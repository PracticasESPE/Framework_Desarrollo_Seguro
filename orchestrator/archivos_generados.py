"""Archivos generados de cada documento: inventario, vista previa, descarga y borrado.

Solo se llega a lo que el framework generó para ese documento (requisitos, arquitectura y
servicios): nunca se sigue un enlace ni se sale de esas carpetas. Ver y descargar solo leen, así
que no reservan el documento; borrar sí lo reserva.
"""

import os
import stat
from base64 import b64encode
from codecs import getincrementaldecoder
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from itertools import islice
from pathlib import Path
from tempfile import TemporaryFile
from typing import Annotated, BinaryIO, Literal
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from orchestrator.acceso import auditar, exigir_operador
from orchestrator.api_comun import (
    Carpeta,
    CarpetaArquitectura,
    CarpetaRequisitos,
    CarpetaServicios,
    IdDocumento,
    Registro,
    respuesta_de_error,
)
from orchestrator.documentos import DocumentoNoEncontrado, candado_documentos, obtener_documento
from orchestrator.ejecuciones import DocumentoEnBorrado, EjecucionEnCurso, RegistroEjecuciones
from orchestrator.generation.sistema import ARCHIVO_RESUMEN
from orchestrator.limpieza import (
    ArchivoEnUso,
    Carpetas,
    archivos_del_documento,
    borrar,
    espacio_del_documento,
    generaciones_anteriores,
)

router = APIRouter(dependencies=[Depends(exigir_operador)])
OCUPADO = "El motor lo está procesando o un archivo está abierto en otro programa"


class EspacioDocumento(BaseModel):
    bytes: int = Field(description="Todo lo del documento: original, fases y generaciones")
    generaciones: int = Field(description="Veces que se generaron los microservicios")
    generaciones_anteriores: int = Field(description="Las que ya no se usan: todas menos la última")
    bytes_anteriores: int


class Liberado(BaseModel):
    bytes_liberados: int
    borradas: int = Field(default=0, description="Generaciones anteriores borradas")


def _carpetas(
    carpeta: Carpeta,
    destino: CarpetaRequisitos,
    destino_arquitectura: CarpetaArquitectura,
    destino_servicios: CarpetaServicios,
) -> Carpetas:
    return Carpetas(carpeta, destino, destino_arquitectura, destino_servicios)


CarpetasSalida = Annotated[Carpetas, Depends(_carpetas)]


def _exigir_documento(carpetas: Carpetas, id_documento: str) -> None:
    try:
        obtener_documento(carpetas.documentos, id_documento)
    except DocumentoNoEncontrado as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


class ArchivoGenerado(BaseModel):
    ruta: str
    fase: int
    carpeta: bool


@router.get(
    "/documentos/{id_documento}/archivos",
    tags=["documentos"],
    summary="Archivos y carpetas generados para un documento",
)
def listar_archivos_generados(
    id_documento: IdDocumento,
    carpetas: CarpetasSalida,
    carpeta: Annotated[str | None, Query(min_length=1, max_length=1024)] = None,
) -> list[ArchivoGenerado]:
    if carpeta is None:
        return [archivo for archivo, _ in _archivos_generados(id_documento, carpetas)]
    padre, ubicacion = _encontrar_archivo(id_documento, carpetas, carpeta)
    if not padre.carpeta:
        raise HTTPException(404, "La carpeta no existe para este documento")
    try:
        hijos = list(_hijos_generados(padre, ubicacion))
    except FileNotFoundError as error:
        raise HTTPException(404, "La carpeta ya no está disponible") from error
    return sorted(hijos, key=lambda hijo: (not hijo.carpeta, hijo.ruta.casefold(), hijo.ruta))


def _nombre_explorable(nombre: str) -> bool:
    """Omite dependencias, datos de Git y credenciales locales del inventario."""
    nombre = nombre.casefold()
    if nombre in {"", ".", "..", "node_modules", ".git"} or any(
        separador in nombre for separador in ("/", "\\", ":", "\x00")
    ):
        return False
    if nombre.endswith((" ", ".")):
        return False
    es_entorno = nombre == ".env" or nombre.startswith(".env.")
    return not es_entorno or nombre == ".env.example" or nombre.endswith(".jinja")


