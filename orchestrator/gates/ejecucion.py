"""Ejecución de los scripts de los gates desde el motor (fases 4 y 8 en el dashboard).

Los scripts necesitan Bash y sus herramientas (el Gate 2, además, Node y Spectral). En el host
las ejecutan con Docker; en la imagen del motor vienen instaladas y `GATES_NATIVOS=1` les dice que
las llamen directamente. En Windows, el «bash» del PATH suele ser el de WSL, que no sirve: se usa
el de Git. La salida se lee línea a línea para mostrar el avance, y la ejecución se puede cancelar
sin esperar a que el script termine.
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
from orchestrator.generation.logica import entorno_de_compilacion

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


# Lo que cada gate busca en el PATH cuando corre sin Docker.
NATIVAS_GATE1 = ("semgrep", "gitleaks", "trivy", "hadolint")
NATIVAS_GATE2 = ("conftest",)
# Variables propias de los scripts, que pasan aunque el resto del entorno se recorte.
VARIABLES_DE_LOS_SCRIPTS = ("GATES_NATIVOS", "DIR_CACHE_TRIVY", "DB_TRIVY", "PAUSA")


def gates_nativos() -> bool:
    return os.environ.get("GATES_NATIVOS") == "1"


def _hay(programas: tuple[str, ...]) -> bool:
    return all(shutil.which(nombre) for nombre in programas)


def gate1_disponible(raiz: Path = RAIZ) -> bool:
    """El Gate 1 necesita su script y, para sus herramientas, Docker o tenerlas instaladas."""
    herramientas = NATIVAS_GATE1 if gates_nativos() else ("docker",)
    return (raiz / SCRIPT).is_file() and _hay(herramientas)


def gate2_disponible(raiz: Path = RAIZ) -> bool:
    """El Gate 2 necesita además Node y npm (compila los servicios generados) y Spectral."""
    herramientas = (*(NATIVAS_GATE2 if gates_nativos() else ("docker",)), "node", "npm")
    return _hay(herramientas) and (raiz / SCRIPT_GATE2).is_file() and (raiz / SPECTRAL).is_file()


def _entorno_del_script() -> dict[str, str]:
    """En la imagen del motor, las claves del LLM son variables de entorno: el script, que corre
    npm, tsc y ESLint sobre código generado, recibe el mismo entorno sin secretos que la fase 3."""
    if not gates_nativos():
        return dict(os.environ)
    propias = {n: os.environ[n] for n in VARIABLES_DE_LOS_SCRIPTS if n in os.environ}
    return {**entorno_de_compilacion(), **propias}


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
    entorno = {**_entorno_del_script(), "MSYS_NO_PATHCONV": "1", "PYTHONIOENCODING": "utf-8"}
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
        return _correr(SCRIPT_GATE2, carpeta, al_linea, comprobar, raiz, _entorno_del_script())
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
