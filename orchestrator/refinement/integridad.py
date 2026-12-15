"""Integridad funcional: lista los endpoints HTTP de un servicio generado.

La lista la saca `tools/ts-integrity/endpoints.js` con el compilador de TypeScript del propio
servicio. La salvaguarda 5 de `salvaguardas.py` compara la lista antes y después del parche.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

RUTA_ENDPOINTS = Path(__file__).resolve().parents[2] / "tools" / "ts-integrity" / "endpoints.js"


class ErrorIntegridad(Exception):
    """No se pudieron listar los endpoints del servicio."""


def listar_endpoints(carpeta: Path, tiempo_s: int = 120) -> set[str]:
    """Los endpoints del servicio, como «MÉTODO /ruta»."""
    try:
        proceso = subprocess.run(
            ["node", str(RUTA_ENDPOINTS), str(carpeta)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=tiempo_s,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ErrorIntegridad(f"no se pudo ejecutar node: {error}") from error
    if proceso.returncode != 0:
        raise ErrorIntegridad(proceso.stderr.strip()[-300:] or "node terminó con error")
    return set(json.loads(proceso.stdout))
