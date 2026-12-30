"""Matriz de trazabilidad de una ejecución, leída de Neo4j con una consulta Cypher.

requisito → decisión → microservicio → archivos → pruebas → controles (plan técnico, sección 9.3).
La consulta está en graph/consultas/matriz_trazabilidad.cypher: se puede pegar en Neo4j Browser.
"""

from __future__ import annotations

from collections import Counter
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, computed_field

from orchestrator.knowledge.registro import ErrorGrafo, _ejecutar, existe_ejecucion
from orchestrator.report.evidencia import RAIZ

CONSULTA = RAIZ / "graph" / "consultas" / "matriz_trazabilidad.cypher"


class Cobertura(StrEnum):
    IMPLEMENTADO = "implementado"
    PARCIAL = "parcial"
    PENDIENTE = "pendiente"
    ASIGNADO = "asignado"
    TRANSVERSAL = "transversal"
    SIN_ASIGNAR = "sin asignar"


EXPLICACION = {
    Cobertura.IMPLEMENTADO: "La lógica de una entidad declara que lo cumple y no dejó pendientes",
    Cobertura.PARCIAL: "Una lógica declara que lo cumple, pero quedó algo pendiente anotado",
    Cobertura.PENDIENTE: "Solo aparece como pendiente: ninguna lógica declara que lo cumple",
    Cobertura.ASIGNADO: "Tiene servicio, pero ninguna lógica declara que lo cumple",
    Cobertura.TRANSVERSAL: "Lo cumple la infraestructura (gateway, TLS, despliegue), no un archivo",
    Cobertura.SIN_ASIGNAR: "No llega a ningún servicio",
}


class PendienteFila(BaseModel):
    archivo: str
    detalle: str


class PruebaFila(BaseModel):
    id: str
    tipo: str
    servicio: str
    total: int
    fallidas: int


class FilaMatriz(BaseModel):
    id: str
    tipo: str
    texto: str
    transversal: bool = False
    decisiones: list[str] = Field(default_factory=list)
    servicios: list[str] = Field(default_factory=list)
    archivos: list[str] = Field(default_factory=list)
    pendientes: list[PendienteFila] = Field(default_factory=list)
    pruebas: list[PruebaFila] = Field(default_factory=list)
    controles: list[str] = Field(default_factory=list)

    @computed_field
    @property
    def cobertura(self) -> Cobertura:
        if self.archivos:
            return Cobertura.PARCIAL if self.pendientes else Cobertura.IMPLEMENTADO
        if self.pendientes:
            return Cobertura.PENDIENTE
        if self.servicios:
            return Cobertura.ASIGNADO
        return Cobertura.TRANSVERSAL if self.transversal else Cobertura.SIN_ASIGNAR


class Matriz(BaseModel):
    ejecucion_id: str
    filas: list[FilaMatriz]

    @computed_field
    @property
    def por_cobertura(self) -> dict[str, int]:
        conteo = Counter(f.cobertura for f in self.filas)
        return {c.value: conteo.get(c, 0) for c in Cobertura}

    @property
    def trazados(self) -> int:
        """Requisitos con decisión y con servicio (o transversales): la cadena no se corta."""
        return sum(bool(f.decisiones and (f.servicios or f.transversal)) for f in self.filas)

    @computed_field
    @property
    def explicacion(self) -> dict[str, str]:
        return {c.value: texto for c, texto in EXPLICACION.items()}


def consultar_matriz(
    driver: Any, ejecucion_id: str, base_datos: str = "neo4j", consulta: Path = CONSULTA
) -> Matriz:
    if not existe_ejecucion(driver, ejecucion_id, base_datos):
        raise ErrorGrafo(f"No existe la ejecución {ejecucion_id}")
    registros = _ejecutar(
        driver, consulta.read_text(encoding="utf-8"), base_datos, ejecucion_id=ejecucion_id
    ).records
    if not registros:
        raise ErrorGrafo(f"La ejecución {ejecucion_id} no tiene requisitos registrados")
    return Matriz(
        ejecucion_id=ejecucion_id, filas=[FilaMatriz.model_validate(r.data()) for r in registros]
    )


_ITERACIONES = """
MATCH (i:Iteracion {ejecucion_id: $ejecucion_id})
RETURN i.numero AS numero, i.estado AS estado, i.identificados AS identificados,
       i.seleccionados AS seleccionados, i.parches AS parches, i.motivo AS motivo
ORDER BY i.numero
"""


def listar_iteraciones(
    driver: Any, ejecucion_id: str, base_datos: str = "neo4j"
) -> list[dict[str, Any]]:
    """Las iteraciones del refinamiento registradas en la ejecución."""
    resultado = _ejecutar(driver, _ITERACIONES, base_datos, ejecucion_id=ejecucion_id)
    return [registro.data() for registro in resultado.records]
