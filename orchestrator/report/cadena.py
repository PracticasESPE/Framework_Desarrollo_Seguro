"""Registra en Neo4j la cadena completa de una ejecución, de los requisitos a las pruebas.

Lo usan `framework informe registrar` y el informe que se pide desde el dashboard.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from orchestrator.architecture import ResultadoCiclo
from orchestrator.generation import parametros_de_arquitectura
from orchestrator.generation.trazabilidad import (
    ResumenTrazabilidad,
    enlaces_de_servicios,
    registrar_trazabilidad,
)
from orchestrator.ingest import ModeloRequisitos
from orchestrator.knowledge import crear_ejecucion, registrar_requisitos
from orchestrator.knowledge.registro import existe_ejecucion, registrar_decisiones
from orchestrator.report.evidencia import ResumenRegistro, leer_evidencia, registrar_evidencia


class DocumentosDistintos(Exception):
    """Los requisitos y la arquitectura no son del mismo documento."""


@dataclass(frozen=True)
class CadenaRegistrada:
    ejecucion_id: str
    trazabilidad: ResumenTrazabilidad
    evidencia: ResumenRegistro


def registrar_cadena(
    driver: Any,
    sistema: Path,
    modelo: ModeloRequisitos,
    ciclo: ResultadoCiclo,
    ejecucion_id: str | None = None,
    base_datos: str = "neo4j",
) -> CadenaRegistrada:
    """Con un `ejecucion_id` que ya existe se actualiza esa ejecución; si no, se crea."""
    if modelo.documento.sha256 != ciclo.documento.sha256:
        raise DocumentosDistintos("los requisitos y la arquitectura son de documentos distintos")
    arquitectura = ciclo.final.arquitectura
    # Se lee todo antes de escribir: un archivo que falta no deja la ejecución a medias.
    evidencia = leer_evidencia(sistema)
    enlaces = enlaces_de_servicios(parametros_de_arquitectura(arquitectura).servicios, sistema)

    if ejecucion_id is None or not existe_ejecucion(driver, ejecucion_id, base_datos):
        ejecucion_id = crear_ejecucion(
            driver,
            documento=modelo.documento.nombre,
            base_datos=base_datos,
            id_ejecucion=ejecucion_id,
        )
    registrar_requisitos(driver, ejecucion_id, modelo, base_datos=base_datos)
    registrar_decisiones(driver, ejecucion_id, ciclo, base_datos=base_datos)
    trazabilidad = registrar_trazabilidad(driver, ejecucion_id, enlaces, base_datos=base_datos)
    resumen = registrar_evidencia(
        driver, ejecucion_id, evidencia, arquitectura.transversales, base_datos=base_datos
    )
    return CadenaRegistrada(ejecucion_id, trazabilidad, resumen)
