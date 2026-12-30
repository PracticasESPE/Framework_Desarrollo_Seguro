"""Los objetivos de la calibración del DAST: VAmPI y crAPI (#115).

Cada uno se levanta en su propia red de Docker, solo accesible desde esta máquina (`127.0.0.1`),
con un usuario de usar y tirar. Las herramientas entran por la red de Docker y el motor, por el
puerto publicado, para registrarse, iniciar sesión y vigilar que el objetivo siga respondiendo.
Todo se baja al terminar, con los volúmenes del proyecto de la calibración y nada más.
"""

from __future__ import annotations

import json
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError

from orchestrator.integration.calibrar import Destino, Objetivo
from orchestrator.integration.compose import ErrorIntegracion
from orchestrator.integration.entorno import Ejecutar

Peticion = Callable[..., tuple[int, Any]]
Esperar = Callable[[float], None]

# La imagen se fija por su contenido: la etiqueta `latest` se puede mover.
IMAGEN_VAMPI = (
    "erev0s/vampi:latest@sha256:d3d562f8fc1660767228018cc9f48a26782321a3f142f319b13592061284bd71"
)
# El compose de crAPI usa `latest` (y postgres:14 y mongo:4.4, que también se mueven): se fijan por
# su contenido, tal como estaban el 29/12/2026, para que dos calibraciones comparen lo mismo.
IMAGENES_DE_CRAPI = {
    "crapi-identity": (
        "crapi/crapi-identity@sha256:"
        "5d1db5b3ba8e02bc68711ec6fc4e35ed7cd8b87e63785ece9e7ff5b5e36c5260"
    ),
    "crapi-community": (
        "crapi/crapi-community@sha256:"
        "8ba0c7eda86ae065a673f1fa554d0109a24f25c5a8d65097ae024e5ee715c54e"
    ),
    "crapi-workshop": (
        "crapi/crapi-workshop@sha256:"
        "d4d2d94d35a31e211b04d5a771881f5ae13e358e8fa0804463ae3bace05dd815"
    ),
    "crapi-web": (
        "crapi/crapi-web@sha256:b27d246c646bd33898e7d1d2095b6e7576c0993a7b81a73aa7386929493d7151"
    ),
    "mailhog": (
        "crapi/mailhog@sha256:015c23f79d40c9dc1800cd0a458503b89aeda3b585a12c37d53829d6c7d61fdd"
    ),
    "postgresdb": (
        "postgres:14@sha256:c0e9c0e9bac7e4c1834b698217a03ee5c708de30d313c84a506972de0e24b059"
    ),
    "mongodb": (
        "mongo:4.4@sha256:4be76f674fc4b27859816811b8baa3c51830eb1dbf4ca81a51e26b79edd662ef"
    ),
}
REPOSITORIO_CRAPI = "https://github.com/OWASP/crAPI.git"
VERSION_CRAPI = "v1.1.6"
INTENTOS_DE_ARRANQUE = 30
ESPERA_DE_ARRANQUE_S = 2
ESPERA_DE_CRAPI_S = 900
ESPERA_DE_PETICION_S = 10
ESPERA_DEL_VIGILANTE_S = 5
USUARIO_DE_CRAPI = {
    "name": "Calibracion",
    "email": "calibracion@example.com",
    "number": "5551234567",
    "password": "Calibr4cion!2026",  # un usuario de usar y tirar de un objetivo local y desechable
}


def peticion_http(metodo: str, url: str, cuerpo: Any = None, timeout: float = 10.0):
    """Una petición JSON a un objetivo local. Devuelve (estado, cuerpo); sin respuesta, error."""
    datos = None if cuerpo is None else json.dumps(cuerpo).encode("utf-8")
    cabeceras = {"Content-Type": "application/json"}
    solicitud = urllib.request.Request(url, data=datos, method=metodo, headers=cabeceras)
    try:
        with urllib.request.urlopen(solicitud, timeout=timeout) as respuesta:  # noqa: S310
            return respuesta.status, _interpretar(respuesta.read())
    except HTTPError as error:
        return error.code, _interpretar(error.read())
    except (URLError, OSError) as error:
        raise ErrorIntegracion(f"{url} no respondió: {error}") from error


def _interpretar(contenido: bytes) -> Any:
    try:
        return json.loads(contenido)
    except ValueError:
        return contenido.decode("utf-8", errors="replace")


