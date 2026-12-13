"""Compose con Traefik para los servicios de la fase 3.

Funciones puras que devuelven diccionarios, sin LLM: Traefik descubre los servicios con el
proveedor de archivos (`traefik/dynamic.yml`) y no con `docker.sock`, que el Gate 2 prohíbe montar.
"""

import json
import os
import secrets
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, TypeAdapter, ValidationError

from orchestrator.architecture.modelo import NombreServicio
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema, ServicioGenerado
from orchestrator.integration.realm import VARIABLE_CLAVE_PRUEBA, construir_realm, nombre_de_realm

IMAGEN_TRAEFIK = "traefik:v3.8.0"
IMAGEN_POSTGRES = "postgres:16-alpine"
# Event bus (fase 7, #84): la familia del RabbitMQ de docker-compose.yml, con versión fija.
IMAGEN_RABBITMQ = "rabbitmq:4.3.8-management-alpine"
# Constantes separadas: la imagen completa en una sola línea la marca Gitleaks como falso positivo.
REPOSITORIO_VALIDADOR_JWT = "quay.io/oauth2-proxy/oauth2-proxy"
VERSION_VALIDADOR_JWT = "v7.15.6-alpine"
IMAGEN_VALIDADOR_JWT = f"{REPOSITORIO_VALIDADOR_JWT}:{VERSION_VALIDADOR_JWT}"
# Keycloak propio del sistema (#86): la misma versión que docker-compose.yml.
REPOSITORIO_KEYCLOAK = "quay.io/keycloak/keycloak"
VERSION_KEYCLOAK = "26.7.3"
# El mismo digest que docker-compose.yml: el Gate 2 solo admite la excepción de solo lectura con él.
_HUELLA_SSO = "29be7252db0a106f1cd2ac17b9a56ff2668073da645638a38b9fc67deeb2d6c4"
IMAGEN_KEYCLOAK = f"{REPOSITORIO_KEYCLOAK}:{VERSION_KEYCLOAK}@sha256:{_HUELLA_SSO}"

# Redes separadas (#88): el gateway, Keycloak y los servicios en «gateway»; el broker solo con los
# servicios que usan eventos; y cada base en una red interna solo con su servicio.
RED_GATEWAY = "gateway"
RED_EVENTOS = "eventos"
SUFIJO_RED_DATOS = "-datos"
ARCHIVO_DINAMICO = "/etc/traefik/dynamic.yml"

# Identidad por sistema: su Keycloak con el realm que se genera desde sus servicios.
SERVICIO_KEYCLOAK = "keycloak"
PUERTO_KEYCLOAK = 8080
PUERTO_GESTION_KEYCLOAK = 9000
# En el equipo: 8180, porque 8080 y 8081 los puede usar el Keycloak de desarrollo.
PUERTO_KEYCLOAK_LOCAL = 8180
VARIABLE_ADMIN_KEYCLOAK = "KEYCLOAK_ADMIN_PASSWORD"
ARCHIVO_REALM_LOCAL = "keycloak/realm.json"
RUTA_REALM = "/opt/keycloak/data/import/realm.json"
PUERTO_POSTGRES = 5432

# Validador de tokens del gateway: Traefik le consulta cada petición (forwardAuth).
SERVICIO_AUTH = "gateway-auth"
PUERTO_AUTH = 4180
CLIENTE_GATEWAY = "gateway"
VARIABLES_GATEWAY = ("GATEWAY_COOKIE_SECRET", "GATEWAY_CLIENT_SECRET")

# Broker de eventos: solo si algún servicio publica o escucha (dependencias asíncronas).
SERVICIO_RABBITMQ = "rabbitmq"
USUARIO_RABBITMQ = "eventos"
VARIABLE_CLAVE_RABBITMQ = "RABBITMQ_PASSWORD"
PUERTO_AMQP = 5672
PUERTO_CONSOLA_RABBITMQ = 15672
# En el equipo: 15673, porque el 15672 lo usa el RabbitMQ de docker-compose.yml.
PUERTO_CONSOLA_RABBITMQ_LOCAL = 15673
VOLUMEN_RABBITMQ = "rabbitmq-datos"

