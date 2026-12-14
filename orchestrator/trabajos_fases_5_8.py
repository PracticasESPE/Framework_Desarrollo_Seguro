"""Las fases 5, 7 y 8 lanzadas desde la API: priorizar, integrar y pasar el Gate 2.

Ninguna usa el LLM. Parten de la última generación de la fase 3 y guardan su resultado junto a
ella. Un resultado solo vale mientras sea más reciente que lo que usó: repetir una fase anterior
deja pendientes las siguientes.

La fase 8 ejecuta el código generado (para obtener sus contratos OpenAPI), igual que la fase 3
con sus pruebas: scripts/gate2.sh le quita los secretos del entorno.
"""

from __future__ import annotations

import logging
import re
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ValidationError

from orchestrator.documentos import DocumentoCargado
from orchestrator.ejecuciones import Ejecucion, ErrorFase, Trabajo, ultima_fase3
from orchestrator.gates.decision import (
    DecisionGate,
    EntradaGate,
    ErrorDecision,
    construir_entrada,
)
from orchestrator.gates.decision import evaluar as evaluar_con_opa
from orchestrator.gates.ejecucion import RAIZ, CorrerGate, correr_gate2
from orchestrator.gates.integracion import SARIF_DEL_SISTEMA, contratos_del_sistema
from orchestrator.gates.revision import ARCHIVO_GATE1, ResultadoGate1
from orchestrator.generation.dependencias import ErrorDependencias, verificar_servicio
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema
from orchestrator.integration.compose import (
    ARCHIVO_COMPOSE,
    ARCHIVO_DINAMICO_LOCAL,
    ARCHIVO_REALM_LOCAL,
    ErrorIntegracion,
    escribir_integracion,
    leer_servicios,
)
from orchestrator.resultados_fases import (
    MAXIMO_PRIORIZADOS,
    HallazgoPriorizado,
    ResultadoGate2,
    ResultadoPriorizacion,
    ResultadoSistemaIntegrado,
    RutaDelSistema,
)

log = logging.getLogger(__name__)

ARCHIVO_PRIORIZACION = "priorizacion.json"
ARCHIVO_INTEGRACION = "integracion.json"
ARCHIVO_GATE2 = "gate2.json"
NOMBRE_FASE5 = "Priorizar los hallazgos"
NOMBRE_FASE7 = "Integración del sistema"
NOMBRE_FASE8 = "Security Gate 2: contratos e integración"
# Las filas de la tabla del script que significan que el gate no llegó a comprobar algo.
_NO_TERMINO = re.compile(
    r"^\| (?P<nombre>.+?) \| ERROR DE LA HERRAMIENTA \(codigo \d+\) \|$"
    r"|^\| (?P<prueba>Autoprueba de las reglas propias|Conftest: pruebas de las políticas)"
    r" \| HALLAZGOS \|$"
)
_PASOS_GATE2 = {
    "=== 2/4": ("Comprobando las reglas propias de Spectral", 0.6),
    "=== 3/4": ("Spectral: reglas OWASP API Top 10 sobre los contratos", 0.7),
    "=== 4/4": ("Conftest: políticas sobre el Docker Compose", 0.8),
}
_SERVICIO_GATE2 = re.compile(r"^--- (?P<servicio>[a-z][a-z0-9_]*) ---$")

Evaluar = Callable[[EntradaGate], DecisionGate]


# --- Lo guardado ---


def _vigente(archivo: Path, *origenes: Path) -> bool:
    """Si `archivo` existe y no es anterior a lo que se usó para producirlo."""
    try:
        fecha = archivo.stat().st_mtime_ns
        return all(origen.stat().st_mtime_ns <= fecha for origen in origenes)
    except OSError:
        return False


def _leer[Resultado: BaseModel](
    modelo: type[Resultado], archivo: Path, *origenes: Path
) -> Resultado | None:
    if not _vigente(archivo, *origenes):
        return None
    try:
        return modelo.model_validate_json(archivo.read_bytes())
    except (OSError, ValidationError):
        return None


def gate1_vigente(carpeta: Path) -> bool:
    return _vigente(carpeta / ARCHIVO_GATE1, carpeta / ARCHIVO_RESUMEN)


def priorizacion_guardada(carpeta: Path) -> ResultadoPriorizacion | None:
    return _leer(
        ResultadoPriorizacion,
        carpeta / ARCHIVO_PRIORIZACION,
        carpeta / ARCHIVO_RESUMEN,
        carpeta / ARCHIVO_GATE1,
    )


