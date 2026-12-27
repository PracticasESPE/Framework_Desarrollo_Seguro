"""Fase 4 desde la API: el Gate 1 sobre los servicios de la fase 3, con progreso por SSE.

El script del Gate 1 (Docker) y OPA se simulan: aquí se prueba lo que hace el motor con su salida
(el avance por servicio, el resultado, el estado del documento y la cancelación). El script real
lo cubren tests/test_gate1_servicios.py y la ejecución con un documento.
"""

from __future__ import annotations

import functools
import json
import time
from pathlib import Path

import pytest

import orchestrator.api as api
from orchestrator.ejecuciones import trabajo_fase4
from orchestrator.gates.revision import ARCHIVO_GATE1, HERRAMIENTAS
from tests.test_ejecuciones import eventos
from tests.test_ejecuciones_fase3 import _fase_1_y_2, _lanzar
from tests.test_ejecuciones_fase3 import entorno as entorno  # fixture compartida
from tests.test_fases_1_4 import _resultado, _sarif

SERVICIOS = ("usuarios", "pedidos", "notificaciones")


def _simular_gate1(entorno, monkeypatch, codigo: int = 1, lento: bool = False):
    """El script escribe los SARIF de cada servicio y OPA rechaza `notificaciones`."""
    salida = entorno["servicios"].parent / "salida"
    llamadas: list[Path] = []

    def correr(carpeta, al_linea, comprobar):
        llamadas.append(carpeta)
        al_linea("=== Preparación: imágenes de las herramientas y ESLint del framework ===")
        al_linea("::notice::Descargando semgrep (primera vez en esta máquina)")
        al_linea("::warning::Reintento 1 de 2 para: docker pull semgrep")
        for servicio in SERVICIOS:
            al_linea(f"################ {servicio} ({carpeta.as_posix()}/{servicio}) ###########")
            al_linea(f"=== {servicio} 1/7 tsc --noEmit ===")
            al_linea(f"=== {servicio} 2/7 ESLint + eslint-plugin-security ===")
            destino = salida / "security" / "sarif" / "servicios" / servicio
            destino.mkdir(parents=True, exist_ok=True)
            for herramienta in HERRAMIENTAS:
                contenido = _sarif()
                if (servicio, herramienta) == ("notificaciones", "eslint"):
                    contenido = _sarif(_resultado("no-unused-vars", "error", "src/n.ts", 9))
                (destino / f"{herramienta}.sarif").write_text(json.dumps(contenido), "utf-8")
            (destino / "compilacion.txt").write_text("ok", encoding="utf-8")
        while lento:  # no termina solo: la prueba pide cancelar
            comprobar()
            time.sleep(0.05)
        return codigo

    def decidir(sarif, carpeta_salida):
        for servicio in SERVICIOS:
            aprobado = servicio != "notificaciones"
            decision = {
                "aprobado": aprobado,
                "justificacion": "Gate 1 aprobado" if aprobado else "Gate 1 rechazado",
                "bloqueantes": [] if aprobado else [{"motivo": "ESLint: 1 error"}],
            }
            destino = carpeta_salida / "gates" / "servicios" / servicio
            destino.mkdir(parents=True, exist_ok=True)
            (destino / "gate1.json").write_text(json.dumps({"decision": decision}), "utf-8")
        return []

    # Estas pruebas simulan el script: no dependen de que esta máquina tenga Docker.
    monkeypatch.setitem(api.app.dependency_overrides, api.gate1_disponible_aqui, lambda: True)
    monkeypatch.setattr(
        api,
        "trabajo_fase4",
        functools.partial(trabajo_fase4, correr=correr, decidir=decidir, salida=salida),
    )
    return llamadas


def _lanzar_fase_4(entorno) -> tuple[str, list[dict]]:
    respuesta = entorno["cliente"].post(
        "/ejecuciones", json={"documento": entorno["documento"].id, "fase": 4}
    )
    assert respuesta.status_code == 201, respuesta.text
    id_ejecucion = respuesta.json()["id"]
    return id_ejecucion, eventos(entorno["cliente"], id_ejecucion)


def _estado(entorno) -> dict:
    return entorno["cliente"].get(f"/documentos/{entorno['documento'].id}/estado").json()


def test_sin_la_fase_3_no_se_pasa_el_gate_1(entorno):
    _fase_1_y_2(entorno)
    respuesta = entorno["cliente"].post(
        "/ejecuciones", json={"documento": entorno["documento"].id, "fase": 4}
    )
    assert respuesta.status_code == 409
    assert "Falta la fase 3" in respuesta.json()["detail"]