# Entradas de Traefik dentro del contenedor: puertos altos, así que no necesita capacidades.
PUERTO_HTTP = 8000
PUERTO_HTTPS = 8443
PUERTO_DASHBOARD = 8080

# RNF-06: no más de 100 peticiones por minuto desde una misma IP (ráfaga corta para una página).
LIMITE_PETICIONES = {"average": 100, "period": "1m", "burst": 20}  # contador por router (servicio)
HSTS_SEGUNDOS = 31536000

ARCHIVO_COMPOSE = "docker-compose.yml"
ARCHIVO_DINAMICO_LOCAL = "traefik/dynamic.yml"
ARCHIVO_ENV = ".env"
ARCHIVO_ENV_EJEMPLO = ".env.example"
PUERTO_MINIMO = 1024
PUERTO_MAXIMO = 65535
NOMBRE_RESERVADO = "traefik"
BYTES_CLAVE = 24  # token_urlsafe(24) da 32 caracteres de [A-Za-z0-9_-]: valen dentro de una URL

_REINICIO = "unless-stopped"
_SIN_PRIVILEGIOS = ["no-new-privileges:true"]
# Gate 2 (políticas de integración v2): ningún contenedor como root y, salvo Keycloak en
# start-dev, con el sistema de archivos en solo lectura. 65532 es el «nonroot» de las imágenes
# distroless de los servicios y de oauth2-proxy; Traefik no trae usuario propio y usa el mismo,
# porque solo lee dynamic.yml y escucha en puertos altos. Keycloak, RabbitMQ y PostgreSQL usan el
# UID de la cuenta que crea su imagen (la variante alpine en las dos últimas); el Gate 2 no admite
# nombres.
_NO_ROOT = "65532:65532"
_USUARIO_DE_KEYCLOAK = "1000"
_USUARIO_DE_RABBITMQ = "100"
_USUARIO_DE_POSTGRES = "70"
# PostgreSQL deja su socket en /var/run/postgresql y sus temporales en /tmp.
_EN_MEMORIA_DE_POSTGRES = ["/tmp", "/var/run/postgresql"]


def variable_clave_bd(servicio: str) -> str:
    """Variable de `.env` con la contraseña de la base de un servicio."""
    return f"{servicio.upper()}_DB_PASSWORD"


def _volumen_bd(servicio: str) -> str:
    return f"{servicio}_db_data"


def red_de_datos(servicio: str) -> str:
    """La red interna que solo comparten un servicio y su base (Database per Service)."""
    return f"{servicio}{SUFIJO_RED_DATOS}"


def _traefik() -> dict[str, Any]:
    return {
        "image": IMAGEN_TRAEFIK,
        "user": _NO_ROOT,
        "read_only": True,
        "command": [
            "--api.dashboard=true",
            # Solo es alcanzable por el puerto publicado en 127.0.0.1.
            "--api.insecure=true",
            "--ping=true",
            f"--providers.file.filename={ARCHIVO_DINAMICO}",
            f"--entrypoints.web.address=:{PUERTO_HTTP}",
            f"--entrypoints.websecure.address=:{PUERTO_HTTPS}",
            "--entrypoints.web.http.redirections.entrypoint.to=:${GATEWAY_HTTPS_PORT:-8443}",
            "--entrypoints.web.http.redirections.entrypoint.scheme=https",
        ],
        "ports": [
            f"127.0.0.1:${{GATEWAY_HTTP_PORT:-8088}}:{PUERTO_HTTP}",
            f"127.0.0.1:${{GATEWAY_HTTPS_PORT:-8443}}:{PUERTO_HTTPS}",
            f"127.0.0.1:${{GATEWAY_DASHBOARD_PORT:-8090}}:{PUERTO_DASHBOARD}",
        ],
        "volumes": [f"./traefik/dynamic.yml:{ARCHIVO_DINAMICO}:ro"],
        "healthcheck": {
            "test": ["CMD", "traefik", "healthcheck", "--ping"],
            "interval": "30s",
            "timeout": "5s",
            "retries": 3,
        },
        "security_opt": list(_SIN_PRIVILEGIOS),
        "cap_drop": ["ALL"],
        "restart": _REINICIO,
        "networks": [RED_GATEWAY],
    }


