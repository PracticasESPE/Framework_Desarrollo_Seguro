"""Gate 2 sobre el sistema generado (fase 8).

scripts/gate2.sh, con la carpeta del sistema como argumento, deja un contrato OpenAPI por
servicio en salida/openapi/sistema/ y los SARIF de Spectral y Conftest en
salida/security/sarif/sistema/. La decisión es la misma política que la del servicio de
referencia (policies/gates/gate2.rego), una sola para todo el sistema.
"""

from __future__ import annotations

from pathlib import Path

from orchestrator.integration.compose import leer_servicios

SARIF_DEL_SISTEMA = Path("security", "sarif", "sistema")
CONTRATOS_DEL_SISTEMA = Path("openapi", "sistema")


def contratos_del_sistema(sistema: Path, salida: Path) -> list[Path]:
    """El contrato que debe existir por cada servicio que entra en el Compose del sistema.

    La lista sale de sistema.json y no de los archivos generados: si un servicio no produjo su
    contrato, el gate tiene que notarlo.
    """
    return [salida / CONTRATOS_DEL_SISTEMA / f"{s.servicio}.json" for s in leer_servicios(sistema)]
