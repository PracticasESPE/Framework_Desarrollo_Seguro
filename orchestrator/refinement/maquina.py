"""Máquina de estados del refinamiento de identificar y priorizar.

    PENDIENTE --> IDENTIFICANDO --> PRIORIZANDO --> LISTO --> SELECCIONANDO_CONTROL
        --> CONTROLADO --> REFINANDO --> REFINADO
                       |                |                          |             |
                       +----> FALLIDO <-+--------------------------+-------------+

Solo se avanza por los caminos de arriba. Cualquier otro cambio se rechaza, para que el
refinamiento no salte un paso sin que quede registrado. Si se pasa un bus de eventos, cada
cambio de estado se publica en él.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum

from orchestrator.gates.hallazgos import Hallazgo
from orchestrator.knowledge.base_conocimiento import BaseConocimiento
from orchestrator.llm.base import ProveedorLLM
from orchestrator.refinement.identificar import Identificado, identificar
from orchestrator.refinement.priorizar import Prioridad, priorizar
from orchestrator.refinement.refinar import Parche, refinar
from orchestrator.refinement.seleccionar_control import Seleccion
from orchestrator.refinement.seleccionar_control import (
    seleccionar_control as _seleccionar_control,
)


class EstadoRefinamiento(StrEnum):
    PENDIENTE = "pendiente"
    IDENTIFICANDO = "identificando"
    PRIORIZANDO = "priorizando"
    LISTO = "listo"
    SELECCIONANDO_CONTROL = "seleccionando_control"
    CONTROLADO = "controlado"
    REFINANDO = "refinando"
    REFINADO = "refinado"
    FALLIDO = "fallido"


_TRANSICIONES: dict[EstadoRefinamiento, frozenset[EstadoRefinamiento]] = {
    EstadoRefinamiento.PENDIENTE: frozenset({EstadoRefinamiento.IDENTIFICANDO}),
    EstadoRefinamiento.IDENTIFICANDO: frozenset(
        {EstadoRefinamiento.PRIORIZANDO, EstadoRefinamiento.FALLIDO}
    ),
    EstadoRefinamiento.PRIORIZANDO: frozenset(
        {EstadoRefinamiento.LISTO, EstadoRefinamiento.FALLIDO}
    ),
    EstadoRefinamiento.LISTO: frozenset({EstadoRefinamiento.SELECCIONANDO_CONTROL}),
    EstadoRefinamiento.SELECCIONANDO_CONTROL: frozenset(
        {EstadoRefinamiento.CONTROLADO, EstadoRefinamiento.FALLIDO}
    ),
    EstadoRefinamiento.CONTROLADO: frozenset({EstadoRefinamiento.REFINANDO}),
    EstadoRefinamiento.REFINANDO: frozenset(
        {EstadoRefinamiento.REFINADO, EstadoRefinamiento.FALLIDO}
    ),
    EstadoRefinamiento.REFINADO: frozenset(),
    EstadoRefinamiento.FALLIDO: frozenset(),
}


class ErrorTransicion(Exception):
    """Un cambio de estado que el refinamiento no admite."""


class MaquinaRefinamiento:
    """Lleva un refinamiento por sus pasos y guarda lo que produce cada uno."""

    def __init__(self, al_cambiar: Callable[[EstadoRefinamiento], None] | None = None) -> None:
        self.estado = EstadoRefinamiento.PENDIENTE
        self.identificados: list[Identificado] = []
        self.priorizados: list[Prioridad] = []
        self.seleccionados: list[Seleccion] = []
        self.parches: list[Parche] = []
        self.motivo: str | None = None
        self._al_cambiar = al_cambiar

    def _pasar(self, destino: EstadoRefinamiento) -> None:
        if destino not in _TRANSICIONES[self.estado]:
            raise ErrorTransicion(f"no se puede pasar de {self.estado} a {destino}")
        self.estado = destino
        if self._al_cambiar is not None:
            self._al_cambiar(destino)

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

    def seleccionar_control(self, base: BaseConocimiento) -> list[Seleccion]:
        self._pasar(EstadoRefinamiento.SELECCIONANDO_CONTROL)
        self.seleccionados = _seleccionar_control(self.priorizados, base)
        self._pasar(EstadoRefinamiento.CONTROLADO)
        return self.seleccionados

    def refinar(self, proveedor: ProveedorLLM) -> list[Parche]:
        """Pide un parche por cada hallazgo que tiene control. Los que no tienen se omiten."""
        self._pasar(EstadoRefinamiento.REFINANDO)
        try:
            self.parches = [
                refinar(seleccion, proveedor)
                for seleccion in self.seleccionados
                if seleccion.tiene_control
            ]
        except Exception as error:
            self._pasar(EstadoRefinamiento.FALLIDO)
            self.motivo = str(error)
            raise
        self._pasar(EstadoRefinamiento.REFINADO)
        return self.parches

    def fallar(self, motivo: str) -> None:
        """Marca el refinamiento como fallido desde cualquier paso en curso."""
        self._pasar(EstadoRefinamiento.FALLIDO)
        self.motivo = motivo