def emisor_de(realm: str) -> str:
    """El emisor de los tokens del sistema. Keycloak lo fija con KC_HOSTNAME, así que es el mismo
    aunque el token se pida desde un contenedor: es lo que comparan los servicios con `iss`."""
    return f"http://localhost:${{KEYCLOAK_PORT:-{PUERTO_KEYCLOAK_LOCAL}}}/realms/{realm}"


def _interno(realm: str) -> str:
    """El realm visto desde la red del Compose: para descargar las claves y nada más."""
    return f"http://{SERVICIO_KEYCLOAK}:{PUERTO_KEYCLOAK}/realms/{realm}"


def claves_de(realm: str) -> str:
    return f"{_interno(realm)}/protocol/openid-connect/certs"


def _keycloak() -> dict[str, Any]:
    """El Keycloak del sistema, con su realm importado al arrancar (solo si aún no existe).

    `start-dev` (el Gate 2 lo marca como aviso): sin base de datos externa ni TLS, que es lo que
    necesita la integración en local. La consola solo escucha en 127.0.0.1.
    """
    return {
        "image": IMAGEN_KEYCLOAK,
        # Sin read_only: start-dev reescribe sus propias librerías al arrancar.
        "user": _USUARIO_DE_KEYCLOAK,
        "command": ["start-dev", "--import-realm"],
        "environment": {
            "KC_BOOTSTRAP_ADMIN_USERNAME": "admin",
            "KC_BOOTSTRAP_ADMIN_PASSWORD": _exigida(VARIABLE_ADMIN_KEYCLOAK),
            # La contraseña del usuario de prueba: el realm la toma de aquí al importarse.
            VARIABLE_CLAVE_PRUEBA: _exigida(VARIABLE_CLAVE_PRUEBA),
            # Emisor fijo y canal interno dinámico: los tokens dicen siempre localhost, y los
            # servicios descargan las claves por http://keycloak:8080.
            "KC_HOSTNAME": f"http://localhost:${{KEYCLOAK_PORT:-{PUERTO_KEYCLOAK_LOCAL}}}",
            "KC_HOSTNAME_BACKCHANNEL_DYNAMIC": "true",
            "KC_HEALTH_ENABLED": "true",
        },
        "ports": [f"127.0.0.1:${{KEYCLOAK_PORT:-{PUERTO_KEYCLOAK_LOCAL}}}:{PUERTO_KEYCLOAK}"],
        "volumes": [f"./{ARCHIVO_REALM_LOCAL}:{RUTA_REALM}:ro"],
        "healthcheck": {
            # La imagen no trae curl: se consulta /health/ready del puerto de gestión con bash.
            "test": [
                "CMD-SHELL",
                f"exec 3<>/dev/tcp/127.0.0.1/{PUERTO_GESTION_KEYCLOAK} && "
                "printf 'GET /health/ready HTTP/1.0\r\nHost: localhost\r\n\r\n' >&3 && "
                "grep -q UP <&3",
            ],
            "interval": "15s",
            "timeout": "5s",
            "retries": 20,
            "start_period": "30s",
        },
        "security_opt": list(_SIN_PRIVILEGIOS),
        "cap_drop": ["ALL"],
        "restart": _REINICIO,
        "networks": [RED_GATEWAY],
    }


