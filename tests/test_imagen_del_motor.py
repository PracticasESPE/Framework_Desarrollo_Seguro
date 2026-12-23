"""La imagen del motor trae las herramientas de los Gates, con las versiones de los scripts."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
DOCKERFILE = (RAIZ / "Dockerfile").read_text(encoding="utf-8")


def _fijada(script: str, variable: str) -> str:
    texto = (RAIZ / "scripts" / script).read_text(encoding="utf-8")
    return re.search(rf"^{variable}=(\S+)", texto, flags=re.M).group(1)


@pytest.mark.parametrize(
    ("script", "variable"),
    [
        ("gate1-servicios.sh", "GITLEAKS"),
        ("gate1-servicios.sh", "TRIVY_IMG"),
        ("gate1-servicios.sh", "HADOLINT"),
        ("gate2.sh", "CONFTEST_IMG"),
    ],
)
def test_cada_binario_sale_de_la_misma_imagen_que_usan_los_scripts(script, variable):
    assert f"FROM {_fijada(script, variable)}@sha256:" in DOCKERFILE


def test_semgrep_se_instala_en_la_misma_version():
    version = _fijada("gate1-servicios.sh", "SEMGREP").rsplit(":", 1)[1]
    assert f"semgrep=={version}" in DOCKERFILE


@pytest.mark.parametrize("carpeta", ["scripts", "semgrep_rules", "eslint", "spectral"])
def test_la_imagen_lleva_lo_que_leen_los_gates(carpeta):
    ignorados = (RAIZ / "Dockerfile.dockerignore").read_text(encoding="utf-8")
    assert f"!{carpeta}/**" in ignorados


def test_la_imagen_activa_los_gates_sin_docker():
    assert "GATES_NATIVOS=1" in DOCKERFILE


def test_la_cache_de_trivy_queda_en_el_volumen_de_cache():
    assert "DIR_CACHE_TRIVY=/app/.cache/trivy" in DOCKERFILE


def test_el_motor_no_monta_el_socket_de_docker():
    compose = (RAIZ / "docker-compose.yml").read_text(encoding="utf-8")
    assert "docker.sock" not in compose
