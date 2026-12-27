"""Piezas que comparten los módulos de la API: carpetas de salida, id de documento, registro de
ejecuciones y el cuerpo de los errores."""

from pathlib import Path
from typing import Annotated

from fastapi import Depends
from fastapi import Path as ParametroRuta
from pydantic import BaseModel

from orchestrator.config import obtener_configuracion
from orchestrator.documentos import ID_DOCUMENTO
from orchestrator.ejecuciones import RegistroEjecuciones


class Error(BaseModel):
    """Cuerpo de las respuestas de error."""

    detail: str


def respuesta_de_error(descripcion: str) -> dict[str, object]:
    return {"model": Error, "description": descripcion}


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


REGISTRO = RegistroEjecuciones()


def registro_ejecuciones() -> RegistroEjecuciones:
    return REGISTRO


Registro = Annotated[RegistroEjecuciones, Depends(registro_ejecuciones)]