def _gateway_auth(servicios: Sequence[ServicioGenerado], realm: str) -> dict[str, Any]:
    """oauth2-proxy solo para validar el JWT (firma, emisor, vigencia y audiencia).

    Sin descubrimiento OIDC: arranca aunque Keycloak aún no esté y, si no responde, Traefik rechaza
    las peticiones (falla cerrado). Las audiencias admitidas son las de los servicios; cada
    servicio sigue exigiendo la suya.
    """
    emisor = emisor_de(realm)
    interno = _interno(realm)
    audiencias = ",".join(f"{s.servicio}-api" for s in servicios)
    return {
        "image": IMAGEN_VALIDADOR_JWT,
        "user": _NO_ROOT,
        "read_only": True,
        "command": [
            "--provider=oidc",
            f"--client-id={CLIENTE_GATEWAY}",
            f"--oidc-issuer-url={emisor}",
            "--skip-oidc-discovery=true",
            f"--oidc-jwks-url={claves_de(realm)}",
            f"--login-url={interno}/protocol/openid-connect/auth",
            f"--redeem-url={interno}/protocol/openid-connect/token",
            f"--oidc-extra-audience={audiencias}",
            "--oidc-email-claim=sub",
            "--skip-jwt-bearer-tokens=true",
            "--email-domain=*",
            "--upstream=static://202",
            f"--http-address=0.0.0.0:{PUERTO_AUTH}",
            "--skip-provider-button=true",
        ],
        "environment": {
            "OAUTH2_PROXY_COOKIE_SECRET": _exigida("GATEWAY_COOKIE_SECRET"),
            "OAUTH2_PROXY_CLIENT_SECRET": _exigida("GATEWAY_CLIENT_SECRET"),
        },
        "healthcheck": {
            "test": ["CMD", "wget", "-q", "--spider", f"http://127.0.0.1:{PUERTO_AUTH}/ping"],
            "interval": "30s",
            "timeout": "5s",
            "retries": 3,
        },
        "security_opt": list(_SIN_PRIVILEGIOS),
        "cap_drop": ["ALL"],
        "restart": _REINICIO,
        "networks": [RED_GATEWAY],
    }


def _exigida(variable: str) -> str:
    return f"${{{variable}:?Falta {variable} en .env}}"


def _prueba_de_puerto(puerto: int) -> list[str]:
    conexion = (
        f"require('net').connect({puerto},'127.0.0.1')"
        ".on('connect',()=>process.exit(0)).on('error',()=>process.exit(1))"
    )
    return ["CMD", "/nodejs/bin/node", "-e", conexion]


def usa_eventos(servicios: Sequence[ServicioGenerado]) -> bool:
    """Si algún servicio publica o escucha eventos: entonces el Compose lleva RabbitMQ."""
    return any(s.eventos.usa_eventos for s in servicios)


def _rabbitmq() -> dict[str, Any]:
    """El broker de eventos: la consola de gestión solo en el equipo; el puerto AMQP, en la red
    interna (los servicios lo usan por su nombre, `rabbitmq`)."""
    return {
        "image": IMAGEN_RABBITMQ,
        "user": _USUARIO_DE_RABBITMQ,
        "read_only": True,
        "tmpfs": ["/tmp"],
        "environment": {
            "RABBITMQ_DEFAULT_USER": USUARIO_RABBITMQ,
            "RABBITMQ_DEFAULT_PASS": _exigida(VARIABLE_CLAVE_RABBITMQ),
        },
        "ports": [
            f"127.0.0.1:${{RABBITMQ_CONSOLA_PORT:-{PUERTO_CONSOLA_RABBITMQ_LOCAL}}}"
            f":{PUERTO_CONSOLA_RABBITMQ}"
        ],
        "volumes": [f"{VOLUMEN_RABBITMQ}:/var/lib/rabbitmq"],
        "healthcheck": {
            "test": ["CMD", "rabbitmq-diagnostics", "-q", "ping"],
            "interval": "10s",
            "timeout": "10s",
            "retries": 10,
            "start_period": "20s",
        },
        "security_opt": list(_SIN_PRIVILEGIOS),
        "cap_drop": ["ALL"],
        "restart": _REINICIO,
        # Solo con los servicios que publican o escuchan: ni el gateway ni Keycloak lo ven.
        "networks": [RED_EVENTOS],
    }


