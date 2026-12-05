"""Refinamiento iterativo, fases 5 y 6: identificar y priorizar.

Toma los hallazgos de los gates (SARIF normalizado), los asocia con su debilidad (CWE) y los
ordena por prioridad. La máquina de estados marca en qué paso va el refinamiento.
"""

from orchestrator.refinement.bus import BusEventos, ErrorBus
from orchestrator.refinement.identificar import Identificado, identificar
from orchestrator.refinement.maquina import (
    ErrorTransicion,
    EstadoRefinamiento,
    MaquinaRefinamiento,
)
from orchestrator.refinement.priorizar import Prioridad, priorizar
from orchestrator.refinement.refinar import Parche, refinar
from orchestrator.refinement.seleccionar_control import Seleccion, seleccionar_control

__all__ = [
    "BusEventos",
    "ErrorBus",
    "ErrorTransicion",
    "EstadoRefinamiento",
    "Identificado",
    "MaquinaRefinamiento",
    "Parche",
    "Prioridad",
    "Seleccion",
    "identificar",
    "priorizar",
    "refinar",
    "seleccionar_control",
]
