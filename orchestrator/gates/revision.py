"""Resultado del Gate 1 sobre los servicios generados, listo para mostrar (fase 4).

`scripts/gate1-servicios.sh` deja los SARIF de cada servicio y `decidir_servicios` la decisión de
OPA; aquí se juntan en un solo resultado por servicio: aprobado o rechazado, por qué, si compila y
cada hallazgo de cada herramienta. Lo usan el dashboard (fase 4) y la evaluación
(evaluation/fases_1_4.py).
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field, computed_field

from orchestrator.gates.sarif import ErrorSarif, leer_sarif

# Las herramientas del Gate 1 sobre un servicio, en el orden en que se muestran.
HERRAMIENTAS = ("eslint", "semgrep", "gitleaks", "trivy-fs", "trivy-config", "hadolint")
ARCHIVO_GATE1 = "gate1.json"
MAXIMO_MENSAJE = 300


class HallazgoServicio(BaseModel):
    regla: str
    severidad: str
    archivo: str | None = None
    linea: int | None = None
    mensaje: str
    # Para el refinamiento (fase 5): la debilidad y la huella que sigue al hallazgo entre
    # iteraciones. Un gate1.json guardado antes no las trae y se sigue leyendo.
    cwe: list[str] = Field(default_factory=list)
    huella: str | None = None


class ServicioRevisado(BaseModel):
    servicio: str
    aprobado: bool | None = Field(description="None si OPA no dio decisión para el servicio")
    justificacion: str
    bloqueantes: list[str] = Field(default_factory=list)
    compila: bool
    herramientas: dict[str, list[HallazgoServicio] | str] = Field(
        description="Los hallazgos de cada herramienta, o el motivo si no dio resultado"
    )

    @computed_field
    @property
    def hallazgos(self) -> int:
        return sum(len(h) for h in self.herramientas.values() if isinstance(h, list))


class ResultadoGate1(BaseModel):
    """Se guarda en <carpeta de los servicios>/gate1.json y se muestra en el dashboard."""

    documento: str
    carpeta: str = Field(description="Carpeta con los servicios que se analizaron")
    servicios: list[ServicioRevisado]
    segundos: float = 0.0

    @computed_field
    @property
    def aprobados(self) -> int:
        return sum(s.aprobado is True for s in self.servicios)


def revisar_servicios(
    servicios: list[str], sarif_raiz: Path, decisiones_raiz: Path
) -> list[ServicioRevisado]:
    """Por servicio: la decisión de OPA y cada hallazgo de cada herramienta."""
    revision = []
    for servicio in servicios:
        decision = _leer_decision(decisiones_raiz / servicio / ARCHIVO_GATE1)
        carpeta = sarif_raiz / servicio
        herramientas: dict[str, list[HallazgoServicio] | str] = {}
        for herramienta in HERRAMIENTAS:
            herramientas[herramienta] = _leer_herramienta(carpeta / f"{herramienta}.sarif")
        revision.append(
            ServicioRevisado(
                servicio=servicio,
                aprobado=decision["aprobado"] if decision else None,
                justificacion=decision["justificacion"] if decision else "sin decisión de OPA",
                bloqueantes=[b["motivo"] for b in decision["bloqueantes"]] if decision else [],
                compila=_compila(carpeta),
                herramientas=herramientas,
            )
        )
    return revision


def _leer_decision(archivo: Path) -> dict | None:
    try:
        return json.loads(archivo.read_text(encoding="utf-8"))["decision"]
    except (OSError, ValueError, KeyError):
        return None


def _leer_herramienta(sarif: Path) -> list[HallazgoServicio] | str:
    if not sarif.is_file():
        return "sin resultado (la herramienta no terminó)"
    try:
        return [
            HallazgoServicio(
                regla=h.regla_id,
                severidad=h.severidad.value,
                archivo=h.archivo,
                linea=h.linea_inicio,
                mensaje=h.mensaje[:MAXIMO_MENSAJE],
                cwe=h.cwe,
                huella=h.huella,
            )
            for h in leer_sarif(sarif)
        ]
    except ErrorSarif as error:
        return f"SARIF no válido: {error}"


def _compila(carpeta: Path) -> bool:
    try:
        return (carpeta / "compilacion.txt").read_text(encoding="utf-8").strip() == "ok"
    except OSError:
        return False
