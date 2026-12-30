"""Datos del informe de evidencia: el sistema generado y los hallazgos de sus gates.

Un servicio sin carpeta de SARIF se marca como «sin datos» y no como «sin hallazgos»: la ausencia
de resultados nunca cuenta como un resultado limpio.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from pydantic import BaseModel, Field

from orchestrator.gates.hallazgos import ORDEN_SEVERIDAD, Hallazgo
from orchestrator.gates.sarif import leer_carpeta_sarif

LOGICA_ACEPTADA = "aceptada"


class EntidadInforme(BaseModel):
    nombre: str
    tiene_logica: bool
    requisitos: list[str] = Field(default_factory=list)


class ServicioInforme(BaseModel):
    nombre: str
    puerto: int | None = None
    entidades: list[EntidadInforme] = Field(default_factory=list)
    sarif_disponible: bool
    hallazgos_por_severidad: dict[str, int] = Field(default_factory=dict)
    hallazgos_por_herramienta: dict[str, int] = Field(default_factory=dict)

    @property
    def total_hallazgos(self) -> int:
        return sum(self.hallazgos_por_herramienta.values())

    @property
    def entidades_sin_logica(self) -> list[str]:
        return [e.nombre for e in self.entidades if not e.tiene_logica]


class Informe(BaseModel):
    documento: str
    compilado: bool
    servicios: list[ServicioInforme]

    @property
    def total_entidades(self) -> int:
        return sum(len(s.entidades) for s in self.servicios)

    @property
    def entidades_con_logica(self) -> int:
        return sum(1 for s in self.servicios for e in s.entidades if e.tiene_logica)

    @property
    def total_hallazgos(self) -> int:
        return sum(s.total_hallazgos for s in self.servicios)


def _resumen_de_hallazgos(hallazgos: list[Hallazgo]) -> tuple[dict[str, int], dict[str, int]]:
    por_severidad = Counter(h.severidad.value for h in hallazgos)
    por_herramienta = Counter(h.herramienta for h in hallazgos)
    severidades = {s.value: por_severidad.get(s.value, 0) for s in ORDEN_SEVERIDAD}
    return severidades, dict(por_herramienta)


def construir_informe(sistema: Path, sarif_raiz: Path) -> Informe:
    """Arma el informe a partir de `sistema.json` y de las carpetas SARIF de cada servicio."""
    datos = json.loads(sistema.read_text(encoding="utf-8"))
    servicios: list[ServicioInforme] = []
    for servicio in datos.get("servicios", []):
        nombre = servicio["servicio"]
        carpeta_sarif = sarif_raiz / nombre
        disponible = carpeta_sarif.is_dir()
        severidades: dict[str, int] = {}
        herramientas: dict[str, int] = {}
        if disponible:
            severidades, herramientas = _resumen_de_hallazgos(leer_carpeta_sarif(carpeta_sarif))
        entidades = [
            EntidadInforme(
                nombre=e["nombre"],
                tiene_logica=e.get("logica") == LOGICA_ACEPTADA,
                requisitos=list(e.get("requisitos", [])),
            )
            for e in servicio.get("entidades", [])
        ]
        servicios.append(
            ServicioInforme(
                nombre=nombre,
                puerto=servicio.get("puerto"),
                entidades=entidades,
                sarif_disponible=disponible,
                hallazgos_por_severidad=severidades,
                hallazgos_por_herramienta=herramientas,
            )
        )
    return Informe(
        documento=datos.get("documento", ""),
        compilado=bool(datos.get("compilado", False)),
        servicios=servicios,
    )