def _describir_archivo(ubicacion: Path, ruta: str, fase: int) -> ArchivoGenerado | None:
    try:
        modo = ubicacion.lstat().st_mode
    except FileNotFoundError:
        return None
    if ubicacion.is_junction() or not (stat.S_ISDIR(modo) or stat.S_ISREG(modo)):
        return None
    return ArchivoGenerado(ruta=ruta, fase=fase, carpeta=stat.S_ISDIR(modo))


def _hijos_generados(padre: ArchivoGenerado, ubicacion: Path) -> Iterator[ArchivoGenerado]:
    for hijo in ubicacion.iterdir():
        if _nombre_explorable(hijo.name):
            archivo = _describir_archivo(hijo, f"{padre.ruta}/{hijo.name}", padre.fase)
            if archivo is not None:
                yield archivo


def _archivos_generados(
    id_documento: str, carpetas: Carpetas
) -> list[tuple[ArchivoGenerado, Path]]:
    _exigir_documento(carpetas, id_documento)
    fases = {carpetas.requisitos: 1, carpetas.arquitectura: 2, carpetas.servicios: 3}
    salida = carpetas.documentos.parent.name
    archivos = []
    for ruta in archivos_del_documento(carpetas, id_documento):
        fase = fases.get(ruta.parent)
        if fase is None or ruta.parent.is_symlink() or ruta.parent.is_junction():
            continue
        archivo = _describir_archivo(ruta, f"{salida}/{ruta.parent.name}/{ruta.name}", fase)
        if archivo is not None:
            archivos.append((archivo, ruta))
    return sorted(archivos, key=lambda par: (par[0].fase, par[0].ruta))


def _encontrar_archivo(
    id_documento: str, carpetas: Carpetas, ruta: str
) -> tuple[ArchivoGenerado, Path]:
    for archivo, ubicacion in _archivos_generados(id_documento, carpetas):
        if archivo.ruta == ruta:
            return archivo, ubicacion
        if not archivo.carpeta or not ruta.startswith(f"{archivo.ruta}/"):
            continue
        for nombre in ruta[len(archivo.ruta) + 1 :].split("/"):
            if not archivo.carpeta or not _nombre_explorable(nombre):
                break
            destino = ubicacion / nombre
            if os.name == "nt" and not any(
                entrada.name == nombre for entrada in ubicacion.iterdir()
            ):
                break
            hijo = _describir_archivo(destino, f"{archivo.ruta}/{nombre}", archivo.fase)
            if hijo is None:
                break
            ubicacion = destino
            archivo = hijo
        else:
            return archivo, ubicacion
    raise HTTPException(404, "El archivo generado no existe para este documento")


def _zip_generado(carpeta: Path) -> BinaryIO:
    temporal = TemporaryFile()
    try:
        with ZipFile(temporal, "w", compression=ZIP_DEFLATED) as comprimido:
            for raiz, directorios, archivos in os.walk(carpeta):
                directorio = Path(raiz)
                directorios[:] = [
                    nombre
                    for nombre in directorios
                    if _nombre_explorable(nombre)
                    and not (directorio / nombre).is_symlink()
                    and not (directorio / nombre).is_junction()
                ]
                comprimido.write(directorio, directorio.relative_to(carpeta.parent))
                for nombre in archivos:
                    hijo = directorio / nombre
                    if _nombre_explorable(nombre) and stat.S_ISREG(hijo.lstat().st_mode):
                        comprimido.write(hijo, hijo.relative_to(carpeta.parent))
        temporal.seek(0)
        return temporal
    except BaseException:
        temporal.close()
        raise


def _bloques(archivo: BinaryIO) -> Iterator[bytes]:
    with archivo:
        yield from iter(lambda: archivo.read(64 * 1024), b"")


class VistaArchivo(BaseModel):
    tipo: Literal["texto", "carpeta", "imagen", "sin_vista"]
    texto: str = ""
    entradas: list[str] = Field(default_factory=list)
    truncado: bool = False
    imagen: str | None = None


