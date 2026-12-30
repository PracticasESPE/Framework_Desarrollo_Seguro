"""Informe de evidencia de un documento desde la API: generar, ver y descargar.

Las fases 1 a 3 corren con el LLM simulado. Neo4j se simula caído o se reemplaza el registro: la
matriz real la cubre tests/test_matriz.py.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

import orchestrator.informe_documento as modulo
from orchestrator.gates.revision import HallazgoServicio, ResultadoGate1, ServicioRevisado
from orchestrator.knowledge import ErrorGrafo
from orchestrator.report.metricas import gates_del_documento
from orchestrator.report.pdf import ErrorPdf
from orchestrator.resultados_fases import ResultadoGate2
from tests.test_ejecuciones_fase3 import _fase_1_y_2, _lanzar
from tests.test_ejecuciones_fase3 import entorno as entorno  # fixture compartida


@pytest.fixture(autouse=True)
def sin_neo4j_ni_pango(monkeypatch):
    def sin_grafo(*_):
        raise ErrorGrafo("no responde bolt://secreto:7687")

    def sin_pdf(*_):
        raise ErrorPdf("sin Pango")

    monkeypatch.setattr(modulo, "conectar", sin_grafo)
    monkeypatch.setattr(modulo, "generar_pdf", sin_pdf)


def _url(entorno) -> str:
    return f"/documentos/{entorno['documento'].id}/informe"


def _con_intentos(entorno) -> None:
    """Una arquitectura guardada cualquiera: aquí solo importa que exista."""
    origen = Path("evaluation/resultados/sprint4/fases_1_4/03_citas_medicas")
    destino = entorno["arquitectura"] / f"{entorno['documento'].id}.intentos.json"
    destino.write_bytes((origen / "requisitos-docx.intentos.json").read_bytes())


def _generar(entorno) -> dict:
    respuesta = entorno["cliente"].post(_url(entorno))
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


def _ultima(entorno) -> Path:
    return next(p for p in entorno["servicios"].iterdir() if (p / "sistema.json").is_file())


def test_sin_la_fase_3_no_hay_informe(entorno):
    respuesta = entorno["cliente"].post(_url(entorno))
    assert respuesta.status_code == 404
    assert "Falta la fase 3" in respuesta.json()["detail"]


def test_sin_neo4j_ni_pango_sale_el_informe_y_dice_que_le_falta(entorno):
    _fase_1_y_2(entorno)
    _con_intentos(entorno)
    _lanzar(entorno)
    assert entorno["cliente"].get(_url(entorno)).status_code == 404

    resumen = _generar(entorno)
    assert resumen["matriz"] is None
    assert resumen["formatos"] == ["html", "json"]
    avisos = " ".join(resumen["avisos"])
    assert "Neo4j no está disponible" in avisos and "Pango" in avisos
    assert "secreto" not in avisos  # la dirección de la base no sale del motor
    assert resumen["metricas"]["seguridad"]["gates"] == []
    assert entorno["cliente"].get(_url(entorno)).json() == resumen


def test_se_descarga_como_adjunto_y_solo_lo_que_existe(entorno):
    _fase_1_y_2(entorno)
    _lanzar(entorno)
    _generar(entorno)
    descarga = f"{_url(entorno)}/descarga"
    html = entorno["cliente"].get(descarga, params={"formato": "html"})
    assert html.status_code == 200 and "Informe de evidencia" in html.text
    assert html.headers["content-disposition"].startswith("attachment")
    assert entorno["cliente"].get(descarga, params={"formato": "pdf"}).status_code == 404
    assert entorno["cliente"].get(descarga, params={"formato": "../x"}).status_code == 422


def test_sin_intentos_guardados_lo_dice(entorno):
    _fase_1_y_2(entorno)
    _lanzar(entorno)
    assert "faltan los requisitos" in _generar(entorno)["avisos"][0]


def test_queda_desactualizado_si_cambia_una_fase(entorno):
    _fase_1_y_2(entorno)
    _lanzar(entorno)
    assert _generar(entorno)["vigente"] is True
    despues = time.time() + 5
    os.utime(_ultima(entorno) / "sistema.json", (despues, despues))
    assert entorno["cliente"].get(_url(entorno)).json()["vigente"] is False


def _gate1(herramientas: dict) -> ResultadoGate1:
    servicio = ServicioRevisado(
        servicio="pedidos", aprobado=True, justificacion="", compila=True, herramientas=herramientas
    )
    return ResultadoGate1(documento="d", carpeta="c", servicios=[servicio])


def test_gates_de_un_documento():
    alta = HallazgoServicio(regla="r", severidad="alta", mensaje="m")
    gate2 = ResultadoGate2(
        documento="d",
        carpeta="c",
        aprobado=False,
        justificacion="falta TLS",
        criterios=[],
        bloqueantes=["TLS"],
        advertencias=[],
        contratos=[],
        omitidos=[],
        segundos=1,
    )
    primero, segundo = gates_del_documento(_gate1({"eslint": [alta]}), gate2)
    assert primero.hallazgos["alta"] == 1
    # El Gate 2 guarda criterios, no severidades: no se puede decir «cero hallazgos».
    assert (segundo.aprobado, segundo.hallazgos) == (False, None)


def test_una_herramienta_sin_resultado_deja_el_conteo_sin_datos():
    (gate,) = gates_del_documento(_gate1({"eslint": [], "trivy": "no dio resultado"}), None)
    assert gate.hallazgos is None
