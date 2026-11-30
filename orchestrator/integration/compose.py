"""Compose con Traefik para los servicios de la fase 3.

Funciones puras que devuelven diccionarios, sin LLM: Traefik descubre los servicios con el
proveedor de archivos (`traefik/dynamic.yml`) y no con `docker.sock`, que el Gate 2 prohíbe montar.
"""

import os
import secrets
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, TypeAdapter, ValidationError

from orchestrator.architecture.modelo import NombreServicio
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema, ServicioGenerado

IMAGEN_TRAEFIK = "traefik:v3.8.0"
IMAGEN_POSTGRES = "postgres:16-alpine"

RED = "red"
ARCHIVO_DINAMICO = "/etc/traefik/dynamic.yml"
EMISOR_POR_DEFECTO = "http://host.docker.internal:8080/realms/framework"
PUERTO_POSTGRES = 5432

# Entradas de Traefik dentro del contenedor: puertos altos, así que no necesita capacidades.
PUERTO_HTTP = 8000
PUERTO_HTTPS = 8443
PUERTO_DASHBOARD = 8080

LIMITE_PETICIONES = {"average": 50, "burst": 100}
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


def variable_clave_bd(servicio: str) -> str:
    """Variable de `.env` con la contraseña de la base de un servicio."""
    return f"{servicio.upper()}_DB_PASSWORD"


def _volumen_bd(servicio: str) -> str:
    return f"{servicio}_db_data"


def _traefik() -> dict[str, Any]:
    return {
        "image": IMAGEN_TRAEFIK,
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
        "networks": [RED],
    }


def _prueba_de_puerto(puerto: int) -> list[str]:
    conexion = (
        f"require('net').connect({puerto},'127.0.0.1')"
        ".on('connect',()=>process.exit(0)).on('error',()=>process.exit(1))"
    )
    return ["CMD", "/nodejs/bin/node", "-e", conexion]


def _servicio(s: ServicioGenerado) -> dict[str, Any]:
    clave = variable_clave_bd(s.servicio)
    base = f"{s.servicio}-db"
    return {
        "build": {"context": f"./{s.carpeta}"},
        "image": f"{s.servicio}:dev",
        "environment": {
            "NODE_ENV": "production",
            "PORT": str(s.puerto),
            "DATABASE_URL": (
                f"postgresql://{s.servicio}:${{{clave}}}@{base}:{PUERTO_POSTGRES}/{s.base_datos}"
            ),
            "KEYCLOAK_ISSUER": f"${{KEYCLOAK_ISSUER:-{EMISOR_POR_DEFECTO}}}",
            "KEYCLOAK_AUDIENCE": f"{s.servicio}-api",
        },
        "extra_hosts": ["host.docker.internal:host-gateway"],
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
        "networks": [RED],
    }


def _base_de_datos(s: ServicioGenerado) -> dict[str, Any]:
    clave = variable_clave_bd(s.servicio)
    return {
        "image": IMAGEN_POSTGRES,
        "environment": {
            "POSTGRES_USER": s.servicio,
            "POSTGRES_PASSWORD": f"${{{clave}:?Falta {clave} en .env}}",
            "POSTGRES_DB": s.base_datos,
        },
        "volumes": [f"{_volumen_bd(s.servicio)}:/var/lib/postgresql/data"],
        "healthcheck": {
            "test": ["CMD", "pg_isready", "-U", s.servicio, "-d", s.base_datos],
            "interval": "10s",
            "timeout": "5s",
            "retries": 5,
        },
        # Sin cap_drop: el entrypoint de PostgreSQL necesita cambiar de usuario.
        "security_opt": list(_SIN_PRIVILEGIOS),
        "restart": _REINICIO,
        "networks": [RED],
    }


def construir_compose(servicios: Sequence[ServicioGenerado]) -> dict[str, Any]:
    """El `docker-compose.yml`: Traefik y, por cada servicio completo, él y su base."""
    completos = [s for s in servicios if s.completo]
    definiciones: dict[str, Any] = {"traefik": _traefik()}
    for s in completos:
        definiciones[s.servicio] = _servicio(s)
        definiciones[f"{s.servicio}-db"] = _base_de_datos(s)
    return {
        "services": definiciones,
        "networks": {RED: {}},
        "volumes": {_volumen_bd(s.servicio): {} for s in completos},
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
                    "middlewares": ["limite", "cabeceras"],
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
    lineas = ["# Contraseña de la base de cada servicio."]
    for s in servicios:
        clave = _clave_nueva() if con_secretos else ""
        lineas.append(f"{variable_clave_bd(s.servicio)}={clave}")
    lineas += [
        "",
        "# Emisor de Keycloak que valida los tokens (vacío: el Keycloak de desarrollo del equipo).",
        "KEYCLOAK_ISSUER=",
        "",
        "# Puertos del gateway en el equipo (solo escuchan en 127.0.0.1).",
        "GATEWAY_HTTP_PORT=8088",
        "GATEWAY_HTTPS_PORT=8443",
        "GATEWAY_DASHBOARD_PORT=8090",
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
    """Añade al `.env` existente la contraseña de los servicios que aún no la tienen."""
    texto = archivo.read_text(encoding="utf-8")
    definidas = {linea.split("=", 1)[0].strip() for linea in texto.splitlines()}
    faltan = [
        v for v in map(variable_clave_bd, (s.servicio for s in servicios)) if v not in definidas
    ]
    if faltan:
        separador = "" if texto.endswith("\n") or not texto else "\n"
        nuevas = "".join(f"{variable}={_clave_nueva()}\n" for variable in faltan)
        with archivo.open("a", encoding="utf-8") as destino:
            destino.write(separador + nuevas)
    return faltan


def _escribir_archivos(
    carpeta: Path, servicios: Sequence[ServicioGenerado]
) -> ResultadoIntegracion:
    (carpeta / "traefik").mkdir(exist_ok=True)
    _escribir_yaml(carpeta / ARCHIVO_COMPOSE, construir_compose(servicios))
    _escribir_yaml(carpeta / ARCHIVO_DINAMICO_LOCAL, construir_dinamico(servicios))
    (carpeta / ARCHIVO_ENV_EJEMPLO).write_text(
        construir_env(servicios, con_secretos=False), encoding="utf-8"
    )
    archivos = [ARCHIVO_COMPOSE, ARCHIVO_DINAMICO_LOCAL, ARCHIVO_ENV_EJEMPLO]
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
