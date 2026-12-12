"""Ejecución de scripts/gate1-servicios.sh desde el motor (fase 4 en el dashboard).

El script necesita Docker (Semgrep, Gitleaks, Trivy y Hadolint) y Bash. En Windows, el «bash» del
PATH suele ser el de WSL, que no sirve: se usa el de Git. La salida se lee línea a línea para
mostrar el avance, y la ejecución se puede cancelar sin esperar a que el script termine.
"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = "scripts/gate1-servicios.sh"
# Cada cuánto se mira si se pidió cancelar mientras el script no escribe nada.
ESPERA_CANCELACION_S = 0.5

AlLinea = Callable[[str], None]
Cancelacion = Callable[[], None]
CorrerGate = Callable[[Path, AlLinea, Cancelacion], int]


def gate1_disponible(raiz: Path = RAIZ) -> bool:
    """El Gate 1 necesita el script del repositorio y Docker. La imagen del motor no trae ni uno
    ni otro (sus herramientas corren en contenedores propios), así que ahí no puede lanzarse."""
    return (raiz / SCRIPT).is_file() and shutil.which("docker") is not None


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
    proceso = subprocess.Popen(  # noqa: S603  (el script y la ruta son del propio repositorio)
        [bash(), SCRIPT, carpeta.resolve().relative_to(raiz.resolve()).as_posix()],
        cwd=raiz,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=entorno,
    )
    lineas: queue.Queue[str | None] = queue.Queue()

    def leer() -> None:
        assert proceso.stdout is not None
        for linea in proceso.stdout:
            lineas.put(linea.rstrip())
        lineas.put(None)

    lector = threading.Thread(target=leer, daemon=True)
    lector.start()
    try:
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
    except BaseException:
        proceso.terminate()
        raise
    finally:
        lector.join(timeout=5)
    return proceso.wait()
