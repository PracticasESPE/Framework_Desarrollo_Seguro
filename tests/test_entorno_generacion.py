"""El código que genera el LLM se compila y se prueba con npm, tsc y jest: ese proceso no debe
heredar las claves, contraseñas y tokens del motor.
"""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from orchestrator.generation.logica import _ejecutar, entorno_de_compilacion

SECRETOS = {
    "GROQ_API_KEY": "gsk-secreta",
    "ANTHROPIC_API_KEY": "sk-secreta",
    "NEO4J_PASSWORD": "neo-secreta",
    "TELEGRAM_BOT_TOKEN": "123:token",
    "KEYCLOAK_ADMIN_PASSWORD": "kc-secreta",
    "GITHUB_TOKEN": "ghp-secreto",
    "AWS_SECRET_ACCESS_KEY": "aws-secreta",
    "RABBITMQ_PASSWORD": "rabbit-secreta",
    "OLLAMA_HOST": "http://interno:11434",
    "DIRECTORIO_SALIDA": "/datos/salida",
}
NECESARIAS = {
    "PATH": "/usr/bin",
    "HOME": "/home/framework",
    "SystemRoot": r"C:\Windows",
    "TEMP": "/tmp",
    "HTTPS_PROXY": "http://proxy:3128",
    "NODE_EXTRA_CA_CERTS": "/etc/ca.pem",
    "npm_config_registry": "https://registro.interno/",
    "LC_ALL": "C.UTF-8",
}


def test_el_entorno_de_compilacion_no_hereda_secretos_ni_configuracion_del_motor():
    entorno = entorno_de_compilacion({**SECRETOS, **NECESARIAS})
    assert not set(SECRETOS) & set(entorno)
    assert "secreta" not in " ".join(entorno.values())


def test_el_entorno_de_compilacion_conserva_lo_que_npm_y_jest_necesitan():
    entorno = entorno_de_compilacion({**SECRETOS, **NECESARIAS})
    assert NECESARIAS.items() <= entorno.items()
    assert entorno["DATABASE_URL"].startswith("postgresql://compilar:")


@pytest.mark.parametrize(
    "variable",
    ["NPM_CONFIG__AUTHTOKEN", "npm_config_//registry.npmjs.org/:_authToken", "PRISMA_KEY"],
)
def test_aunque_el_prefijo_sea_de_npm_un_token_no_pasa(variable):
    assert variable not in entorno_de_compilacion({variable: "secreto", "PATH": "/usr/bin"})


def test_el_proceso_que_compila_recibe_el_entorno_filtrado(monkeypatch):
    """Lo que el subproceso ve de verdad, no lo que la función prometía."""
    python = shutil.which(sys.executable) or shutil.which("python")
    if python is None:
        pytest.skip("no se encontró python en el PATH")
    for nombre, valor in SECRETOS.items():
        monkeypatch.setenv(nombre, valor)
    resultado = _ejecutar(
        [python, "-c", "import os, json; print(json.dumps(sorted(os.environ)))"],
        carpeta=__import__("pathlib").Path.cwd(),
        tiempo_s=60,
    )
    visibles = {nombre.upper() for nombre in json.loads(resultado.stdout)}
    assert not {nombre.upper() for nombre in SECRETOS} & visibles
    assert "PATH" in visibles
