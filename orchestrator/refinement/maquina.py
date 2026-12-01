"""Máquina de estados del refinamiento de identificar y priorizar.

    PENDIENTE --> IDENTIFICANDO --> PRIORIZANDO --> LISTO
                       |                |
                       +----> FALLIDO <-+

Solo se avanza por los caminos de arriba. Cualquier otro cambio se rechaza, para que el
refinamiento no salte un paso sin que quede registrado.
"""

from __future__ import annotations

from enum import StrEnum

from orchestrator.gates.hallazgos import Hallazgo
from orchestrator.refinement.identificar import Identificado, identificar
from orchestrator.refinement.priorizar import Prioridad, priorizar


class EstadoRefinamiento(StrEnum):
    PENDIENTE = "pendiente"
    IDENTIFICANDO = "identificando"
    PRIORIZANDO = "priorizando"
    LISTO = "listo"
    FALLIDO = "fallido"


_TRANSICIONES: dict[EstadoRefinamiento, frozenset[EstadoRefinamiento]] = {
    EstadoRefinamiento.PENDIENTE: frozenset({EstadoRefinamiento.IDENTIFICANDO}),
    EstadoRefinamiento.IDENTIFICANDO: frozenset(
        {EstadoRefinamiento.PRIORIZANDO, EstadoRefinamiento.FALLIDO}
    ),
    EstadoRefinamiento.PRIORIZANDO: frozenset(
        {EstadoRefinamiento.LISTO, EstadoRefinamiento.FALLIDO}
    ),
    EstadoRefinamiento.LISTO: frozenset(),
    EstadoRefinamiento.FALLIDO: frozenset(),
}


class ErrorTransicion(Exception):
    """Un cambio de estado que el refinamiento no admite."""


class MaquinaRefinamiento:
    """Lleva un refinamiento por sus pasos y guarda lo que produce cada uno."""

    def __init__(self) -> None:
        self.estado = EstadoRefinamiento.PENDIENTE
        self.identificados: list[Identificado] = []
        self.priorizados: list[Prioridad] = []
        self.motivo: str | None = None

    def _pasar(self, destino: EstadoRefinamiento) -> None:
        if destino not in _TRANSICIONES[self.estado]:
            raise ErrorTransicion(f"no se puede pasar de {self.estado} a {destino}")
        self.estado = destino

    def identificar(self, hallazgos: list[Hallazgo]) -> list[Identificado]:
        self._pasar(EstadoRefinamiento.IDENTIFICANDO)
        self.identificados = identificar(hallazgos)
        self._pasar(EstadoRefinamiento.PRIORIZANDO)
        return self.identificados

    def priorizar(self) -> list[Prioridad]:
        if self.estado is not EstadoRefinamiento.PRIORIZANDO:
            raise ErrorTransicion("priorizar solo se hace después de identificar")
        self.priorizados = priorizar(self.identificados)
        self._pasar(EstadoRefinamiento.LISTO)
        return self.priorizados

    def fallar(self, motivo: str) -> None:
        """Marca el refinamiento como fallido desde cualquier paso en curso."""
        self._pasar(EstadoRefinamiento.FALLIDO)
        self.motivo = motivo