def integracion_guardada(carpeta: Path) -> ResultadoSistemaIntegrado | None:
    return _leer(
        ResultadoSistemaIntegrado, carpeta / ARCHIVO_INTEGRACION, carpeta / ARCHIVO_RESUMEN
    )


def gate2_guardado(carpeta: Path) -> ResultadoGate2 | None:
    """La decisión caduca si se rehace una fase anterior o cambian el Compose, las rutas o el
    realm. No detecta ediciones a mano del código de los servicios."""
    if integracion_guardada(carpeta) is None:
        return None
    revisado = (ARCHIVO_INTEGRACION, ARCHIVO_COMPOSE, ARCHIVO_DINAMICO_LOCAL, ARCHIVO_REALM_LOCAL)
    return _leer(ResultadoGate2, carpeta / ARCHIVO_GATE2, *(carpeta / a for a in revisado))


def sin_servicios_completos(carpeta: Path) -> bool:
    try:
        return not _servicios_completos(carpeta)
    except ErrorFase:
        return False  # el resumen no se lee: la fase 7 lo dice con su motivo


def _sistema(carpeta: Path) -> ResultadoSistema:
    try:
        return ResultadoSistema.model_validate_json((carpeta / ARCHIVO_RESUMEN).read_bytes())
    except (OSError, ValidationError) as error:
        raise ErrorFase("El resumen de la fase 3 no se puede leer: vuelve a generarla") from error


def _omitidos(carpeta: Path) -> list[str]:
    return [s.servicio for s in _sistema(carpeta).servicios if not s.completo]


# --- Común a los trabajos ---


def _guardar(archivo: Path, resultado: BaseModel) -> None:
    archivo.write_text(resultado.model_dump_json(indent=2), encoding="utf-8")


def _sin_rutas(texto: str, carpeta: Path) -> str:
    """Los mensajes de las fases llevan la ruta completa: al dashboard solo llega el nombre."""
    for ruta in (carpeta.resolve(), carpeta):
        texto = texto.replace(ruta.as_posix(), carpeta.name).replace(str(ruta), carpeta.name)
    return texto


def _carpeta_o_error(carpeta_servicios: Path, id_documento: str) -> Path:
    destino = ultima_fase3(carpeta_servicios, id_documento)
    if destino is None:
        raise ErrorFase("Falta la fase 3: genera los microservicios antes")
    return destino


def _avisador(ejecucion: Ejecucion, fase: int) -> Callable[..., None]:
    def avance(mensaje: str, progreso: float | None = None) -> None:
        campos = {} if progreso is None else {"progreso": round(min(progreso, 1.0), 3)}
        ejecucion.publicar("avance", mensaje, fase=fase, **campos)

    return avance


# --- Fase 5 ---


def trabajo_fase5(documento: DocumentoCargado, carpeta_servicios: Path) -> Trabajo:
    """Junta los hallazgos del Gate 1 con lo que la fase 3 dejó pendiente y los ordena."""

    def trabajo(ejecucion: Ejecucion) -> None:
        from orchestrator.refinement.entrada import ErrorEntrada, refinar_carpeta

        ejecucion.publicar("fase", NOMBRE_FASE5, fase=5, estado="en_curso", progreso=0.0)
        destino = _carpeta_o_error(carpeta_servicios, documento.id)
        _avisador(ejecucion, 5)("Se identifican y ordenan los hallazgos de los servicios", 0.3)
        try:
            refinamiento = refinar_carpeta(destino)
        except ErrorEntrada as error:
            raise ErrorFase(_sin_rutas(str(error), destino)) from error
        resultado = _resumen_priorizacion(documento.nombre, destino, refinamiento)
        _guardar(destino / ARCHIVO_PRIORIZACION, resultado)
        mensaje = f"{resultado.total} hallazgos ordenados por urgencia"
        ejecucion.publicar("resultado", mensaje, fase=5, progreso=1.0, priorizacion=resultado)
        ejecucion.publicar("fase", NOMBRE_FASE5, fase=5, estado="completada", progreso=1.0)

    return trabajo


def _resumen_priorizacion(documento: str, destino: Path, refinamiento) -> ResultadoPriorizacion:  # noqa: ANN001
    entrada = refinamiento.entrada
    priorizados = refinamiento.priorizados
    # refinar_carpeta ya lo leyó y lo validó.
    gate1 = ResultadoGate1.model_validate_json((destino / ARCHIVO_GATE1).read_bytes())
    return ResultadoPriorizacion(
        documento=documento,
        carpeta=destino.name,
        sin_aprobar=len(gate1.servicios) - gate1.aprobados,
        total=entrada.total,
        del_gate1=entrada.por_origen.get("gate1", 0),
        pendientes=entrada.por_origen.get("pendientes", 0),
        por_severidad=Counter(p.identificado.hallazgo.severidad for p in priorizados),
        primeros=[_hallazgo_priorizado(p) for p in priorizados[:MAXIMO_PRIORIZADOS]],
    )


