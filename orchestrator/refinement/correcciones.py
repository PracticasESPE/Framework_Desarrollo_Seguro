"""Fase 6: proponer correcciones para los hallazgos priorizados y aplicar las que se aprueben.

Por cada entidad con hallazgos, el LLM reescribe las reglas del punto de extensión de su
service.ts. La propuesta se prueba en una copia del servicio (`Banco`) y se guarda en
`correcciones.json`; el código solo cambia cuando alguien la aplica.
"""

from __future__ import annotations

import difflib
import hashlib
import logging
import os
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, Field, ValidationError

from orchestrator.gates.hallazgos import Hallazgo
from orchestrator.gates.revision import ARCHIVO_GATE1
from orchestrator.generation.logica import (
    ErrorLogica,
    ResultadoLogica,
    insertar_logica,
    problemas_del_codigo,
    solo_codigo,
)
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema, ServicioGenerado
from orchestrator.llm.base import ErrorLLM, ErrorProveedorLLM, ProveedorLLM, mensaje_breve
from orchestrator.llm.prompts.correccion import Correccion, prompt_correccion
from orchestrator.llm.prompts.logica import LogicaEntidad
from orchestrator.refinement.priorizar import Prioridad

log = logging.getLogger(__name__)

ARCHIVO_CORRECCIONES = "correcciones.json"
# Lo que deja de valer cuando cambia el código de un servicio.
INVALIDA_AL_APLICAR = (ARCHIVO_GATE1, "gate2.json")
MAXIMO_ENTIDADES = 10
INTENTOS = 2

FUERA_DEL_PUNTO = (
    "Está fuera de las reglas de negocio, que es lo único que escribe la IA: lo corrige una persona"
)
SIN_CAMBIOS = "La IA no propuso ningún cambio para esto: revísalo a mano"
SIN_TURNO = (
    f"Se intentan {MAXIMO_ENTIDADES} archivos por vez: aplica estas propuestas y vuelve a buscar"
)


class ErrorPropuesta(Exception):
    """La propuesta no se puede aplicar o descartar. El mensaje se puede mostrar."""


class PropuestaNoExiste(Exception):
    """No hay ninguna propuesta vigente con ese número."""


class IASinRespuesta(Exception):
    """El LLM no respondió a ninguna petición: no hay nada que mostrar."""


Aviso = tuple[str, str]
"""Un aviso de ESLint sin su línea, que cambia al editar: (regla, mensaje)."""


class Banco(Protocol):
    """Donde se prueba una propuesta sin tocar el servicio."""

    def problemas_previos(self) -> list[str]:
        """Por qué no se puede probar nada en este servicio; vacío si se puede."""
        ...

    def probar(self, archivo: str, contenido: str, por_corregir: list[Aviso]) -> list[str]:
        """Por qué `contenido` no vale como `archivo` del servicio; vacío si vale."""
        ...


AbrirBanco = Callable[[Path], AbstractContextManager[Banco]]


class Propuesta(BaseModel):
    id: int = 0
    estado: Literal["lista", "aplicada", "descartada", "manual"]
    severidad: str
    servicio: str
    archivo: str | None = None
    hallazgos: list[str]
    explicacion: str | None = None
    diff: str | None = None
    motivo: str | None = None
    # Para aplicarla: la entidad, la huella del archivo que se probó y las reglas nuevas.
    entidad: str | None = None
    huella: str | None = None
    logica: LogicaEntidad | None = None


class Correcciones(BaseModel):
    """Se guarda en <carpeta de los servicios>/correcciones.json."""

    propuestas: list[Propuesta] = Field(default_factory=list)


@dataclass(frozen=True)
class Objetivo:
    """Los hallazgos de una entidad, que se corrigen juntos."""

    servicio: ServicioGenerado
    entidad: str
    hallazgos: tuple[Hallazgo, ...]

    @property
    def archivo_en_servicio(self) -> str:
        return f"src/{_archivo_de(self.entidad)}"

    @property
    def archivo(self) -> str:
        return f"{self.servicio.carpeta}/{self.archivo_en_servicio}"


