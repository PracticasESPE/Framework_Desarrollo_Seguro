"""Entrada del refinamiento (fase 5): lo que hay que corregir en los servicios de la fase 3.

Junta hasta tres orígenes en el modelo común de hallazgos (`Hallazgo`), que es lo que reciben
`identificar` y `priorizar`:

- **El Gate 1 (fase 4):** cada hallazgo de cada herramienta sobre cada servicio, leído de
  `<carpeta de los servicios>/gate1.json`, con su CWE y su huella.
- **Lo pendiente de la fase 3:** lo que el LLM no pudo implementar en la lógica de una entidad
  (`pendientes` en `sistema.json`, también como `// Pendiente:` en el código). Son reglas del
  documento que el servicio todavía no cumple, así que entran como hallazgos de severidad media,
  sin CWE: una persona o la fase 6 decide la debilidad.
- **El DAST (Gate 3), opcional:** las alertas de ZAP y Nuclei que bloquearon el Gate 3 sobre el
  sistema levantado, leídas de `salida/gates/sistema/gate3.json`. Su ubicación es una ruta de la
  API (`api/citas/sede`) y no un archivo; la huella lleva el servicio. Las exceptuadas con
  caducidad ya no están ahí, y las de la imagen tampoco: se corrigen en el Dockerfile, no en la
  lógica.

Las rutas quedan relativas a la carpeta de los servicios (`<servicio>/src/...`), las mismas para
los dos orígenes, y cada huella lleva el servicio: la misma regla en dos servicios son dos
hallazgos.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError, computed_field

from orchestrator.gates.hallazgos import Hallazgo, Severidad, calcular_huella
from orchestrator.gates.revision import ARCHIVO_GATE1, ResultadoGate1
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema
from orchestrator.refinement.maquina import EstadoRefinamiento, MaquinaRefinamiento
from orchestrator.refinement.priorizar import Prioridad

ARCHIVO_REFINAMIENTO = "refinamiento.json"
ORIGEN_GATE1 = "gate1"
ORIGEN_PENDIENTES = "pendientes"
ORIGEN_GATE3 = "gate3"
HERRAMIENTA_PENDIENTES = "generador"
REGLA_PENDIENTE = "logica-pendiente"
SEVERIDAD_PENDIENTE = Severidad.MEDIA


class ErrorEntrada(Exception):
    """Falta una fase anterior o su resultado no se puede leer."""


class EntradaRefinamiento(BaseModel):
    carpeta: str = Field(description="Carpeta de los servicios de la fase 3")
    servicios: list[str]
    por_origen: dict[str, int]
    hallazgos: list[Hallazgo] = Field(exclude=True)

    @computed_field
    @property
    def total(self) -> int:
        return len(self.hallazgos)


class ResultadoRefinamiento(BaseModel):
    """Se guarda en <carpeta de los servicios>/refinamiento.json."""

    estado: EstadoRefinamiento
    entrada: EntradaRefinamiento
    priorizados: list[Prioridad]
    motivo: str | None = None


def _relativa(archivo: str | None, carpeta: str) -> str | None:
    """`salida/servicios/<carpeta>/auth/src/a.ts` -> `auth/src/a.ts`."""
    if archivo is None:
        return None
    marca = f"{carpeta}/"
    return archivo.split(marca, 1)[1] if marca in archivo else archivo


def hallazgos_gate1(gate1: ResultadoGate1) -> list[Hallazgo]:
    """Cada hallazgo de cada herramienta de cada servicio. Una herramienta sin resultado no
    aporta nada (el Gate 1 ya lo muestra como tal)."""
    hallazgos: list[Hallazgo] = []
    for servicio in gate1.servicios:
        for herramienta, resultado in servicio.herramientas.items():
            if not isinstance(resultado, list):
                continue
            for h in resultado:
                archivo = _relativa(h.archivo, gate1.carpeta)
                huella = (
                    f"{servicio.servicio}:{h.huella}"
                    if h.huella
                    else calcular_huella(
                        herramienta,
                        h.regla,
                        archivo,
                        f"{servicio.servicio}|{h.linea or ''}|{h.mensaje}",
                    )
                )
                hallazgos.append(
                    Hallazgo(
                        herramienta=herramienta,
                        regla_id=h.regla,
                        mensaje=h.mensaje,
                        severidad=Severidad(h.severidad),
                        archivo=archivo,
                        linea_inicio=h.linea,
                        linea_fin=h.linea,
                        cwe=list(h.cwe),
                        huella=huella,
                    )
                )
    return hallazgos


def hallazgos_pendientes(sistema: ResultadoSistema) -> list[Hallazgo]:
    """Un hallazgo por cada pendiente de la lógica, en el service.ts de su entidad."""
    hallazgos: list[Hallazgo] = []
    for servicio in sistema.servicios:
        for entidad in servicio.entidades:
            # El mismo nombre de archivo que usa la fase 3 (orchestrator/generation/logica.py).
            archivo = f"{servicio.carpeta}/src/{entidad.nombre.replace('_', '-')}.service.ts"
            for pendiente in entidad.pendientes:
                hallazgos.append(
                    Hallazgo(
                        herramienta=HERRAMIENTA_PENDIENTES,
                        regla_id=REGLA_PENDIENTE,
                        mensaje=pendiente,
                        severidad=SEVERIDAD_PENDIENTE,
                        archivo=archivo,
                        huella=calcular_huella(
                            HERRAMIENTA_PENDIENTES, REGLA_PENDIENTE, archivo, pendiente
                        ),
                    )
                )
    return hallazgos


def _alertas_dast(archivo: Path) -> list[dict[str, Any]]:
    """La lista `entrada.dast` del `gate3.json`; cualquier otra forma es un archivo ilegible."""
    try:
        contenido = json.loads(archivo.read_bytes())
        alertas = contenido["entrada"]["dast"]
    except FileNotFoundError as error:
        raise ErrorEntrada(
            f"Falta el resultado del Gate 3 ({archivo.as_posix()}): pasa el Gate 3 del sistema "
            "antes de refinar desde el DAST"
        ) from error
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ErrorEntrada(
            f"El resultado del Gate 3 ({archivo.as_posix()}) no se puede leer: repite el Gate 3"
        ) from error
    if not isinstance(alertas, list):
        raise ErrorEntrada(
            f"El resultado del Gate 3 ({archivo.as_posix()}) no se puede leer: repite el Gate 3"
        )
    return alertas


def hallazgos_gate3(archivo: Path) -> list[Hallazgo]:
    """Las alertas del DAST que bloquearon el Gate 3, una por servicio y regla.

    La herramienta llega como `zap (citas)`: queda `zap` y el servicio pasa a la huella.
    """
    hallazgos: list[Hallazgo] = []
    for alerta in _alertas_dast(archivo):
        try:
            hallazgo = Hallazgo.model_validate(alerta)
        except ValidationError as error:
            raise ErrorEntrada(
                f"El resultado del Gate 3 ({archivo.as_posix()}) tiene una alerta que no se "
                "puede leer: repite el Gate 3"
            ) from error
        herramienta, _, resto = hallazgo.herramienta.partition(" (")
        servicio = resto.rstrip(")")
        huella = f"{servicio}:{hallazgo.huella}" if servicio else hallazgo.huella
        hallazgos.append(hallazgo.model_copy(update={"herramienta": herramienta, "huella": huella}))
    return hallazgos


def cargar_entrada(carpeta: Path, gate3: Path | None = None) -> EntradaRefinamiento:
    """Lo que hay que refinar en una carpeta de la fase 3 que ya pasó el Gate 1 (fase 4).

    Con `gate3` (el `gate3.json` del sistema) se suman las alertas del DAST como tercer origen.
    """
    try:
        sistema = ResultadoSistema.model_validate_json((carpeta / ARCHIVO_RESUMEN).read_bytes())
    except FileNotFoundError as error:
        raise ErrorEntrada(
            f"Falta la fase 3: {carpeta.as_posix()} no tiene {ARCHIVO_RESUMEN}"
        ) from error
    except (OSError, ValidationError) as error:
        raise ErrorEntrada(
            f"El resumen de la fase 3 ({ARCHIVO_RESUMEN}) no se puede leer: vuelve a generarla"
        ) from error
    try:
        gate1 = ResultadoGate1.model_validate_json((carpeta / ARCHIVO_GATE1).read_bytes())
    except FileNotFoundError as error:
        raise ErrorEntrada(
            "Falta la fase 4: pasa el Gate 1 sobre estos servicios antes de refinarlos"
        ) from error
    except (OSError, ValidationError) as error:
        raise ErrorEntrada(
            f"El resultado del Gate 1 ({ARCHIVO_GATE1}) no se puede leer: repite la fase 4"
        ) from error

    del_gate1 = hallazgos_gate1(gate1)
    pendientes = hallazgos_pendientes(sistema)
    por_origen = {ORIGEN_GATE1: len(del_gate1), ORIGEN_PENDIENTES: len(pendientes)}
    hallazgos = del_gate1 + pendientes
    if gate3 is not None:
        del_dast = hallazgos_gate3(gate3)
        por_origen[ORIGEN_GATE3] = len(del_dast)
        hallazgos += del_dast
    return EntradaRefinamiento(
        carpeta=carpeta.as_posix(),
        servicios=[s.servicio for s in sistema.servicios],
        por_origen=por_origen,
        hallazgos=hallazgos,
    )


def refinar_carpeta(carpeta: Path, gate3: Path | None = None) -> ResultadoRefinamiento:
    """Fase 5 sobre una carpeta de la fase 3: identifica, prioriza y guarda el resultado."""
    entrada = cargar_entrada(carpeta, gate3)
    maquina = MaquinaRefinamiento()
    maquina.identificar(entrada.hallazgos)
    maquina.priorizar()
    resultado = ResultadoRefinamiento(
        estado=maquina.estado,
        entrada=entrada,
        priorizados=maquina.priorizados,
        motivo=maquina.motivo,
    )
    (carpeta / ARCHIVO_REFINAMIENTO).write_text(
        resultado.model_dump_json(indent=2), encoding="utf-8"
    )
    return resultado
