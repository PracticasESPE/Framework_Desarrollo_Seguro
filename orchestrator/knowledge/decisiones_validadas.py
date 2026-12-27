"""Retroalimentación del 09/12: nodos DecisionValidada para las decisiones de arquitectura
que OPA aprobó.

Una decisión de arquitectura (`Decision` con tipo «arquitectura» y estado «aceptada») ya pasó por
las reglas de OPA en el ciclo LLM ↔ OPA. Aquí se registra como `DecisionValidada`, enlazada con
`VALIDADA_COMO`, para que la validación quede como nodo propio y se pueda consultar en Neo4j.

El identificador es único en todo el grafo (constraint de graph/01_restricciones.cypher), así que
se compone con la ejecución: «<ejecucion_id>:<decision_id>». Volver a correrlo no duplica nodos.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

CONSULTA_VALIDADAS = """
MATCH (:Ejecucion {id: $ejecucion_id})-[:TIENE_DECISION]->(d:Decision)
WHERE d.tipo = 'arquitectura' AND d.estado = 'aceptada'
MERGE (v:DecisionValidada {id: $ejecucion_id + ':' + d.id})
SET v.ejecucion_id = $ejecucion_id,
    v.decision_id = d.id,
    v.titulo = d.titulo,
    v.validada_por = 'OPA',
    v.momento = $momento
MERGE (d)-[:VALIDADA_COMO]->(v)
RETURN count(v) AS validadas
"""


def registrar_decisiones_validadas(
    driver: Any, ejecucion_id: str, base_datos: str = "neo4j"
) -> int:
    """Crea o actualiza un DecisionValidada por cada decisión de arquitectura aceptada por OPA.
    Devuelve cuántas decisiones validadas tiene la ejecución."""
    resultado = driver.execute_query(
        CONSULTA_VALIDADAS,
        {"ejecucion_id": ejecucion_id, "momento": datetime.now(UTC).isoformat()},
        database_=base_datos,
    )
    return int(resultado.records[0]["validadas"]) if resultado.records else 0
