"""Excepciones con caducidad para las alertas del DAST (Security Gate 3, #113).

Un falso positivo comprobado a mano no debe dejar el gate en rojo para siempre, pero tampoco
borrarse en silencio. `dast/excepciones.yaml` lista cada alerta exceptuada por su huella, con el
motivo y una fecha de caducidad de 90 días como máximo. Mientras vale, el Gate 3 no la cuenta como
bloqueante y la deja como advertencia con su motivo; al caducar, vuelve a bloquear.

Es el mismo criterio de `.trivyignore.yaml` para las imágenes. Una excepción solo vale para el
servicio y la huella que nombra, y solo para el DAST: las imágenes tienen su propio archivo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError, field_validator

from orchestrator.integration.compose import ErrorIntegracion

RAIZ = Path(__file__).resolve().parents[2]
EXCEPCIONES_POR_DEFECTO = RAIZ / "dast" / "excepciones.yaml"
MAXIMO_DIAS = 90


class ErrorExcepciones(ErrorIntegracion):
    """El archivo de excepciones no se puede leer o una excepción está mal formada."""


class Excepcion(BaseModel):
    huella: str
    servicio: str
    regla: str
    ubicacion: str
    motivo: str
    caduca: date

    @field_validator("huella", "servicio", "motivo")
    @classmethod
    def _con_texto(cls, valor: str) -> str:
        if not valor.strip():
            raise ValueError("no puede estar vacío")
        return valor.strip()


@dataclass(frozen=True)
class Excepciones:
    entradas: tuple[Excepcion, ...] = ()
    hoy: date = field(default_factory=lambda: datetime.now(UTC).date())

    def aplicable(self, servicio: str, huella: str) -> Excepcion | None:
        """La excepción vigente de esa alerta en ese servicio; el último día todavía vale."""
        for entrada in self.entradas:
            if entrada.servicio == servicio and entrada.huella == huella:
                if self.hoy <= entrada.caduca:
                    return entrada
        return None


def _entradas(archivo: Path) -> list[object]:
    try:
        documento = yaml.safe_load(archivo.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise ErrorExcepciones(f"No se pudo leer {archivo.name}: {error}") from error
    if not isinstance(documento, dict) or not isinstance(documento.get("excepciones"), list):
        raise ErrorExcepciones(f"{archivo.name} debe tener una lista «excepciones».")
    return documento["excepciones"]


def cargar_excepciones(archivo: Path, hoy: date | None = None) -> Excepciones:
    """Lee y valida el archivo. Sin archivo no hay excepciones; con una mal formada, error."""
    hoy = hoy or datetime.now(UTC).date()
    if not archivo.is_file():
        return Excepciones(hoy=hoy)
    entradas = []
    for crudo in _entradas(archivo):
        try:
            entrada = Excepcion.model_validate(crudo)
        except ValidationError as error:
            raise ErrorExcepciones(f"Excepción no válida en {archivo.name}: {error}") from error
        if entrada.caduca > hoy + timedelta(days=MAXIMO_DIAS):
            raise ErrorExcepciones(
                f"La excepción {entrada.huella} caduca el {entrada.caduca}, en más de "
                f"{MAXIMO_DIAS} días: una excepción es temporal."
            )
        entradas.append(entrada)
    return Excepciones(tuple(entradas), hoy)
