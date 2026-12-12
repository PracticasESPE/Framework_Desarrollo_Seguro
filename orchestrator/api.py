"""API del motor del framework. También sirve el dashboard compilado (dashboard/dist).

La documentación interactiva está en `/docs` (Swagger UI) y `/redoc`. La API escucha solo en
127.0.0.1 por defecto. Las operaciones del panel requieren una sesión de operador.
"""

import asyncio
import ipaddress
import os
import secrets
import stat
from base64 import b64encode
from codecs import getincrementaldecoder
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from itertools import islice
from pathlib import Path
from tempfile import TemporaryFile
from typing import Annotated, BinaryIO, Literal
from urllib.parse import quote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi import Path as ParametroRuta
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from orchestrator import __version__
from orchestrator.acceso import exigir_operador, inicializar_acceso
from orchestrator.acceso import router as router_acceso
from orchestrator.architecture import Arquitectura
from orchestrator.config import obtener_configuracion
from orchestrator.documentos import (
    ID_DOCUMENTO,
    TAMANO_MAXIMO,
    DocumentoCargado,
    DocumentoDemasiadoGrande,
    DocumentoNoEncontrado,
    ErrorDocumento,
    FormatoNoPermitido,
    NombreNoValido,
    candado_documentos,
    detectar_formato,
    guardar_documento,
    listar_documentos,
    obtener_documento,
    renombrar_documento,
)
from orchestrator.ejecuciones import (
    ID_EJECUCION,
    CrearContexto,
    DetalleEjecucion,
    DocumentoEnBorrado,
    Ejecucion,
    EjecucionEnCurso,
    EjecucionTerminada,
    Estado,
    EstadoEjecucion,
    Evento,
    RegistrarDecisiones,
    RegistrarEnNeo4j,
    RegistroEjecuciones,
    ResumenFase2,
    contexto_graphrag_en_neo4j,
    nombre_arquitectura,
    nombre_modelo_requisitos,
    registrar_decisiones_en_neo4j,
    registrar_en_neo4j,
    resumen_fase2_guardado,
    trabajo_fase1,
    trabajo_fase2,
    trabajo_fase3,
    trabajo_fase4,
    ultima_fase3,
)
from orchestrator.fases import FASES, Fase
from orchestrator.gates.revision import ARCHIVO_GATE1, ResultadoGate1
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema
from orchestrator.ingest.requisito import ModeloRequisitos
from orchestrator.limpieza import (
    ArchivoEnUso,
    Carpetas,
    archivos_del_documento,
    borrar,
    espacio_del_documento,
    generaciones_anteriores,
)
from orchestrator.llm import ProveedorLLM, crear_proveedor

DASHBOARD = Path(__file__).resolve().parent.parent / "dashboard" / "dist"

# El dashboard solo carga recursos propios y llama a esta misma API, así que no necesita CORS.
POLITICA_DE_CONTENIDO = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)
CABECERAS_DE_SEGURIDAD = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
# La documentación interactiva de FastAPI carga Swagger UI y ReDoc desde una CDN.
RUTAS_DE_DOCUMENTACION = {"/docs", "/docs/oauth2-redirect", "/redoc"}

DESCRIPCION = """
API del motor del framework de desarrollo seguro guiado por conocimiento.

Flujo de las fases 1 y 2 desde el dashboard o desde cualquier cliente:

1. `POST /documentos` carga el documento de requisitos y devuelve su `id`.
2. `POST /ejecuciones` con ese `id` lanza la fase 1 en segundo plano.
3. `GET /ejecuciones/{id}/eventos` sigue el progreso en tiempo real (Server-Sent Events), o
   `GET /ejecuciones/{id}` consulta el estado en un momento dado.
4. `GET /documentos/{id}/requisitos` devuelve el `modelo_requisitos.json` generado. Se revisa antes
   de seguir: la fase 2 gasta llamadas al LLM y por eso no arranca sola.
5. `POST /ejecuciones` con ese `id` y `"fase": 2` lanza la propuesta arquitectónica: el LLM propone,
   OPA valida, y si aprueba se generan los ADR y el diagrama C4.
6. `POST /ejecuciones` con `"fase": 3` genera un microservicio por servicio de la arquitectura
   aprobada, y con `"fase": 4` pasa el Gate 1 (análisis estático, sin LLM, con Docker) sobre ellos.
7. `GET /documentos/{id}/estado` dice qué fases tiene hechas el documento (se lee del disco).

Para utilizar el motor, inicia sesión con `POST /acceso/login` y conserva la cookie de sesión.
El motor requiere el rol `operador`. La comprobación de salud es pública.
"""

