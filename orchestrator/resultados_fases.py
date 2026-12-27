"""Lo que las fases 5, 6, 7 y 8 muestran en el dashboard.

Son vistas reducidas de lo que dejan los módulos de cada fase: sin rutas de la máquina, sin el
contenido del `.env` y con la lista de hallazgos acotada.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from orchestrator.gates.decision import Criterio

# Cuántos hallazgos de la lista priorizada viajan al dashboard; el total va aparte.
MAXIMO_PRIORIZADOS = 20


class HallazgoPriorizado(BaseModel):
    puesto: int
    severidad: str
    cwe: list[str]
    herramienta: str
    regla: str
    archivo: str | None = None
    linea: int | None = None
    mensaje: str


class ResultadoPriorizacion(BaseModel):
    """Fase 5: qué corregir en los servicios y en qué orden."""

    documento: str
    carpeta: str = Field(description="Carpeta de los servicios, sin la ruta de la máquina")
    total: int
    del_gate1: int
    pendientes: int = Field(description="Reglas del documento que la fase 3 dejó sin implementar")
    sin_aprobar: int = Field(
        description="Servicios que el Gate 1 no aprobó; pueden no tener hallazgos (no compila)"
    )
    por_severidad: dict[str, int]
    primeros: list[HallazgoPriorizado] = Field(description="Los más urgentes, en orden")


class PropuestaDeCorreccion(BaseModel):
    id: int
    estado: Literal["lista", "aplicada", "descartada", "manual"]
    severidad: str
    servicio: str
    archivo: str | None = None
    hallazgos: list[str] = Field(description="Lo que se pedía corregir en ese archivo")
    explicacion: str | None = None
    diff: str | None = Field(default=None, description="El cambio propuesto, en formato unificado")
    motivo: str | None = Field(default=None, description="Por qué queda para revisión manual")


class ResultadoCorrecciones(BaseModel):
    """Fase 6: lo que propone la IA y qué se decidió sobre cada propuesta."""

    documento: str
    carpeta: str
    propuestas: list[PropuestaDeCorreccion]


class RutaDelSistema(BaseModel):
    servicio: str
    prefijo: str


class ResultadoSistemaIntegrado(BaseModel):
    """Fase 7: lo que se escribió para levantar el sistema."""

    documento: str
    carpeta: str
    rutas: list[RutaDelSistema]
    archivos: list[str] = Field(description="Nombres de lo escrito; el .env no se puede ver")
    realm: str
    con_eventos: bool
    env_creado: bool = Field(description="False si ya había un .env y se conservó")
    omitidos: list[str] = Field(description="Servicios incompletos, que no entran en el sistema")


class ResultadoGate2(BaseModel):
    """Fase 8: la decisión de OPA sobre el sistema generado."""

    documento: str
    carpeta: str
    aprobado: bool
    justificacion: str
    criterios: list[Criterio]
    bloqueantes: list[str]
    advertencias: list[str]
    contratos: list[str] = Field(description="Servicios cuyo contrato OpenAPI se generó")
    omitidos: list[str] = Field(description="Servicios incompletos, que este gate no revisó")
    segundos: float
