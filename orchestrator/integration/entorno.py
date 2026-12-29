"""Lo que las fases que atacan el sistema levantado (9 y 11) necesitan saber de él.

La carpeta del sistema guarda su `.env` (con la contraseña del usuario de pruebas) y el realm de
Keycloak; la red por la que se llega a los servicios la pone Docker Compose con el nombre del
proyecto. La contraseña viaja siempre por el entorno de los procesos, nunca por una línea de
comandos ni en un archivo.
"""

from __future__ import annotations

import json
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from orchestrator.generation.sistema import ServicioGenerado
from orchestrator.integration.compose import (
    PUERTO_KEYCLOAK_LOCAL,
    RED_GATEWAY,
    SERVICIO_KEYCLOAK,
    ErrorIntegracion,
)
from orchestrator.integration.realm import USUARIO_PRUEBA, VARIABLE_CLAVE_PRUEBA, cliente_de

Ejecutar = Callable[[list[str], Path, dict[str, str]], subprocess.CompletedProcess]
ESPERA_DEL_TOKEN_S = 15
LIMITE_DEL_MOTIVO = 300
# Keycloak rechaza con «Invalid user credentials» los inicios de sesión simultáneos del mismo
# usuario, y cada rechazo cuenta para el bloqueo por fuerza bruta (5 fallos y el usuario queda
# deshabilitado de 1 a 15 min). Los servicios se prueban a la vez, pero cada token se pide solo.
_UNO_A_LA_VEZ = threading.Lock()


def variables(carpeta: Path) -> dict[str, str]:
    archivo = carpeta / ".env"
    if not archivo.is_file():
        raise ErrorIntegracion(f"Falta {archivo}: levanta antes el sistema (fase 7).")
    lineas = archivo.read_text(encoding="utf-8").splitlines()
    pares = (linea.split("=", 1) for linea in lineas if "=" in linea)
    return {clave.strip(): valor.strip() for clave, valor in pares if not clave.startswith("#")}


def clave_de_pruebas(carpeta: Path) -> str:
    clave = variables(carpeta).get(VARIABLE_CLAVE_PRUEBA, "")
    if not clave:
        raise ErrorIntegracion(f"Falta {VARIABLE_CLAVE_PRUEBA} en el .env del sistema.")
    return clave


def realm_de(carpeta: Path) -> str:
    archivo = carpeta / "keycloak" / "realm.json"
    try:
        return json.loads(archivo.read_text(encoding="utf-8"))["realm"]
    except (OSError, ValueError, KeyError) as error:
        raise ErrorIntegracion(f"No se pudo leer el realm de {archivo}: {error}") from error


def contrato_de(servicio: ServicioGenerado, contratos: Path) -> Path:
    archivo = contratos / f"{servicio.servicio}.json"
    if not archivo.is_file():
        raise ErrorIntegracion(f"Falta el contrato {archivo.name} en {contratos}: pasa el Gate 2.")
    return archivo


def red_del_sistema(carpeta: Path, ejecutar: Ejecutar) -> str:
    """La red del gateway del sistema levantado: el nombre lleva el del proyecto de Compose."""
    ps = ejecutar(["docker", "compose", "ps", "-q", SERVICIO_KEYCLOAK], carpeta, {})
    contenedor = ps.stdout.strip()
    if ps.returncode != 0 or not contenedor:
        raise ErrorIntegracion("El sistema no está levantado: levanta antes el Docker Compose.")
    plantilla = "{{range $nombre, $_ := .NetworkSettings.Networks}}{{$nombre}}\n{{end}}"
    redes = ejecutar(["docker", "inspect", "-f", plantilla, contenedor], carpeta, {}).stdout
    for nombre in redes.split():
        if nombre.endswith(f"_{RED_GATEWAY}"):
            return nombre
    raise ErrorIntegracion(f"El Keycloak del sistema no está en una red {RED_GATEWAY}.")


def url_del_token(carpeta: Path) -> str:
    """El Keycloak del sistema publica su puerto solo en 127.0.0.1; el emisor del token es fijo."""
    puerto = variables(carpeta).get("KEYCLOAK_PORT") or PUERTO_KEYCLOAK_LOCAL
    ruta = f"realms/{realm_de(carpeta)}/protocol/openid-connect/token"
    return f"http://127.0.0.1:{puerto}/{ruta}"


def pedir_token(url: str, servicio: str, clave: str) -> str:
    """Un token de acceso del usuario de pruebas, con la audiencia del servicio."""
    return pedir_sesion(url, servicio, clave)["access_token"]


def pedir_sesion(url: str, servicio: str, clave: str) -> dict[str, str]:
    """La respuesta de Keycloak al inicio de sesión: el token de acceso y el de renovación."""
    cuerpo = urlencode(
        {
            "grant_type": "password",
            "client_id": cliente_de(servicio),
            "username": USUARIO_PRUEBA,
            "password": clave,
        }
    ).encode("utf-8")
    try:
        with _UNO_A_LA_VEZ:
            peticion = Request(url, data=cuerpo, method="POST")
            with urlopen(peticion, timeout=ESPERA_DEL_TOKEN_S) as r:  # noqa: S310
                sesion = json.load(r)
        return {"access_token": sesion["access_token"], "refresh_token": sesion["refresh_token"]}
    except HTTPError as error:
        raise ErrorIntegracion(
            f"{servicio}: Keycloak no entregó el token: {error}. {_motivo(error)}"
        ) from error
    except (URLError, OSError, ValueError, KeyError) as error:
        raise ErrorIntegracion(f"{servicio}: Keycloak no entregó el token: {error}") from error


def _motivo(error: HTTPError) -> str:
    """Lo que respondió Keycloak (`invalid_grant`, cuenta bloqueada...); nunca incluye la clave."""
    try:
        return error.read(LIMITE_DEL_MOTIVO).decode("utf-8", errors="replace")
    except OSError:
        return ""
