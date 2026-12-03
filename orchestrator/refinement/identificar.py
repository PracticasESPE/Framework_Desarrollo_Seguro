"""Identificar: asocia cada hallazgo de los gates con su debilidad (CWE).

Un hallazgo puede traer varios CWE o ninguno. Sin CWE no se descarta: se identifica como
«sin-cwe» para que siga en la lista y una persona decida qué hacer con él.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from orchestrator.gates.hallazgos import Hallazgo

SIN_CWE = "sin-cwe"


class Identificado(BaseModel):
    """Un hallazgo con la debilidad que lo describe."""

    model_config = ConfigDict(frozen=True)

    hallazgo: Hallazgo
    cwe: tuple[str, ...]

    @property
    def huella(self) -> str:
        return self.hallazgo.huella


def identificar(hallazgos: list[Hallazgo]) -> list[Identificado]:
    """Un Identificado por hallazgo, en el mismo orden. Los CWE se ordenan y no se repiten."""
    resultado: list[Identificado] = []
    for hallazgo in hallazgos:
        cwe = tuple(sorted(set(hallazgo.cwe))) or (SIN_CWE,)
        resultado.append(Identificado(hallazgo=hallazgo, cwe=cwe))
    return resultado
