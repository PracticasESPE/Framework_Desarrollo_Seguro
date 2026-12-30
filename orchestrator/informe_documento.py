"""Informe de evidencia de un documento desde el dashboard: generarlo, verlo y descargarlo.

Se arma con lo que dejaron las fases en disco, sobre la última generación. Neo4j y Pango son
opcionales: sin ellos el informe sale sin la matriz o sin el PDF, y lo dice.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from orchestrator.acceso import auditar, exigir_operador
from orchestrator.api_comun import (
    Carpeta,
    CarpetaArquitectura,
    CarpetaRequisitos,
    CarpetaServicios,
    IdDocumento,
    Registro,
    respuesta_de_error,
)
from orchestrator.architecture import ResultadoCiclo
from orchestrator.config import obtener_configuracion
from orchestrator.documentos import DocumentoNoEncontrado, obtener_documento
from orchestrator.ejecuciones import (
    DocumentoEnBorrado,
    EjecucionEnCurso,
    nombre_modelo_requisitos,
    ultima_fase3,
)
from orchestrator.gates.revision import ARCHIVO_GATE1, ResultadoGate1
from orchestrator.generation import ErrorParametros
from orchestrator.generation.sistema import ARCHIVO_RESUMEN
from orchestrator.generation.trazabilidad import ErrorTrazabilidad
from orchestrator.ingest import ModeloRequisitos
from orchestrator.knowledge import ErrorGrafo, conectar
from orchestrator.knowledge.registro import listar_decisiones
from orchestrator.report.cadena import DocumentosDistintos, registrar_cadena
from orchestrator.report.datos import Informe, construir_informe
from orchestrator.report.evidencia import ErrorEvidencia
from orchestrator.report.informe import generar_informe
from orchestrator.report.matriz import Matriz, consultar_matriz
from orchestrator.report.metricas import Metricas, calcular_metricas, gates_del_documento
from orchestrator.report.pdf import ErrorPdf, generar_pdf
from orchestrator.trabajos_fases_5_8 import ARCHIVO_GATE2, gate1_vigente, gate2_guardado

log = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(exigir_operador)])

CARPETA_INFORME = "informe"
RESUMEN = "resumen.json"
Formato = Literal["html", "pdf", "json"]
ARCHIVOS: dict[str, tuple[str, str]] = {
    "html": ("informe_evidencia.html", "text/html"),
    "pdf": ("informe_evidencia.pdf", "application/pdf"),
    "json": ("metricas.json", "application/json"),
}


class ResumenInforme(BaseModel):
    fecha: datetime
    metricas: Metricas
    matriz: Matriz | None = Field(description="None si Neo4j no estaba disponible")
    avisos: list[str] = Field(description="Lo que le falta a este informe y por qué")
    formatos: list[Formato]
    vigente: bool = Field(
        default=True, description="False si una fase cambió algo después de generarlo"
    )


def _ultima(carpeta: Path, servicios: Path, id_documento: str) -> Path:
    try:
        obtener_documento(carpeta, id_documento)
    except DocumentoNoEncontrado as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    ultima = ultima_fase3(servicios, id_documento)
    if ultima is None:
        raise HTTPException(404, "Falta la fase 3: genera los microservicios antes del informe")
    return ultima


def _gate1(ultima: Path) -> ResultadoGate1 | None:
    if not gate1_vigente(ultima):
        return None
    try:
        return ResultadoGate1.model_validate_json((ultima / ARCHIVO_GATE1).read_bytes())
    except (OSError, ValidationError):
        return None


def _con_hallazgos(informe: Informe, gate1: ResultadoGate1 | None) -> None:
    """Un documento no guarda sus SARIF: los hallazgos por servicio salen de su Gate 1."""
    revisados = {s.servicio: s for s in gate1.servicios} if gate1 else {}
    for servicio in informe.servicios:
        revisado = revisados.get(servicio.nombre)
        if revisado is None or any(isinstance(h, str) for h in revisado.herramientas.values()):
            continue  # sin un análisis completo no se afirma que no haya hallazgos
        severidades: dict[str, int] = {}
        for herramienta, hallazgos in revisado.herramientas.items():
            if hallazgos:
                servicio.hallazgos_por_herramienta[herramienta] = len(hallazgos)
            for hallazgo in hallazgos:
                severidades[hallazgo.severidad] = severidades.get(hallazgo.severidad, 0) + 1
        servicio.hallazgos_por_severidad = severidades
        servicio.sarif_disponible = True


def _con_matriz(informe: Informe, ultima: Path, requisitos: Path, intentos: Path) -> None:
    config = obtener_configuracion()
    db = config.neo4j_database
    modelo = ModeloRequisitos.model_validate_json(requisitos.read_bytes())
    ciclo = ResultadoCiclo.model_validate_json(intentos.read_bytes())
    driver = conectar(config)
    try:
        # Una ejecución por generación: repetir el informe la actualiza en vez de duplicarla.
        cadena = registrar_cadena(driver, ultima, modelo, ciclo, f"informe-{ultima.name}", db)
        informe.matriz = consultar_matriz(driver, cadena.ejecucion_id, db)
        informe.decisiones = listar_decisiones(driver, cadena.ejecucion_id, db)
    finally:
        driver.close()
    for clave, n in cadena.evidencia.perdidos.items():
        informe.avisos.append(f"{n} {clave} no se pudieron enlazar con su requisito o archivo.")


@router.post(
    "/documentos/{id_documento}/informe",
    tags=["documentos"],
    summary="Generar el informe de evidencia de la última generación",
    responses={
        404: respuesta_de_error("El documento no existe o le falta la fase 3"),
        409: respuesta_de_error("El motor está procesando el documento"),
    },
)
def crear_informe(
    id_documento: IdDocumento,
    carpeta: Carpeta,
    destino: CarpetaRequisitos,
    destino_arquitectura: CarpetaArquitectura,
    destino_servicios: CarpetaServicios,
    registro: Registro,
    request: Request,
) -> ResumenInforme:
    """No usa el LLM. Tarda más con Neo4j, porque registra la trazabilidad antes de consultarla."""
    ultima = _ultima(carpeta, destino_servicios, id_documento)
    try:
        # Una fase a la vez que el informe mezclaría datos de antes y de después.
        with registro.sin_ejecutar(id_documento):
            resumen = _generar(
                ultima,
                destino / nombre_modelo_requisitos(id_documento),
                destino_arquitectura / f"{id_documento}.intentos.json",
            )
    except (EjecucionEnCurso, DocumentoEnBorrado) as error:
        raise HTTPException(
            409, "El motor está trabajando con este documento: espera a que termine"
        ) from error
    auditar(request, "informe_generado", documento=id_documento)
    return resumen


def _generar(ultima: Path, requisitos: Path, intentos: Path) -> ResumenInforme:
    try:
        informe = construir_informe(ultima / ARCHIVO_RESUMEN, ultima / "sin-sarif")
    except (OSError, ValueError, KeyError) as error:
        log.exception("No se pudo leer el resumen de %s", ultima.name)
        raise HTTPException(500, "El resumen de la fase 3 no se puede leer") from error
    gate1 = _gate1(ultima)
    _con_hallazgos(informe, gate1)
    ciclo = None
    try:
        _con_matriz(informe, ultima, requisitos, intentos)
    except FileNotFoundError:
        informe.avisos.append(
            "Sin matriz de trazabilidad: faltan los requisitos de la fase 1 o la fase 2."
        )
    except ErrorGrafo:
        log.warning("Informe sin matriz: Neo4j no está disponible", exc_info=True)
        informe.avisos.append("Sin matriz de trazabilidad: Neo4j no está disponible.")
    except (ErrorTrazabilidad, ErrorParametros, ErrorEvidencia, DocumentosDistintos, ValueError):
        log.exception("Informe sin matriz: los datos de las fases no encajan")
        informe.avisos.append(
            "Sin matriz de trazabilidad: la arquitectura guardada no corresponde a los servicios "
            "generados. Vuelve a ejecutar la fase 3."
        )
    try:
        ciclo = ResultadoCiclo.model_validate_json(intentos.read_bytes())
    except (OSError, ValidationError):
        pass  # las métricas de arquitectura quedan «sin datos»
    informe.metricas = calcular_metricas(
        ultima,
        ultima,
        matriz=informe.matriz,
        ciclo=ciclo,
        gates=gates_del_documento(gate1, gate2_guardado(ultima)),
    )

    salida = ultima / CARPETA_INFORME
    html = generar_informe(informe, salida / ARCHIVOS["html"][0])
    formatos: list[Formato] = ["html", "json"]
    (salida / ARCHIVOS["json"][0]).write_text(
        informe.metricas.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    pdf = salida / ARCHIVOS["pdf"][0]
    pdf.unlink(missing_ok=True)  # el de un informe anterior no corresponde a este
    try:
        generar_pdf(html.read_text(encoding="utf-8"), pdf)
        formatos.insert(1, "pdf")
    except ErrorPdf:
        informe.avisos.append(
            "Sin PDF: a este equipo le faltan las librerías de Pango. La imagen del motor las trae."
        )
    resumen = ResumenInforme(
        fecha=datetime.now(UTC),
        metricas=informe.metricas,
        matriz=informe.matriz,
        avisos=informe.avisos,
        formatos=formatos,
    )
    (salida / RESUMEN).write_text(resumen.model_dump_json(indent=2), encoding="utf-8")
    return resumen


def _vigente(ultima: Path) -> bool:
    generado = (ultima / CARPETA_INFORME / RESUMEN).stat().st_mtime_ns
    entradas = (ultima / n for n in (ARCHIVO_RESUMEN, ARCHIVO_GATE1, ARCHIVO_GATE2))
    return all(e.stat().st_mtime_ns <= generado for e in entradas if e.is_file())


@router.get(
    "/documentos/{id_documento}/informe",
    tags=["documentos"],
    summary="El último informe de evidencia, con sus métricas y su matriz",
    responses={404: respuesta_de_error("No hay informe de la última generación")},
)
def ver_informe(
    id_documento: IdDocumento, carpeta: Carpeta, destino_servicios: CarpetaServicios
) -> ResumenInforme:
    ultima = _ultima(carpeta, destino_servicios, id_documento)
    try:
        resumen = ResumenInforme.model_validate_json(
            (ultima / CARPETA_INFORME / RESUMEN).read_bytes()
        )
        resumen.vigente = _vigente(ultima)
    except (OSError, ValidationError) as error:
        raise HTTPException(404, "Todavía no se ha generado el informe") from error
    return resumen


@router.get(
    "/documentos/{id_documento}/informe/descarga",
    tags=["documentos"],
    summary="Descargar el informe en HTML, PDF o sus métricas en JSON",
    responses={404: respuesta_de_error("El informe no existe en ese formato")},
)
def descargar_informe(
    id_documento: IdDocumento,
    carpeta: Carpeta,
    destino_servicios: CarpetaServicios,
    formato: Annotated[Formato, Query()],
) -> FileResponse:
    nombre, tipo = ARCHIVOS[formato]
    ruta = _ultima(carpeta, destino_servicios, id_documento) / CARPETA_INFORME / nombre
    if not ruta.is_file():
        raise HTTPException(404, "El informe no existe en ese formato")
    # Siempre como adjunto: el HTML no se abre dentro de la sesión del dashboard.
    return FileResponse(
        ruta, media_type=tipo, filename=nombre, headers={"X-Content-Type-Options": "nosniff"}
    )