def _servicio(s: ServicioGenerado, realm: str) -> dict[str, Any]:
    clave = variable_clave_bd(s.servicio)
    base = f"{s.servicio}-db"
    definicion = {
        "build": {"context": f"./{s.carpeta}"},
        "image": f"{s.servicio}:dev",
        "user": _NO_ROOT,
        "read_only": True,
        "tmpfs": ["/tmp"],
        "environment": {
            "NODE_ENV": "production",
            "PORT": str(s.puerto),
            "DATABASE_URL": (
                f"postgresql://{s.servicio}:${{{clave}}}@{base}:{PUERTO_POSTGRES}/{s.base_datos}"
            ),
            "KEYCLOAK_ISSUER": emisor_de(realm),
            "KEYCLOAK_AUDIENCE": f"{s.servicio}-api",
            "KEYCLOAK_JWKS_URI": claves_de(realm),
        },
        "depends_on": {base: {"condition": "service_healthy"}},
        "healthcheck": {
            "test": _prueba_de_puerto(s.puerto),
            "interval": "30s",
            "timeout": "5s",
            "retries": 3,
            "start_period": "30s",
        },
        "security_opt": list(_SIN_PRIVILEGIOS),
        "cap_drop": ["ALL"],
        "restart": _REINICIO,
        # El gateway le llega por «gateway»; a su base, solo él, por su red de datos.
        "networks": [RED_GATEWAY, red_de_datos(s.servicio)],
    }
    if s.eventos.usa_eventos:
        # El servicio publica o escucha eventos: su URL del broker y espera a que esté listo.
        definicion["environment"]["RABBITMQ_URL"] = (
            f"amqp://{USUARIO_RABBITMQ}:${{{VARIABLE_CLAVE_RABBITMQ}}}"
            f"@{SERVICIO_RABBITMQ}:{PUERTO_AMQP}"
        )
        definicion["depends_on"][SERVICIO_RABBITMQ] = {"condition": "service_healthy"}
        definicion["networks"].append(RED_EVENTOS)
    return definicion


def _base_de_datos(s: ServicioGenerado) -> dict[str, Any]:
    clave = variable_clave_bd(s.servicio)
    return {
        "image": IMAGEN_POSTGRES,
        "user": _USUARIO_DE_POSTGRES,
        "read_only": True,
        "tmpfs": list(_EN_MEMORIA_DE_POSTGRES),
        "environment": {
            "POSTGRES_USER": s.servicio,
            "POSTGRES_PASSWORD": _exigida(clave),
            "POSTGRES_DB": s.base_datos,
        },
        "volumes": [f"{_volumen_bd(s.servicio)}:/var/lib/postgresql/data"],
        "healthcheck": {
            "test": ["CMD", "pg_isready", "-U", s.servicio, "-d", s.base_datos],
            "interval": "10s",
            "timeout": "5s",
            "retries": 5,
        },
        "security_opt": list(_SIN_PRIVILEGIOS),
        "cap_drop": ["ALL"],
        "restart": _REINICIO,
        # Sin puertos publicados y sin más vecino que su servicio.
        "networks": [red_de_datos(s.servicio)],
    }


