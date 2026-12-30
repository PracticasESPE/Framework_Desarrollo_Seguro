"""API del motor del framework. También sirve el dashboard compilado (dashboard/dist).

La documentación interactiva está en `/docs` (Swagger UI) y exige sesión. La API escucha solo en
127.0.0.1 por defecto. Las operaciones del panel requieren una sesión de operador.
"""

import asyncio
import ipaddress
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal, NoReturn
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi import Path as ParametroRuta
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from orchestrator import __version__
from orchestrator.acceso import (
    activar_registro_de_auditoria,
    auditar,
    exigir_operador,
    inicializar_acceso,
)
from orchestrator.acceso import router as router_acceso

# Las pruebas y quien sobrescribe dependencias importan desde aquí las que llevan «as».
from orchestrator.api_comun import (
    Carpeta,
    CarpetaArquitectura,
    CarpetaRequisitos,
    CarpetaServicios,
    IdDocumento,
    Registro,
    respuesta_de_error,
)
from orchestrator.api_comun import carpeta_arquitectura as carpeta_arquitectura
from orchestrator.api_comun import carpeta_documentos as carpeta_documentos
from orchestrator.api_comun import carpeta_requisitos as carpeta_requisitos
from orchestrator.api_comun import carpeta_servicios as carpeta_servicios
from orchestrator.api_comun import registro_ejecuciones as registro_ejecuciones
from orchestrator.architecture import Arquitectura
from orchestrator.archivos_generados import router as router_archivos
from orchestrator.config import obtener_configuracion
from orchestrator.documentacion import (
    POLITICA_DE_DOCUMENTACION,
    RUTA_DOCUMENTACION,
)
from orchestrator.documentacion import router as router_documentacion
from orchestrator.documentos import (
    ID_DOCUMENTO,
    TAMANO_MAXIMO,
    DocumentoCargado,
    DocumentoDemasiadoGrande,
    DocumentoNoEncontrado,
    ErrorDocumento,
    FormatoNoPermitido,
    NombreNoValido,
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
    ResumenFase2,
    Trabajo,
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
from orchestrator.gates.ejecucion import gate1_disponible, gate2_disponible
from orchestrator.gates.revision import ARCHIVO_GATE1, ResultadoGate1
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema
from orchestrator.informe_documento import router as router_informe
from orchestrator.ingest.requisito import ModeloRequisitos
from orchestrator.llm import ProveedorLLM, crear_proveedor
from orchestrator.refinement import correcciones as correcciones_fase6
from orchestrator.resultados_fases import (
    ResultadoCorrecciones,
    ResultadoGate2,
    ResultadoPriorizacion,
    ResultadoSistemaIntegrado,
)
from orchestrator.trabajos_fase6 import correcciones_guardadas, detalle_de, trabajo_fase6, vista
from orchestrator.trabajos_fases_5_8 import (
    gate1_vigente,
    gate2_guardado,
    integracion_guardada,
    priorizacion_guardada,
    sin_servicios_completos,
    trabajo_fase5,
    trabajo_fase7,
    trabajo_fase8,
)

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
    activar_registro_de_auditoria()
    inicializar_acceso()
    yield


app = FastAPI(
    title="Framework de desarrollo seguro",
    description=DESCRIPCION,
    version=__version__,
    openapi_tags=ETIQUETAS,
    lifespan=iniciar_panel,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


motor = APIRouter(dependencies=[Depends(exigir_operador)])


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
    politica = POLITICA_DE_DOCUMENTACION if request.url.path == RUTA_DOCUMENTACION else None
    respuesta.headers.setdefault("Content-Security-Policy", politica or POLITICA_DE_CONTENIDO)
    recurso = request.url.path.removeprefix("/").partition("/")[0]
    if recurso in {"acceso", "documentos", "ejecuciones", "configuracion", "fases"}:
        cache = respuesta.headers.get("Cache-Control")
        respuesta.headers["Cache-Control"] = f"{cache}, no-store" if cache else "no-store"
    return respuesta


# --- Motor -----------------------------------------------------------------------------------


@app.get("/salud", tags=["motor"], summary="Comprobar que el motor responde")
def salud() -> dict[str, str]:
    return {"estado": "ok", "version": __version__}


def gate1_disponible_aqui() -> bool:
    return gate1_disponible()


def gate2_disponible_aqui() -> bool:
    return gate2_disponible()


@motor.get("/fases", tags=["motor"], summary="Las 11 fases del pipeline")
def listar_fases(
    gate1: Annotated[bool, Depends(gate1_disponible_aqui)],
    gate2: Annotated[bool, Depends(gate2_disponible_aqui)],
) -> list[Fase]:
    aqui = {4: gate1, 8: gate2}
    return [
        fase.model_copy(update={"disponible_aqui": aqui[fase.numero]})
        if fase.numero in aqui
        else fase
        for fase in FASES
    ]


@motor.get("/configuracion", tags=["motor"], summary="Configuración activa, sin secretos")
def ver_configuracion() -> dict[str, object]:
    return obtener_configuracion().resumen()


# --- Documentos ------------------------------------------------------------------------------


@motor.post(
    "/documentos",
    tags=["documentos"],
    status_code=201,
    summary="Cargar el documento de requisitos",
    responses={
        400: respuesta_de_error("El contenido no corresponde al formato"),
        413: respuesta_de_error("El documento supera el tamaño máximo"),
        415: respuesta_de_error("Formato no permitido"),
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
    responses={404: respuesta_de_error("El documento no existe o todavía no se ha procesado")},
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
    responses={404: respuesta_de_error("El documento no existe o la fase 2 todavía no se ejecutó")},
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

# Cada cuánto se revisan los eventos nuevos de una ejecución mientras hay un navegador conectado.
INTERVALO_EVENTOS_S = 0.25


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


# Las fases que se lanzan desde la API.
FaseEjecutable = Literal[1, 2, 3, 4, 5, 6, 7, 8]


class FaseDelDocumento(BaseModel):
    fase: FaseEjecutable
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
    priorizacion: ResultadoPriorizacion | None = None
    correcciones: ResultadoCorrecciones | None = None
    integracion: ResultadoSistemaIntegrado | None = None
    gate2: ResultadoGate2 | None = None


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
        404: respuesta_de_error("El documento no existe"),
        422: respuesta_de_error("El nombre queda vacío o cambia la extensión"),
    },
)
def cambiar_nombre_del_documento(
    id_documento: IdDocumento, solicitud: SolicitudRenombrar, carpeta: Carpeta, request: Request
) -> DocumentoCargado:
    """Solo cambia la ficha: los archivos en disco conservan el nombre que generó el servidor."""
    try:
        documento = renombrar_documento(carpeta, id_documento, solicitud.nombre)
        auditar(request, "documento_renombrado", documento=id_documento)
        return documento
    except DocumentoNoEncontrado as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except NombreNoValido as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@motor.get(
    "/documentos/{id_documento}/estado",
    tags=["documentos"],
    summary="Qué fases se completaron con el documento y cuáles faltan",
    responses={404: respuesta_de_error("El documento no existe")},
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
        documento, _ = obtener_documento(carpeta, id_documento)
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
    posteriores = _resultados_posteriores(destino_servicios, documento)
    fases += _fases_posteriores(posteriores, en_curso)
    return EstadoDocumento(
        documento=id_documento,
        fases=fases,
        servicios=servicios,
        gate1=gate1,
        **posteriores,
    )


NOMBRES_FASES = {
    1: "Requisitos",
    2: "Arquitectura",
    3: "Microservicios",
    4: "Gate 1",
    5: "Priorizar",
    6: "Corregir",
    7: "Integración",
    8: "Gate 2",
}


def _resultados_posteriores(carpeta: Path, documento: DocumentoCargado) -> dict[str, Any]:
    """Lo que dejaron las fases 5 a 8 sobre la última generación, si sigue vigente."""
    ultima = ultima_fase3(carpeta, documento.id)
    if ultima is None:
        return {"priorizacion": None, "correcciones": None, "integracion": None, "gate2": None}
    return {
        "priorizacion": priorizacion_guardada(ultima),
        "correcciones": correcciones_guardadas(documento, ultima),
        "integracion": integracion_guardada(ultima),
        "gate2": gate2_guardado(ultima),
    }


def _fases_posteriores(
    resultados: dict[str, Any], en_curso: set[int | None]
) -> list[FaseDelDocumento]:
    priorizacion = resultados["priorizacion"]
    correcciones = resultados["correcciones"]
    integracion = resultados["integracion"]
    gate2 = resultados["gate2"]
    decision = None if gate2 is None else ("Aprobado" if gate2.aprobado else "Rechazado")
    return [
        _fase_del_documento(
            5,
            NOMBRES_FASES[5],
            en_curso,
            None if priorizacion is None else f"{priorizacion.total} hallazgos",
        ),
        _fase_del_documento(
            6,
            NOMBRES_FASES[6],
            en_curso,
            None if correcciones is None else detalle_de(correcciones),
        ),
        _fase_del_documento(
            7,
            NOMBRES_FASES[7],
            en_curso,
            None if integracion is None else _detalle_integracion(integracion),
        ),
        _fase_del_documento(
            8,
            NOMBRES_FASES[8],
            en_curso,
            decision,
            con_hallazgos=gate2 is not None and not gate2.aprobado,
        ),
    ]


def _detalle_integracion(integracion: ResultadoSistemaIntegrado) -> str:
    dentro = len(integracion.rutas)
    if not integracion.omitidos:
        return f"{dentro} servicios"
    return f"{dentro} de {dentro + len(integracion.omitidos)} servicios"


def _fase_del_documento(
    fase: FaseEjecutable,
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
    if ultima is None or not gate1_vigente(ultima):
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
    fase: FaseEjecutable = Field(
        default=1,
        description="1: adquisición de requisitos. 2: propuesta arquitectónica, que parte del "
        "modelo de requisitos que dejó la fase 1 y gasta llamadas al LLM. 3: generación de los "
        "microservicios, que parte de la arquitectura aprobada en la fase 2 y gasta llamadas "
        "al LLM. 4: Security Gate 1 (análisis estático) sobre los servicios de la fase 3; no usa "
        "el LLM pero necesita Docker y tarda unos 2 minutos por servicio. 5: ordena los hallazgos "
        "del Gate 1 y lo que la fase 3 dejó pendiente. 6: el LLM propone correcciones para esa "
        "lista y las prueba en una copia; no cambia el código hasta que se aplican. 7: escribe "
        "el Compose, las rutas y el realm del sistema generado. 8: Security Gate 2 sobre ese "
        "sistema; necesita Docker, Node y Spectral. La 5, la 7 y la 8 van sin LLM",
    )
    reanudar: bool = Field(
        default=False,
        description="Solo con la fase 3: continuar en la última carpeta generada para el "
        "documento, conservando los servicios completos y generando los demás",
    )


def _trabajo_posterior(
    fase: int, documento: DocumentoCargado, carpeta: Path, gate2: bool
) -> Trabajo:
    """El trabajo de la fase 5, 7 u 8, o 409 con lo que falta para lanzarla."""
    if fase == 8 and not gate2:
        _rechazar(
            "A este motor le faltan herramientas del Gate 2. Con Docker Compose vienen en la "
            "imagen (reconstrúyela con «docker compose up -d --build --wait api»). Con el motor "
            "local hacen falta Docker, Node, Spectral («npm ci --ignore-scripts --prefix "
            "spectral») y los scripts del repositorio"
        )
    ultima = ultima_fase3(carpeta, documento.id)
    if ultima is None:
        _rechazar("Falta la fase 3: genera los microservicios antes")
    if fase == 5:
        if not gate1_vigente(ultima):
            _rechazar("Falta la fase 4: pasa el Gate 1 antes de priorizar sus hallazgos")
        return trabajo_fase5(documento, carpeta)
    if fase == 7:
        if sin_servicios_completos(ultima):
            _rechazar("Ningún servicio está completo: reanuda la fase 3 antes de integrar")
        return trabajo_fase7(documento, carpeta)
    if integracion_guardada(ultima) is None:
        _rechazar("Falta la fase 7: integra el sistema antes de pasar el Gate 2")
    return trabajo_fase8(documento, carpeta)


def _trabajo_de_correcciones(
    documento: DocumentoCargado, carpeta: Path, crear_llm: Callable[[], ProveedorLLM]
) -> Trabajo:
    ultima = ultima_fase3(carpeta, documento.id)
    if ultima is None or priorizacion_guardada(ultima) is None:
        _rechazar("Falta la fase 5: prioriza los hallazgos antes de buscar correcciones")
    return trabajo_fase6(documento, carpeta, crear_llm)


def _rechazar(motivo: str) -> NoReturn:
    raise HTTPException(status_code=409, detail=motivo)


@motor.post(
    "/ejecuciones",
    tags=["ejecuciones"],
    status_code=201,
    summary="Lanzar una fase del pipeline con un documento cargado",
    responses={
        404: respuesta_de_error("No existe el documento"),
        409: respuesta_de_error(
            "Ya hay una ejecución en curso (el motor procesa un documento a la vez), falta la "
            "fase de la que parte la pedida (2→1, 3→2, 4→3, 5→4, 6→5, 7→3, 8→7) o a este motor le "
            "faltan sus herramientas (4 y 8)"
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
    gate1: Annotated[bool, Depends(gate1_disponible_aqui)],
    gate2: Annotated[bool, Depends(gate2_disponible_aqui)],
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
    if solicitud.fase in (5, 7, 8):
        trabajo = _trabajo_posterior(solicitud.fase, documento, destino_servicios, gate2)
    elif solicitud.fase == 6:
        trabajo = _trabajo_de_correcciones(documento, destino_servicios, crear_llm)
    elif solicitud.fase == 4:
        if not gate1:
            raise HTTPException(
                status_code=409,
                detail="A este motor le faltan herramientas del Gate 1. En el contenedor vienen "
                "en la imagen (reconstrúyela con «docker compose up -d --build --wait api»). Con "
                "el motor local hacen falta Docker y los scripts del repositorio",
            )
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


class DecisionSobrePropuesta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accion: Literal["aplicar", "descartar"]


@motor.post(
    "/documentos/{id_documento}/correcciones/{numero}",
    tags=["documentos"],
    summary="Aplicar o descartar una corrección propuesta por la fase 6",
    responses={
        404: respuesta_de_error("El documento o la propuesta no existen"),
        409: respuesta_de_error(
            "La propuesta ya se decidió, el archivo cambió o el motor está procesando el documento"
        ),
    },
)
def decidir_correccion(
    id_documento: IdDocumento,
    numero: int,
    decision: DecisionSobrePropuesta,
    request: Request,
    carpeta: Carpeta,
    destino_servicios: CarpetaServicios,
    registro: Registro,
) -> ResultadoCorrecciones:
    """Aplicar escribe el cambio en el servicio e invalida el Gate 1 y el Gate 2."""
    try:
        documento, _ = obtener_documento(carpeta, id_documento)
    except DocumentoNoEncontrado as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    try:
        with registro.sin_ejecutar(id_documento):
            ultima, guardadas = _decidir(destino_servicios, id_documento, numero, decision)
    except (EjecucionEnCurso, DocumentoEnBorrado) as error:
        _rechazar(str(error))
    auditar(request, f"correccion_{decision.accion}", documento=id_documento)
    return vista(documento, ultima, guardadas)


def _decidir(
    carpeta: Path, id_documento: str, numero: int, decision: DecisionSobrePropuesta
) -> tuple[Path, correcciones_fase6.Correcciones]:
    ultima = ultima_fase3(carpeta, id_documento)
    if ultima is None:
        raise HTTPException(status_code=404, detail="El documento no tiene servicios generados")
    accion = {
        "aplicar": correcciones_fase6.aplicar,
        "descartar": correcciones_fase6.descartar,
    }[decision.accion]
    try:
        return ultima, accion(ultima, numero)
    except correcciones_fase6.PropuestaNoExiste as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except correcciones_fase6.ErrorPropuesta as error:
        _rechazar(str(error))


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
    responses={404: respuesta_de_error("No existe la ejecución")},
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
        404: respuesta_de_error("No existe la ejecución"),
        409: respuesta_de_error("La ejecución ya terminó"),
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
    responses={404: respuesta_de_error("No existe la ejecución")},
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
app.include_router(router_archivos)
app.include_router(router_informe)
app.include_router(router_documentacion)
montar_dashboard(app)
