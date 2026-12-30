"""Evidencia de un sistema generado, y su registro en Neo4j para la matriz de trazabilidad.

Lee lo que dejaron las fases en disco (`sistema.json`, las pruebas e2e y las de contrato) y lo
enlaza en el grafo con los requisitos, los componentes y los archivos que ya registran las fases
1 a 3:

    (:Requisito)-[:IMPLEMENTADO_POR]->(:Archivo)   la entidad cuya lógica dice cumplirlo
    (:Requisito)-[:PENDIENTE_EN {detalle}]->(:Archivo)
    (:Requisito)-[:EXIGE]->(:Control)              por las etiquetas de seguridad del requisito
    (:Prueba)-[:VERIFICA]->(:Componente)

Una prueba verifica un servicio, no un requisito suelto: las pruebas e2e y de contrato salen de la
API del servicio y no saben qué requisito ejercitan.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, ValidationError

from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema
from orchestrator.knowledge.registro import ErrorGrafo, _ejecutar, existe_ejecucion

RAIZ = Path(__file__).resolve().parents[2]
ETIQUETAS_CONTROLES = RAIZ / "knowledge_base" / "etiquetas_controles.yaml"
_ID_REQUISITO = re.compile(r"\b(?:RF|RNF|RS)-\d{2,3}\b")


class ErrorEvidencia(Exception):
    """Falta el resumen de la fase 3 o no se puede leer."""


class Enlace(BaseModel):
    requisito: str
    archivo: str = Field(description="Ruta con el servicio delante: auth/src/cuenta.service.ts")


class Pendiente(Enlace):
    detalle: str


class Prueba(BaseModel):
    id: str = Field(description="«e2e:auth» o «contrato:auth»")
    tipo: str
    servicio: str
    total: int
    fallidas: int


class Evidencia(BaseModel):
    implementados: list[Enlace] = Field(default_factory=list)
    pendientes: list[Pendiente] = Field(default_factory=list)
    pruebas: list[Prueba] = Field(default_factory=list)


def leer_json(ruta: Path) -> dict[str, Any] | None:
    """El objeto JSON del archivo, o None si falta o no se puede leer."""
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return datos if isinstance(datos, dict) else None


def leer_sistema(carpeta: Path) -> ResultadoSistema:
    ruta = carpeta / ARCHIVO_RESUMEN
    try:
        return ResultadoSistema.model_validate_json(ruta.read_bytes())
    except (OSError, ValidationError) as error:
        raise ErrorEvidencia(f"no se pudo leer {ruta}: {error}") from error


def _pruebas_e2e(carpeta: Path, servicios: set[str]) -> list[Prueba]:
    """Las pruebas de Supertest de cada servicio: su bloque `describe` lleva el nombre."""
    reporte = leer_json(carpeta / "e2e" / "reporte" / "jest.json") or {}
    total: Counter[str] = Counter()
    fallidas: Counter[str] = Counter()
    for archivo in reporte.get("testResults", []):
        for caso in archivo.get("assertionResults", []):
            bloque = (caso.get("ancestorTitles") or [""])[0]
            servicio = re.split(r"[\s.:/]", bloque, maxsplit=1)[0]
            # Una prueba omitida no verificó nada: no cuenta.
            if servicio not in servicios or caso.get("status") not in ("passed", "failed"):
                continue
            total[servicio] += 1
            fallidas[servicio] += caso["status"] == "failed"
    return [
        Prueba(id=f"e2e:{s}", tipo="e2e", servicio=s, total=total[s], fallidas=fallidas[s])
        for s in sorted(total)
    ]


def _pruebas_de_contrato(carpeta: Path, servicios: set[str]) -> list[Prueba]:
    """Operaciones que probó Schemathesis; falla la que da un 500 o la que quedó sin probar."""
    resumen = leer_json(carpeta / "contrato" / "resumen.json") or {}
    return [
        Prueba(
            id=f"contrato:{s['servicio']}",
            tipo="contrato",
            servicio=s["servicio"],
            total=s["operaciones"],
            fallidas=s["errores500"] + s["sin_probar"],
        )
        for s in resumen.get("servicios", [])
        if s["servicio"] in servicios
    ]


def leer_evidencia(carpeta: Path) -> Evidencia:
    """Reúne la evidencia de la carpeta del sistema. Lo que falta queda vacío, no inventado."""
    sistema = leer_sistema(carpeta)
    evidencia = Evidencia()
    for servicio in sistema.servicios:
        for entidad in servicio.entidades:
            archivo = f"{servicio.servicio}/src/{entidad.nombre.replace('_', '-')}.service.ts"
            if entidad.logica == "aceptada":
                evidencia.implementados += [
                    Enlace(requisito=r, archivo=archivo) for r in entidad.requisitos
                ]
            for detalle in entidad.pendientes:
                evidencia.pendientes += [
                    Pendiente(requisito=r, archivo=archivo, detalle=detalle)
                    for r in sorted(set(_ID_REQUISITO.findall(detalle)))
                ]
    nombres = {s.servicio for s in sistema.servicios}
    evidencia.pruebas = _pruebas_e2e(carpeta, nombres) + _pruebas_de_contrato(carpeta, nombres)
    return evidencia


def controles_por_etiqueta(ruta: Path = ETIQUETAS_CONTROLES) -> dict[str, list[str]]:
    return yaml.safe_load(ruta.read_text(encoding="utf-8"))


# Borra la evidencia anterior de la ejecución: volver a registrar no deja enlaces viejos.
_LIMPIAR = """
MATCH (:Ejecucion {id: $ejecucion_id})-[:TIENE_REQUISITO]->(r:Requisito)
SET r.transversal = r.id IN $transversales
WITH r
OPTIONAL MATCH (r)-[x:IMPLEMENTADO_POR|PENDIENTE_EN|EXIGE]->()
DELETE x
"""

_LIMPIAR_PRUEBAS = "MATCH (p:Prueba {ejecucion_id: $ejecucion_id}) DETACH DELETE p"

_IMPLEMENTADOS = """
UNWIND $filas AS f
MATCH (r:Requisito {ejecucion_id: $ejecucion_id, id: f.requisito})
MATCH (a:Archivo {ejecucion_id: $ejecucion_id, ruta: f.archivo})
MERGE (r)-[:IMPLEMENTADO_POR]->(a)
RETURN count(*) AS total
"""

_PENDIENTES = """
UNWIND $filas AS f
MATCH (r:Requisito {ejecucion_id: $ejecucion_id, id: f.requisito})
MATCH (a:Archivo {ejecucion_id: $ejecucion_id, ruta: f.archivo})
MERGE (r)-[:PENDIENTE_EN {detalle: f.detalle}]->(a)
RETURN count(*) AS total
"""

_CONTROLES = """
UNWIND $filas AS f
MATCH (:Ejecucion {id: $ejecucion_id})-[:TIENE_REQUISITO]->(r:Requisito)
WHERE f.etiqueta IN r.etiquetas
UNWIND f.controles AS control
MERGE (k:Control {id: control})
MERGE (r)-[:EXIGE]->(k)
RETURN count(*) AS total
"""

_PRUEBAS = """
UNWIND $filas AS f
MATCH (c:Componente {ejecucion_id: $ejecucion_id, id: f.servicio})
MERGE (p:Prueba {ejecucion_id: $ejecucion_id, id: f.id})
SET p.tipo = f.tipo, p.total = f.total, p.fallidas = f.fallidas
MERGE (p)-[:VERIFICA]->(c)
RETURN count(*) AS total
"""


class ResumenRegistro(BaseModel):
    """Enlaces escritos y cuántos había que escribir: si no coinciden, falta un nodo."""

    escritos: dict[str, int]
    esperados: dict[str, int]

    @property
    def perdidos(self) -> dict[str, int]:
        return {
            clave: esperado - self.escritos[clave]
            for clave, esperado in self.esperados.items()
            if esperado != self.escritos[clave]
        }


def registrar_evidencia(
    driver: Any,
    ejecucion_id: str,
    evidencia: Evidencia,
    transversales: list[str],
    base_datos: str = "neo4j",
) -> ResumenRegistro:
    """Enlaza la evidencia con los requisitos, archivos y componentes de la ejecución."""
    if not existe_ejecucion(driver, ejecucion_id, base_datos):
        raise ErrorGrafo(f"No existe la ejecución {ejecucion_id}")

    def escribir(consulta: str, filas: list[dict[str, Any]]) -> int:
        if not filas:
            return 0
        resultado = _ejecutar(
            driver, consulta, base_datos, ejecucion_id=ejecucion_id, filas=filas
        ).records
        return resultado[0]["total"] if resultado else 0

    _ejecutar(driver, _LIMPIAR, base_datos, ejecucion_id=ejecucion_id, transversales=transversales)
    _ejecutar(driver, _LIMPIAR_PRUEBAS, base_datos, ejecucion_id=ejecucion_id)
    implementados = [e.model_dump() for e in evidencia.implementados]
    pendientes = [e.model_dump() for e in evidencia.pendientes]
    pruebas = [e.model_dump() for e in evidencia.pruebas]
    escritos = {
        "implementados": escribir(_IMPLEMENTADOS, implementados),
        "pendientes": escribir(_PENDIENTES, pendientes),
        "pruebas": escribir(_PRUEBAS, pruebas),
    }
    escribir(
        _CONTROLES,
        [{"etiqueta": e, "controles": c} for e, c in controles_por_etiqueta().items()],
    )
    return ResumenRegistro(
        escritos=escritos,
        esperados={
            "implementados": len(implementados),
            "pendientes": len(pendientes),
            "pruebas": len(pruebas),
        },
    )