ETIQUETAS = [
    {"name": "motor", "description": "Estado y configuración del motor."},
    {
        "name": "documentos",
        "description": "Carga del documento de requisitos (PDF, DOCX, TXT o Markdown) y el "
        "modelo de requisitos generado a partir de él.",
    },
    {
        "name": "ejecuciones",
        "description": "Ejecución del pipeline: lanzarla, consultar su estado, seguir su "
        "progreso en tiempo real y cancelarla. Hoy ejecuta las fases 1 y 2.",
    },
]


@asynccontextmanager
async def iniciar_panel(_: FastAPI) -> AsyncIterator[None]:
    inicializar_acceso()
    yield


app = FastAPI(
    title="Framework de desarrollo seguro",
    description=DESCRIPCION,
    version=__version__,
    openapi_tags=ETIQUETAS,
    lifespan=iniciar_panel,
)


motor = APIRouter(dependencies=[Depends(exigir_operador)])


class Error(BaseModel):
    """Cuerpo de las respuestas de error."""

    detail: str


def _error(descripcion: str) -> dict[str, object]:
    return {"model": Error, "description": descripcion}


METODOS_QUE_CAMBIAN = {"POST", "PUT", "PATCH", "DELETE"}
NOMBRES_LOCALES = {"localhost", "127.0.0.1", "::1"}


