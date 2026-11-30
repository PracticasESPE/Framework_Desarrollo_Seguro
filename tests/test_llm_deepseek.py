"""Pruebas del adaptador de DeepSeek con un cliente simulado (sin llamadas de red)."""

import json
from types import SimpleNamespace

import httpx
import openai
import pytest
from pydantic import BaseModel

from orchestrator.config import Configuracion
from orchestrator.llm import (
    ErrorLimiteLLM,
    ErrorLLM,
    ErrorProveedorLLM,
    ProveedorEnCadena,
    ProveedorLLM,
    crear_proveedor,
)
from orchestrator.llm.deepseek import ProveedorDeepSeek

URL = "https://api.deepseek.com/chat/completions"


class Requisito(BaseModel):
    id: str
    tipo: str


VALIDO = '{"id": "RF-01", "tipo": "funcional"}'
ESPERADO = Requisito(id="RF-01", tipo="funcional")


def _cliente(*contenidos):
    llamadas: list[dict] = []
    pendientes = list(contenidos)

    def create(**kwargs):
        llamadas.append(kwargs)
        contenido = pendientes.pop(0)
        if isinstance(contenido, Exception):
            raise contenido
        mensaje = SimpleNamespace(content=contenido)
        uso = SimpleNamespace(prompt_tokens=10, completion_tokens=5)
        return SimpleNamespace(choices=[SimpleNamespace(message=mensaje)], usage=uso)

    cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return cliente, llamadas


def _respuesta(estado: int, **cabeceras) -> httpx.Response:
    return httpx.Response(estado, request=httpx.Request("POST", URL), headers=cabeceras)


def test_deepseek_devuelve_el_esquema_validado_en_modo_json():
    cliente, llamadas = _cliente(VALIDO)
    proveedor = ProveedorDeepSeek(cliente=cliente)
    resultado = proveedor.generar_estructurado(
        "extrae", Requisito, nivel="razonamiento", sistema="Eres analista"
    )

    assert isinstance(proveedor, ProveedorLLM)
    assert resultado == ESPERADO
    llamada = llamadas[0]
    assert llamada["model"] == "deepseek-v4-pro"
    assert llamada["max_tokens"] == 16384
    # DeepSeek solo admite json_object: el esquema va en el prompt, con la palabra «JSON».
    assert llamada["response_format"] == {"type": "json_object"}
    sistema, usuario = llamada["messages"]
    assert sistema["role"] == "system" and sistema["content"].startswith("Eres analista")
    assert "JSON" in sistema["content"]
    assert json.dumps(Requisito.model_json_schema(), ensure_ascii=False) in sistema["content"]
    assert usuario == {"role": "user", "content": "extrae"}
    assert (proveedor.uso.llamadas, proveedor.uso.tokens_entrada) == (1, 10)


def test_deepseek_sin_sistema_igual_lleva_la_instruccion_del_esquema():
    cliente, llamadas = _cliente(VALIDO)
    ProveedorDeepSeek(cliente=cliente).generar_estructurado("x", Requisito)
    sistema = llamadas[0]["messages"][0]
    assert sistema["role"] == "system" and "JSON" in sistema["content"]
    assert llamadas[0]["model"] == "deepseek-flash"  # el nivel rápido


def test_deepseek_reintenta_si_la_salida_no_cumple_el_esquema():
    cliente, llamadas = _cliente('{"id": "RF-01"}', VALIDO)
    assert ProveedorDeepSeek(cliente=cliente).generar_estructurado("x", Requisito) == ESPERADO
    assert len(llamadas) == 2


def test_deepseek_sin_saldo_aparta_la_clave_como_una_cuota_diaria():
    """402: la cuenta no tiene saldo. No se reintenta en cada petición: se aparta un buen rato."""
    error = openai.APIStatusError("Insufficient Balance", response=_respuesta(402), body=None)
    cliente, llamadas = _cliente(error, VALIDO)
    with pytest.raises(ErrorLimiteLLM, match="saldo") as capturado:
        ProveedorDeepSeek(cliente=cliente).generar_estructurado("x", Requisito)
    assert capturado.value.diario and len(llamadas) == 1