def construir_compose(
    servicios: Sequence[ServicioGenerado], realm: str = nombre_de_realm("sistema")
) -> dict[str, Any]:
    """El `docker-compose.yml`: Traefik y, por cada servicio completo, él y su base.

    Database per Service también en la red: cada base está en una red interna (sin salida y sin
    puertos publicados) que solo comparte con su servicio, así que ningún otro contenedor la
    alcanza, ni por su nombre ni por su IP.
    """
    completos = [s for s in servicios if s.completo]
    definiciones: dict[str, Any] = {
        "traefik": _traefik(),
        SERVICIO_AUTH: _gateway_auth(completos, realm),
        SERVICIO_KEYCLOAK: _keycloak(),
    }
    volumenes: dict[str, Any] = {_volumen_bd(s.servicio): {} for s in completos}
    redes: dict[str, Any] = {RED_GATEWAY: {}}
    if usa_eventos(completos):
        definiciones[SERVICIO_RABBITMQ] = _rabbitmq()
        volumenes[VOLUMEN_RABBITMQ] = {}
        # No interna: la consola de RabbitMQ se publica en 127.0.0.1.
        redes[RED_EVENTOS] = {}
    for s in completos:
        definiciones[s.servicio] = _servicio(s, realm)
        definiciones[f"{s.servicio}-db"] = _base_de_datos(s)
        redes[red_de_datos(s.servicio)] = {"internal": True}
    return {
        "services": definiciones,
        "networks": redes,
        "volumes": volumenes,
    }


def construir_dinamico(servicios: Sequence[ServicioGenerado]) -> dict[str, Any]:
    """La configuración dinámica de Traefik: un router y un servicio por microservicio."""
    completos = [s for s in servicios if s.completo]
    return {
        "http": {
            "routers": {
                s.servicio: {
                    "rule": f"PathPrefix(`{s.prefijo}`)",
                    "entryPoints": ["websecure"],
                    "middlewares": ["cabeceras", "limite", "autenticacion"],
                    "service": s.servicio,
                    "tls": {},
                }
                for s in completos
            },
            "services": {
                s.servicio: {
                    "loadBalancer": {"servers": [{"url": f"http://{s.servicio}:{s.puerto}"}]}
                }
                for s in completos
            },
            "middlewares": {
                "limite": {"rateLimit": dict(LIMITE_PETICIONES)},
                "autenticacion": {
                    "forwardAuth": {
                        "address": f"http://{SERVICIO_AUTH}:{PUERTO_AUTH}/oauth2/auth",
                        "authRequestHeaders": ["Authorization"],
                        "trustForwardHeader": False,
                    }
                },
                "cabeceras": {
                    "headers": {
                        "stsSeconds": HSTS_SEGUNDOS,
                        "contentTypeNosniff": True,
                        "frameDeny": True,
                    }
                },
            },
        }
    }


class ErrorIntegracion(Exception):
    """No se puede generar la integración: falta la fase 3 o no hay nada que integrar."""


class ResultadoIntegracion(BaseModel):
    carpeta: str
    servicios: list[str]
    archivos: list[str] = []
    env_creado: bool
    variables_nuevas: list[str] = []
    con_eventos: bool = False
    realm: str = ""


_NOMBRE = TypeAdapter(NombreServicio)


def _motivo_invalido(s: ServicioGenerado) -> str | None:
    """Por qué un servicio de `sistema.json` no se puede poner en el Compose, o None si vale.

    Sus datos acaban en un shell, en una regla de Traefik y en rutas del Compose: se revalidan
    aquí porque el archivo puede haberse editado después de la fase 3.
    """
    try:
        _NOMBRE.validate_python(s.servicio)
        _NOMBRE.validate_python(s.base_datos)
    except ValidationError:
        return "el nombre del servicio y el de su base deben ser [a-z][a-z0-9_]"
    if s.servicio == NOMBRE_RESERVADO:
        return f"«{NOMBRE_RESERVADO}» es el nombre del gateway"
    if s.servicio == SERVICIO_RABBITMQ:
        return f"«{SERVICIO_RABBITMQ}» es el nombre del broker de eventos"
    if s.servicio == SERVICIO_KEYCLOAK:
        return f"«{SERVICIO_KEYCLOAK}» es el nombre del servidor de identidad"
    if s.carpeta != s.servicio:
        return "su carpeta no se llama como el servicio"
    if s.prefijo != f"/api/{s.servicio}":
        return "su prefijo no es /api/<servicio>"
    if not PUERTO_MINIMO <= s.puerto <= PUERTO_MAXIMO:
        return f"su puerto debe estar entre {PUERTO_MINIMO} y {PUERTO_MAXIMO}"
    return None


