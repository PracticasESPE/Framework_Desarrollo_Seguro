"""Token de Keycloak para Schemathesis (fase 9, pruebas de contrato).

Schemathesis carga este módulo con SCHEMATHESIS_HOOKS=auth_keycloak. Pide el token al cliente de
pruebas del servicio y lo renueva antes de que venza: el realm generado los emite de 5 minutos y un
fuzzing dura más. Solo lee variables de entorno, así que ninguna contraseña viaja en la línea de
comandos ni queda en un archivo:

  FW_TOKEN_URL   dirección del endpoint /protocol/openid-connect/token del realm
  FW_CLIENT_ID   cliente de pruebas del servicio (<servicio>-cli)
  FW_USUARIO     usuario de pruebas
  FW_CLAVE       su contraseña

La petición y sus reintentos están en token_keycloak.py.
"""

import requests
import schemathesis
from token_keycloak import pedir_token

# Menos que la vida del token (300 s) para no mandar nunca uno que ya venció.
RENOVAR_CADA_S = 240


@schemathesis.auth(refresh_interval=RENOVAR_CADA_S)
class TokenKeycloak:
    def get(self, case: schemathesis.Case, ctx: schemathesis.AuthContext) -> str:
        return pedir_token(requests.post)

    def set(self, case: schemathesis.Case, data: str, ctx: schemathesis.AuthContext) -> None:
        case.headers = case.headers or {}
        case.headers["Authorization"] = f"Bearer {data}"
