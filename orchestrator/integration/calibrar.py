"""Ejecuta la calibración del DAST: ZAP y Nuclei contra un objetivo vulnerable a propósito (#115).

Usa las mismas imágenes, las mismas plantillas y la misma configuración que la fase 11
(`orchestrator/integration/dast.py`): lo que se calibra es ese DAST, no otro. La evaluación contra
lo que el objetivo documenta está en `calibracion.py`.

Para cada modo del objetivo (`vulnerable` y, si lo tiene, `seguro`) se levanta, se ataca con ZAP y
con Nuclei y se baja, pase lo que pase. Un **vigilante** reinicia el objetivo si deja de responder:
VAmPI se queda colgado con una sola expresión regular maliciosa (su ReDoS) y, sin reiniciarlo, el
resto del escaneo se perdería en esperas y el reporte saldría «limpio» sin haber probado nada.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any, Protocol

from pydantic import BaseModel

from orchestrator.integration.calibracion import (
    CARPETA_DE_VERDADES,
    Alerta,
    Evaluacion,
    alertas_de_nuclei,
    alertas_de_zap,
    cargar_verdad,
    evaluar,
    tabla_de_deteccion,
)
from orchestrator.integration.compose import ErrorIntegracion
from orchestrator.integration.dast import (
    ESTADOS_DE_ZAP,
    PLANTILLAS_POR_DEFECTO,
    RAIZ,
    VECTORES_INYECTABLES,
    _cola,
    _ejecutar,
    _no_arranco,
    orden_nuclei,
    orden_zap,
    preparar_plantillas,
)
from orchestrator.integration.entorno import Ejecutar

INTERVALO_DEL_VIGILANTE_S = 10
ARCHIVO_DE_LA_TABLA = "tasa-de-deteccion.md"


@dataclass(frozen=True)
class Destino:
    """Cómo llegar al objetivo ya levantado, desde la red de Docker de las herramientas."""

    red: str
    url: str  # http://<contenedor>:<puerto>
    sitio: str  # <contenedor>:<puerto>
    token: str
    contrato: dict[str, Any]  # OpenAPI con `servers` apuntando a `url`


class Objetivo(Protocol):
    nombre: str
    modos: tuple[str, ...]

    def levantar(self, modo: str) -> Destino: ...
    def esta_vivo(self) -> bool: ...
    def reiniciar(self) -> None: ...
    def bajar(self) -> None: ...


@dataclass(frozen=True)
class Opciones:
    salida: Path
    plantillas: Path = PLANTILLAS_POR_DEFECTO
    verdades: Path = CARPETA_DE_VERDADES
    vectores: int = VECTORES_INYECTABLES  # `scanner.injectable` de ZAP


class ResultadoCalibracion(BaseModel):
    objetivo: str
    evaluaciones: dict[str, Evaluacion]
    reinicios: dict[str, int]
    tabla: str


class Vigilante:
    """Reinicia el objetivo cada vez que deja de responder mientras las herramientas lo atacan."""

    def __init__(self, objetivo: Objetivo, intervalo_s: float = INTERVALO_DEL_VIGILANTE_S) -> None:
        self._objetivo = objetivo
        self._intervalo_s = intervalo_s
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._vigilar, daemon=True)
        self.reinicios = 0

    def _vigilar(self) -> None:
        while not self._parar.wait(self._intervalo_s):
            if not self._objetivo.esta_vivo():
                self._objetivo.reiniciar()
                self.reinicios += 1

    def __enter__(self) -> Vigilante:
        self._hilo.start()
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        error: BaseException | None,
        pila: TracebackType | None,
    ) -> None:
        self._parar.set()
        self._hilo.join()


# --- Las herramientas ---------------------------------------------------------------------------


def _con_zap(destino: Destino, carpeta: Path, opciones: Opciones, ejecutar: Ejecutar) -> None:
    trabajo = carpeta / "zap"
    trabajo.mkdir(parents=True, exist_ok=True)
    (trabajo / "openapi-dast.json").write_text(json.dumps(destino.contrato, indent=2), "utf-8")
    shutil.copyfile(RAIZ / "dast" / "zap-reglas.conf", trabajo / "zap-reglas.conf")
    shutil.copyfile(RAIZ / "dast" / "calibracion" / "zap-hook.py", trabajo / "zap-hook.py")
    trabajo.chmod(0o777)  # ZAP corre con su propio usuario, no con el del motor
    entorno = {"ZAP_ACCESS_TOKEN": destino.token, "ZAP_SITIO": destino.sitio}
    orden = orden_zap(trabajo, destino.red, opciones.vectores)
    proceso = ejecutar(orden, carpeta, entorno)
    if _no_arranco(proceso):  # la carrera por el puerto de ZAP, igual que en la fase 11
        proceso = ejecutar(orden, carpeta, entorno)
    (trabajo / "zap.log").write_text(f"{proceso.stdout}\n{proceso.stderr}".strip(), "utf-8")
    if proceso.returncode not in ESTADOS_DE_ZAP:
        raise ErrorIntegracion(f"ZAP no terminó bien ({proceso.returncode}): {_cola(proceso)}")
    reporte = trabajo / "zap.json"
    if not reporte.is_file() or reporte.stat().st_size == 0:
        raise ErrorIntegracion("ZAP no dejó su reporte zap.json.")


def _con_nuclei(destino: Destino, carpeta: Path, opciones: Opciones, ejecutar: Ejecutar) -> None:
    trabajo = carpeta / "nuclei"
    trabajo.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fw-calibracion-") as temporal:
        cabecera = Path(temporal) / "cabecera.txt"
        cabecera.write_text(f"Authorization: Bearer {destino.token}\n", encoding="utf-8")
        orden = orden_nuclei(destino.url, destino.red, opciones.plantillas, trabajo, cabecera)
        proceso = ejecutar(orden, carpeta, {})
    consola = f"{proceso.stdout}\n{proceso.stderr}"
    (trabajo / "nuclei.log").write_text(consola, encoding="utf-8")
    if proceso.returncode != 0:
        raise ErrorIntegracion(f"Nuclei no pudo correr: {_cola(proceso)}")
    if f"Skipped {destino.sitio}" in consola:
        raise ErrorIntegracion(
            "Nuclei abandonó el objetivo; el escaneo está incompleto y no cuenta como limpio."
        )


# --- La calibración -----------------------------------------------------------------------------


def _atacar(
    objetivo: Objetivo, modo: str, carpeta: Path, opciones: Opciones, ejecutar: Ejecutar
) -> int:
    """Levanta el objetivo, lo ataca y lo baja. Devuelve cuántas veces hubo que reiniciarlo."""
    try:
        destino = objetivo.levantar(modo)
        with Vigilante(objetivo) as vigilante:
            _con_zap(destino, carpeta, opciones, ejecutar)
            _con_nuclei(destino, carpeta, opciones, ejecutar)
        return vigilante.reinicios
    finally:
        objetivo.bajar()


def _alertas_guardadas(carpeta: Path) -> list[Alerta]:
    zap, nuclei = carpeta / "zap" / "zap.json", carpeta / "nuclei" / "nuclei.jsonl"
    if not zap.is_file():
        raise ErrorIntegracion(f"No hay reportes en {carpeta.as_posix()}: ataca antes el objetivo.")
    alertas = alertas_de_zap(json.loads(zap.read_text(encoding="utf-8")))
    filas = nuclei.read_text(encoding="utf-8").splitlines() if nuclei.is_file() else []
    return alertas + alertas_de_nuclei([json.loads(f) for f in filas if f.strip()])


def _evaluar_lo_guardado(
    nombre: str, modos: tuple[str, ...], reinicios: dict[str, int], opciones: Opciones
) -> ResultadoCalibracion:
    """Evalúa los reportes de la carpeta de salida contra la verdad vigente y escribe la tabla."""
    verdad = cargar_verdad(opciones.verdades / f"{nombre}.yaml")
    base = opciones.salida / nombre
    evaluaciones: dict[str, Evaluacion] = {}
    for modo in modos:
        modo_de_evaluacion = "seguro" if modo == "seguro" else "vulnerable"
        evaluacion = evaluar(verdad, _alertas_guardadas(base / modo), modo_de_evaluacion)
        (base / modo / "evaluacion.json").write_text(evaluacion.model_dump_json(indent=2), "utf-8")
        evaluaciones[modo] = evaluacion
    tabla = tabla_de_deteccion(evaluaciones["vulnerable"], evaluaciones.get("seguro"))
    (base / ARCHIVO_DE_LA_TABLA).write_text(tabla, encoding="utf-8")
    return ResultadoCalibracion(
        objetivo=nombre, evaluaciones=evaluaciones, reinicios=reinicios, tabla=tabla
    )


def calibrar(
    objetivo: Objetivo, opciones: Opciones, ejecutar: Ejecutar | None = None
) -> ResultadoCalibracion:
    ejecutar = ejecutar or _ejecutar
    cargar_verdad(opciones.verdades / f"{objetivo.nombre}.yaml")  # antes de gastar minutos
    base = opciones.salida / objetivo.nombre
    base.mkdir(parents=True, exist_ok=True)
    preparar_plantillas(base, opciones.plantillas, ejecutar)
    reinicios: dict[str, int] = {}
    for modo in objetivo.modos:
        carpeta = base / modo
        carpeta.mkdir(parents=True, exist_ok=True)
        reinicios[modo] = _atacar(objetivo, modo, carpeta, opciones, ejecutar)
    return _evaluar_lo_guardado(objetivo.nombre, objetivo.modos, reinicios, opciones)


def reevaluar(nombre: str, modos: tuple[str, ...], opciones: Opciones) -> ResultadoCalibracion:
    """Vuelve a evaluar los reportes ya guardados, sin levantar ni atacar nada."""
    return _evaluar_lo_guardado(nombre, modos, {}, opciones)