def _hallazgo_priorizado(prioridad) -> HallazgoPriorizado:  # noqa: ANN001
    from orchestrator.refinement.identificar import SIN_CWE

    hallazgo = prioridad.identificado.hallazgo
    return HallazgoPriorizado(
        puesto=prioridad.puesto,
        severidad=hallazgo.severidad,
        cwe=[cwe for cwe in prioridad.identificado.cwe if cwe != SIN_CWE],
        herramienta=hallazgo.herramienta,
        regla=hallazgo.regla_id,
        archivo=hallazgo.archivo,
        linea=hallazgo.linea_inicio,
        mensaje=hallazgo.mensaje,
    )


# --- Fase 7 ---


def trabajo_fase7(documento: DocumentoCargado, carpeta_servicios: Path) -> Trabajo:
    """Escribe el Compose, las rutas del gateway y el realm junto a los servicios."""

    def trabajo(ejecucion: Ejecucion) -> None:
        ejecucion.publicar("fase", NOMBRE_FASE7, fase=7, estado="en_curso", progreso=0.0)
        destino = _carpeta_o_error(carpeta_servicios, documento.id)
        # Si algo falla a medias, lo anterior ya no describe lo que hay en la carpeta.
        (destino / ARCHIVO_INTEGRACION).unlink(missing_ok=True)
        _avisador(ejecucion, 7)("Se escriben el Compose, las rutas y el realm", 0.3)
        resultado = _integrar(documento.nombre, destino)
        _guardar(destino / ARCHIVO_INTEGRACION, resultado)
        mensaje = f"{len(resultado.rutas)} servicios integrados"
        ejecucion.publicar("resultado", mensaje, fase=7, progreso=1.0, integracion=resultado)
        ejecucion.publicar("fase", NOMBRE_FASE7, fase=7, estado="completada", progreso=1.0)

    return trabajo


def _integrar(documento: str, destino: Path) -> ResultadoSistemaIntegrado:
    try:
        escrito = escribir_integracion(destino)
        servicios = leer_servicios(destino)
    except ErrorIntegracion as error:
        if isinstance(error.__cause__, OSError):
            log.warning("Fase 7 sin poder escribir: %s", error)
            raise ErrorFase(
                "No se pudo escribir junto a los servicios: cierra los programas que tengan "
                "abiertos sus archivos y vuelve a intentarlo"
            ) from error
        raise ErrorFase(_sin_rutas(str(error), destino)) from error
    return ResultadoSistemaIntegrado(
        documento=documento,
        carpeta=destino.name,
        rutas=[RutaDelSistema(servicio=s.servicio, prefijo=s.prefijo) for s in servicios],
        archivos=escrito.archivos,
        realm=escrito.realm,
        con_eventos=escrito.con_eventos,
        env_creado=escrito.env_creado,
        omitidos=_omitidos(destino),
    )


# --- Fase 8 ---


def trabajo_fase8(
    documento: DocumentoCargado,
    carpeta_servicios: Path,
    correr: CorrerGate | None = None,
    evaluar: Evaluar | None = None,
    salida: Path | None = None,
) -> Trabajo:
    """Corre scripts/gate2.sh sobre el sistema integrado y pide a OPA la decisión.

    Que OPA rechace el sistema no es un fallo de la fase: es el resultado que se muestra. Que
    una herramienta no termine sí lo es, para no decidir sin haber comprobado.
    """

    def trabajo(ejecucion: Ejecucion) -> None:
        ejecucion.publicar("fase", NOMBRE_FASE8, fase=8, estado="en_curso", progreso=0.0)
        destino = _carpeta_o_error(carpeta_servicios, documento.id)
        if integracion_guardada(destino) is None:
            raise ErrorFase("Falta la fase 7: integra el sistema antes de pasar el Gate 2")
        # Como hace el script con los suyos: una decisión anterior no pasa por la de ahora.
        (destino / ARCHIVO_GATE2).unlink(missing_ok=True)
        _comprobar_dependencias(destino)
        inicio = time.perf_counter()
        _correr_script(ejecucion, destino, correr or correr_gate2)
        _avisador(ejecucion, 8)("Comprobaciones terminadas: OPA decide", 0.95)
        # El script escribe siempre en la salida del repositorio.
        decision, contratos = _decidir(destino, salida or RAIZ / "salida", evaluar)
        resultado = ResultadoGate2(
            documento=documento.nombre,
            carpeta=destino.name,
            aprobado=decision.aprobado,
            justificacion=decision.justificacion,
            criterios=decision.criterios,
            bloqueantes=[m.motivo for m in decision.bloqueantes],
            advertencias=[m.motivo for m in decision.advertencias],
            contratos=contratos,
            omitidos=_omitidos(destino),
            segundos=round(time.perf_counter() - inicio, 1),
        )
        _guardar(destino / ARCHIVO_GATE2, resultado)
        mensaje = "Gate 2 aprobado" if resultado.aprobado else "Gate 2 rechazado"
        ejecucion.publicar("resultado", mensaje, fase=8, progreso=1.0, gate2=resultado)
        ejecucion.publicar("fase", NOMBRE_FASE8, fase=8, estado="completada", progreso=1.0)

    return trabajo


