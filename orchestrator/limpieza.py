"""Espacio que ocupa cada documento y borrado de lo que generó.

Cada fase deja sus archivos con el id del documento en el nombre, así que se localizan sin
recorrer nada más:

- `documentos/<id>.json` y `documentos/<id>.<formato>`: la ficha y el original.
- `requisitos/<id>.*`: el modelo de requisitos de la fase 1.
- `arquitectura/<id>.*`: la arquitectura, sus intentos, el diagrama y la carpeta de ADR.
- `servicios/<id>-<fecha>/`: una carpeta por cada vez que se lanzó la fase 3, con su Gate 1.

Lo compartido no se toca: `servicios/.dependencias/` (el node_modules de cada servicio es un enlace
ahí), los resultados globales del último Gate 1 y la trazabilidad en Neo4j, que es la evidencia
de seguridad del proyecto.

Para no dejar un documento a medias, primero se mueve todo a una papelera dentro de la carpeta de
salida (mover es atómico en el mismo disco) y después se borra. Si algo no se puede mover (un
archivo abierto en otro programa), se devuelve lo que ya se movió y no se borra nada.
"""

from __future__ import annotations

import logging
import os
import re
import stat
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from orchestrator.documentos import ID_DOCUMENTO
from orchestrator.ejecuciones import ultima_fase3

log = logging.getLogger(__name__)

PAPELERA = ".papelera"
PENDIENTE = ".pendiente"


class ArchivoEnUso(Exception):
    """Algo del documento no se pudo mover porque otro programa lo tiene abierto."""


@dataclass(frozen=True)
class Carpetas:
    """Dónde deja cada fase sus archivos; todas cuelgan de la carpeta de salida."""

    documentos: Path
    requisitos: Path
    arquitectura: Path
    servicios: Path

    @property
    def papelera(self) -> Path:
        return self.documentos.parent / PAPELERA


@dataclass(frozen=True)
class Espacio:
    bytes: int
    generaciones: int
    generaciones_anteriores: int
    bytes_anteriores: int


def espacio_del_documento(carpetas: Carpetas, id_documento: str) -> Espacio:
    """Cuánto ocupa todo lo del documento y cuánto de eso son generaciones anteriores."""
    anteriores = generaciones_anteriores(carpetas.servicios, id_documento)
    return Espacio(
        bytes=sum(tamano(ruta) for ruta in archivos_del_documento(carpetas, id_documento)),
        generaciones=len(_generaciones(carpetas.servicios, id_documento)),
        generaciones_anteriores=len(anteriores),
        bytes_anteriores=sum(tamano(ruta) for ruta in anteriores),
    )


def archivos_del_documento(carpetas: Carpetas, id_documento: str) -> list[Path]:
    """Todo lo que existe en disco por este documento (archivos y carpetas de primer nivel)."""
    _exigir_id(id_documento)
    propios = [
        ruta
        for carpeta in (carpetas.requisitos, carpetas.arquitectura, carpetas.documentos)
        for ruta in _con_prefijo(carpeta, f"{id_documento}.")
    ]
    # La ficha va al final: mientras exista, el documento sigue apareciendo en la lista.
    propios.sort(key=lambda ruta: ruta == carpetas.documentos / f"{id_documento}.json")
    return _generaciones(carpetas.servicios, id_documento) + propios


def generaciones_anteriores(carpeta_servicios: Path, id_documento: str) -> list[Path]:
    """Carpetas de la fase 3 que ya no se usan: todas menos la última que terminó.

    El estado del documento, el Gate 1 y la reanudación parten siempre de la última. Si ninguna
    terminó, no hay una última que conservar y no se considera ninguna anterior.
    """
    ultima = ultima_fase3(carpeta_servicios, id_documento)
    if ultima is None:
        return []
    return [g for g in _generaciones(carpeta_servicios, id_documento) if g != ultima]


def borrar(rutas: Iterable[Path], papelera: Path) -> int:
    """Mueve las rutas a la papelera y la vacía. Devuelve los bytes liberados.

    Lanza ArchivoEnUso si alguna no se puede mover; en ese caso devuelve a su sitio lo movido.
    Mientras se mueve, la carpeta de este borrado se llama `<uuid>.pendiente` y ningún vaciado
    la toca: si algo no vuelve a su sitio, o el proceso muere a medias, ahí se conserva.
    """
    rutas = list(rutas)
    liberados = sum(tamano(ruta) for ruta in rutas)
    nombre = uuid.uuid4().hex
    pendiente = papelera / f"{nombre}{PENDIENTE}"
    pendiente.mkdir(parents=True)
    movidas: list[tuple[Path, Path]] = []
    for numero, ruta in enumerate(rutas):
        nueva = pendiente / f"{numero}-{ruta.name}"
        try:
            os.replace(ruta, nueva)
        except OSError as error:
            raise _deshacer(movidas, pendiente, ruta, error) from error
        movidas.append((ruta, nueva))
    os.replace(pendiente, papelera / nombre)
    vaciar_papelera(papelera)
    return liberados