_LIMITE_VISTA = 256 * 1024
_ENTRADAS_VISTA = 200
_LIMITE_IMAGEN = 4 * 1024 * 1024
_FORMATOS_IMAGEN = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}
_FORMATOS_VISTA = {
    ".json",
    ".jsonl",
    ".md",
    ".markdown",
    ".txt",
    ".log",
    ".csv",
    ".tsv",
    ".xml",
    ".html",
    ".svg",
    ".yml",
    ".yaml",
    ".ts",
    ".tsx",
    ".js",
    ".py",
    ".css",
    ".rego",
    ".sql",
    ".prisma",
    ".toml",
}


@router.get("/documentos/{id_documento}/archivos/vista", tags=["documentos"])
def visualizar_archivo_generado(
    id_documento: IdDocumento,
    carpetas: CarpetasSalida,
    ruta: Annotated[str, Query(min_length=1, max_length=1024)],
) -> VistaArchivo:
    """Leer no cambia nada: no reserva el documento. Si un borrado se lleva el archivo mientras
    se lee, se responde 404."""
    try:
        archivo, ubicacion = _encontrar_archivo(id_documento, carpetas, ruta)
        if archivo.carpeta:
            entradas = list(islice(_hijos_generados(archivo, ubicacion), _ENTRADAS_VISTA + 1))
            return VistaArchivo(
                tipo="carpeta",
                entradas=sorted(
                    hijo.ruta.rsplit("/", 1)[-1] + ("/" if hijo.carpeta else "")
                    for hijo in entradas[:_ENTRADAS_VISTA]
                ),
                truncado=len(entradas) > _ENTRADAS_VISTA,
            )
        mime = _FORMATOS_IMAGEN.get(ubicacion.suffix.lower())
        if mime:
            with ubicacion.open("rb") as lectura:
                imagen = lectura.read(_LIMITE_IMAGEN + 1)
            if len(imagen) > _LIMITE_IMAGEN:
                return VistaArchivo(tipo="sin_vista")
            return VistaArchivo(
                tipo="imagen", imagen=f"data:{mime};base64,{b64encode(imagen).decode('ascii')}"
            )
        if ubicacion.suffix.lower() not in _FORMATOS_VISTA and ubicacion.name not in {
            "Dockerfile",
            ".env.example",
            ".gitignore",
        }:
            return VistaArchivo(tipo="sin_vista")
        with ubicacion.open("rb") as lectura:
            datos = lectura.read(_LIMITE_VISTA + 1)
    except FileNotFoundError as error:
        raise HTTPException(404, "El archivo generado ya no está disponible") from error
    truncado = len(datos) > _LIMITE_VISTA
    try:
        decodificador = getincrementaldecoder("utf-8-sig")()
        texto = decodificador.decode(datos[:_LIMITE_VISTA], final=not truncado)
    except UnicodeDecodeError:
        return VistaArchivo(tipo="sin_vista")
    return VistaArchivo(tipo="texto", texto=texto, truncado=truncado)


@router.get("/documentos/{id_documento}/archivos/descarga", tags=["documentos"])
def descargar_archivo_generado(
    id_documento: IdDocumento,
    carpetas: CarpetasSalida,
    ruta: Annotated[str, Query(min_length=1, max_length=1024)],
) -> StreamingResponse:
    """Como la vista previa, no reserva el documento: descargar no cambia nada."""
    try:
        archivo, ubicacion = _encontrar_archivo(id_documento, carpetas, ruta)
        contenido = _zip_generado(ubicacion) if archivo.carpeta else ubicacion.open("rb")
    except FileNotFoundError as error:
        raise HTTPException(404, "El archivo generado ya no está disponible") from error
    nombre = ubicacion.name + (".zip" if archivo.carpeta else "")
    return StreamingResponse(
        _bloques(contenido),
        media_type="application/zip" if archivo.carpeta else "application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(nombre, safe='')}"},
    )