def _esperar_a(responde: Callable[[], bool], esperar: Esperar, quien: str) -> None:
    for _ in range(INTENTOS_DE_ARRANQUE):
        if responde():
            return
        esperar(ESPERA_DE_ARRANQUE_S)
    raise ErrorIntegracion(f"{quien} no respondió tras {INTENTOS_DE_ARRANQUE} intentos.")


def _responde(peticion: Peticion, url: str) -> bool:
    try:
        return peticion("GET", url, None, ESPERA_DEL_VIGILANTE_S)[0] == 200
    except ErrorIntegracion:
        return False


class Vampi:
    """https://github.com/erev0s/VAmPI: modo vulnerable (`vulnerable=1`) y modo seguro (`=0`)."""

    nombre = "vampi"
    modos = ("vulnerable", "seguro")
    CONTENEDOR = "calib-vampi"
    PUERTO = 5000
    VIDA_DEL_TOKEN_S = 3600  # más que el escaneo: no hace falta renovarlo
    USUARIO = {"username": "name1", "password": "pass1"}  # uno de los que crea /createdb

    def __init__(self, ejecutar: Ejecutar, peticion: Peticion, esperar: Esperar = time.sleep):
        self._ejecutar, self._peticion, self._esperar = ejecutar, peticion, esperar
        self._base = ""

    def _docker(self, *orden: str) -> str:
        return self._ejecutar(["docker", *orden], Path.cwd(), {}).stdout

    def _publicar(self) -> None:
        puerto = self._docker("port", self.CONTENEDOR, f"{self.PUERTO}/tcp").splitlines()[0]
        self._base = f"http://127.0.0.1:{puerto.rsplit(':', 1)[1]}"
        _esperar_a(lambda: _responde(self._peticion, f"{self._base}/"), self._esperar, "VAmPI")
        self._peticion("GET", f"{self._base}/createdb")

    def levantar(self, modo: str) -> Destino:
        self._docker("network", "create", self.CONTENEDOR)  # si ya existe, no pasa nada
        self._docker("rm", "-f", self.CONTENEDOR)
        vulnerable = "1" if modo == "vulnerable" else "0"
        self._docker(
            *["run", "-d", "--name", self.CONTENEDOR, "--network", self.CONTENEDOR],
            *["-p", f"127.0.0.1::{self.PUERTO}", "-e", f"vulnerable={vulnerable}"],
            *["-e", f"tokentimetolive={self.VIDA_DEL_TOKEN_S}", IMAGEN_VAMPI],
        )
        self._publicar()
        _, sesion = self._peticion("POST", f"{self._base}/users/v1/login", self.USUARIO)
        url = f"http://{self.CONTENEDOR}:{self.PUERTO}"
        _, contrato = self._peticion("GET", f"{self._base}/openapi.json")
        contrato["servers"] = [{"url": url}]
        return Destino(
            self.CONTENEDOR, url, f"{self.CONTENEDOR}:{self.PUERTO}", sesion["auth_token"], contrato
        )

    def esta_vivo(self) -> bool:
        return _responde(self._peticion, f"{self._base}/")

    def reiniciar(self) -> None:
        self._docker("restart", self.CONTENEDOR)
        self._publicar()  # el puerto publicado puede cambiar y la base vuelve a quedar vacía

    def bajar(self) -> None:
        self._docker("rm", "-f", self.CONTENEDOR)
        self._docker("network", "rm", self.CONTENEDOR)


