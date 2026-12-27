"""Pide el token de pruebas a Keycloak y reintenta si el usuario está bloqueado un momento.

Sin dependencias de Schemathesis, para poder probarlo aparte. El realm generado bloquea al usuario
de pruebas durante 60 s (waitIncrementSeconds) cuando su protección contra fuerza bruta se
dispara, y varios contenedores pidiendo su token a la vez pueden dispararla. Un token que no llega
deja operaciones sin probar: por eso se reintenta, esperando más que ese bloqueo.
"""

import os
import time

# Entre un intento y el siguiente. Suman 75 s: más que el bloqueo de 60 s.
ESPERAS_S = (5, 25, 45)
ESPERA_PETICION_S = 10


def pedir_token(post, esperar=time.sleep) -> str:
    """`post` es requests.post (o un doble en las pruebas); `esperar`, time.sleep."""
    datos = {
        "grant_type": "password",
        "client_id": os.environ["FW_CLIENT_ID"],
        "username": os.environ["FW_USUARIO"],
        "password": os.environ["FW_CLAVE"],
    }
    for espera in (*ESPERAS_S, None):
        respuesta = post(os.environ["FW_TOKEN_URL"], data=datos, timeout=ESPERA_PETICION_S)
        if respuesta.status_code == 200:
            return respuesta.json()["access_token"]
        if espera is None:
            break
        esperar(espera)
    # Solo el estado y el comienzo de la respuesta de Keycloak (su motivo), nunca lo enviado.
    raise RuntimeError(
        f"Keycloak respondió {respuesta.status_code} al pedir el token: {respuesta.text[:200]}"
    )