@app.middleware("http")
async def solo_desde_un_origen_local(
    request: Request, siguiente: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Frena el DNS rebinding: una web ajena cuyo dominio pasa a resolver a 127.0.0.1 es, para
    el navegador, el mismo origen, pero su cabecera Origin la delata (CWE-350).

    Sin Origin se permite la solicitud. Las rutas protegidas comprueban la sesión.
    """
    origen = request.headers.get("origin")
    if request.method in METODOS_QUE_CAMBIAN and origen and not _origen_local(origen, request):
        return JSONResponse(
            status_code=403, content={"detail": "Petición rechazada: viene de otro sitio web"}
        )
    return await siguiente(request)


def _origen_local(origen: str, request: Request) -> bool:
    """Loopback, *.localhost, o la misma IP literal con la que se llamó (con --host 0.0.0.0).
    Un dominio que no sea localhost nunca vale: es justo lo que usa el DNS rebinding."""
    nombre = urlsplit(origen).hostname or ""
    if nombre in NOMBRES_LOCALES or nombre.endswith(".localhost"):
        return True
    try:
        ipaddress.ip_address(nombre)
    except ValueError:
        return False
    return nombre == urlsplit(f"//{request.headers.get('host', '')}").hostname


@app.middleware("http")
async def cabeceras_de_seguridad(
    request: Request, siguiente: Callable[[Request], Awaitable[Response]]
) -> Response:
    respuesta = await siguiente(request)
    for cabecera, valor in CABECERAS_DE_SEGURIDAD.items():
        respuesta.headers.setdefault(cabecera, valor)
    if request.url.path not in RUTAS_DE_DOCUMENTACION:
        respuesta.headers.setdefault("Content-Security-Policy", POLITICA_DE_CONTENIDO)
    recurso = request.url.path.removeprefix("/").partition("/")[0]
    if recurso in {"acceso", "documentos", "ejecuciones", "configuracion", "fases"}:
        cache = respuesta.headers.get("Cache-Control")
        respuesta.headers["Cache-Control"] = f"{cache}, no-store" if cache else "no-store"
    return respuesta


# --- Motor -----------------------------------------------------------------------------------


@app.get("/salud", tags=["motor"], summary="Comprobar que el motor responde")
def salud() -> dict[str, str]:
    return {"estado": "ok", "version": __version__}


@motor.get("/fases", tags=["motor"], summary="Las 11 fases del pipeline")
def listar_fases() -> list[Fase]:
    return list(FASES)


@motor.get("/configuracion", tags=["motor"], summary="Configuración activa, sin secretos")
def ver_configuracion() -> dict[str, object]:
    return obtener_configuracion().resumen()


# --- Documentos ------------------------------------------------------------------------------


def carpeta_documentos() -> Path:
    return obtener_configuracion().directorio_salida / "documentos"


def carpeta_requisitos() -> Path:
    return obtener_configuracion().directorio_salida / "requisitos"


def carpeta_arquitectura() -> Path:
    return obtener_configuracion().directorio_salida / "arquitectura"


def carpeta_servicios() -> Path:
    return obtener_configuracion().directorio_salida / "servicios"


Carpeta = Annotated[Path, Depends(carpeta_documentos)]
CarpetaRequisitos = Annotated[Path, Depends(carpeta_requisitos)]
CarpetaArquitectura = Annotated[Path, Depends(carpeta_arquitectura)]
CarpetaServicios = Annotated[Path, Depends(carpeta_servicios)]
IdDocumento = Annotated[
    str, ParametroRuta(pattern=ID_DOCUMENTO, description="Id que devolvió la carga")
]


@motor.post(
    "/documentos",
    tags=["documentos"],
    status_code=201,
    summary="Cargar el documento de requisitos",
    responses={
        400: _error("El contenido no corresponde al formato"),
        413: _error("El documento supera el tamaño máximo"),
        415: _error("Formato no permitido"),
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def cargar_documento(
    request: Request,
    carpeta: Carpeta,
    nombre: Annotated[
        str,
        Query(
            min_length=1,
            max_length=255,
            description="Nombre original del archivo: solo se muestra y da el formato.",
        ),
    ],
) -> DocumentoCargado:
    """Recibe el archivo como cuerpo binario y lo guarda con un nombre generado por el servidor.

    El cuerpo se lee por partes y se corta al superar el máximo, sin esperar a recibirlo entero.
    """
    try:
        detectar_formato(nombre)
    except FormatoNoPermitido as error:
        raise HTTPException(status_code=415, detail=str(error)) from error

    demasiado_grande = HTTPException(
        status_code=413,
        detail=f"El documento supera el máximo de {TAMANO_MAXIMO // (1024 * 1024)} MB",
    )
    declarado = request.headers.get("content-length", "")
    if declarado.isdigit() and int(declarado) > TAMANO_MAXIMO:
        raise demasiado_grande
    datos = bytearray()
    async for trozo in request.stream():
        datos.extend(trozo)
        if len(datos) > TAMANO_MAXIMO:
            raise demasiado_grande

    try:
        return guardar_documento(bytes(datos), nombre, carpeta)
    except DocumentoDemasiadoGrande as error:
        raise HTTPException(status_code=413, detail=str(error)) from error
    except ErrorDocumento as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@motor.get(
    "/documentos",
    tags=["documentos"],
    summary="Documentos cargados, del más reciente al más antiguo",
)
def ver_documentos(carpeta: Carpeta) -> list[DocumentoCargado]:
    return listar_documentos(carpeta)


@motor.get(
    "/documentos/{id_documento}/requisitos",
    tags=["documentos"],
    summary="Modelo de requisitos generado por la fase 1",
    responses={404: _error("El documento no existe o todavía no se ha procesado")},
)
def ver_requisitos(
    id_documento: IdDocumento, carpeta: Carpeta, destino: CarpetaRequisitos
) -> ModeloRequisitos:
    """Devuelve el `modelo_requisitos.json` de la última ejecución completada con ese documento.

    Se lee del disco, así que sigue disponible después de reiniciar la API.
    """
    try:
        obtener_documento(carpeta, id_documento)
    except DocumentoNoEncontrado as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    archivo = destino / f"{id_documento}.modelo_requisitos.json"
    try:
        return ModeloRequisitos.model_validate_json(archivo.read_bytes())
    except FileNotFoundError as error:
        raise HTTPException(
            status_code=404, detail="El documento todavía no se ha procesado"
        ) from error
    except ValidationError as error:
        # Lo escribe el propio motor; si no valida, es que se editó a mano o cambió el esquema.
        raise HTTPException(
            status_code=500, detail="El modelo de requisitos guardado no es válido"
        ) from error


@motor.get(
    "/documentos/{id_documento}/arquitectura",
    tags=["documentos"],
    summary="Arquitectura de la fase 2: intentos con OPA, servicios, decisiones, ADR y diagrama",
    responses={404: _error("El documento no existe o la fase 2 todavía no se ejecutó")},
)
def ver_arquitectura(
    id_documento: IdDocumento, carpeta: Carpeta, destino: CarpetaArquitectura
) -> ResumenFase2:
    """Lo mismo que muestra el dashboard al terminar la fase 2, leído del disco.

    Sigue disponible después de reiniciar la API. Si OPA rechazó todas las propuestas, se devuelve
    la última, sin ADR ni diagrama.
    """
    try:
        obtener_documento(carpeta, id_documento)
    except DocumentoNoEncontrado as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    resumen = resumen_fase2_guardado(destino, id_documento)
    if resumen is None:
        raise HTTPException(status_code=404, detail="La arquitectura todavía no se ha propuesto")
    return resumen


# --- Ejecuciones -----------------------------------------------------------------------------

REGISTRO = RegistroEjecuciones()
# Cada cuánto se revisan los eventos nuevos de una ejecución mientras hay un navegador conectado.
INTERVALO_EVENTOS_S = 0.25


def registro_ejecuciones() -> RegistroEjecuciones:
    return REGISTRO


def fabrica_llm() -> Callable[[], ProveedorLLM]:
    return crear_proveedor


def registrador_neo4j() -> RegistrarEnNeo4j | None:
    """Al terminar la fase 1, los requisitos se guardan como nodos Requisito en Neo4j."""
    return registrar_en_neo4j


def registrador_decisiones() -> RegistrarDecisiones | None:
    """Al terminar la fase 2, las decisiones se guardan como nodos Decision en Neo4j."""
    return registrar_decisiones_en_neo4j


def fabrica_contexto() -> CrearContexto | None:
    """En la fase 3, el contexto de seguridad de cada servicio sale de GraphRAG (Neo4j)."""
    return contexto_graphrag_en_neo4j


Registro = Annotated[RegistroEjecuciones, Depends(registro_ejecuciones)]


class FaseDelDocumento(BaseModel):
    fase: Literal[1, 2, 3, 4]
    nombre: str
    estado: Literal["completada", "incompleta", "con_hallazgos", "en_curso", "pendiente"]
    detalle: str | None = Field(default=None, description="Qué dejó la fase, p. ej. «4 de 6»")


class EstadoDocumento(BaseModel):
    documento: str
    fases: list[FaseDelDocumento]
    servicios: ResultadoSistema | None = Field(
        default=None, description="Resumen de la última generación de la fase 3, si la hay"
    )
    gate1: ResultadoGate1 | None = Field(
        default=None, description="Resultado del último Gate 1 sobre esos servicios, si se pasó"
    )


class SolicitudRenombrar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: str = Field(
        min_length=1,
        max_length=255,
        description="Nombre nuevo, con la misma extensión: solo se muestra",
    )


@motor.patch(
    "/documentos/{id_documento}",
    tags=["documentos"],
    summary="Cambiar el nombre que se muestra del documento",
    responses={
        404: _error("El documento no existe"),
        422: _error("El nombre queda vacío o cambia la extensión"),
    },
)
def cambiar_nombre_del_documento(
    id_documento: IdDocumento, solicitud: SolicitudRenombrar, carpeta: Carpeta
) -> DocumentoCargado:
    """Solo cambia la ficha: los archivos en disco conservan el nombre que generó el servidor."""
    try:
        return renombrar_documento(carpeta, id_documento, solicitud.nombre)
    except DocumentoNoEncontrado as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except NombreNoValido as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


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


@motor.get(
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


@motor.get("/documentos/{id_documento}/archivos/vista", tags=["documentos"])
def visualizar_archivo_generado(
    id_documento: IdDocumento,
    carpetas: CarpetasSalida,
    registro: Registro,
    ruta: Annotated[str, Query(min_length=1, max_length=1024)],
) -> VistaArchivo:
    try:
        with _sin_ejecutar(registro, id_documento):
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


@motor.get("/documentos/{id_documento}/archivos/descarga", tags=["documentos"])
def descargar_archivo_generado(
    id_documento: IdDocumento,
    carpetas: CarpetasSalida,
    registro: Registro,
    ruta: Annotated[str, Query(min_length=1, max_length=1024)],
) -> StreamingResponse:
    try:
        with _sin_ejecutar(registro, id_documento):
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


@motor.delete("/documentos/{id_documento}/archivos", tags=["documentos"])
def borrar_archivo_generado(
    id_documento: IdDocumento,
    carpetas: CarpetasSalida,
    registro: Registro,
    ruta: Annotated[str, Query(min_length=1, max_length=1024)],
) -> Liberado:
    with candado_documentos, _sin_ejecutar(registro, id_documento):
        _, ubicacion = _encontrar_archivo(id_documento, carpetas, ruta)
        liberados = _borrar([ubicacion], carpetas)
    return Liberado(bytes_liberados=liberados, borradas=1)


@motor.get(
    "/documentos/{id_documento}/espacio",
    tags=["documentos"],
    summary="Cuánto ocupa en disco lo que generó el documento",
    responses={404: _error("El documento no existe")},
)
def ver_espacio_del_documento(
    id_documento: IdDocumento, carpetas: CarpetasSalida
) -> EspacioDocumento:
    """No cuenta las dependencias compartidas de los servicios: son de todos los documentos."""
    _exigir_documento(carpetas, id_documento)
    espacio = espacio_del_documento(carpetas, id_documento)
    return EspacioDocumento(**vars(espacio))


@motor.delete(
    "/documentos/{id_documento}",
    tags=["documentos"],
    summary="Borrar el documento y todo lo que generó",
    responses={
        404: _error("El documento no existe"),
        409: _error("El motor lo está procesando o un archivo está abierto en otro programa"),
    },
)
def borrar_documento(
    id_documento: IdDocumento, carpetas: CarpetasSalida, registro: Registro
) -> Liberado:
    """Borra el original, los requisitos, la arquitectura y todas las generaciones de la fase 3.

    No toca la trazabilidad en Neo4j ni las dependencias compartidas de los servicios.
    """
    # Bajo el candado: un segundo DELETE simultáneo encuentra el documento ya borrado (404).
    with candado_documentos, _sin_ejecutar(registro, id_documento) as olvidar:
        _exigir_documento(carpetas, id_documento)
        liberados = _borrar(archivos_del_documento(carpetas, id_documento), carpetas)
        olvidar()
    return Liberado(bytes_liberados=liberados)


@motor.delete(
    "/documentos/{id_documento}/generaciones-anteriores",
    tags=["documentos"],
    summary="Borrar las generaciones de la fase 3 que ya no se usan",
    responses={
        404: _error("El documento no existe"),
        409: _error("El motor lo está procesando o un archivo está abierto en otro programa"),
    },
)
def borrar_generaciones_anteriores(
    id_documento: IdDocumento, carpetas: CarpetasSalida, registro: Registro
) -> Liberado:
    """Deja solo la última: es la que usan el estado del documento, el Gate 1 y la reanudación."""
    with candado_documentos, _sin_ejecutar(registro, id_documento):
        _exigir_documento(carpetas, id_documento)
        anteriores = generaciones_anteriores(carpetas.servicios, id_documento)
        liberados = _borrar(anteriores, carpetas)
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


@motor.get(
    "/documentos/{id_documento}/estado",
    tags=["documentos"],
    summary="Qué fases se completaron con el documento y cuáles faltan",
    responses={404: _error("El documento no existe")},
)
def ver_estado_del_documento(
    id_documento: IdDocumento,
    carpeta: Carpeta,
    destino: CarpetaRequisitos,
    destino_arquitectura: CarpetaArquitectura,
    destino_servicios: CarpetaServicios,
    registro: Registro,
) -> EstadoDocumento:
    """Se lee del disco (lo que dejaron las fases), así que sigue valiendo tras reiniciar la API.

    La fase 3 queda «incompleta» si algún servicio no terminó (por ejemplo, por el límite de uso
    del LLM): se puede reanudar sin repetir los que ya están.
    """
    try:
        obtener_documento(carpeta, id_documento)
    except DocumentoNoEncontrado as error:
        raise HTTPException(status_code=404, detail=str(error)) from error

    # La fase pedida se sabe desde que se crea; fase_actual solo llega con el primer evento.
    en_curso = {
        e.fase or e.fase_actual
        for e in registro.listar()
        if e.documento == id_documento and not e.terminada
    } - {None}
    fases = [
        _fase_del_documento(1, NOMBRES_FASES[1], en_curso, _detalle_fase1(destino, id_documento)),
        _fase_del_documento(
            2, NOMBRES_FASES[2], en_curso, _detalle_fase2(destino_arquitectura, id_documento)
        ),
    ]
    servicios = _servicios_guardados(destino_servicios, id_documento)
    if servicios is None:
        fases.append(_fase_del_documento(3, NOMBRES_FASES[3], en_curso, None))
    else:
        total = len(servicios.servicios)
        fases.append(
            _fase_del_documento(
                3,
                NOMBRES_FASES[3],
                en_curso,
                f"{servicios.completos} de {total} servicios",
                incompleta=servicios.completos < total,
            )
        )
    gate1 = _gate1_guardado(destino_servicios, id_documento)
    if gate1 is None:
        fases.append(_fase_del_documento(4, NOMBRES_FASES[4], en_curso, None))
    else:
        fases.append(
            _fase_del_documento(
                4,
                NOMBRES_FASES[4],
                en_curso,
                f"{gate1.aprobados} de {len(gate1.servicios)} servicios aprobados",
                con_hallazgos=gate1.aprobados < len(gate1.servicios),
            )
        )
    return EstadoDocumento(documento=id_documento, fases=fases, servicios=servicios, gate1=gate1)


NOMBRES_FASES = {1: "Requisitos", 2: "Arquitectura", 3: "Microservicios", 4: "Gate 1"}


def _fase_del_documento(
    fase: Literal[1, 2, 3, 4],
    nombre: str,
    en_curso: set[int | None],
    detalle: str | None,
    incompleta: bool = False,
    con_hallazgos: bool = False,
) -> FaseDelDocumento:
    if fase in en_curso:
        estado = "en_curso"
    elif detalle is None:
        estado = "pendiente"
    elif con_hallazgos:
        estado = "con_hallazgos"
    else:
        estado = "incompleta" if incompleta else "completada"
    return FaseDelDocumento(fase=fase, nombre=nombre, estado=estado, detalle=detalle)


def _detalle_fase1(carpeta: Path, id_documento: str) -> str | None:
    try:
        modelo = ModeloRequisitos.model_validate_json(
            (carpeta / f"{id_documento}.modelo_requisitos.json").read_bytes()
        )
    except (OSError, ValidationError):
        return None
    return f"{len(modelo.requisitos)} requisitos"


def _detalle_fase2(carpeta: Path, id_documento: str) -> str | None:
    """Solo existe `arquitectura.json` si OPA aprobó la propuesta."""
    try:
        arquitectura = Arquitectura.model_validate_json(
            (carpeta / nombre_arquitectura(id_documento)).read_bytes()
        )
    except (OSError, ValidationError):
        return None
    return f"{len(arquitectura.servicios)} servicios"


def _gate1_guardado(carpeta: Path, id_documento: str) -> ResultadoGate1 | None:
    """El Gate 1 de la última generación: si se generó otra vez, el anterior ya no vale."""
    ultima = ultima_fase3(carpeta, id_documento)
    if ultima is None:
        return None
    try:
        return ResultadoGate1.model_validate_json((ultima / ARCHIVO_GATE1).read_bytes())
    except (OSError, ValidationError):
        return None


def _servicios_guardados(carpeta: Path, id_documento: str) -> ResultadoSistema | None:
    ultima = ultima_fase3(carpeta, id_documento)
    if ultima is None:
        return None
    try:
        resultado = ResultadoSistema.model_validate_json((ultima / ARCHIVO_RESUMEN).read_bytes())
    except (OSError, ValidationError):
        return None
    # Solo el nombre de la carpeta, como en el evento de la fase 3: nunca la ruta de la máquina.
    resultado.carpeta = ultima.name
    return resultado


class SolicitudEjecucion(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"documento": "0123456789abcdef0123456789abcdef"},
                {"documento": "0123456789abcdef0123456789abcdef", "fase": 2},
                {"documento": "0123456789abcdef0123456789abcdef", "fase": 3},
                {"documento": "0123456789abcdef0123456789abcdef", "fase": 3, "reanudar": True},
            ]
        },
    )

    documento: str = Field(pattern=ID_DOCUMENTO, description="Id de un documento cargado")
    fase: Literal[1, 2, 3, 4] = Field(
        default=1,
        description="1: adquisición de requisitos. 2: propuesta arquitectónica, que parte del "
        "modelo de requisitos que dejó la fase 1 y gasta llamadas al LLM. 3: generación de los "
        "microservicios, que parte de la arquitectura aprobada en la fase 2 y gasta llamadas "
        "al LLM. 4: Security Gate 1 (análisis estático) sobre los servicios de la fase 3; no usa "
        "el LLM pero necesita Docker y tarda unos 2 minutos por servicio",
    )
    reanudar: bool = Field(
        default=False,
        description="Solo con la fase 3: continuar en la última carpeta generada para el "
        "documento, conservando los servicios completos y generando los demás",
    )


@motor.post(
    "/ejecuciones",
    tags=["ejecuciones"],
    status_code=201,
    summary="Lanzar la fase 1, la 2 o la 3 con un documento cargado",
    responses={
        404: _error("No existe el documento"),
        409: _error(
            "Ya hay una ejecución en curso (el motor procesa un documento a la vez) o falta la "
            "fase anterior: la 2 parte de los requisitos de la 1 y la 3 de la arquitectura de la 2"
        ),
    },
)
def iniciar_ejecucion(
    solicitud: SolicitudEjecucion,
    respuesta: Response,
    carpeta: Carpeta,
    destino: CarpetaRequisitos,
    destino_arquitectura: CarpetaArquitectura,
    destino_servicios: CarpetaServicios,
    registro: Registro,
    crear_llm: Annotated[Callable[[], ProveedorLLM], Depends(fabrica_llm)],
    registrar: Annotated[RegistrarEnNeo4j | None, Depends(registrador_neo4j)],
    registrar_arquitectura: Annotated[RegistrarDecisiones | None, Depends(registrador_decisiones)],
    crear_contexto: Annotated[CrearContexto | None, Depends(fabrica_contexto)],
) -> EstadoEjecucion:
    """Lanza la ejecución en segundo plano y responde enseguida.

    Con `fase: 2` hace falta que el documento ya haya pasado por la fase 1: parte del
    `modelo_requisitos.json` guardado en disco. Es una petición aparte para que una persona revise
    los requisitos antes de gastar las llamadas al LLM de la propuesta arquitectónica. Con
    `fase: 3` hace falta además la arquitectura que aprobó OPA en la fase 2: una persona la revisa
    antes de generar los microservicios.

    El progreso se sigue en `/ejecuciones/{id}/eventos` y el estado se consulta en
    `/ejecuciones/{id}`, que es lo que indica la cabecera `Location`.
    """
    try:
        documento, ruta = obtener_documento(carpeta, solicitud.documento)
    except DocumentoNoEncontrado as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    if (
        solicitud.fase in (2, 3)
        and not (destino / nombre_modelo_requisitos(documento.id)).is_file()
    ):
        raise HTTPException(
            status_code=409,
            detail="Falta la fase 1: procesa el documento antes de proponer la arquitectura",
        )
    if solicitud.reanudar and solicitud.fase != 3:
        raise HTTPException(status_code=422, detail="«reanudar» solo vale para la fase 3")
    if solicitud.fase == 4:
        if ultima_fase3(destino_servicios, documento.id) is None:
            raise HTTPException(
                status_code=409,
                detail="Falta la fase 3: genera los microservicios antes de pasar el Gate 1",
            )
        trabajo = trabajo_fase4(documento, destino_servicios)
    elif solicitud.fase == 3:
        if not (destino_arquitectura / nombre_arquitectura(documento.id)).is_file():
            raise HTTPException(
                status_code=409,
                detail="Falta la fase 2: propón y aprueba la arquitectura antes de generar los "
                "servicios",
            )
        trabajo = trabajo_fase3(
            documento,
            destino,
            destino_arquitectura,
            destino_servicios,
            crear_llm,
            crear_contexto,
            reanudar=solicitud.reanudar,
        )
    elif solicitud.fase == 2:
        trabajo = trabajo_fase2(
            documento, destino, destino_arquitectura, crear_llm, registrar_arquitectura
        )
    else:
        trabajo = trabajo_fase1(documento, ruta, destino, crear_llm, registrar)
    try:
        ejecucion, al_crear = registro.iniciar(
            documento.id, trabajo, nombre_documento=documento.nombre, fase=solicitud.fase
        )
    except (EjecucionEnCurso, DocumentoEnBorrado) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    respuesta.headers["Location"] = f"/ejecuciones/{ejecucion.id}"
    return al_crear


@motor.get(
    "/ejecuciones",
    tags=["ejecuciones"],
    summary="Ejecuciones recientes, de la más reciente a la más antigua",
)
def listar_ejecuciones(
    registro: Registro,
    estado: Annotated[
        Estado | None, Query(description="Solo las ejecuciones en este estado")
    ] = None,
) -> list[EstadoEjecucion]:
    """Ejecuciones que recuerda el motor desde que arrancó: hasta 20, en memoria.

    Con `estado=en_curso`, el dashboard retoma la ejecución en marcha al recargar la página.
    """
    return [e.resumen() for e in registro.listar() if estado is None or e.estado == estado]


def ejecucion_existente(
    id_ejecucion: Annotated[
        str, ParametroRuta(pattern=ID_EJECUCION, description="Id que devolvió la creación")
    ],
    registro: Registro,
) -> Ejecucion:
    # Se comprueba en una dependencia porque, una vez abierto el flujo de eventos, ya no se
    # puede responder con un 404.
    ejecucion = registro.obtener(id_ejecucion)
    if ejecucion is None:
        raise HTTPException(status_code=404, detail="No existe la ejecución")
    return ejecucion


EjecucionExistente = Annotated[Ejecucion, Depends(ejecucion_existente)]


@motor.get(
    "/ejecuciones/{id_ejecucion}",
    tags=["ejecuciones"],
    summary="Estado de una ejecución y de cada fase",
    responses={404: _error("No existe la ejecución")},
)
def ver_ejecucion(ejecucion: EjecucionExistente) -> DetalleEjecucion:
    """Estado en este momento: el de la ejecución, el de cada una de las 11 fases y, cuando
    termina la fase 1 o la 2, su resultado. Para seguir el progreso sin consultar a cada rato, usa
    `/ejecuciones/{id}/eventos`."""
    return ejecucion.detalle()


@motor.post(
    "/ejecuciones/{id_ejecucion}/cancelar",
    tags=["ejecuciones"],
    status_code=202,
    summary="Pedir que se cancele una ejecución",
    responses={
        404: _error("No existe la ejecución"),
        409: _error("La ejecución ya terminó"),
    },
)
def cancelar_ejecucion(ejecucion: EjecucionExistente) -> EstadoEjecucion:
    """La ejecución se detiene en el siguiente paso: tras la extracción, antes de la siguiente
    sección que clasifica el LLM o antes de la siguiente llamada de la fase 2. Por eso responde
    202: el evento «fin» con estado `cancelada` llega por `/ejecuciones/{id}/eventos`."""
    try:
        ejecucion.pedir_cancelacion()
    except EjecucionTerminada as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return ejecucion.resumen()


@motor.get(
    "/ejecuciones/{id_ejecucion}/eventos",
    tags=["ejecuciones"],
    response_class=EventSourceResponse,
    summary="Progreso de una ejecución en tiempo real (Server-Sent Events)",
    responses={404: _error("No existe la ejecución")},
)
async def eventos_de_ejecucion(
    ejecucion: EjecucionExistente,
    last_event_id: Annotated[
        int | None,
        Header(ge=0, description="Último evento recibido; lo envía EventSource al reconectar"),
    ] = None,
) -> AsyncIterator[ServerSentEvent]:
    """Envía los eventos de la ejecución (`data` es un `Evento` en JSON) hasta el evento «fin».

    Quien se conecta tarde recibe primero todo lo ocurrido; quien se reconecta, solo lo que le
    faltaba. FastAPI añade un comentario `: ping` cada 15 s para que la conexión no caduque.
    """
    enviados = last_event_id or 0
    while True:
        for evento in ejecucion.eventos_desde(enviados):
            yield _evento_sse(evento)
            enviados = evento.id
            if evento.tipo == "fin":
                return
        if ejecucion.terminada and not ejecucion.eventos_desde(enviados):
            return  # el navegador ya tenía el evento «fin»
        await asyncio.sleep(INTERVALO_EVENTOS_S)


def _evento_sse(evento: Evento) -> ServerSentEvent:
    return ServerSentEvent(data=evento.model_dump(mode="json"), id=str(evento.id))


def montar_dashboard(aplicacion: FastAPI, carpeta: Path = DASHBOARD) -> bool:
    """Sirve el dashboard compilado en la raíz, si existe. Se monta después de las rutas de la API,
    que tienen prioridad."""
    indice = carpeta / "index.html"
    if not indice.is_file():
        return False

    @aplicacion.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    @aplicacion.api_route("/index.html", methods=["GET", "HEAD"], include_in_schema=False)
    def portada() -> HTMLResponse:
        nonce = secrets.token_urlsafe(24)
        politica = POLITICA_DE_CONTENIDO.replace(
            "style-src 'self'", f"style-src 'self' 'nonce-{nonce}'"
        )
        return HTMLResponse(
            indice.read_text(encoding="utf-8").replace("__NONCE_ESTILOS__", nonce),
            headers={"Content-Security-Policy": politica, "Cache-Control": "no-store"},
        )

    aplicacion.mount("/", StaticFiles(directory=carpeta), name="dashboard")
    return True


app.include_router(router_acceso)
app.include_router(motor)
montar_dashboard(app)
