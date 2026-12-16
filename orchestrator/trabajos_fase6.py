"""La fase 6 lanzada desde la API: la IA propone correcciones y una persona decide.

Parte de `refinamiento.json` (fase 5). Gasta llamadas al LLM y ejecuta tsc, Jest y ESLint sobre una
copia de cada servicio; el código generado no cambia hasta que alguien aplica una propuesta.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ValidationError

from orchestrator.documentos import DocumentoCargado
from orchestrator.ejecuciones import Ejecucion, ErrorFase, Trabajo, ultima_fase3
from orchestrator.generation.sistema import ESPERAS_LIMITE_S, LLMConEsperas
from orchestrator.llm import ProveedorLLM
from orchestrator.refinement import correcciones
from orchestrator.refinement.banco import abrir_banco
from orchestrator.refinement.entrada import ARCHIVO_REFINAMIENTO
from orchestrator.refinement.priorizar import Prioridad
from orchestrator.resultados_fases import ResultadoCorrecciones

log = logging.getLogger(__name__)

NOMBRE_FASE6 = "Proponer correcciones"
ESPERAS_S = ESPERAS_LIMITE_S


class _ListaDeLaFase5(BaseModel):
    """Lo único que hace falta de `refinamiento.json`, que no guarda los hallazgos en bruto."""

    priorizados: list[Prioridad]


def vista(
    documento: DocumentoCargado, carpeta: Path, guardadas: correcciones.Correcciones
) -> ResultadoCorrecciones:
    """Lo que se enseña de las propuestas: sin los datos que solo sirven para aplicarlas."""
    return ResultadoCorrecciones.model_validate(
        {"documento": documento.nombre, "carpeta": carpeta.name, **guardadas.model_dump()}
    )


def correcciones_guardadas(
    documento: DocumentoCargado, carpeta: Path | None
) -> ResultadoCorrecciones | None:
    guardadas = None if carpeta is None else correcciones.guardadas(carpeta)
    return None if guardadas is None else vista(documento, carpeta, guardadas)


def detalle_de(resultado: ResultadoCorrecciones) -> str:
    cuantas = Counter(p.estado for p in resultado.propuestas)
    if cuantas["lista"]:
        return f"{cuantas['lista']} por revisar"
    if cuantas["aplicada"] == 1:
        return "1 aplicada"
    if cuantas["aplicada"]:
        return f"{cuantas['aplicada']} aplicadas"
    return "Nada por aplicar"


def trabajo_fase6(
    documento: DocumentoCargado,
    carpeta_servicios: Path,
    crear_llm: Callable[[], ProveedorLLM],
    abrir: correcciones.AbrirBanco = abrir_banco,
) -> Trabajo:
    def trabajo(ejecucion: Ejecucion) -> None:
        ejecucion.publicar("fase", NOMBRE_FASE6, fase=6, estado="en_curso", progreso=0.0)
        destino = ultima_fase3(carpeta_servicios, documento.id)
        if destino is None:
            raise ErrorFase("Falta la fase 3: genera los microservicios antes")
        herramientas = _herramientas(ejecucion, crear_llm, abrir)
        try:
            encontradas = correcciones.buscar_correcciones(
                destino, _priorizados(destino), herramientas
            )
        except correcciones.IASinRespuesta as error:
            raise ErrorFase(f"{error}. Vuelve a intentarlo más tarde") from error
        correcciones.guardar(destino, encontradas)
        resultado = vista(documento, destino, encontradas)
        mensaje = detalle_de(resultado)
        ejecucion.publicar("resultado", mensaje, fase=6, progreso=1.0, correcciones=resultado)
        ejecucion.publicar("fase", NOMBRE_FASE6, fase=6, estado="completada", progreso=1.0)

    return trabajo


def _priorizados(carpeta: Path) -> list[Prioridad]:
    try:
        archivo = (carpeta / ARCHIVO_REFINAMIENTO).read_bytes()
        return _ListaDeLaFase5.model_validate_json(archivo).priorizados
    except (OSError, ValidationError) as error:
        log.warning("Fase 6 sin la lista priorizada: %s", error)
        raise ErrorFase("La lista de la fase 5 no se puede leer: vuelve a priorizar") from error


def _herramientas(
    ejecucion: Ejecucion,
    crear_llm: Callable[[], ProveedorLLM],
    abrir: correcciones.AbrirBanco,
) -> correcciones.Herramientas:
    def avance(mensaje: str, progreso: float | None = None) -> None:
        campos = {} if progreso is None else {"progreso": round(min(progreso, 1.0), 3)}
        ejecucion.publicar("avance", mensaje, fase=6, **campos)

    llm = LLMConEsperas(
        crear_llm(),
        esperar=ejecucion.esperar,
        avisar=avance,
        comprobar_cancelacion=ejecucion.comprobar_cancelacion,
        esperas_s=ESPERAS_S,
    )
    return correcciones.Herramientas(llm, abrir, avance, ejecucion.comprobar_cancelacion)
