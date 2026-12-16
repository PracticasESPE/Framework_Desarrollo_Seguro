"""La fase 6 desde la API: buscar correcciones, verlas y decidir sobre cada una.

El LLM y el banco de pruebas se simulan; los servicios, la fase 5 y los archivos son de verdad.
"""

from __future__ import annotations

import functools
import json
from contextlib import contextmanager

import pytest

import orchestrator.api as api
from orchestrator.ejecuciones import EjecucionEnCurso
from orchestrator.llm.base import ErrorProveedorLLM
from orchestrator.llm.prompts.correccion import Correccion
from orchestrator.trabajos_fase6 import trabajo_fase6
from tests.test_ejecuciones_fase3 import entorno as entorno  # fixture compartida
from tests.test_ejecuciones_fase4 import _lanzar_fase_4, _simular_gate1
from tests.test_ejecuciones_fases_5_8 import (
    _carpeta,
    _correr_fase,
    _estado,
    _fases,
    _generar,
    _pedir,
    _resultado_de,
    _sin_rutas,
)

PENDIENTE = "Validar que la fecha no sea anterior a hoy"


class _LLM:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    def generar_estructurado(self, prompt, esquema, nivel="rapido", sistema=None):
        if self.error:
            raise self.error
        return Correccion(
            reglas_al_crear="if (!datos) throw new BadRequestException('Faltan los datos');",
            reglas_al_actualizar="",
            reglas_al_eliminar="",
            explicacion="Comprueba los datos antes de guardar.",
        )


class _Banco:
    def problemas_previos(self) -> list[str]:
        return []

    def probar(self, archivo, contenido, por_corregir) -> list[str]:
        return []


@contextmanager
def _abrir(servicio):
    yield _Banco()


def _simular(monkeypatch, error: Exception | None = None) -> None:
    monkeypatch.setitem(api.app.dependency_overrides, api.fabrica_llm, lambda: lambda: _LLM(error))
    monkeypatch.setattr(api, "trabajo_fase6", functools.partial(trabajo_fase6, abrir=_abrir))


def _con_un_pendiente(entorno) -> str:
    """Deja una regla pendiente en la primera entidad y devuelve el archivo de su servicio."""
    resumen = _carpeta(entorno) / "sistema.json"
    sistema = json.loads(resumen.read_text(encoding="utf-8"))
    for servicio in sistema["servicios"]:
        for entidad in servicio["entidades"]:
            entidad["pendientes"] = []
    servicio = sistema["servicios"][0]
    servicio["entidades"][0]["pendientes"] = [PENDIENTE]
    resumen.write_text(json.dumps(sistema), encoding="utf-8")
    nombre = servicio["entidades"][0]["nombre"].replace("_", "-")
    return f"{servicio['carpeta']}/src/{nombre}.service.ts"


@pytest.fixture
def priorizado(entorno, monkeypatch) -> str:
    _generar(entorno)
    archivo = _con_un_pendiente(entorno)
    _simular_gate1(entorno, monkeypatch)
    _lanzar_fase_4(entorno)
    _correr_fase(entorno, 5)
    _simular(monkeypatch)
    return archivo


def _lista(entorno) -> dict:
    propuestas = _resultado_de(_correr_fase(entorno, 6), "correcciones")["propuestas"]
    return next(p for p in propuestas if p["estado"] == "lista")


def _decidir(entorno, numero: int, accion: str):
    ruta = f"/documentos/{entorno['documento'].id}/correcciones/{numero}"
    return entorno["cliente"].post(ruta, json={"accion": accion})


def test_corregir_necesita_la_fase_5(entorno, monkeypatch):
    _generar(entorno)
    _simular(monkeypatch)

    respuesta = _pedir(entorno, 6)

    assert respuesta.status_code == 409 and "Falta la fase 5" in respuesta.json()["detail"]


def test_la_fase_6_esta_entre_las_del_documento(entorno):
    _generar(entorno)

    assert list(_fases(entorno)) == [1, 2, 3, 4, 5, 6, 7, 8]
    assert _fases(entorno)[6] == ("pendiente", None)
    assert _estado(entorno)["correcciones"] is None