def test_deepseek_limite_de_peticiones():
    error = openai.RateLimitError(
        "Too many", response=_respuesta(429, **{"retry-after": "7"}), body=None
    )
    cliente, _ = _cliente(error)
    with pytest.raises(ErrorLimiteLLM) as capturado:
        ProveedorDeepSeek(cliente=cliente).generar_estructurado("x", Requisito)
    assert capturado.value.espera_s == 7.0 and not capturado.value.diario


def test_deepseek_clave_no_valida():
    error = openai.AuthenticationError("bad key", response=_respuesta(401), body=None)
    cliente, _ = _cliente(error)
    with pytest.raises(ErrorProveedorLLM, match="DEEPSEEK_API_KEY no es válida"):
        ProveedorDeepSeek(cliente=cliente).generar_estructurado("x", Requisito)


def test_deepseek_otro_error_de_la_api_no_se_reintenta():
    error = openai.APIStatusError("Invalid parameters", response=_respuesta(422), body=None)
    cliente, llamadas = _cliente(error, VALIDO)
    with pytest.raises(ErrorProveedorLLM, match="error 422"):
        ProveedorDeepSeek(cliente=cliente).generar_estructurado("x", Requisito)
    assert len(llamadas) == 1


def test_deepseek_respuesta_vacia_y_error_de_conexion():
    cliente, _ = _cliente(None)
    with pytest.raises(ErrorProveedorLLM, match="vacía"):
        ProveedorDeepSeek(cliente=cliente).generar_estructurado("x", Requisito)

    peticion = httpx.Request("POST", URL)
    cliente, _ = _cliente(openai.APIConnectionError(request=peticion))
    with pytest.raises(ErrorProveedorLLM, match="conectar"):
        ProveedorDeepSeek(cliente=cliente).generar_estructurado("x", Requisito)


def test_fabrica_crea_deepseek_y_exige_su_clave(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    con_clave = Configuracion(
        _env_file=None, llm_provider="deepseek", deepseek_api_key="k", llm_cache=False
    )
    assert isinstance(crear_proveedor(configuracion=con_clave), ProveedorDeepSeek)

    with pytest.raises(ErrorLLM, match="DEEPSEEK_API_KEY"):
        crear_proveedor(configuracion=Configuracion(_env_file=None, llm_provider="deepseek"))


def test_deepseek_es_el_cuarto_proveedor_y_sus_dos_claves_van_juntas(monkeypatch):
    for variable in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.delenv(variable, raising=False)
    config = Configuracion(
        _env_file=None,
        llm_provider="groq",
        llm_respaldo="gemini,openrouter,deepseek",
        groq_api_key="g1",
        gemini_api_key="m1",
        openrouter_api_key="o1",
        deepseek_api_key="d1",
        deepseek_api_key_2="d2",
        llm_cache=False,
    )
    cadena = crear_proveedor(configuracion=config)
    assert isinstance(cadena, ProveedorEnCadena)
    assert cadena.nombres == [
        "groq",
        "gemini",
        "openrouter",
        "deepseek (clave 1)",
        "deepseek (clave 2)",
    ]
    assert [p._cliente.api_key for p in cadena.proveedores[3:]] == ["d1", "d2"]


def test_el_resumen_de_la_configuracion_no_revela_las_claves_de_deepseek():
    config = Configuracion(
        _env_file=None, deepseek_api_key="secreto-1", deepseek_api_key_2="secreto-2"
    )
    resumen = config.resumen()
    assert resumen["deepseek_api_key_definida"] and resumen["deepseek_api_key_2_definida"]
    assert "secreto" not in json.dumps(resumen)
