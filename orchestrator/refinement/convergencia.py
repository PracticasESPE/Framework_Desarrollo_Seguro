"""Refinamiento hasta aprobar el Gate 1: el bucle de iteraciones del 10/12.

Cada vuelta corre una iteración (identificar, priorizar, seleccionar control y refinar) sobre los
hallazgos que quedan, la registra en Neo4j y avisa por Telegram. Después vuelve a evaluar el
Gate 1 sobre el sistema corregido (`evaluar`, que lo entrega quien llama). El bucle termina cuando:

- el Gate 1 ya no tiene hallazgos (aprobado),
- la evaluación no cambia los hallazgos (convergencia: repetir no sirve),
- se alcanza el máximo de iteraciones (`max_iteraciones` de la configuración), o
- una iteración falla.

El bucle no aplica parches por sí mismo: `evaluar` decide qué pasa con los cambios.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from orchestrator.config import obtener_configuracion
from orchestrator.gates.hallazgos import Hallazgo
from orchestrator.knowledge.base_conocimiento import BaseConocimiento
from orchestrator.llm.base import ProveedorLLM
from orchestrator.refinement.iteraciones import ResultadoIteracion, correr_iteracion
from orchestrator.refinement.maquina import EstadoRefinamiento

Evaluar = Callable[[int], list[Hallazgo]]


@dataclass
class ResultadoBucle:
    aprobado: bool
    motivo: str
    iteraciones: list[ResultadoIteracion] = field(default_factory=list)


def _huellas(hallazgos: list[Hallazgo]) -> frozenset[str]:
    return frozenset(h.huella for h in hallazgos)


def refinar_hasta_aprobar(
    *,
    ejecucion_id: str,
    hallazgos: list[Hallazgo],
    base: BaseConocimiento,
    proveedor: ProveedorLLM,
    evaluar: Evaluar,
    abrir_sesion: Callable[[], Any] | None,
    avisar: Callable[[str], Any] | None = None,
    max_iteraciones: int | None = None,
    ejecutar: Callable[..., ResultadoIteracion] = correr_iteracion,
) -> ResultadoBucle:
    limite = max_iteraciones or obtener_configuracion().max_iteraciones
    resultado = ResultadoBucle(aprobado=False, motivo="sin iteraciones")
    actuales = hallazgos

    for numero in range(1, limite + 1):
        if not actuales:
            resultado.aprobado = True
            resultado.motivo = "el Gate 1 no tiene hallazgos"
            return resultado

        iteracion = ejecutar(
            ejecucion_id=ejecucion_id,
            numero=numero,
            hallazgos=actuales,
            base=base,
            proveedor=proveedor,
            abrir_sesion=abrir_sesion,
            avisar=avisar,
        )
        resultado.iteraciones.append(iteracion)
        if iteracion.estado is EstadoRefinamiento.FALLIDO:
            resultado.motivo = f"la iteración {numero} falló: {iteracion.motivo}"
            return resultado

        nuevos = evaluar(numero)
        if _huellas(nuevos) == _huellas(actuales):
            resultado.motivo = f"convergencia: la iteración {numero} no cambió los hallazgos"
            return resultado
        actuales = nuevos

    if not actuales:
        resultado.aprobado = True
        resultado.motivo = "el Gate 1 no tiene hallazgos"
    else:
        resultado.motivo = f"se alcanzó el máximo de {limite} iteraciones"
    return resultado