class Crapi:
    """https://github.com/OWASP/crAPI en su versión fijada, sin el chatbot (pide un LLM)."""

    nombre = "crapi"
    modos = ("vulnerable",)
    PROYECTO = "calib-crapi"
    SERVICIO_WEB = "crapi-web"
    PUERTO_PUBLICADO = 18888
    BASE = f"http://127.0.0.1:{PUERTO_PUBLICADO}"
    # El compose de crAPI publica el 8025 (mailhog), el 8443 y otros que en una máquina con más
    # proyectos suelen estar ocupados. Solo hace falta la web, y en un puerto propio. Su nginx no
    # arranca si no resuelve `crapi-chatbot`, que no se levanta (pide la clave de un LLM): ese
    # nombre apunta a otro contenedor y las rutas del chatbot contestan error, fuera de lo medido.
    ADICIONES = {
        "mailhog": "    ports: !reset []\n    networks:\n      default:\n"
        "        aliases:\n          - crapi-chatbot\n",
        SERVICIO_WEB: f'    ports: !override\n      - "127.0.0.1:{PUERTO_PUBLICADO}:80"\n',
    }

    def __init__(
        self, carpeta: Path, ejecutar: Ejecutar, peticion: Peticion, esperar: Esperar = time.sleep
    ) -> None:
        # Absoluta: git y compose corren dentro de esta carpeta y una ruta relativa se anidaría.
        self._carpeta, self._ejecutar, self._peticion = carpeta.resolve(), ejecutar, peticion
        self._esperar = esperar
        self._fuente = self._carpeta / "crapi-fuente"
        self._compose = self._fuente / "deploy" / "docker" / "docker-compose.yml"
        self._override = self._compose.with_name("docker-compose.calibracion.yml")

    def _texto_del_override(self) -> str:
        servicios = (
            f"  {servicio}:\n    image: {imagen}\n{self.ADICIONES.get(servicio, '')}"
            for servicio, imagen in IMAGENES_DE_CRAPI.items()
        )
        return "services:\n" + "".join(servicios)

    def _correr(self, orden: list[str], entorno: dict[str, str] | None = None) -> None:
        proceso = self._ejecutar(orden, self._carpeta, entorno or {})
        if proceso.returncode != 0:
            detalle = (proceso.stderr or proceso.stdout).strip()[-400:]
            raise ErrorIntegracion(f"{' '.join(orden[:3])} falló: {detalle}")

    def _clonar(self) -> None:
        if self._compose.is_file():
            return
        clonar = ["git", "-c", "advice.detachedHead=false", "clone", "--quiet", "--depth", "1"]
        self._correr([*clonar, "--branch", VERSION_CRAPI, REPOSITORIO_CRAPI, str(self._fuente)])
        if not self._compose.is_file():
            raise ErrorIntegracion(f"El clon de crAPI no trae {self._compose.name}.")

    def _compose_con(self, *orden: str) -> list[str]:
        archivos = ["-f", str(self._compose), "-f", str(self._override)]
        return ["docker", "compose", "-p", self.PROYECTO, *archivos, *orden]

    def levantar(self, modo: str) -> Destino:
        self._clonar()
        self._override.write_text(self._texto_del_override(), encoding="utf-8")
        entorno = {"TLS_ENABLED": "false", "LISTEN_IP": "127.0.0.1", "VERSION": "latest"}
        espera = ["--wait", "--wait-timeout", str(ESPERA_DE_CRAPI_S)]
        self._correr(self._compose_con("up", "-d", *espera, self.SERVICIO_WEB), entorno)
        _esperar_a(lambda: _responde(self._peticion, f"{self.BASE}/health"), self._esperar, "crAPI")
        self._peticion("POST", f"{self.BASE}/identity/api/auth/signup", USUARIO_DE_CRAPI)
        credenciales = {k: USUARIO_DE_CRAPI[k] for k in ("email", "password")}
        _, sesion = self._peticion("POST", f"{self.BASE}/identity/api/auth/login", credenciales)
        url = f"http://{self.SERVICIO_WEB}:80"
        try:
            ruta = self._fuente / "openapi-spec" / "crapi-openapi-spec.json"
            contrato = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ErrorIntegracion(f"No se pudo leer el contrato de crAPI: {error}") from error
        contrato["servers"] = [{"url": url}]
        sitio = f"{self.SERVICIO_WEB}:80"
        return Destino(f"{self.PROYECTO}_default", url, sitio, sesion["token"], contrato)

    def esta_vivo(self) -> bool:
        return _responde(self._peticion, f"{self.BASE}/health")

    def reiniciar(self) -> None:
        self._correr(self._compose_con("restart"))

    def bajar(self) -> None:
        self._correr(self._compose_con("down", "-v"))


def objetivo_llamado(nombre: str, carpeta: Path, ejecutar: Ejecutar) -> Objetivo:
    if nombre == "vampi":
        return Vampi(ejecutar, peticion_http)
    if nombre == "crapi":
        return Crapi(carpeta, ejecutar, peticion_http)
    raise ErrorIntegracion(f"Objetivo desconocido «{nombre}»: los hay vampi, crapi.")
