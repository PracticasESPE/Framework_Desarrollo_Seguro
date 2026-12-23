"""GET /documentos/{id}/estado: qué fases se completaron con un documento y cuáles faltan.

Se lee del disco; el LLM se simula como en test_ejecuciones_fase3.
"""

from __future__ import annotations

from tests.test_ejecuciones_fase3 import _fase_1_y_2, _lanzar
from tests.test_ejecuciones_fase3 import entorno as entorno  # fixture compartida
from tests.test_sistema_fase3 import LLMSimulado


def _estado(entorno) -> dict:
    respuesta = entorno["cliente"].get(f"/documentos/{entorno['documento'].id}/estado")
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


def _por_fase(estado: dict) -> dict[int, tuple[str, str | None]]:
    return {f["fase"]: (f["estado"], f["detalle"]) for f in estado["fases"]}


def test_un_documento_recien_cargado_tiene_todo_pendiente(entorno):
    estado = _estado(entorno)
    assert _por_fase(estado) == {
        1: ("pendiente", None),
        2: ("pendiente", None),
        3: ("pendiente", None),
        4: ("pendiente", None),
        5: ("pendiente", None),
        6: ("pendiente", None),
        7: ("pendiente", None),
        8: ("pendiente", None),
    }
    assert estado["servicios"] is None and estado["gate1"] is None


def test_con_las_fases_1_y_2_en_disco_falta_la_3(entorno):
    _fase_1_y_2(entorno)
    estado = _estado(entorno)
    assert _por_fase(estado) == {
        1: ("completada", "4 requisitos"),
        2: ("completada", "3 servicios"),
        3: ("pendiente", None),
        4: ("pendiente", None),
        5: ("pendiente", None),
        6: ("pendiente", None),
        7: ("pendiente", None),
        8: ("pendiente", None),
    }


def test_con_la_fase_3_completa_devuelve_el_resumen_sin_rutas_de_la_maquina(entorno):
    _fase_1_y_2(entorno)
    _lanzar(entorno)
    estado = _estado(entorno)
    assert _por_fase(estado)[3] == ("completada", "3 de 3 servicios")
    servicios = estado["servicios"]
    assert servicios["completos"] == 3
    assert servicios["carpeta"].startswith(f"{entorno['documento'].id}-")
    assert "/" not in servicios["carpeta"] and "\\" not in servicios["carpeta"]


def test_un_servicio_sin_terminar_deja_la_fase_3_incompleta(entorno):
    _fase_1_y_2(entorno)
    entorno["estado"]["llm"] = LLMSimulado(falla_en="pedidos")
    _lanzar(entorno)
    estado = _estado(entorno)
    assert _por_fase(estado)[3] == ("incompleta", "2 de 3 servicios")
    assert estado["servicios"]["completos"] == 2


def test_un_modelo_guardado_que_no_valida_cuenta_como_pendiente(entorno):
    _fase_1_y_2(entorno)
    for archivo in entorno["requisitos"].glob("*.modelo_requisitos.json"):
        archivo.write_text("{no es json", encoding="utf-8")
    assert _por_fase(_estado(entorno))[1] == ("pendiente", None)


def test_un_documento_que_no_existe(entorno):
    respuesta = entorno["cliente"].get(f"/documentos/{'0' * 32}/estado")
    assert respuesta.status_code == 404
    assert entorno["cliente"].get("/documentos/../estado").status_code in (404, 422)
