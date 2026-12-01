"""Priorizar: ordena los hallazgos identificados de más a menos urgente.

El criterio es la severidad (crítica antes que alta, y así sucesivamente). Dentro de cada
severidad, primero los que tienen más debilidades asociadas, y al final la huella, para que el
orden sea el mismo en cada ejecución.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from orchestrator.gates.hallazgos import ORDEN_SEVERIDAD, Severidad
from orchestrator.refinement.identificar import Identificado


class Prioridad(BaseModel):
    """Un hallazgo identificado con su puesto en la lista priorizada (1 es el más urgente)."""

    model_config = ConfigDict(frozen=True)

    puesto: int
    identificado: Identificado


_RANGO = {severidad: indice for indice, severidad in enumerate(ORDEN_SEVERIDAD)}


def _clave(identificado: Identificado) -> tuple[int, int, str]:
    severidad = Severidad(identificado.hallazgo.severidad)
    return (_RANGO[severidad], -len(identificado.cwe), identificado.huella)


def priorizar(identificados: list[Identificado]) -> list[Prioridad]:
    """La lista ordenada, con el puesto de cada hallazgo. Un puesto por hallazgo, sin huecos."""
    ordenados = sorted(identificados, key=_clave)
    return [
        Prioridad(puesto=puesto, identificado=identificado)
        for puesto, identificado in enumerate(ordenados, start=1)
    ]
