"""Ejecución de los scripts de los gates desde el motor (fases 4 y 8 en el dashboard).

Los scripts necesitan Docker y Bash (el Gate 2, además, Node y Spectral). En Windows, el «bash»
del PATH suele ser el de WSL, que no sirve: se usa el de Git. La salida se lee línea a línea para
mostrar el avance, y la ejecución se puede cancelar sin esperar a que el script termine.
"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

from orchestrator.gates.procesos import SinContencion, contener

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = "scripts/gate1-servicios.sh"
SCRIPT_GATE2 = "scripts/gate2.sh"
SPECTRAL = "spectral/node_modules/.bin/spectral"
# Cada cuánto se mira si se pidió cancelar mientras el script no escribe nada.
ESPERA_CANCELACION_S = 0.5
# El Gate 2 ejecuta el código generado: sin plazo, un servicio que no termina bloquearía el motor.
PLAZO_GATE2_S = 1800.0

AlLinea = Callable[[str], None]
Cancelacion = Callable[[], None]
CorrerGate = Callable[[Path, AlLinea, Cancelacion], int]


def gate1_disponible(raiz: Path = RAIZ) -> bool:
    """El Gate 1 necesita el script del repositorio y Docker. La imagen del motor no trae ni uno
    ni otro (sus herramientas corren en contenedores propios), así que ahí no puede lanzarse."""
    return (raiz / SCRIPT).is_file() and shutil.which("docker") is not None


def gate2_disponible(raiz: Path = RAIZ) -> bool:
    """El Gate 2 necesita además Node y npm (compila los servicios generados) y Spectral."""
    herramientas = all(shutil.which(nombre) for nombre in ("docker", "node", "npm"))
    return herramientas and (raiz / SCRIPT_GATE2).is_file() and (raiz / SPECTRAL).is_file()


class _PlazoVencido(Exception):
    pass


def bash() -> str:
    """Git Bash en Windows (el «bash» de PowerShell es el de WSL); bash en los demás."""
    if os.name == "nt":
        git_bash = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/bin/bash.exe"
        if git_bash.is_file():
            return str(git_bash)
    return shutil.which("bash") or "bash"


def correr_gate1_servicios(
    carpeta: Path, al_linea: AlLinea, comprobar_cancelacion: Cancelacion, raiz: Path = RAIZ
) -> int:
    """Corre el Gate 1 sobre la carpeta de servicios y devuelve el código del script.

    0: sin hallazgos. 1: hay hallazgos (no es un fallo del motor). 2: no pudo ejecutarse (sin
    Docker, sin servicios, sin Python). Si `comprobar_cancelacion` lanza, el script se detiene.
    """
    # Rutas de Docker sin convertir en Git Bash y salida de Python en UTF-8.
    entorno = {**os.environ, "MSYS_NO_PATHCONV": "1", "PYTHONIOENCODING": "utf-8"}
    return _correr(SCRIPT, carpeta, al_linea, comprobar_cancelacion, raiz, entorno)


def correr_gate2(
    carpeta: Path, al_linea: AlLinea, comprobar_cancelacion: Cancelacion, raiz: Path = RAIZ
) -> int:
    """Corre el Gate 2 sobre el sistema generado. 0: sin hallazgos. 1: hay hallazgos o alguna
    herramienta falló (lo dice su tabla). 2: no pudo ejecutarse.

    Sin MSYS_NO_PATHCONV: el script entrega rutas de Git Bash a Node, que necesita las nativas
    (él mismo la activa solo para Docker).
    """
    if not carpeta.resolve().is_relative_to(raiz.resolve()):
        al_linea("::error::La carpeta de los servicios tiene que estar dentro del repositorio")
        return 2
    plazo = time.monotonic() + PLAZO_GATE2_S

    def comprobar() -> None:
        comprobar_cancelacion()
        if time.monotonic() > plazo:
            raise _PlazoVencido

    try:
        return _correr(SCRIPT_GATE2, carpeta, al_linea, comprobar, raiz, dict(os.environ))
    except _PlazoVencido:
        al_linea(f"::error::Se agotó el plazo de {PLAZO_GATE2_S / 60:.0f} minutos")
        return 2


def _correr(
    script: str,
    carpeta: Path,
    al_linea: AlLinea,
    comprobar_cancelacion: Cancelacion,
    raiz: Path,
    entorno: dict[str, str],
) -> int:
    proceso = subprocess.Popen(  # noqa: S603  (el script y la ruta son del propio repositorio)
        [bash(), script, carpeta.resolve().relative_to(raiz.resolve()).as_posix()],
        cwd=raiz,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=entorno,
        start_new_session=True,  # en POSIX, para poder detener todo el grupo
    )
    try:
        # Se espera a bash dentro del bloque: al salir se mata lo que haya dejado en marcha.
        with contener(proceso):
            _seguir(proceso, al_linea, comprobar_cancelacion)
            return proceso.wait()
    except SinContencion:
        al_linea("::error::No se pudieron contener los procesos del gate, así que no se ejecutó")
        return 2


def _seguir(
    proceso: subprocess.Popen, al_linea: AlLinea, comprobar_cancelacion: Cancelacion
) -> None:
    """Entrega la salida del script línea a línea, comprobando la cancelación mientras tanto."""
    lineas: queue.Queue[str | None] = queue.Queue()

    def leer() -> None:
        assert proceso.stdout is not None
        for linea in proceso.stdout:
            lineas.put(linea.rstrip())
        lineas.put(None)

    lector = threading.Thread(target=leer, daemon=True)
    lector.start()
    while True:
        try:
            linea = lineas.get(timeout=ESPERA_CANCELACION_S)
        except queue.Empty:
            comprobar_cancelacion()
            continue
        if linea is None:
            break
        al_linea(linea)
        comprobar_cancelacion()
    lector.join(timeout=5)
