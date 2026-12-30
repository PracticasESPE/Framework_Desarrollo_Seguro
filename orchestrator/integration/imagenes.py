"""Fase 10: imágenes finales del sistema generado, con su análisis de Trivy y su SBOM de Syft.

Construye la imagen de cada servicio con el mismo Compose que la levanta (así es la que se analiza
y la que se ejecuta), la exporta a un archivo y la analiza sin darle acceso al socket de Docker:

- Trivy image deja un SARIF por servicio con las vulnerabilidades altas y críticas del sistema
  operativo y de las librerías, con las excepciones con caducidad de `.trivyignore.yaml`.
- Syft deja el inventario de componentes (SBOM) en CycloneDX, el entregable verificable.

Las vulnerabilidades no detienen esta fase: las decide OPA en el Gate 3 (fase 11), con sus
criterios y su justificación. Aquí solo se exige lo que hace inservible el entregable: que la
imagen exista, que no corra como root y que su SBOM describa componentes. Ambas herramientas
escriben por la salida estándar y es el motor quien guarda los archivos: así pertenecen al usuario
que ejecuta el motor, no a root (Docker en Linux).
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, computed_field

from orchestrator.gates.hallazgos import Severidad
from orchestrator.gates.sarif import ErrorSarif, convertir_sarif
from orchestrator.generation.sistema import ServicioGenerado
from orchestrator.integration.compose import ErrorIntegracion, leer_servicios

# Las mismas versiones que scripts/gate3.sh (lo comprueba tests/test_imagenes_sistema.py). El
# digest fija el contenido: la etiqueta, sola, se puede mover.
IMAGEN_TRIVY = (
    "aquasec/trivy:0.71.1@sha256:53570e6911c2361ebe7995228088cf83a6b9b73e7f3cdca44bd8f8f425e80fa7"
)
IMAGEN_SYFT = (
    "anchore/syft:v1.54.1@sha256:3eb5379ba7b409c3f4069b686110527af0c47df993fa5c10d13e7cf34f49b1aa"
)
RAIZ = Path(__file__).resolve().parents[2]
EXCEPCIONES_POR_DEFECTO = RAIZ / ".trivyignore.yaml"
# De dónde baja Trivy su base de datos: public.ecr.aws fue unas 30 veces más rápido que el origen
# por defecto (medido en scripts/gate1-servicios.sh), pero limita las descargas: si responde
# TOOMANYREQUESTS, Trivy pasa al siguiente de la lista. Se cambia con la variable DB_TRIVY.
BASE_DE_TRIVY = ",".join(
    (
        "public.ecr.aws/aquasecurity/trivy-db:2",
        "ghcr.io/aquasecurity/trivy-db:2",
        "mirror.gcr.io/aquasec/trivy-db:2",
    )
)
ESPERA_S = 30 * 60
# Como en scripts/gate1-servicios.sh: bajar la base (unos 2 GB descomprimida) cuenta dentro del
# límite de Trivy y con los 10 minutos por defecto la primera ejecución se cortaba.
TIEMPO_DE_TRIVY = "30m"
SEVERIDADES_DE_TRIVY = "HIGH,CRITICAL"
USUARIOS_ROOT = ("", "root", "0")

Ejecutar = Callable[[list[str], Path, dict[str, str]], subprocess.CompletedProcess]


def imagen_de(servicio: str) -> str:
    """El nombre con el que `docker compose build` etiqueta la imagen del servicio."""
    return f"{servicio}:dev"


@dataclass(frozen=True)
class Opciones:
    sarif: Path  # un <servicio>.sarif por imagen
    sbom: Path  # un <servicio>.cdx.json por imagen
    informe: Path  # resumen.json e informe.md
    cache: Path = Path(".trivy-cache")  # la base de vulnerabilidades, para no bajarla cada vez
    excepciones: Path | None = EXCEPCIONES_POR_DEFECTO


@dataclass(frozen=True)
class Contexto:
    carpeta: Path
    opciones: Opciones
    temporal: Path
    ejecutar: Ejecutar


class ResultadoImagen(BaseModel):
    servicio: str
    imagen: str
    id: str
    tamano_mb: float
    usuario: str
    criticas: int
    altas: int
    componentes: int
    sarif: str
    sbom: str

    @computed_field
    @property
    def sin_privilegios(self) -> bool:
        return self.usuario.split(":")[0] not in USUARIOS_ROOT

    @computed_field
    @property
    def aprobado(self) -> bool:
        return self.sin_privilegios and self.componentes > 0


class ResumenImagenes(BaseModel):
    servicios: list[ResultadoImagen]

    @computed_field
    @property
    def criticas(self) -> int:
        return sum(s.criticas for s in self.servicios)

    @computed_field
    @property
    def altas(self) -> int:
        return sum(s.altas for s in self.servicios)

    @computed_field
    @property
    def aprobado(self) -> bool:
        return all(s.aprobado for s in self.servicios)


def _ejecutar(orden: list[str], carpeta: Path, entorno: dict[str, str]):
    try:
        return subprocess.run(
            orden,
            cwd=carpeta,
            env=os.environ | entorno,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=ESPERA_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ErrorIntegracion(f"no se pudo ejecutar Docker: {error}") from error


def _cola(proceso: subprocess.CompletedProcess) -> str:
    return (proceso.stderr or proceso.stdout or "").strip()[-400:]


# --- Construir y exportar --------------------------------------------------------------------


def _construir(carpeta: Path, servicios: list[ServicioGenerado], ejecutar: Ejecutar) -> None:
    orden = ["docker", "compose", "build", *(s.servicio for s in servicios)]
    proceso = ejecutar(orden, carpeta, {})
    if proceso.returncode != 0:
        raise ErrorIntegracion(f"no se pudieron construir las imágenes: {_cola(proceso)}")


def _inspeccionar(servicio: str, contexto: Contexto) -> dict[str, Any]:
    imagen = imagen_de(servicio)
    proceso = contexto.ejecutar(["docker", "image", "inspect", imagen], contexto.carpeta, {})
    try:
        return json.loads(proceso.stdout)[0] if proceso.returncode == 0 else {}
    except (ValueError, IndexError) as error:
        raise ErrorIntegracion(f"{servicio}: no se puede leer la ficha de {imagen}") from error


def _exportar(servicio: str, contexto: Contexto) -> Path:
    destino = contexto.temporal / f"{servicio}.tar"
    orden = ["docker", "save", "-o", str(destino), imagen_de(servicio)]
    proceso = contexto.ejecutar(orden, contexto.carpeta, {})
    if proceso.returncode != 0:
        raise ErrorIntegracion(f"{servicio}: no se pudo exportar la imagen: {_cola(proceso)}")
    return destino


# --- Trivy ------------------------------------------------------------------------------------


def _trivy(opciones: Opciones, montajes: list[str], argumentos: list[str]) -> list[str]:
    """`docker run` de Trivy con su caché montada y la base de vulnerabilidades de DB_TRIVY."""
    base = os.environ.get("DB_TRIVY", BASE_DE_TRIVY)
    orden = ["docker", "run", "--rm", "-e", f"TRIVY_DB_REPOSITORY={base}"]
    orden += ["-v", f"{opciones.cache.resolve().as_posix()}:/root/.cache/trivy"]
    for montaje in montajes:
        orden += ["-v", montaje]
    return [*orden, IMAGEN_TRIVY, *argumentos, "--quiet", "--timeout", TIEMPO_DE_TRIVY]


def _preparar_base(carpeta: Path, opciones: Opciones, ejecutar: Ejecutar) -> None:
    """Baja la base de vulnerabilidades una vez, con tiempo de sobra, si la caché no la tiene."""
    if (opciones.cache / "db" / "trivy.db").is_file():
        return
    proceso = ejecutar(_trivy(opciones, [], ["image", "--download-db-only"]), carpeta, {})
    if proceso.returncode != 0:
        raise ErrorIntegracion(f"no se pudo bajar la base de datos de Trivy: {_cola(proceso)}")


def _orden_trivy(archivo: Path, opciones: Opciones) -> list[str]:
    montajes = [f"{archivo.resolve().as_posix()}:/imagen.tar:ro"]
    argumentos = ["image", "--input", "/imagen.tar", "--scanners", "vuln"]
    argumentos += ["--severity", SEVERIDADES_DE_TRIVY, "--format", "sarif"]
    if opciones.excepciones is not None and opciones.excepciones.is_file():
        montajes.append(f"{opciones.excepciones.resolve().as_posix()}:/excepciones.yaml:ro")
        argumentos += ["--ignorefile", "/excepciones.yaml"]
    return _trivy(opciones, montajes, argumentos)


def _etiquetar(documento: dict[str, Any], servicio: str) -> None:
    """GitHub rechaza varios SARIF con la misma herramienta y categoría: cada uno lleva la suya."""
    ejecuciones = documento["runs"]
    for indice, ejecucion in enumerate(ejecuciones):
        sufijo = "" if len(ejecuciones) == 1 else f"-{indice + 1}"
        ejecucion["automationDetails"] = {"id": f"fase10/{servicio}/trivy-image{sufijo}/"}


def _analizar_vulnerabilidades(servicio: str, archivo: Path, contexto: Contexto) -> dict[str, int]:
    orden = _orden_trivy(archivo, contexto.opciones)
    proceso = contexto.ejecutar(orden, contexto.carpeta, {})
    if proceso.returncode != 0:
        raise ErrorIntegracion(f"{servicio}: Trivy no pudo analizar la imagen: {_cola(proceso)}")
    try:
        documento = json.loads(proceso.stdout)
        hallazgos = convertir_sarif(documento)
    except (ValueError, ErrorSarif) as error:
        raise ErrorIntegracion(f"{servicio}: la salida de Trivy no es un SARIF válido") from error
    _etiquetar(documento, servicio)
    destino = contexto.opciones.sarif / f"{servicio}.sarif"
    destino.write_text(json.dumps(documento, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "criticas": sum(h.severidad == Severidad.CRITICA for h in hallazgos),
        "altas": sum(h.severidad == Severidad.ALTA for h in hallazgos),
    }


# --- Syft -------------------------------------------------------------------------------------


def _generar_sbom(servicio: str, archivo: Path, contexto: Contexto) -> int:
    orden = ["docker", "run", "--rm", "-v", f"{archivo.resolve().as_posix()}:/imagen.tar:ro"]
    orden += [IMAGEN_SYFT, "docker-archive:/imagen.tar", "--quiet", "--output", "cyclonedx-json"]
    proceso = contexto.ejecutar(orden, contexto.carpeta, {})
    if proceso.returncode != 0:
        raise ErrorIntegracion(f"{servicio}: Syft no pudo generar el SBOM: {_cola(proceso)}")
    try:
        sbom = json.loads(proceso.stdout)
    except ValueError:
        sbom = None
    if not isinstance(sbom, dict) or sbom.get("bomFormat") != "CycloneDX":
        raise ErrorIntegracion(f"{servicio}: la salida de Syft no es un SBOM CycloneDX")
    destino = contexto.opciones.sbom / f"{servicio}.cdx.json"
    destino.write_text(json.dumps(sbom, indent=2, ensure_ascii=False), encoding="utf-8")
    return len(sbom.get("components") or [])


# --- El resultado de cada imagen --------------------------------------------------------------


def _analizar(servicio: str, contexto: Contexto) -> ResultadoImagen:
    ficha = _inspeccionar(servicio, contexto)
    if not ficha:
        raise ErrorIntegracion(f"{servicio}: no existe la imagen {imagen_de(servicio)}")
    archivo = _exportar(servicio, contexto)
    vulnerabilidades = _analizar_vulnerabilidades(servicio, archivo, contexto)
    componentes = _generar_sbom(servicio, archivo, contexto)
    opciones = contexto.opciones
    return ResultadoImagen(
        servicio=servicio,
        imagen=imagen_de(servicio),
        id=ficha.get("Id", ""),
        tamano_mb=round(ficha.get("Size", 0) / 1_000_000, 1),
        usuario=(ficha.get("Config") or {}).get("User", ""),
        componentes=componentes,
        sarif=(opciones.sarif / f"{servicio}.sarif").as_posix(),
        sbom=(opciones.sbom / f"{servicio}.cdx.json").as_posix(),
        **vulnerabilidades,
    )


# --- El informe -------------------------------------------------------------------------------


def _informe(resumen: ResumenImagenes) -> str:
    lineas = [
        "# Fase 10: imágenes finales del sistema",
        "",
        f"Análisis con `{IMAGEN_TRIVY.split('@')[0]}` (vulnerabilidades altas y críticas, con las "
        f"excepciones con caducidad de `.trivyignore.yaml`) y `{IMAGEN_SYFT.split('@')[0]}` "
        "(SBOM en CycloneDX). Las vulnerabilidades las decide el Gate 3.",
        "",
        "| Servicio | Imagen | Tamaño | Usuario | Críticas | Altas | Componentes | Resultado |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for s in resumen.servicios:
        fila = f"| {s.servicio} | `{s.imagen}` | {s.tamano_mb} MB | `{s.usuario or 'root'}` |"
        estado = "aprobada" if s.aprobado else "**NO aprobada**"
        lineas.append(f"{fila} {s.criticas} | {s.altas} | {s.componentes} | {estado} |")
    veredicto = "aprobada" if resumen.aprobado else "NO aprobada"
    criterio = "imagen sin privilegios y SBOM con componentes"
    return "\n".join([*lineas, "", f"**Criterio de paso ({criterio}): {veredicto}.**", ""])


def _escribir(resumen: ResumenImagenes, informe: Path) -> None:
    (informe / "resumen.json").write_text(resumen.model_dump_json(indent=2), encoding="utf-8")
    (informe / "informe.md").write_text(_informe(resumen), encoding="utf-8")


def analizar_imagenes(
    carpeta: Path, opciones: Opciones, ejecutar: Ejecutar | None = None
) -> ResumenImagenes:
    """Construye y analiza la imagen de cada servicio del sistema y escribe sus evidencias."""
    ejecutar = ejecutar or _ejecutar
    servicios = leer_servicios(carpeta)
    _construir(carpeta, servicios, ejecutar)
    for destino in (opciones.sarif, opciones.sbom, opciones.informe, opciones.cache):
        destino.mkdir(parents=True, exist_ok=True)
    _preparar_base(carpeta, opciones, ejecutar)
    with tempfile.TemporaryDirectory(prefix="fw-imagenes-") as temporal:
        contexto = Contexto(carpeta, opciones, Path(temporal), ejecutar)
        resultados = [_analizar(s.servicio, contexto) for s in servicios]
    resumen = ResumenImagenes(servicios=resultados)
    _escribir(resumen, opciones.informe)
    return resumen