@router.delete("/documentos/{id_documento}/archivos", tags=["documentos"])
def borrar_archivo_generado(
    id_documento: IdDocumento,
    carpetas: CarpetasSalida,
    registro: Registro,
    request: Request,
    ruta: Annotated[str, Query(min_length=1, max_length=1024)],
) -> Liberado:
    with candado_documentos, _sin_ejecutar(registro, id_documento):
        _, ubicacion = _encontrar_archivo(id_documento, carpetas, ruta)
        if ubicacion.name == ARCHIVO_RESUMEN and ubicacion.parent.parent == carpetas.servicios:
            raise HTTPException(
                409,
                "Ese archivo identifica la última generación de microservicios: "
                "borra la generación entera o genera otra",
            )
        liberados = _borrar([ubicacion], carpetas)
    auditar(request, "archivo_borrado", documento=id_documento, ruta=ruta, bytes=liberados)
    return Liberado(bytes_liberados=liberados, borradas=1)


@router.get(
    "/documentos/{id_documento}/espacio",
    tags=["documentos"],
    summary="Cuánto ocupa en disco lo que generó el documento",
    responses={404: respuesta_de_error("El documento no existe")},
)
def ver_espacio_del_documento(
    id_documento: IdDocumento, carpetas: CarpetasSalida
) -> EspacioDocumento:
    """No cuenta las dependencias compartidas de los servicios: son de todos los documentos."""
    _exigir_documento(carpetas, id_documento)
    espacio = espacio_del_documento(carpetas, id_documento)
    return EspacioDocumento(**vars(espacio))


@router.delete(
    "/documentos/{id_documento}",
    tags=["documentos"],
    summary="Borrar el documento y todo lo que generó",
    responses={
        404: respuesta_de_error("El documento no existe"),
        409: respuesta_de_error(
            "El motor lo está procesando o un archivo está abierto en otro programa"
        ),
    },
)
def borrar_documento(
    id_documento: IdDocumento, carpetas: CarpetasSalida, registro: Registro, request: Request
) -> Liberado:
    """Borra el original, los requisitos, la arquitectura y todas las generaciones de la fase 3.

    No toca la trazabilidad en Neo4j ni las dependencias compartidas de los servicios.
    """
    # Bajo el candado: un segundo DELETE simultáneo encuentra el documento ya borrado (404).
    with candado_documentos, _sin_ejecutar(registro, id_documento) as olvidar:
        _exigir_documento(carpetas, id_documento)
        liberados = _borrar(archivos_del_documento(carpetas, id_documento), carpetas)
        olvidar()
    auditar(request, "documento_borrado", documento=id_documento, bytes=liberados)
    return Liberado(bytes_liberados=liberados)


@router.delete(
    "/documentos/{id_documento}/generaciones-anteriores",
    tags=["documentos"],
    summary="Borrar las generaciones de la fase 3 que ya no se usan",
    responses={
        404: respuesta_de_error("El documento no existe"),
        409: respuesta_de_error(
            "El motor lo está procesando o un archivo está abierto en otro programa"
        ),
    },
)
def borrar_generaciones_anteriores(
    id_documento: IdDocumento, carpetas: CarpetasSalida, registro: Registro, request: Request
) -> Liberado:
    """Deja solo la última: es la que usan el estado del documento, el Gate 1 y la reanudación."""
    with candado_documentos, _sin_ejecutar(registro, id_documento):
        _exigir_documento(carpetas, id_documento)
        anteriores = generaciones_anteriores(carpetas.servicios, id_documento)
        liberados = _borrar(anteriores, carpetas)
    auditar(
        request,
        "generaciones_borradas",
        documento=id_documento,
        generaciones=len(anteriores),
        bytes=liberados,
    )
    return Liberado(bytes_liberados=liberados, borradas=len(anteriores))


@contextmanager
def _sin_ejecutar(registro: RegistroEjecuciones, id_documento: str) -> Iterator[Callable[[], None]]:
    try:
        with registro.sin_ejecutar(id_documento) as olvidar:
            yield olvidar
    except EjecucionEnCurso as error:
        raise HTTPException(
            status_code=409,
            detail="El motor está procesando este documento: espera a que termine o cancélalo",
        ) from error
    except DocumentoEnBorrado as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


def _borrar(rutas: list[Path], carpetas: Carpetas) -> int:
    try:
        return borrar(rutas, carpetas.papelera)
    except ArchivoEnUso as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
