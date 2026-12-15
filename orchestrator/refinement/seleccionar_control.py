"""Seleccionar control: asocia cada hallazgo priorizado con los controles ASVS que atienden su CWE.

Un control se recupera si su lista de CWE comparte alguna debilidad con el hallazgo. Si ninguno
coincide, el hallazgo queda sin control y una persona decide qué hacer con él.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from orchestrator.knowledge.base_conocimiento import BaseConocimiento
from orchestrator.refinement.priorizar import Prioridad


class Seleccion(BaseModel):
    """Un hallazgo priorizado con los controles recuperados para él (puede no haber ninguno)."""

    model_config = ConfigDict(frozen=True)

    prioridad: Prioridad
    controles: tuple[str, ...]

    @property
    def huella(self) -> str:
        return self.prioridad.identificado.huella

    @property
    def tiene_control(self) -> bool:
        return bool(self.controles)


def seleccionar_control(prioridades: list[Prioridad], base: BaseConocimiento) -> list[Seleccion]:
    """Una Seleccion por prioridad, en el mismo orden. Los controles van ordenados por id."""
    resultado: list[Seleccion] = []
    for prioridad in prioridades:
        cwe = set(prioridad.identificado.cwe)
        ids = sorted({control.id for control in base.controles if cwe & set(control.cwe)})
        resultado.append(Seleccion(prioridad=prioridad, controles=tuple(ids)))
    return resultado