def _sin_aviso(mensaje: str, progreso: float | None = None) -> None:
    del mensaje, progreso


@dataclass(frozen=True)
class Herramientas:
    """Con qué se buscan las correcciones."""

    llm: ProveedorLLM
    abrir_banco: AbrirBanco
    avance: Callable[..., None] = _sin_aviso
    comprobar_cancelacion: Callable[[], None] = field(default=lambda: None)


def _archivo_de(entidad: str) -> str:
    return f"{entidad.replace('_', '-')}.service.ts"


def _huella(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


# --- Qué se intenta ----------------------------------------------------------------------------


def agrupar(
    priorizados: Iterable[Prioridad], sistema: ResultadoSistema
) -> tuple[list[Objetivo], list[Hallazgo]]:
    """Los hallazgos por entidad, en orden de urgencia, y aparte los que no son de ninguna."""
    entidades = {
        f"{s.carpeta}/src/{_archivo_de(e.nombre)}": (s, e.nombre)
        for s in sistema.servicios
        for e in s.entidades
    }
    propios: dict[str, list[Hallazgo]] = {}
    fuera: list[Hallazgo] = []
    for prioridad in priorizados:
        hallazgo = prioridad.identificado.hallazgo
        if hallazgo.archivo in entidades:
            propios.setdefault(hallazgo.archivo, []).append(hallazgo)
        else:
            fuera.append(hallazgo)
    objetivos = [Objetivo(*entidades[a], tuple(h)) for a, h in propios.items()]
    return objetivos, fuera


# --- Proponer ----------------------------------------------------------------------------------


def buscar_correcciones(
    carpeta: Path, priorizados: list[Prioridad], herramientas: Herramientas
) -> Correcciones:
    """Una propuesta por entidad con hallazgos. No modifica los servicios."""
    objetivos, fuera = agrupar(priorizados, _leer_sistema(carpeta))
    propuestas = _Busqueda(carpeta, herramientas).correr(objetivos)
    propuestas += [_manual_de_fuera(h) for h in fuera]
    for numero, propuesta in enumerate(propuestas, 1):
        propuesta.id = numero
    return Correcciones(propuestas=propuestas)


def _leer_sistema(carpeta: Path) -> ResultadoSistema:
    return ResultadoSistema.model_validate_json((carpeta / ARCHIVO_RESUMEN).read_bytes())


def _manual(objetivo: Objetivo, motivo: str) -> Propuesta:
    return Propuesta(
        estado="manual",
        severidad=objetivo.hallazgos[0].severidad.value,
        servicio=objetivo.servicio.servicio,
        archivo=objetivo.archivo,
        hallazgos=[h.mensaje for h in objetivo.hallazgos],
        motivo=motivo,
    )


def _manual_de_fuera(hallazgo: Hallazgo) -> Propuesta:
    servicio = (hallazgo.archivo or "").split("/", 1)[0]
    return Propuesta(
        estado="manual",
        severidad=hallazgo.severidad.value,
        servicio=servicio,
        archivo=hallazgo.archivo,
        hallazgos=[hallazgo.mensaje],
        motivo=FUERA_DEL_PUNTO,
    )


class _Busqueda:
    """Una pasada por los objetivos. Recuerda si el LLM llegó a responder y por qué dejó de."""

    def __init__(self, carpeta: Path, herramientas: Herramientas) -> None:
        self.carpeta = carpeta
        self.h = herramientas
        self.respondio = False
        self.corte: str | None = None
        self.hechos = 0

    def correr(self, objetivos: list[Objetivo]) -> list[Propuesta]:
        intentados, sin_turno = objetivos[:MAXIMO_ENTIDADES], objetivos[MAXIMO_ENTIDADES:]
        total = len(intentados)
        resultado: dict[str, Propuesta] = {}
        por_servicio = sorted(intentados, key=lambda o: o.servicio.carpeta)
        for _, grupo in groupby(por_servicio, key=lambda o: o.servicio.carpeta):
            for objetivo, propuesta in self._de_un_servicio(list(grupo), total):
                resultado[objetivo.archivo] = propuesta
        if self.corte and not self.respondio:
            raise IASinRespuesta(self.corte)
        ordenadas = [resultado[o.archivo] for o in intentados]
        return ordenadas + [_manual(o, SIN_TURNO) for o in sin_turno]

    def _de_un_servicio(self, objetivos: list[Objetivo], total: int):
        servicio = self.carpeta / objetivos[0].servicio.carpeta
        with self.h.abrir_banco(servicio) as banco:
            previos = banco.problemas_previos()
            for objetivo in objetivos:
                self.h.comprobar_cancelacion()
                self.h.avance(f"Corrigiendo {objetivo.archivo}", self.hechos / total)
                self.hechos += 1
                if previos:
                    yield objetivo, _manual(objetivo, "; ".join(previos))
                else:
                    yield objetivo, self._proponer(objetivo, banco)

    def _proponer(self, objetivo: Objetivo, banco: Banco) -> Propuesta:
        if self.corte:
            return _manual(objetivo, self.corte)
        try:
            return _Intento(self, objetivo, banco).proponer()
        except ErrorProveedorLLM as error:
            self.corte = f"La IA no está disponible ahora ({mensaje_breve(error)})"
            return _manual(objetivo, self.corte)
        except ErrorLLM as error:
            log.warning("Fase 6: respuesta no válida para %s: %s", objetivo.archivo, error)
            return _manual(objetivo, "La IA no devolvió una respuesta válida: revísalo a mano")
        except (ErrorLogica, OSError) as error:
            log.warning("Fase 6: no se pudo preparar %s: %s", objetivo.archivo, error)
            return _manual(objetivo, "El archivo no tiene la forma que generó la fase 3")


class _Intento:
    """Pedir y probar la corrección de una entidad, con un reintento."""

    def __init__(self, busqueda: _Busqueda, objetivo: Objetivo, banco: Banco) -> None:
        self.busqueda = busqueda
        self.objetivo = objetivo
        self.banco = banco
        servicio = busqueda.carpeta / objetivo.servicio.carpeta
        self.original = (servicio / objetivo.archivo_en_servicio).read_text(encoding="utf-8")
        self.anterior = _logica_guardada(servicio, objetivo.entidad)
        # Comprueba el punto de extensión antes de gastar una llamada al LLM.
        insertar_logica(self.original, objetivo.entidad, self.anterior)
        self.esquema = _leer_o_vacio(servicio / "prisma" / "schema.prisma")

    def proponer(self) -> Propuesta:
        motivos: list[str] = []
        for _ in range(INTENTOS):
            self.busqueda.h.comprobar_cancelacion()
            correccion = self._pedir(motivos)
            logica = self._logica(correccion)
            motivos = _problemas_de(correccion)
            if motivos:
                continue
            nuevo = insertar_logica(self.original, self.objetivo.entidad, logica)
            # Cambiar solo comentarios o espacios no es una corrección.
            if _compacto(nuevo) == _compacto(self.original):
                return _manual(self.objetivo, SIN_CAMBIOS)
            motivos = self.banco.probar(
                self.objetivo.archivo_en_servicio, nuevo, _avisos_de(self.objetivo)
            )
            if not motivos:
                return self._lista(correccion, logica, nuevo)
        return _manual(self.objetivo, "La propuesta no pasó las comprobaciones: " + motivos[0])

    def _pedir(self, motivos: list[str]) -> Correccion:
        problemas = [h.mensaje for h in self.objetivo.hallazgos]
        prompt = prompt_correccion(self.original, self.esquema, problemas, motivos or None)
        correccion = prompt.enviar(self.busqueda.h.llm)
        self.busqueda.respondio = True
        return correccion

    def _logica(self, correccion: Correccion) -> LogicaEntidad:
        return self.anterior.model_copy(
            update={
                "reglas_al_crear": correccion.reglas_al_crear,
                "reglas_al_actualizar": correccion.reglas_al_actualizar,
                "reglas_al_eliminar": correccion.reglas_al_eliminar,
                "pendientes": correccion.pendientes,
            }
        )

    def _lista(self, correccion: Correccion, logica: LogicaEntidad, nuevo: str) -> Propuesta:
        archivo = self.objetivo.archivo
        diff = difflib.unified_diff(
            self.original.splitlines(), nuevo.splitlines(), archivo, archivo, lineterm=""
        )
        propuesta = _manual(self.objetivo, "")
        return propuesta.model_copy(
            update={
                "estado": "lista",
                "motivo": None,
                "explicacion": correccion.explicacion,
                "diff": "\n".join(diff),
                "entidad": self.objetivo.entidad,
                "huella": _huella(self.original),
                "logica": logica,
            }
        )


def _compacto(texto: str) -> str:
    return "".join(solo_codigo(texto).split())


def _problemas_de(correccion: Correccion) -> list[str]:
    problemas = []
    for metodo in ("reglas_al_crear", "reglas_al_actualizar", "reglas_al_eliminar"):
        cuerpo = getattr(correccion, metodo)
        problemas += [f"{metodo}: {p}" for p in problemas_del_codigo(cuerpo)]
        if "eslint-disable" in cuerpo or "@ts-" in cuerpo:
            problemas.append(f"{metodo}: no se permite desactivar ESLint ni TypeScript")
    return problemas


def _avisos_de(objetivo: Objetivo) -> list[Aviso]:
    return [(h.regla_id, h.mensaje) for h in objetivo.hallazgos if h.herramienta == "eslint"]


def _leer_o_vacio(archivo: Path) -> str:
    try:
        return archivo.read_text(encoding="utf-8")
    except OSError:
        return ""


def _archivo_logica(servicio: Path, entidad: str) -> Path:
    return servicio / "logica" / f"{entidad}.json"


def _logica_guardada(servicio: Path, entidad: str) -> LogicaEntidad:
    """Las reglas que dejó la fase 3, con su trazabilidad; vacías si no hay registro."""
    try:
        registro = ResultadoLogica.model_validate_json(
            _archivo_logica(servicio, entidad).read_bytes()
        )
    except (OSError, ValidationError):
        registro = None
    if registro is not None and registro.logica is not None:
        return registro.logica
    return LogicaEntidad(reglas_al_crear="", reglas_al_actualizar="", reglas_al_eliminar="")


# --- Lo guardado -------------------------------------------------------------------------------


def guardar(carpeta: Path, correcciones: Correcciones) -> None:
    _escribir(carpeta / ARCHIVO_CORRECCIONES, correcciones.model_dump_json(indent=2))


def guardadas(carpeta: Path) -> Correcciones | None:
    """Las propuestas de la última búsqueda, mientras no se haya rehecho la fase 3."""
    archivo = carpeta / ARCHIVO_CORRECCIONES
    try:
        if archivo.stat().st_mtime_ns < (carpeta / ARCHIVO_RESUMEN).stat().st_mtime_ns:
            return None
        return Correcciones.model_validate_json(archivo.read_bytes())
    except (OSError, ValidationError):
        return None


def _escribir(archivo: Path, texto: str) -> None:
    """De una vez: quien lea el archivo ve el contenido anterior o el nuevo, nunca uno a medias."""
    temporal = archivo.with_name(f"{archivo.name}.tmp")
    temporal.write_text(texto, encoding="utf-8")
    os.replace(temporal, archivo)


# --- Aplicar y descartar -----------------------------------------------------------------------


def descartar(carpeta: Path, numero: int) -> Correcciones:
    correcciones, propuesta = _por_decidir(carpeta, numero)
    propuesta.estado = "descartada"
    guardar(carpeta, correcciones)
    return correcciones


def aplicar(carpeta: Path, numero: int) -> Correcciones:
    """Escribe en el servicio la corrección que se probó, si el archivo sigue igual."""
    correcciones, propuesta = _por_decidir(carpeta, numero)
    if propuesta.archivo is None or propuesta.entidad is None or propuesta.logica is None:
        raise ErrorPropuesta("La propuesta está incompleta: vuelve a buscar correcciones")
    destino = _dentro(carpeta, propuesta.archivo)
    nuevo = _contenido_nuevo(destino, propuesta)
    # Antes que el código: si algo falla después, no queda un gate aprobado sobre otro código.
    for nombre in INVALIDA_AL_APLICAR:
        (carpeta / nombre).unlink(missing_ok=True)
    _escribir(destino, nuevo)
    _registrar_reglas(carpeta, propuesta)
    propuesta.estado = "aplicada"
    guardar(carpeta, correcciones)
    return correcciones


def _por_decidir(carpeta: Path, numero: int) -> tuple[Correcciones, Propuesta]:
    correcciones = guardadas(carpeta)
    propuestas = correcciones.propuestas if correcciones else []
    propuesta = next((p for p in propuestas if p.id == numero), None)
    if correcciones is None or propuesta is None:
        raise PropuestaNoExiste("Esa propuesta ya no existe: vuelve a buscar correcciones")
    if propuesta.estado == "manual":
        raise ErrorPropuesta("Esto quedó para revisión manual: no hay nada que aplicar")
    if propuesta.estado != "lista":
        raise ErrorPropuesta(f"Esta propuesta ya está {propuesta.estado}")
    return correcciones, propuesta


def _dentro(carpeta: Path, relativo: str) -> Path:
    destino = (carpeta / relativo).resolve()
    if not destino.is_relative_to(carpeta.resolve()):
        raise ErrorPropuesta("La propuesta apunta fuera de los servicios")
    return destino


def _contenido_nuevo(destino: Path, propuesta: Propuesta) -> str:
    cambio = "El archivo cambió desde que se hizo la propuesta: vuelve a buscar correcciones"
    try:
        actual = destino.read_text(encoding="utf-8")
    except OSError as error:
        raise ErrorPropuesta(cambio) from error
    if _huella(actual) != propuesta.huella:
        raise ErrorPropuesta(cambio)
    return insertar_logica(actual, propuesta.entidad, propuesta.logica)


def _registrar_reglas(carpeta: Path, propuesta: Propuesta) -> None:
    """Deja las reglas nuevas en el registro de la entidad y lo pendiente en sistema.json."""
    resumen = carpeta / ARCHIVO_RESUMEN
    sistema = _leer_sistema(carpeta)
    for servicio in sistema.servicios:
        for entidad in servicio.entidades:
            if f"{servicio.carpeta}/src/{_archivo_de(entidad.nombre)}" != propuesta.archivo:
                continue
            entidad.pendientes = list(propuesta.logica.pendientes)
            _actualizar_registro(carpeta / servicio.carpeta, entidad.nombre, propuesta.logica)
    # La fecha del resumen decide si la integración y estas propuestas siguen valiendo.
    antes = resumen.stat()
    _escribir(resumen, sistema.model_dump_json(indent=2))
    os.utime(resumen, ns=(antes.st_atime_ns, antes.st_mtime_ns))


def _actualizar_registro(servicio: Path, entidad: str, logica: LogicaEntidad) -> None:
    archivo = _archivo_logica(servicio, entidad)
    try:
        registro = ResultadoLogica.model_validate_json(archivo.read_bytes())
    except (OSError, ValidationError):
        return
    registro.logica = logica
    _escribir(archivo, registro.model_dump_json(indent=2))
