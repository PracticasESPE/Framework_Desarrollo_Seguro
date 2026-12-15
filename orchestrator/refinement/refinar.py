"""Refinar: pide al LLM un parche (diff unificado) que corrige un hallazgo con su control.

El parche se valida con el esquema antes de aceptarlo: debe traer un archivo, un diff unificado
(con cabeceras «--- », «+++ » y al menos un bloque «@@») y una explicación. Si el LLM no lo
cumple, el proveedor reintenta; si tampoco, el error sube y el refinamiento queda fallido.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from orchestrator.llm.base import Nivel, ProveedorLLM
from orchestrator.refinement.seleccionar_control import Seleccion


class Parche(BaseModel):
    """Un cambio propuesto por el LLM para corregir un hallazgo."""

    archivo: str = Field(min_length=1)
    diff: str = Field(min_length=1)
    explicacion: str = Field(min_length=1)

    @field_validator("diff")
    @classmethod
    def _diff_unificado(cls, valor: str) -> str:
        lineas = valor.splitlines()
        tiene_cabeceras = any(linea.startswith("--- ") for linea in lineas) and any(
            linea.startswith("+++ ") for linea in lineas
        )
        tiene_bloque = any(linea.startswith("@@") for linea in lineas)
        if not (tiene_cabeceras and tiene_bloque):
            raise ValueError("el diff debe ser unificado: cabeceras --- y +++ y un bloque @@")
        return valor


def _prompt(seleccion: Seleccion) -> str:
    hallazgo = seleccion.prioridad.identificado.hallazgo
    controles = ", ".join(seleccion.controles)
    debilidades = ", ".join(seleccion.prioridad.identificado.cwe)
    return (
        "Propón un parche mínimo que corrija el siguiente hallazgo de seguridad.\n"
        f"Herramienta: {hallazgo.herramienta} (regla {hallazgo.regla_id})\n"
        f"Mensaje: {hallazgo.mensaje}\n"
        f"Archivo: {hallazgo.archivo or 'no indicado'}\n"
        f"Debilidades (CWE): {debilidades}\n"
        f"Controles que debe cumplir: {controles}\n\n"
        "Devuelve un diff unificado con cabeceras '--- ' y '+++ ' y bloques '@@'. "
        "Cambia solo lo necesario para corregir el hallazgo."
    )


def refinar(seleccion: Seleccion, proveedor: ProveedorLLM, nivel: Nivel = "razonamiento") -> Parche:
    """Un parche validado para el hallazgo de la selección. Requiere que tenga control."""
    if not seleccion.tiene_control:
        raise ValueError("no se puede refinar un hallazgo sin control")
    return proveedor.generar_estructurado(_prompt(seleccion), Parche, nivel=nivel)
