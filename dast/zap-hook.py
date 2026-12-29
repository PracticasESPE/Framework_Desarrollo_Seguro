"""Hook de zap-api-scan.py (fase 11): mantiene vigente la cabecera Authorization.

El token de acceso de Keycloak vive 5 minutos y un escaneo de ZAP dura bastante más: sin
renovarlo, el servicio contesta 401 (ERR_JWT_EXPIRED) a casi todo lo que ZAP prueba después y el
reporte sale «limpio» sin haber probado nada. El hook corre dentro del contenedor de ZAP, que
comparte la red del sistema, y renueva el token con el refresh token de la misma sesión: una
renovación no es un inicio de sesión, así que no cuenta para el bloqueo por fuerza bruta.

Entorno (los secretos no van en la línea de comandos): ZAP_ACCESS_TOKEN, ZAP_REFRESH_TOKEN,
ZAP_TOKEN_URL, ZAP_CLIENT_ID y ZAP_SITIO (host:puerto del servicio).
"""

import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

INTERVALO_S = 120  # menos que los 300 s del token: siempre queda vigente
INTENTOS = 3
ESPERA_ENTRE_INTENTOS_S = 10
ESPERA_DE_KEYCLOAK_S = 20
CABECERA = "Authorization"
# El motor lo busca al terminar: si existe, parte del escaneo se hizo con un token vencido.
AVISO = Path("/zap/wrk/token-sin-renovar")


class Sesion:
    def __init__(self, acceso: str, refresco: str) -> None:
        self.acceso = acceso
        self.refresco = refresco
        self.numero = 0


def _poner(zap, sesion: Sesion) -> None:
    """La regla nueva entra antes de quitar la vieja: ninguna petición se queda sin cabecera."""
    zap.replacer.add_rule(
        description=f"token-{sesion.numero}",
        enabled="true",
        matchtype="REQ_HEADER",
        matchregex="false",
        matchstring=CABECERA,
        replacement=f"Bearer {sesion.acceso}",
        initiators="",
        url=f"^http://{re.escape(os.environ['ZAP_SITIO'])}/.*",
    )
    if sesion.numero > 0:
        zap.replacer.remove_rule(description=f"token-{sesion.numero - 1}")


def _pedir_renovacion(refresco: str) -> dict:
    cuerpo = urllib.parse.urlencode(
        {
            "grant_type": "refresh_token",
            "client_id": os.environ["ZAP_CLIENT_ID"],
            "refresh_token": refresco,
        }
    ).encode("utf-8")
    peticion = urllib.request.Request(os.environ["ZAP_TOKEN_URL"], data=cuerpo, method="POST")
    with urllib.request.urlopen(peticion, timeout=ESPERA_DE_KEYCLOAK_S) as respuesta:
        return json.load(respuesta)


def renovar(zap, sesion: Sesion) -> bool:
    for intento in range(INTENTOS):
        try:
            datos = _pedir_renovacion(sesion.refresco)
            sesion.acceso, sesion.refresco = datos["access_token"], datos["refresh_token"]
        except (OSError, ValueError, KeyError) as error:
            print(f"zap-hook: no se pudo renovar el token ({error})", flush=True)
            if intento < INTENTOS - 1:
                time.sleep(ESPERA_ENTRE_INTENTOS_S)
            continue
        sesion.numero += 1
        _poner(zap, sesion)
        return True
    AVISO.write_text("Keycloak no entregó un token nuevo", encoding="utf-8")
    return False


def empezar(zap) -> Sesion:
    sesion = Sesion(os.environ["ZAP_ACCESS_TOKEN"], os.environ["ZAP_REFRESH_TOKEN"])
    _poner(zap, sesion)
    return sesion


def _vigilar(zap, sesion: Sesion) -> None:
    while True:
        time.sleep(INTERVALO_S)
        renovar(zap, sesion)


def zap_started(zap, target) -> None:
    sesion = empezar(zap)
    threading.Thread(target=_vigilar, args=(zap, sesion), daemon=True).start()