def _comprobar(servicios: Sequence[ServicioGenerado]) -> None:
    for s in servicios:
        motivo = _motivo_invalido(s)
        if motivo:
            raise ErrorIntegracion(
                f"El servicio {s.servicio!r} de {ARCHIVO_RESUMEN} no es válido: {motivo}."
            )
    for campo in ("servicio", "base_datos"):
        valores = [getattr(s, campo) for s in servicios]
        if len(set(valores)) != len(valores):
            raise ErrorIntegracion(f"{ARCHIVO_RESUMEN} tiene un {campo} repetido.")


def leer_servicios(carpeta: Path) -> list[ServicioGenerado]:
    """Los servicios completos del `sistema.json` de la fase 3, en su orden."""
    archivo = carpeta / ARCHIVO_RESUMEN
    if not archivo.is_file():
        raise ErrorIntegracion(
            f"Falta la fase 3: no hay {ARCHIVO_RESUMEN} en {carpeta}. Genera antes los servicios."
        )
    try:
        resultado = ResultadoSistema.model_validate_json(archivo.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ErrorIntegracion(f"{ARCHIVO_RESUMEN} no se puede leer: {error}") from error
    completos = [s for s in resultado.servicios if s.completo]
    if not completos:
        raise ErrorIntegracion(
            f"{ARCHIVO_RESUMEN} no tiene ningún servicio completo: revisa los errores de la fase 3."
        )
    _comprobar(completos)
    return completos


def _clave_nueva() -> str:
    return secrets.token_urlsafe(BYTES_CLAVE)


def construir_env(servicios: Sequence[ServicioGenerado], con_secretos: bool) -> str:
    """Las variables del Compose. Con secretos son contraseñas aleatorias; sin ellos, vacías."""

    def valor() -> str:
        return _clave_nueva() if con_secretos else ""

    lineas = ["# Contraseña de la base de cada servicio."]
    lineas += [f"{variable_clave_bd(s.servicio)}={valor()}" for s in servicios]
    lineas += [
        "",
        "# Secretos del validador de tokens del gateway (oauth2-proxy).",
        *[f"{variable}={valor()}" for variable in VARIABLES_GATEWAY],
        "",
        "# Keycloak del sistema: contraseña de «admin», la del usuario «prueba» del realm y el",
        "# puerto de su consola (solo en 127.0.0.1).",
        f"{VARIABLE_ADMIN_KEYCLOAK}={valor()}",
        f"{VARIABLE_CLAVE_PRUEBA}={valor()}",
        f"KEYCLOAK_PORT={PUERTO_KEYCLOAK_LOCAL}",
        "",
        "# Puertos del gateway en el equipo (solo escuchan en 127.0.0.1).",
        "GATEWAY_HTTP_PORT=8088",
        "GATEWAY_HTTPS_PORT=8443",
        "GATEWAY_DASHBOARD_PORT=8090",
    ]
    if usa_eventos(servicios):
        lineas += [
            "",
            f"# Event bus: contraseña del usuario «{USUARIO_RABBITMQ}» de RabbitMQ y puerto de su "
            "consola (solo en 127.0.0.1).",
            f"{VARIABLE_CLAVE_RABBITMQ}={valor()}",
            f"RABBITMQ_CONSOLA_PORT={PUERTO_CONSOLA_RABBITMQ_LOCAL}",
        ]
    return "\n".join(lineas) + "\n"


def _escribir_yaml(archivo: Path, contenido: dict[str, Any]) -> None:
    texto = yaml.safe_dump(contenido, sort_keys=False, allow_unicode=True)
    archivo.write_text(texto, encoding="utf-8")


def _crear_env(archivo: Path, texto: str) -> bool:
    """Crea el `.env` solo para su dueño y solo si no existe (atómico). False si ya estaba."""
    try:
        descriptor = os.open(archivo, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "w", encoding="utf-8") as destino:
        destino.write(texto)
    return True


def _completar_env(archivo: Path, servicios: Sequence[ServicioGenerado]) -> list[str]:
    """Añade al `.env` existente los secretos que aún no tiene (servicios nuevos, gateway)."""
    texto = archivo.read_text(encoding="utf-8")
    definidas = {linea.split("=", 1)[0].strip() for linea in texto.splitlines()}
    esperadas = [
        *[variable_clave_bd(s.servicio) for s in servicios],
        *VARIABLES_GATEWAY,
        VARIABLE_ADMIN_KEYCLOAK,
        VARIABLE_CLAVE_PRUEBA,
    ]
    if usa_eventos(servicios):
        esperadas.append(VARIABLE_CLAVE_RABBITMQ)
    faltan = [v for v in esperadas if v not in definidas]
    if faltan:
        separador = "" if texto.endswith("\n") or not texto else "\n"
        nuevas = "".join(f"{variable}={_clave_nueva()}\n" for variable in faltan)
        with archivo.open("a", encoding="utf-8") as destino:
            destino.write(separador + nuevas)
    return faltan


def _documento(carpeta: Path) -> str:
    """El nombre del documento del que salió el sistema, para el título del realm."""
    try:
        resultado = ResultadoSistema.model_validate_json(
            (carpeta / ARCHIVO_RESUMEN).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return ""
    return resultado.documento


def _escribir_archivos(
    carpeta: Path, servicios: Sequence[ServicioGenerado]
) -> ResultadoIntegracion:
    (carpeta / "traefik").mkdir(exist_ok=True)
    (carpeta / "keycloak").mkdir(exist_ok=True)
    realm = nombre_de_realm(carpeta.name)
    _escribir_yaml(carpeta / ARCHIVO_COMPOSE, construir_compose(servicios, realm))
    contenido_realm = construir_realm(carpeta.name, servicios, _documento(carpeta))
    (carpeta / ARCHIVO_REALM_LOCAL).write_text(
        json.dumps(contenido_realm, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    _escribir_yaml(carpeta / ARCHIVO_DINAMICO_LOCAL, construir_dinamico(servicios))
    (carpeta / ARCHIVO_ENV_EJEMPLO).write_text(
        construir_env(servicios, con_secretos=False), encoding="utf-8"
    )
    archivos = [
        ARCHIVO_COMPOSE,
        ARCHIVO_DINAMICO_LOCAL,
        ARCHIVO_REALM_LOCAL,
        ARCHIVO_ENV_EJEMPLO,
    ]
    env = carpeta / ARCHIVO_ENV
    env_creado = _crear_env(env, construir_env(servicios, con_secretos=True))
    if env_creado:
        archivos.append(ARCHIVO_ENV)
    return ResultadoIntegracion(
        carpeta=str(carpeta),
        servicios=[s.servicio for s in servicios],
        archivos=archivos,
        env_creado=env_creado,
        variables_nuevas=[] if env_creado else _completar_env(env, servicios),
        con_eventos=usa_eventos(servicios),
        realm=realm,
    )


def escribir_integracion(carpeta: Path) -> ResultadoIntegracion:
    """Escribe el Compose, la configuración de Traefik y las variables junto a los servicios.

    Un `.env` que ya existe no se reemplaza: las bases ya creadas en sus volúmenes dejarían de
    aceptar unas contraseñas nuevas. Solo se le añaden las de los servicios que le faltan.
    """
    servicios = leer_servicios(carpeta)
    try:
        return _escribir_archivos(carpeta, servicios)
    except OSError as error:
        raise ErrorIntegracion(f"no se puede escribir en {carpeta}: {error}") from error
