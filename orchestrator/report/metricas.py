"""Métricas por dimensión de una ejecución (plan técnico, sección 11.2): `metricas.json`.

Todo sale de lo que dejaron las fases en disco y de la matriz. Un dato que no existe vale None
(«sin datos»), nunca cero: cero hallazgos y «no se analizó» no son lo mismo.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from orchestrator.architecture import ResultadoCiclo
from orchestrator.gates.hallazgos import ORDEN_SEVERIDAD
from orchestrator.gates.revision import ResultadoGate1
from orchestrator.generation.sistema import ResultadoSistema
from orchestrator.report.evidencia import leer_evidencia, leer_json, leer_sistema
from orchestrator.report.matriz import Cobertura, Matriz
from orchestrator.resultados_fases import ResultadoGate2

Conteo = dict[str, int]
_FILA_TIEMPO = re.compile(r"^\|\s*\**(Fase \d+|Total)\**\s*\|\s*\**([^|*]+?)\**\s*\|", re.M)


class ResultadoGate(BaseModel):
    gate: int
    aprobado: bool
    hallazgos: Conteo | None = Field(description="Por severidad; None si no se conocen todos")
    exceptuados: int = 0
    justificacion: str


class Seguridad(BaseModel):
    gates: list[ResultadoGate]
    iniciales: int | None = Field(description="Altos y críticos del Gate 1")
    riesgo_residual: int | None = Field(description="Altos y críticos del Gate 3, y exceptuados")
    reduccion_pct: float | None = Field(description="None si no había hallazgos iniciales")


class Calidad(BaseModel):
    servicios: int
    servicios_que_compilan: int | None
    entidades: int
    entidades_con_logica: int
    logica_al_primer_intento_pct: float | None
    pruebas: int | None
    pruebas_fallidas: int | None
    cobertura_de_codigo_pct: float | None = None
    requisitos_implementados_pct: float | None
    requisitos_con_avance_pct: float | None


class ArquitecturaMedida(BaseModel):
    requisitos: int | None
    requisitos_trazados_pct: float | None
    reglas_cumplidas: int | None
    reglas: int | None
    dependencias_por_servicio: float | None


class Eficiencia(BaseModel):
    iteraciones_refinamiento: int | None
    tokens: int | None
    duracion: dict[str, str] = Field(description="Duración de cada fase en el pipeline")


class Efectividad(BaseModel):
    controles_exigidos: int | None
    controles_en_servicios_probados: int | None


class Metricas(BaseModel):
    version_esquema: str = "1.0"
    documento: str
    ejecucion_id: str | None
    fecha: datetime
    seguridad: Seguridad
    calidad: Calidad
    arquitectura: ArquitecturaMedida
    eficiencia: Eficiencia
    efectividad: Efectividad


def _pct(parte: int, total: int) -> float | None:
    return round(100 * parte / total, 1) if total else None


def _conteo(hallazgos: list[dict[str, Any]]) -> Conteo:
    return {s.value: sum(h["severidad"] == s.value for h in hallazgos) for s in ORDEN_SEVERIDAD}


def _graves(conteo: Conteo | None) -> int | None:
    return conteo["critica"] + conteo["alta"] if conteo is not None else None


def leer_gates(salida: Path, sistema: ResultadoSistema) -> list[ResultadoGate]:
    """Los gates que dejaron su decisión en `salida/gates/`. El que falta no aparece."""
    gates: list[ResultadoGate] = []
    por_servicio = [
        leer_json(salida / "gates" / "servicios" / s.servicio / "gate1.json")
        for s in sistema.servicios
    ]
    # El Gate 1 es de todos los servicios: con uno sin decisión no hay veredicto.
    if por_servicio and all(por_servicio):
        aprobados = [g["decision"]["aprobado"] for g in por_servicio]
        hallazgos = [h for g in por_servicio for h in g["entrada"]["hallazgos"]]
        gates.append(
            ResultadoGate(
                gate=1,
                aprobado=all(aprobados),
                hallazgos=_conteo(hallazgos),
                justificacion=f"{sum(aprobados)} de {len(aprobados)} servicios aprobados",
            )
        )
    for numero in (2, 3):
        datos = leer_json(salida / "gates" / "sistema" / f"gate{numero}.json")
        if datos is None:
            continue
        entrada, decision = datos["entrada"], datos["decision"]
        hallazgos = [h for clave in ("hallazgos", "dast", "imagen") for h in entrada.get(clave, [])]
        gates.append(
            ResultadoGate(
                gate=numero,
                aprobado=decision["aprobado"],
                hallazgos=_conteo(hallazgos),
                exceptuados=len(entrada.get("exceptuados", [])),
                justificacion=decision["justificacion"],
            )
        )
    return gates


def gates_del_documento(
    gate1: ResultadoGate1 | None, gate2: ResultadoGate2 | None
) -> list[ResultadoGate]:
    """Los gates de un documento lanzado desde el dashboard: están junto a sus servicios."""
    gates: list[ResultadoGate] = []
    if gate1:
        por_herramienta = [h for s in gate1.servicios for h in s.herramientas.values()]
        completo = all(isinstance(h, list) for h in por_herramienta)
        hallazgos = [h.model_dump() for lista in por_herramienta if completo for h in lista]
        gates.append(
            ResultadoGate(
                gate=1,
                aprobado=gate1.aprobados == len(gate1.servicios),
                hallazgos=_conteo(hallazgos) if completo else None,
                justificacion=f"{gate1.aprobados} de {len(gate1.servicios)} servicios aprobados",
            )
        )
    if gate2:
        # Esta fase guarda los criterios de OPA, no la severidad de cada hallazgo.
        gates.append(
            ResultadoGate(
                gate=2,
                aprobado=gate2.aprobado,
                hallazgos=None,
                justificacion=gate2.justificacion,
            )
        )
    return gates


def _seguridad(gates: list[ResultadoGate]) -> Seguridad:
    por_numero = {g.gate: g for g in gates}
    primero, final = por_numero.get(1), por_numero.get(3)
    iniciales = _graves(primero.hallazgos) if primero else None
    # Una alerta exceptuada sigue ahí: es riesgo aceptado, no resuelto.
    graves = _graves(final.hallazgos) if final else None
    residual = graves + final.exceptuados if graves is not None else None
    reduccion = None
    if iniciales and residual is not None:
        reduccion = round(100 * (iniciales - residual) / iniciales, 1)
    return Seguridad(
        gates=gates, iniciales=iniciales, riesgo_residual=residual, reduccion_pct=reduccion
    )


def _calidad(sistema: ResultadoSistema, carpeta: Path, matriz: Matriz | None) -> Calidad:
    entidades = [e for s in sistema.servicios for e in s.entidades]
    con_logica = [e for e in entidades if e.logica == "aceptada"]
    pruebas = leer_evidencia(carpeta).pruebas
    compilados = [s.compila for s in sistema.servicios if s.compila is not None]
    por = matriz.por_cobertura if matriz else {}
    implementados = por.get(Cobertura.IMPLEMENTADO.value, 0)
    parciales = por.get(Cobertura.PARCIAL.value, 0)
    total = len(matriz.filas) if matriz else 0
    return Calidad(
        servicios=len(sistema.servicios),
        servicios_que_compilan=sum(compilados) if compilados else None,
        entidades=len(entidades),
        entidades_con_logica=len(con_logica),
        logica_al_primer_intento_pct=_pct(
            sum(e.intentos_logica == 1 for e in con_logica), len(entidades)
        ),
        pruebas=sum(p.total for p in pruebas) if pruebas else None,
        pruebas_fallidas=sum(p.fallidas for p in pruebas) if pruebas else None,
        requisitos_implementados_pct=_pct(implementados, total),
        requisitos_con_avance_pct=_pct(implementados + parciales, total),
    )


def _arquitectura(ciclo: ResultadoCiclo | None, matriz: Matriz | None) -> ArquitecturaMedida:
    servicios = ciclo.final.arquitectura.servicios if ciclo else []
    criterios = [c.cumple for c in ciclo.final.decision.criterios] if ciclo else []
    dependencias = sum(len(s.depende_de) for s in servicios)
    return ArquitecturaMedida(
        requisitos=len(matriz.filas) if matriz else None,
        requisitos_trazados_pct=_pct(matriz.trazados, len(matriz.filas)) if matriz else None,
        reglas_cumplidas=sum(criterios) if criterios else None,
        reglas=len(criterios) if criterios else None,
        dependencias_por_servicio=(round(dependencias / len(servicios), 2) if servicios else None),
    )


def _efectividad(matriz: Matriz | None) -> Efectividad:
    if matriz is None:
        return Efectividad(controles_exigidos=None, controles_en_servicios_probados=None)
    exigidos = {c for f in matriz.filas for c in f.controles}
    probados = {
        c
        for f in matriz.filas
        for c in f.controles
        if any(p.total and not p.fallidas for p in f.pruebas)
    }
    return Efectividad(
        controles_exigidos=len(exigidos), controles_en_servicios_probados=len(probados)
    )


def leer_duraciones(salida: Path) -> dict[str, str]:
    """La tabla «Duración por fase» que escribe el pipeline (orchestrator/tiempos_ci.py)."""
    try:
        texto = (salida / "integracion" / "tiempos.md").read_text(encoding="utf-8")
    except OSError:
        return {}
    return dict(_FILA_TIEMPO.findall(texto))


def calcular_metricas(
    carpeta: Path,
    salida: Path,
    matriz: Matriz | None = None,
    ciclo: ResultadoCiclo | None = None,
    iteraciones: int | None = None,
    gates: list[ResultadoGate] | None = None,
) -> Metricas:
    """`carpeta` es la del sistema generado; `salida`, la que tiene los gates y los reportes."""
    sistema = leer_sistema(carpeta)
    tokens = sum(
        uso.get("tokens_entrada", 0) + uso.get("tokens_salida", 0)
        for uso in sistema.uso_llm.values()
    )
    return Metricas(
        documento=sistema.documento,
        ejecucion_id=matriz.ejecucion_id if matriz else None,
        fecha=datetime.now(UTC),
        seguridad=_seguridad(leer_gates(salida, sistema) if gates is None else gates),
        calidad=_calidad(sistema, carpeta, matriz),
        arquitectura=_arquitectura(ciclo, matriz),
        eficiencia=Eficiencia(
            iteraciones_refinamiento=iteraciones,
            tokens=tokens or None,
            duracion=leer_duraciones(salida),
        ),
        efectividad=_efectividad(matriz),
    )