def _servicios_completos(destino: Path) -> list[str]:
    return [s.servicio for s in _sistema(destino).servicios if s.completo]


def _comprobar_dependencias(destino: Path) -> None:
    """El script instala lo que falte: antes, lo mismo que exige la fase 3 (lista permitida)."""
    for servicio in _servicios_completos(destino):
        try:
            problemas = verificar_servicio(destino / servicio)
        except ErrorDependencias as error:
            raise ErrorFase(_sin_rutas(str(error), destino)) from error
        if problemas:
            detalle = "; ".join(str(p) for p in problemas[:10])
            raise ErrorFase(f"Dependencias no permitidas en {servicio}: {detalle}")


class _SalidaDelGate2:
    """Convierte las líneas del script en avance y apunta lo que no llegó a comprobarse."""

    def __init__(self, avance: Callable[..., None], destino: Path) -> None:
        self.avance = avance
        self.destino = destino
        self.servicios = _servicios_completos(destino)
        self.errores: list[str] = []
        self.sin_terminar: list[str] = []

    def leer(self, linea: str) -> None:
        if linea.startswith("::error::"):
            self.errores.append(_sin_rutas(linea.removeprefix("::error::"), self.destino))
            self.avance(self.errores[-1])
        elif linea.startswith(("::warning::", "::notice::")):
            self.avance(_sin_rutas(linea.split("::", 2)[2], self.destino))
        elif fila := _NO_TERMINO.match(linea):
            self.sin_terminar.append(fila["nombre"] or fila["prueba"])
        elif paso := _PASOS_GATE2.get(linea[:7]):
            self.avance(*paso)
        elif marca := _SERVICIO_GATE2.match(linea):
            self._contrato(marca["servicio"])

    def _contrato(self, servicio: str) -> None:
        if servicio not in self.servicios:
            return
        posicion = self.servicios.index(servicio) + 1
        self.avance(
            f"{servicio} ({posicion}/{len(self.servicios)}): contrato OpenAPI "
            "(instala, compila y ejecuta el servicio)",
            0.55 * (posicion - 1) / len(self.servicios),
        )


def _correr_script(ejecucion: Ejecucion, destino: Path, correr: CorrerGate) -> None:
    """Corre el script, publica el avance y falla si algo quedó sin comprobar."""
    salida = _SalidaDelGate2(_avisador(ejecucion, 8), destino)
    codigo = correr(destino, salida.leer, ejecucion.comprobar_cancelacion)
    if codigo not in (0, 1):
        motivo = salida.errores[-1] if salida.errores else f"terminó con el código {codigo}"
        raise ErrorFase(f"El Gate 2 no pudo ejecutarse: {motivo}")
    if salida.sin_terminar:
        raise ErrorFase(
            f"El Gate 2 no terminó estas comprobaciones: {'; '.join(salida.sin_terminar)}. "
            "No se pide la decisión sin ellas"
        )


def _decidir(
    destino: Path, salida: Path, evaluar: Evaluar | None
) -> tuple[DecisionGate, list[str]]:
    """La decisión de OPA sobre lo que dejó el script y los servicios que tienen contrato."""
    try:
        contratos = contratos_del_sistema(destino, salida)
        entrada = construir_entrada(2, salida, salida / SARIF_DEL_SISTEMA, contratos=contratos)
        decision = (evaluar or evaluar_con_opa)(entrada)
    except (ErrorDecision, ErrorIntegracion, OSError, ValueError) as error:
        log.warning("Fase 8 sin decisión: %s", error, exc_info=True)
        raise ErrorFase(
            "No se pudo pedir la decisión a OPA: comprueba que está instalado (consulta el log "
            "del motor)"
        ) from error
    return decision, [c.stem for c in contratos if c.is_file() and c.stat().st_size > 0]