def test_el_gate_1_publica_el_avance_y_el_resultado_por_servicio(entorno, monkeypatch):
    _fase_1_y_2(entorno)
    _lanzar(entorno)
    llamadas = _simular_gate1(entorno, monkeypatch)

    id_ejecucion, lista = _lanzar_fase_4(entorno)

    assert lista[0] == lista[0] | {"tipo": "fase", "fase": 4, "estado": "en_curso"}
    assert lista[-1]["tipo"] == "fin" and lista[-1]["estado"] == "completada"
    avances = [e["mensaje"] for e in lista if e["tipo"] == "avance"]
    assert avances[0].startswith("Se analizan 3 servicios de ")
    assert "Preparando las herramientas (imágenes de Docker y ESLint del framework)" in avances
    assert "Descargando semgrep (primera vez en esta máquina)" in avances
    assert "Reintento 1 de 2 para: docker pull semgrep" in avances
    assert "pedidos (2/3): tsc --noEmit" in avances
    progresos = [e["progreso"] for e in lista if e.get("progreso") is not None]
    assert progresos == sorted(progresos) and progresos[-1] == 1.0

    resultado = next(e for e in lista if e["tipo"] == "resultado")
    assert resultado["mensaje"] == "2 de 3 servicios aprobados"
    gate1 = resultado["gate1"]
    assert gate1["aprobados"] == 2 and gate1["carpeta"] == llamadas[0].name
    assert [s["servicio"] for s in gate1["servicios"]] == list(SERVICIOS)
    notificaciones = gate1["servicios"][2]
    assert notificaciones["aprobado"] is False and notificaciones["compila"] is True
    assert notificaciones["bloqueantes"] == ["ESLint: 1 error"]
    assert notificaciones["hallazgos"] == 1
    (hallazgo,) = notificaciones["herramientas"]["eslint"]
    assert hallazgo["regla"] == "no-unused-vars" and hallazgo["linea"] == 9
    assert gate1["servicios"][0]["hallazgos"] == 0

    detalle = entorno["cliente"].get(f"/ejecuciones/{id_ejecucion}").json()
    assert detalle["gate1"]["aprobados"] == 2
    fase4 = next(f for f in detalle["fases"] if f["numero"] == 4)
    assert fase4["estado"] == "completada"
    assert (entorno["servicios"] / gate1["carpeta"] / ARCHIVO_GATE1).is_file()


def test_el_estado_del_documento_incluye_el_gate_1_guardado(entorno, monkeypatch):
    _fase_1_y_2(entorno)
    _lanzar(entorno)
    fase4 = {f["fase"]: f for f in _estado(entorno)["fases"]}[4]
    assert (fase4["estado"], fase4["detalle"]) == ("pendiente", None)

    _simular_gate1(entorno, monkeypatch)
    _lanzar_fase_4(entorno)
    estado = _estado(entorno)
    fase4 = {f["fase"]: f for f in estado["fases"]}[4]
    assert (fase4["estado"], fase4["detalle"]) == ("con_hallazgos", "2 de 3 servicios aprobados")
    assert estado["gate1"]["aprobados"] == 2
    assert "/" not in estado["gate1"]["carpeta"] and "\\" not in estado["gate1"]["carpeta"]


def test_generar_de_nuevo_los_servicios_deja_el_gate_1_pendiente(entorno, monkeypatch):
    _fase_1_y_2(entorno)
    _lanzar(entorno)
    _simular_gate1(entorno, monkeypatch)
    _lanzar_fase_4(entorno)
    time.sleep(1.1)  # cada generación usa una carpeta con la fecha en segundos
    _lanzar(entorno)

    estado = _estado(entorno)
    assert {f["fase"]: f["estado"] for f in estado["fases"]}[4] == "pendiente"
    assert estado["gate1"] is None


def test_si_el_script_no_puede_ejecutarse_la_fase_falla_con_el_motivo(entorno, monkeypatch):
    _fase_1_y_2(entorno)
    _lanzar(entorno)

    def correr(carpeta, al_linea, comprobar):
        al_linea("::error::Docker no responde: el Gate 1 necesita Docker para Semgrep")
        return 2

    monkeypatch.setattr(api, "trabajo_fase4", functools.partial(trabajo_fase4, correr=correr))
    _, lista = _lanzar_fase_4(entorno)

    assert [(e["tipo"], e["estado"]) for e in lista[-2:]] == [
        ("fase", "fallida"),
        ("fin", "fallida"),
    ]
    assert "Docker no responde" in lista[-1]["mensaje"]
    assert {f["fase"]: f["estado"] for f in _estado(entorno)["fases"]}[4] == "pendiente"


def test_cancelar_detiene_el_gate_1(entorno, monkeypatch):
    _fase_1_y_2(entorno)
    _lanzar(entorno)
    _simular_gate1(entorno, monkeypatch, lento=True)

    respuesta = entorno["cliente"].post(
        "/ejecuciones", json={"documento": entorno["documento"].id, "fase": 4}
    )
    id_ejecucion = respuesta.json()["id"]
    assert entorno["cliente"].post(f"/ejecuciones/{id_ejecucion}/cancelar").status_code == 202
    lista = eventos(entorno["cliente"], id_ejecucion)

    assert lista[-1]["estado"] == "cancelada"
    assert not any(e["tipo"] == "resultado" for e in lista)


@pytest.mark.parametrize("fase", [0, 9, 10])
def test_el_motor_no_lanza_fases_que_no_tiene(entorno, fase):
    respuesta = entorno["cliente"].post(
        "/ejecuciones", json={"documento": entorno["documento"].id, "fase": fase}
    )
    assert respuesta.status_code == 422
