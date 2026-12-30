"""Fases 5 y 6 con aplicación: cada parche del LLM se prueba antes de tocar el código generado.

Por cada parche se hacen dos copias temporales del servicio:
  1. la copia «con parche», donde se aplica el diff y se corre el Gate 1
     (`scripts/gate1-servicios.sh`) para saber qué hallazgos quedan;
  2. la copia «de prueba», donde `validar_parche` aplica el diff y pasa las salvaguardas (tsc, Jest,
     regresiones y endpoints).

Solo si el parche pasa las salvaguardas se escribe en la carpeta del servicio. Si falla, el código
original queda intacto y el rechazo queda en el registro de la iteración.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from orchestrator.gates.hallazgos import Hallazgo
from orchestrator.gates.sarif import leer_carpeta_sarif
from orchestrator.knowledge.base_conocimiento import BaseConocimiento
from orchestrator.llm.base import ProveedorLLM
from orchestrator.refinement.convergencia import ResultadoBucle, refinar_hasta_aprobar
from orchestrator.refinement.integridad import listar_endpoints
from orchestrator.refinement.iteraciones import ResultadoIteracion, cerrar_iteracion, correr_pasos
from orchestrator.refinement.maquina import EstadoRefinamiento, MaquinaRefinamiento
from orchestrator.refinement.refinar import Parche
from orchestrator.refinement.salvaguardas import (
    ErrorDiff,
    Veredicto,
    aplicar_diff,
    validar_parche,
)

RAIZ = Path(__file__).resolve().parents[2]
GATE1_SERVICIOS = RAIZ / "scripts" / "gate1-servicios.sh"
SARIF_SERVICIOS = RAIZ / "salida" / "security" / "sarif" / "servicios"
# Las pruebas de reglas de negocio que genera la fase 3: src/<entidad>.reglas.spec.ts
ARCHIVO_PRUEBAS = "reglas.spec"
IGNORAR = shutil.ignore_patterns("dist", ".trivy-cache")

Evaluador = Callable[[Path, str], list[Hallazgo]]
Validador = Callable[[Path, str, Parche, list[Hallazgo]], Veredicto]


class ErrorAplicacion(Exception):
    pass


@dataclass
class Aplicacion:
    """Qué pasó con un parche de una iteración."""

    numero: int
    parche: Parche
    veredicto: Veredicto


@dataclass
class RegistroAplicacion:
    """Acumula los parches aplicados o rechazados a lo largo de todas las iteraciones."""

    aplicaciones: list[Aplicacion] = field(default_factory=list)


def copiar_servicio(origen: Path, destino: Path) -> Path:
    shutil.copytree(origen, destino, ignore=IGNORAR)
    return destino


def evaluar_servicio(carpeta: Path, nombre: str) -> list[Hallazgo]:
    """Corre el Gate 1 sobre el servicio tal como está en `carpeta`.

    El análisis se hace sobre una copia con el nombre del servicio, para no tocar la carpeta
    original. Los SARIF quedan en salida/security/sarif/servicios/<nombre>, como en la fase 4.
    """
    with tempfile.TemporaryDirectory() as temporal:
        padre = Path(temporal)
        copiar_servicio(carpeta, padre / nombre)
        subprocess.run(
            ["bash", GATE1_SERVICIOS.as_posix(), padre.as_posix()],
            cwd=RAIZ,
            # Git Bash no debe reescribir las rutas de los montajes de Docker.
            env={**os.environ, "MSYS_NO_PATHCONV": "1"},
            capture_output=True,
            text=True,
            check=False,
            timeout=3600,
        )
    carpeta_sarif = SARIF_SERVICIOS / nombre
    if not carpeta_sarif.is_dir():
        # Sin SARIF no hay forma de saber si el parche sirvió: nunca se trata como «sin hallazgos».
        raise ErrorAplicacion(f"el Gate 1 no dejó SARIF para {nombre} en {carpeta_sarif}")
    return leer_carpeta_sarif(carpeta_sarif)


def _archivo_en_servicio(archivo: str) -> str:
    """Deja la ruta del archivo relativa al servicio (desde `src/`).

    El LLM a veces devuelve la ruta tal como la vio en el informe, con la carpeta del servicio
    delante (p. ej. ../corridas/.../prestamos/src/libro.service.ts). Así no existe en la copia.
    """
    partes = Path(archivo.replace("\\", "/")).parts
    if "src" in partes:
        return "/".join(partes[partes.index("src") :])
    return archivo


def validar_y_aplicar_parche(
    carpeta: Path,
    nombre: str,
    parche: Parche,
    antes: list[Hallazgo],
    *,
    evaluador: Evaluador = evaluar_servicio,
    validador: Callable[..., Veredicto] = validar_parche,
) -> Veredicto:
    """Prueba un parche en copias temporales y lo escribe en `carpeta` solo si es aceptado."""
    parche = parche.model_copy(update={"archivo": _archivo_en_servicio(parche.archivo)})
    with tempfile.TemporaryDirectory() as temporal:
        raiz = Path(temporal)
        con_parche = copiar_servicio(carpeta, raiz / "con-parche" / nombre)
        ruta = con_parche / parche.archivo
        try:
            nuevo = aplicar_diff(ruta.read_text(encoding="utf-8"), parche.diff)
        except (OSError, ErrorDiff) as error:
            return Veredicto.rechazo(1, f"no aplica: {error}")
        ruta.write_text(nuevo, encoding="utf-8")
        despues = evaluador(con_parche, nombre)

        prueba = copiar_servicio(carpeta, raiz / "prueba" / nombre)
        veredicto = validador(
            prueba,
            parche,
            ARCHIVO_PRUEBAS,
            antes,
            despues,
            endpoints=listar_endpoints,
        )
        if veredicto.aceptado:
            aplicado = (prueba / parche.archivo).read_text(encoding="utf-8")
            (carpeta / parche.archivo).write_text(aplicado, encoding="utf-8")
        return veredicto


def ejecutar_iteracion_aplicada(
    *,
    carpeta: Path,
    nombre: str,
    ejecucion_id: str,
    numero: int,
    hallazgos: list[Hallazgo],
    base: BaseConocimiento,
    proveedor: ProveedorLLM,
    abrir_sesion: Callable[[], Any] | None,
    avisar: Callable[[str], Any] | None = None,
    validador: Validador | None = None,
    estado: RegistroAplicacion | None = None,
) -> ResultadoIteracion:
    """Una pasada del refinamiento: pide los parches y aplica solo los que pasan la validación.

    Los hallazgos de referencia (`antes`) son los del inicio de la iteración; así una regresión se
    mide contra el estado en que empezó la pasada.
    """
    validar = validador or (lambda c, n, p, a: validar_y_aplicar_parche(c, n, p, a))
    registro = estado or RegistroAplicacion()
    maquina = MaquinaRefinamiento()
    correr_pasos(maquina, hallazgos, base, proveedor)

    if maquina.estado is not EstadoRefinamiento.FALLIDO:
        aceptados, rechazados = 0, 0
        for parche in maquina.parches:
            veredicto = validar(carpeta, nombre, parche, hallazgos)
            registro.aplicaciones.append(Aplicacion(numero, parche, veredicto))
            if veredicto.aceptado:
                aceptados += 1
            else:
                rechazados += 1
        maquina.motivo = (
            f"parches aplicados: {aceptados}; rechazados: {rechazados}"
            if maquina.parches
            else "sin parches que aplicar"
        )

    return cerrar_iteracion(maquina, ejecucion_id, numero, abrir_sesion, avisar)


def refinar_servicio(
    *,
    carpeta: Path,
    nombre: str,
    ejecucion_id: str,
    hallazgos: list[Hallazgo],
    base: BaseConocimiento,
    proveedor: ProveedorLLM,
    abrir_sesion: Callable[[], Any] | None,
    avisar: Callable[[str], Any] | None = None,
    max_iteraciones: int | None = None,
    evaluador: Evaluador = evaluar_servicio,
    validador: Validador | None = None,
    estado: RegistroAplicacion | None = None,
) -> ResultadoBucle:
    """Bucle de refinamiento de un servicio: repite iteraciones hasta aprobar el Gate 1, converger
    o llegar al máximo. Cada iteración aplica solo los parches validados."""
    registro = estado or RegistroAplicacion()

    def ejecutar(**kwargs: Any) -> ResultadoIteracion:
        return ejecutar_iteracion_aplicada(
            carpeta=carpeta,
            nombre=nombre,
            validador=validador,
            estado=registro,
            **kwargs,
        )

    return refinar_hasta_aprobar(
        ejecucion_id=ejecucion_id,
        hallazgos=hallazgos,
        base=base,
        proveedor=proveedor,
        evaluar=lambda numero: evaluador(carpeta, nombre),
        abrir_sesion=abrir_sesion,
        avisar=avisar,
        max_iteraciones=max_iteraciones,
        ejecutar=ejecutar,
    )


def aplicaciones_de(estado: RegistroAplicacion) -> list[Aplicacion]:
    return list(estado.aplicaciones)
