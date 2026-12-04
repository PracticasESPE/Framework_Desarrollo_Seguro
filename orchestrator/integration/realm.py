"""Realm de Keycloak generado por sistema (fase 7, #86).

Cada sistema de la fase 3 recibe su propio realm, sin LLM, a partir de sus servicios: un cliente de
pruebas por servicio que pone en el token la audiencia `<servicio>-api` (la que exige cada
servicio y el gateway), roles de lectura y escritura por servicio y un usuario de prueba.

El archivo no lleva secretos: la contraseña del usuario es `${KEYCLOAK_PRUEBA_PASSWORD}`, que
Keycloak sustituye con la variable del contenedor al importar el realm. Por eso se puede revisar y
guardar como evidencia sin exponer nada.
"""

import re
from collections.abc import Sequence
from typing import Any

from orchestrator.generation.sistema import ServicioGenerado

USUARIO_PRUEBA = "prueba"
VARIABLE_CLAVE_PRUEBA = "KEYCLOAK_PRUEBA_PASSWORD"
# Tokens de acceso cortos: si uno se filtra, sirve poco tiempo (el mismo valor que el realm de
# desarrollo, keycloak/realm-framework.json).
VIDA_TOKEN_S = 300
POLITICA_CLAVES = "length(12) and notUsername and notEmail"
LARGO_MAXIMO_REALM = 60


def nombre_de_realm(carpeta: str) -> str:
    """`sistema-<carpeta>` con solo minúsculas, cifras y guiones: va en la URL del emisor."""
    limpio = re.sub(r"[^a-z0-9]+", "-", carpeta.lower()).strip("-") or "sin-nombre"
    return f"sistema-{limpio}"[:LARGO_MAXIMO_REALM].rstrip("-")


def cliente_de(servicio: str) -> str:
    """El cliente de pruebas del servicio, con el que se piden sus tokens."""
    return f"{servicio}-cli"


def audiencia_de(servicio: str) -> str:
    return f"{servicio}-api"


def _cliente(servicio: str) -> dict[str, Any]:
    """Cliente público solo para pedir tokens en local (usuario y contraseña). Un frontend real
    usaría el flujo de código con PKCE."""
    return {
        "clientId": cliente_de(servicio),
        "name": f"Cliente de pruebas del servicio {servicio}",
        "enabled": True,
        "protocol": "openid-connect",
        "publicClient": True,
        "standardFlowEnabled": False,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": True,
        "serviceAccountsEnabled": False,
        "protocolMappers": [
            {
                "name": f"audiencia-{audiencia_de(servicio)}",
                "protocol": "openid-connect",
                "protocolMapper": "oidc-audience-mapper",
                "consentRequired": False,
                "config": {
                    "included.custom.audience": audiencia_de(servicio),
                    "access.token.claim": "true",
                    "id.token.claim": "false",
                },
            }
        ],
    }


def _roles(servicio: str) -> list[dict[str, str]]:
    return [
        {"name": f"{servicio}-lectura", "description": f"Consultar los datos de {servicio}"},
        {"name": f"{servicio}-escritura", "description": f"Crear, cambiar y borrar en {servicio}"},
    ]


def construir_realm(
    carpeta: str, servicios: Sequence[ServicioGenerado], documento: str = ""
) -> dict[str, Any]:
    """El realm del sistema: el endurecimiento del de desarrollo y un cliente por servicio."""
    nombres = [s.servicio for s in servicios]
    titulo = re.sub(r"[\x00-\x1f\x7f]", " ", documento).strip()[:100]
    return {
        "realm": nombre_de_realm(carpeta),
        "displayName": f"Sistema generado: {titulo}" if titulo else "Sistema generado",
        "enabled": True,
        # HTTPS exigido salvo en direcciones locales; sin registro de usuarios desde la web.
        "sslRequired": "external",
        "registrationAllowed": False,
        "resetPasswordAllowed": False,
        "editUsernameAllowed": False,
        "rememberMe": False,
        "bruteForceProtected": True,
        "permanentLockout": False,
        "failureFactor": 5,
        "waitIncrementSeconds": 60,
        "maxFailureWaitSeconds": 900,
        "accessTokenLifespan": VIDA_TOKEN_S,
        "passwordPolicy": POLITICA_CLAVES,
        "roles": {"realm": [rol for nombre in nombres for rol in _roles(nombre)]},
        "clients": [_cliente(nombre) for nombre in nombres],
        "users": [
            {
                "username": USUARIO_PRUEBA,
                "enabled": True,
                "email": f"{USUARIO_PRUEBA}@sistema.local",
                "emailVerified": True,
                "firstName": "Usuario",
                "lastName": "de prueba",
                "credentials": [
                    {
                        "type": "password",
                        "value": f"${{{VARIABLE_CLAVE_PRUEBA}}}",
                        "temporary": False,
                    }
                ],
                "realmRoles": [rol["name"] for nombre in nombres for rol in _roles(nombre)],
            }
        ],
    }
