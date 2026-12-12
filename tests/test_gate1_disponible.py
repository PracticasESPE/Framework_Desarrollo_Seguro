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


@pytest.mark.parametrize("disponible", [True, False])
def test_la_lista_de_fases_dice_si_el_gate1_corre_aqui(entorno, monkeypatch, disponible):
    monkeypatch.setitem(api.app.dependency_overrides, api.gate1_disponible_aqui, lambda: disponible)
    fases = entorno["cliente"].get("/fases").json()
    por_numero = {f["numero"]: f["disponible_aqui"] for f in fases}
    assert por_numero[4] is disponible
    assert all(por_numero[n] for n in por_numero if n != 4)


def test_no_se_lanza_el_gate1_donde_no_puede_correr(entorno, monkeypatch):
    cliente: TestClient = entorno["cliente"]
    monkeypatch.setitem(api.app.dependency_overrides, api.gate1_disponible_aqui, lambda: False)
    respuesta = cliente.post("/ejecuciones", json={"documento": entorno["documento"].id, "fase": 4})
    assert respuesta.status_code == 409
    detalle = respuesta.json()["detail"]
    assert "Docker" in detalle and "contenedor" in detalle
    assert cliente.get("/ejecuciones").json() == []
