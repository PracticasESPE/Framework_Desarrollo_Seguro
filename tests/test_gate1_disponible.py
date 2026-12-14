"""El Gate 1 necesita Docker y los scripts del repositorio: dentro del contenedor del motor no
existen, y el panel debe decirlo en lugar de dejar lanzar una fase que no puede correr."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import orchestrator.api as api
from orchestrator.gates import ejecucion
from tests.test_ejecuciones_fase3 import entorno as entorno  # fixture compartida


def test_el_gate1_no_esta_disponible_sin_el_script_o_sin_docker(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    (tmp_path / ejecucion.SCRIPT).write_text("#!/bin/sh", encoding="utf-8")
    monkeypatch.setattr(ejecucion.shutil, "which", lambda programa: "/usr/bin/docker")
    assert ejecucion.gate1_disponible(tmp_path) is True

    monkeypatch.setattr(ejecucion.shutil, "which", lambda programa: None)
    assert ejecucion.gate1_disponible(tmp_path) is False  # sin Docker

    monkeypatch.setattr(ejecucion.shutil, "which", lambda programa: "/usr/bin/docker")
    assert ejecucion.gate1_disponible(tmp_path / "otra-carpeta") is False  # sin el script


@pytest.mark.parametrize(("gate1", "gate2"), [(True, False), (False, True)])
def test_la_lista_de_fases_dice_que_gates_corren_aqui(entorno, monkeypatch, gate1, gate2):
    """Se fijan los dos gates: que el resultado no dependa de tener Docker o Spectral instalados."""
    monkeypatch.setitem(api.app.dependency_overrides, api.gate1_disponible_aqui, lambda: gate1)
    monkeypatch.setitem(api.app.dependency_overrides, api.gate2_disponible_aqui, lambda: gate2)
    fases = entorno["cliente"].get("/fases").json()
    por_numero = {f["numero"]: f["disponible_aqui"] for f in fases}
    assert por_numero[4] is gate1
    assert por_numero[8] is gate2
    assert all(por_numero[n] for n in por_numero if n not in (4, 8))


def test_no_se_lanza_el_gate1_donde_no_puede_correr(entorno, monkeypatch):
    cliente: TestClient = entorno["cliente"]
    monkeypatch.setitem(api.app.dependency_overrides, api.gate1_disponible_aqui, lambda: False)
    respuesta = cliente.post("/ejecuciones", json={"documento": entorno["documento"].id, "fase": 4})
    assert respuesta.status_code == 409
    detalle = respuesta.json()["detail"]
    assert "Docker" in detalle and "contenedor" in detalle
    assert cliente.get("/ejecuciones").json() == []