def vaciar_papelera(papelera: Path) -> None:
    """Borra lo que quedó en la papelera, también de borrados anteriores que no terminaron,
    salvo lo pendiente: un borrado en curso o algo que no se pudo devolver a su sitio."""
    if not papelera.is_dir():
        return
    for resto in papelera.iterdir():
        if not resto.name.endswith(PENDIENTE):
            _borrar_sin_fallar(resto)


def _deshacer(
    movidas: list[tuple[Path, Path]], pendiente: Path, ruta: Path, error: OSError
) -> ArchivoEnUso:
    """Devuelve a su sitio lo movido y explica por qué no se borró nada."""
    if isinstance(error, PermissionError):
        motivo = f"No se pudo mover {ruta.name}: ciérralo si está abierto en otro programa"
    else:
        log.error("No se pudo mover %s a la papelera", ruta, exc_info=error)
        motivo = f"No se pudo mover {ruta.name} a la papelera (el detalle está en el registro)"
    if not _devolver(movidas):
        return ArchivoEnUso(
            f"{motivo}. Algunos archivos no volvieron a su sitio: se conservan en "
            f"{PAPELERA}/{pendiente.name}"
        )
    _borrar_sin_fallar(pendiente)
    return ArchivoEnUso(f"{motivo}. No se borró nada")


def borrar_arbol(ruta: Path) -> None:
    """Borra un archivo o una carpeta sin seguir enlaces: de un enlace (o una unión de
    directorios de Windows) se quita el enlace, nunca lo que hay detrás."""
    if _es_enlace(ruta):
        _quitar_enlace(ruta)
    elif ruta.is_dir():
        for hijo in ruta.iterdir():
            borrar_arbol(hijo)
        _reintentar_escribible(ruta, ruta.rmdir)
    elif ruta.exists():
        _reintentar_escribible(ruta, ruta.unlink)


def tamano(ruta: Path) -> int:
    """Bytes de un archivo o de una carpeta, sin contar lo que hay detrás de un enlace.

    Lo que desaparece mientras se mide (otro borrado, una fase 3 que limpia) cuenta 0."""
    try:
        if _es_enlace(ruta):
            return 0
        if ruta.is_file():
            return ruta.stat().st_size
        if not ruta.is_dir():
            return 0
        return sum(tamano(hijo) for hijo in ruta.iterdir())
    except FileNotFoundError:
        return 0


def _generaciones(carpeta_servicios: Path, id_documento: str) -> list[Path]:
    _exigir_id(id_documento)
    patron = re.compile(rf"^{id_documento}-[0-9-]+$")
    return sorted(
        ruta
        for ruta in _con_prefijo(carpeta_servicios, f"{id_documento}-")
        if patron.fullmatch(ruta.name) and ruta.is_dir() and not _es_enlace(ruta)
    )


def _con_prefijo(carpeta: Path, prefijo: str) -> list[Path]:
    if not carpeta.is_dir():
        return []
    return sorted(ruta for ruta in carpeta.iterdir() if ruta.name.startswith(prefijo))


def _exigir_id(id_documento: str) -> None:
    # El id forma parte de patrones de búsqueda: nada que no sea un id generado (CWE-22).
    if not re.fullmatch(ID_DOCUMENTO, id_documento):
        raise ValueError("Id de documento no válido")


def _es_enlace(ruta: Path) -> bool:
    return ruta.is_symlink() or os.path.isjunction(ruta)


def _quitar_enlace(ruta: Path) -> None:
    if os.path.isjunction(ruta):
        os.rmdir(ruta)  # quita la unión sin entrar en ella
    else:
        ruta.unlink()


def _reintentar_escribible(ruta: Path, accion: Callable[[], None]) -> None:
    """En Windows un archivo de solo lectura no se puede borrar: se le quita esa marca."""
    try:
        accion()
    except PermissionError:
        os.chmod(ruta, stat.S_IWRITE | stat.S_IREAD)
        accion()


def _devolver(movidas: list[tuple[Path, Path]]) -> bool:
    """Devuelve lo movido a su sitio. False si algo no pudo volver."""
    todo = True
    for original, nueva in reversed(movidas):
        try:
            os.replace(nueva, original)
        except OSError:
            todo = False
            log.exception("No se pudo devolver %s a su sitio; quedó en %s", original, nueva)
    return todo


def _borrar_sin_fallar(ruta: Path) -> None:
    try:
        borrar_arbol(ruta)
    except OSError:
        # Queda en la papelera y se reintenta en el próximo borrado.
        log.warning("No se pudo vaciar %s de la papelera", ruta.name, exc_info=True)