def test_buscar_deja_las_propuestas_para_revisar(entorno, priorizado):
    lista = _correr_fase(entorno, 6)

    assert lista[0] == lista[0] | {"tipo": "fase", "fase": 6, "estado": "en_curso"}
    assert lista[-1]["estado"] == "completada"
    resultado = _resultado_de(lista, "correcciones")
    propuesta = next(p for p in resultado["propuestas"] if p["estado"] == "lista")
    assert propuesta["archivo"] == priorizado and propuesta["hallazgos"] == [PENDIENTE]
    assert "+" in propuesta["diff"]
    _sin_rutas(entorno, resultado)
    assert _estado(entorno)["correcciones"] == resultado
    assert _fases(entorno)[6] == ("completada", "1 por revisar")


def test_lo_que_sale_de_la_api_no_lleva_los_datos_internos(entorno, priorizado):
    propuesta = _lista(entorno)

    assert not {"huella", "logica", "entidad"} & propuesta.keys()


def test_aplicar_cambia_el_codigo_y_pide_repetir_el_gate_1(entorno, priorizado):
    propuesta = _lista(entorno)

    respuesta = _decidir(entorno, propuesta["id"], "aplicar")

    assert respuesta.status_code == 200, respuesta.text
    codigo = (_carpeta(entorno) / priorizado).read_text(encoding="utf-8")
    assert "Faltan los datos" in codigo
    fases = _fases(entorno)
    assert fases[4] == ("pendiente", None) and fases[5] == ("pendiente", None)
    assert fases[6] == ("completada", "1 aplicada")


def test_aplicar_no_deja_pendiente_la_integracion(entorno, priorizado):
    _correr_fase(entorno, 7)
    propuesta = _lista(entorno)

    _decidir(entorno, propuesta["id"], "aplicar")

    assert _fases(entorno)[7][0] == "completada"


def test_descartar_no_toca_el_codigo(entorno, priorizado):
    antes = (_carpeta(entorno) / priorizado).read_text(encoding="utf-8")
    propuesta = _lista(entorno)

    respuesta = _decidir(entorno, propuesta["id"], "descartar")

    assert respuesta.status_code == 200
    estados = {p["id"]: p["estado"] for p in respuesta.json()["propuestas"]}
    assert estados[propuesta["id"]] == "descartada"
    assert (_carpeta(entorno) / priorizado).read_text(encoding="utf-8") == antes
    assert _fases(entorno)[4][0] != "pendiente"


def test_aplicar_dos_veces_es_un_conflicto(entorno, priorizado):
    propuesta = _lista(entorno)
    _decidir(entorno, propuesta["id"], "aplicar")

    respuesta = _decidir(entorno, propuesta["id"], "aplicar")

    assert respuesta.status_code == 409 and "ya está aplicada" in respuesta.json()["detail"]


def test_una_propuesta_que_no_existe(entorno, priorizado):
    assert _decidir(entorno, 999, "aplicar").status_code == 404


def test_una_accion_que_no_existe(entorno, priorizado):
    propuesta = _lista(entorno)

    assert _decidir(entorno, propuesta["id"], "borrar").status_code == 422


def test_no_se_decide_mientras_el_motor_procesa_el_documento(entorno, priorizado, monkeypatch):
    propuesta = _lista(entorno)

    @contextmanager
    def ocupado(_self, _documento):
        raise EjecucionEnCurso("abc")
        yield

    monkeypatch.setattr("orchestrator.ejecuciones.RegistroEjecuciones.sin_ejecutar", ocupado)

    respuesta = _decidir(entorno, propuesta["id"], "aplicar")

    assert respuesta.status_code == 409 and "en curso" in respuesta.json()["detail"]


def test_si_la_ia_no_responde_la_fase_falla_con_el_motivo(entorno, priorizado, monkeypatch):
    error = ErrorProveedorLLM("se alcanzó el límite de uso")
    _simular(monkeypatch, error)
    monkeypatch.setattr("orchestrator.trabajos_fase6.ESPERAS_S", ())

    lista = _correr_fase(entorno, 6)

    assert lista[-1]["estado"] == "fallida" and "no está disponible" in lista[-1]["mensaje"]
    assert _fases(entorno)[6] == ("pendiente", None)
