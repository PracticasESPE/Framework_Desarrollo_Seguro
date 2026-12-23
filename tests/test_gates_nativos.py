"""Los Gates sin Docker: dentro de la imagen del motor las herramientas vienen instaladas.

`GATES_NATIVOS=1` lo activa. Sin la variable, todo sigue como en el host: con `docker run`.
"""

from __future__ import annotations

import pytest

from orchestrator.gates import ejecucion

DEL_GATE1 = {"semgrep", "gitleaks", "trivy", "hadolint"}


@pytest.fixture
def raiz(tmp_path):
    for archivo in (ejecucion.SCRIPT, ejecucion.SCRIPT_GATE2, ejecucion.SPECTRAL):
        (tmp_path / archivo).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / archivo).write_text("#!/bin/sh", encoding="utf-8")
    return tmp_path


def _en_el_path(monkeypatch, programas: set[str]) -> None:
    monkeypatch.setattr(
        ejecucion.shutil, "which", lambda p: f"/usr/bin/{p}" if p in programas else None
    )


def test_el_gate1_corre_sin_docker_si_estan_sus_herramientas(raiz, monkeypatch):
    monkeypatch.setenv("GATES_NATIVOS", "1")
    _en_el_path(monkeypatch, DEL_GATE1)

    assert ejecucion.gate1_disponible(raiz) is True


@pytest.mark.parametrize("falta", sorted(DEL_GATE1))
def test_el_gate1_no_corre_si_falta_una_herramienta(raiz, monkeypatch, falta):
    monkeypatch.setenv("GATES_NATIVOS", "1")
    _en_el_path(monkeypatch, DEL_GATE1 - {falta})

    assert ejecucion.gate1_disponible(raiz) is False


def test_sin_el_modo_nativo_tener_las_herramientas_no_basta(raiz, monkeypatch):
    monkeypatch.delenv("GATES_NATIVOS", raising=False)
    _en_el_path(monkeypatch, DEL_GATE1)

    assert ejecucion.gate1_disponible(raiz) is False


def test_el_gate2_corre_sin_docker_si_esta_conftest(raiz, monkeypatch):
    monkeypatch.setenv("GATES_NATIVOS", "1")
    _en_el_path(monkeypatch, {"conftest", "node", "npm"})

    assert ejecucion.gate2_disponible(raiz) is True


@pytest.mark.parametrize("falta", ["conftest", "node", "npm"])
def test_el_gate2_no_corre_si_falta_una_herramienta(raiz, monkeypatch, falta):
    monkeypatch.setenv("GATES_NATIVOS", "1")
    _en_el_path(monkeypatch, {"conftest", "node", "npm"} - {falta})

    assert ejecucion.gate2_disponible(raiz) is False


@pytest.fixture
def entornos(monkeypatch) -> list[dict[str, str]]:
    """El entorno con el que se lanzaría cada script, sin lanzarlo."""
    capturados: list[dict[str, str]] = []

    def falso(script, carpeta, al_linea, comprobar_cancelacion, raiz, entorno):
        capturados.append(entorno)
        return 0

    monkeypatch.setattr(ejecucion, "_correr", falso)
    monkeypatch.setenv("GROQ_API_KEY", "clave-falsa")
    monkeypatch.setenv("NEO4J_PASSWORD", "contrasena-falsa")
    monkeypatch.setenv("DIR_CACHE_TRIVY", "/cache/trivy")
    return capturados


def _lanzar(gate: int, carpeta) -> None:
    correr = ejecucion.correr_gate1_servicios if gate == 1 else ejecucion.correr_gate2
    correr(carpeta, lambda linea: None, lambda: None, carpeta)


@pytest.mark.parametrize("gate", [1, 2])
def test_en_modo_nativo_el_script_no_recibe_los_secretos_del_motor(
    tmp_path, monkeypatch, entornos, gate
):
    monkeypatch.setenv("GATES_NATIVOS", "1")

    _lanzar(gate, tmp_path)

    (entorno,) = entornos
    assert not {"GROQ_API_KEY", "NEO4J_PASSWORD"} & entorno.keys()
    assert entorno["GATES_NATIVOS"] == "1"
    assert entorno["DIR_CACHE_TRIVY"] == "/cache/trivy"
    assert "PATH" in {nombre.upper() for nombre in entorno}


@pytest.mark.parametrize("gate", [1, 2])
def test_en_el_host_el_entorno_del_script_no_cambia(tmp_path, monkeypatch, entornos, gate):
    monkeypatch.delenv("GATES_NATIVOS", raising=False)

    _lanzar(gate, tmp_path)

    (entorno,) = entornos
    assert entorno["GROQ_API_KEY"] == "clave-falsa"
