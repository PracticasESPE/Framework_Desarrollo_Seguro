"""Carga del documento de requisitos: el paso de captura de la fase 1.

El documento llega desde el dashboard o la API y es la entrada menos confiable del framework, así
que se valida antes de guardarlo:

- Lista permitida de formatos (PDF, DOCX, TXT y Markdown) y comprobación de que el contenido
  corresponde al formato, no solo la extensión (CWE-434).
- Tamaño máximo (CWE-400), que la API también aplica mientras recibe el cuerpo.
- El nombre del archivo guardado lo genera el servidor. El nombre original solo se muestra, nunca
  se usa como ruta (CWE-22).
- Un DOCX es un ZIP: se limita el número de entradas y el tamaño descomprimido declarado
  (CWE-409), porque la extracción con Docling lo descomprimirá después.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import threading
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path, PureWindowsPath
from typing import Literal

from pydantic import BaseModel, ValidationError

# Si cambian, hay que cambiar también dashboard/src/validacion.ts (lo comprueba test_documentos).
TAMANO_MAXIMO = 10 * 1024 * 1024
FORMATOS: dict[str, str] = {".pdf": "pdf", ".docx": "docx", ".txt": "txt", ".md": "md"}

DOCX_MAX_ENTRADAS = 1000
DOCX_MAX_DESCOMPRIMIDO = 100 * 1024 * 1024
DOCX_OBLIGATORIOS = ("[Content_Types].xml", "word/document.xml")
LARGO_MAXIMO_NOMBRE = 120
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# Id que genera guardar_documento: uuid4 en hexadecimal.
ID_DOCUMENTO = r"^[0-9a-f]{32}$"

Formato = Literal["pdf", "docx", "txt", "md"]


class ErrorDocumento(ValueError):
    """El documento no se acepta. El mensaje se puede mostrar a quien lo subió."""


class FormatoNoPermitido(ErrorDocumento):
    pass


class DocumentoDemasiadoGrande(ErrorDocumento):
    pass


class ContenidoNoValido(ErrorDocumento):
    pass


class NombreNoValido(ErrorDocumento):
    pass


class DocumentoNoEncontrado(ErrorDocumento):
    pass


class DocumentoCargado(BaseModel):
    """Lo que se guarda junto a cada documento y lo que la API devuelve."""

    id: str
    nombre: str
    formato: Formato
    tamano: int
    sha256: str
    fecha: datetime


def nombre_visible(nombre: str) -> str:
    """Nombre original solo para mostrarlo: sin carpetas ni caracteres de control."""
    # PureWindowsPath trata tanto «/» como «\» como separadores de carpeta.
    base = _CONTROL.sub("", PureWindowsPath(nombre).name).strip()
    if len(base) > LARGO_MAXIMO_NOMBRE:
        raiz, punto, extension = base.rpartition(".")
        if punto and len(extension) <= 10:
            base = f"{raiz[: LARGO_MAXIMO_NOMBRE - len(extension) - 1]}.{extension}"
        else:
            base = base[:LARGO_MAXIMO_NOMBRE]
    return base


def detectar_formato(nombre: str) -> Formato:
    """Formato según la extensión del nombre, solo si está en la lista permitida."""
    extension = Path(nombre_visible(nombre)).suffix.lower()
    formato = FORMATOS.get(extension)
    if formato is None:
        raise FormatoNoPermitido("Formato no permitido: el documento debe ser PDF, DOCX, TXT o MD")
    return formato  # type: ignore[return-value]


def validar_contenido(formato: Formato, datos: bytes) -> None:
    """Comprueba que el contenido es de verdad del formato que indica la extensión."""
    if not datos:
        raise ContenidoNoValido("El archivo está vacío")
    if len(datos) > TAMANO_MAXIMO:
        raise DocumentoDemasiadoGrande(
            f"El documento supera el máximo de {TAMANO_MAXIMO // (1024 * 1024)} MB"
        )
    match formato:
        case "pdf":
            if not datos.startswith(b"%PDF-"):
                raise ContenidoNoValido("El archivo no es un PDF válido")
        case "docx":
            _validar_docx(datos)
        case "txt" | "md":
            if b"\x00" in datos:
                raise ContenidoNoValido("El archivo de texto contiene datos binarios")
            try:
                datos.decode("utf-8-sig")
            except UnicodeDecodeError as error:
                raise ContenidoNoValido("El archivo de texto debe estar en UTF-8") from error


def _validar_docx(datos: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(datos)) as archivo:
            entradas = archivo.infolist()
    except zipfile.BadZipFile as error:
        raise ContenidoNoValido("El archivo no es un DOCX válido") from error
    if len(entradas) > DOCX_MAX_ENTRADAS:
        raise ContenidoNoValido("El DOCX tiene demasiados archivos internos")
    if sum(entrada.file_size for entrada in entradas) > DOCX_MAX_DESCOMPRIMIDO:
        raise ContenidoNoValido("El DOCX descomprimido es demasiado grande")
    nombres = {entrada.filename for entrada in entradas}
    if not all(obligatorio in nombres for obligatorio in DOCX_OBLIGATORIOS):
        raise ContenidoNoValido("El archivo no es un DOCX válido")


_ultima_fecha = datetime.min.replace(tzinfo=UTC)
_candado_fecha = threading.Lock()


def _fecha_creciente() -> datetime:
    """Ahora, sin repetir nunca la fecha anterior: el reloj de Windows avanza cada ~15 ms y dos
    cargas seguidas empatarían, con lo que «del más reciente al más antiguo» quedaría al azar."""
    global _ultima_fecha
    with _candado_fecha:
        _ultima_fecha = max(datetime.now(UTC), _ultima_fecha + timedelta(microseconds=1))
        return _ultima_fecha


def guardar_documento(datos: bytes, nombre: str, carpeta: Path) -> DocumentoCargado:
    """Valida el documento y lo guarda en la carpeta con un nombre generado por el servidor."""
    formato = detectar_formato(nombre)
    validar_contenido(formato, datos)
    documento = DocumentoCargado(
        id=uuid.uuid4().hex,
        nombre=nombre_visible(nombre),
        formato=formato,
        tamano=len(datos),
        sha256=hashlib.sha256(datos).hexdigest(),
        fecha=_fecha_creciente(),
    )
    carpeta.mkdir(parents=True, exist_ok=True)
    # Modo «x»: nunca sobrescribe un archivo existente.
    with (carpeta / f"{documento.id}.{formato}").open("xb") as destino:
        destino.write(datos)
    (carpeta / f"{documento.id}.json").write_text(documento.model_dump_json(), encoding="utf-8")
    return documento


def listar_documentos(carpeta: Path) -> list[DocumentoCargado]:
    """Documentos cargados, del más reciente al más antiguo."""
    if not carpeta.is_dir():
        return []
    documentos = []
    for ficha in carpeta.glob("*.json"):
        try:
            documentos.append(DocumentoCargado.model_validate_json(ficha.read_bytes()))
        except (ValidationError, OSError):
            continue  # una ficha rota, o que se está borrando en este momento
    return sorted(documentos, key=lambda documento: documento.fecha, reverse=True)


def obtener_documento(carpeta: Path, id_documento: str) -> tuple[DocumentoCargado, Path]:
    """Ficha y ruta del documento cargado con ese id.

    Cualquier cosa que no sea un id generado por el servidor podría ser una ruta, así que se
    rechaza antes de tocar el disco (CWE-22).
    """
    if not re.fullmatch(ID_DOCUMENTO, id_documento):
        raise DocumentoNoEncontrado("Id de documento no válido")
    try:
        ficha = DocumentoCargado.model_validate_json(
            (carpeta / f"{id_documento}.json").read_bytes()
        )
    except (OSError, ValidationError) as error:
        raise DocumentoNoEncontrado(f"No existe el documento {id_documento}") from error
    ruta = carpeta / f"{id_documento}.{ficha.formato}"
    if ficha.id != id_documento or not ruta.is_file():
        raise DocumentoNoEncontrado(f"No existe el documento {id_documento}")
    return ficha, ruta


# Cambiar el nombre y borrar no pueden cruzarse: un cambio de nombre tras un borrado dejaría una
# ficha sin documento.
candado_documentos = threading.Lock()


def renombrar_documento(carpeta: Path, id_documento: str, nombre: str) -> DocumentoCargado:
    """Cambia el nombre que se muestra. Solo cambia la ficha: los archivos conservan el nombre que
    generó el servidor. El formato sale de la extensión, así que la extensión no puede cambiar."""
    with candado_documentos:
        documento, _ = obtener_documento(carpeta, id_documento)
        limpio = nombre_visible(nombre)
        if not limpio:
            raise NombreNoValido("El nombre no puede quedar vacío")
        if FORMATOS.get(Path(limpio).suffix.lower()) != documento.formato:
            raise NombreNoValido(f"El nombre tiene que terminar en .{documento.formato}")
        renombrado = documento.model_copy(update={"nombre": limpio})
        ficha = carpeta / f"{id_documento}.json"
        temporal = ficha.with_name(f"{ficha.name}.tmp")
        temporal.write_text(renombrado.model_dump_json(), encoding="utf-8")
        os.replace(temporal, ficha)  # nadie lee nunca una ficha a medio escribir
        return renombrado
