import json
from subprocess import CompletedProcess

import pytest

from orchestrator.config import Configuracion
from orchestrator.ingest.clasificacion import ClasificacionSeccion
from orchestrator.llm.base import ErrorLimiteLLM, ErrorProveedorLLM
from orchestrator.llm.fabrica import crear_adaptador
from orchestrator.llm.opencode import ProveedorOpenCode
from orchestrator.llm.prompts.especificacion import EntidadesPropuestas


@pytest.mark.parametrize(
    ("esquema", "respuesta"),
    [
        (ClasificacionSeccion, {"clasificaciones": []}),
        (
            EntidadesPropuestas,
            {
                "entidades": [
                    {
                        "nombre": "pedido",
                        "campos": [{"nombre": "total", "tipo": "decimal"}],
                    }
                ]
            },
        ),
    ],
)
def test_opencode_valida_el_esquema_del_motor(monkeypatch, esquema, respuesta):
    def ejecutar(argv, **opciones):
        assert argv[1:5] == ["run", "--pure", "--format", "json"]
        assert esquema.__name__ in opciones["input"]
        assert "GROQ_API_KEY" not in opciones["env"]
        assert json.loads(opciones["env"]["OPENCODE_CONFIG_CONTENT"])["permission"] == {"*": "deny"}
        eventos = [
            {"type": "text", "part": {"text": json.dumps(respuesta)}},
            {"type": "step_finish", "part": {"tokens": {"input": 12, "output": 4}}},
        ]
        return CompletedProcess(argv, 0, "\n".join(map(json.dumps, eventos)), "")

    monkeypatch.setenv("GROQ_API_KEY", "secreto")
    monkeypatch.setattr("orchestrator.llm.opencode.subprocess.run", ejecutar)
    proveedor = ProveedorOpenCode("opencode")

    assert proveedor.generar_estructurado("Petición de prueba", esquema) == esquema.model_validate(
        respuesta
    )
    assert proveedor.uso.tokens_entrada == 12
    assert proveedor.uso.tokens_salida == 4


@pytest.mark.parametrize(
    ("evento", "error"),
    [
        ({"type": "error", "error": {"status": 429}}, ErrorLimiteLLM),
        ({"type": "text", "part": {"text": "{}"}}, ErrorProveedorLLM),
    ],
)
def test_opencode_permite_continuar_a_otro_respaldo(monkeypatch, evento, error):
    monkeypatch.setattr(
        "orchestrator.llm.opencode.subprocess.run",
        lambda argv, **_: CompletedProcess(argv, 0, json.dumps(evento), ""),
    )
    proveedor = ProveedorOpenCode("opencode", max_intentos=1)
    with pytest.raises(error):
        proveedor.generar_estructurado("Prueba", ClasificacionSeccion)


def test_opencode_usa_su_modelo_cuando_es_respaldo():
    config = Configuracion(_env_file=None, opencode_modelo="opencode/otro-modelo")
    proveedor = crear_adaptador("opencode", config, modelos_configurados=False)
    assert proveedor.modelos == dict.fromkeys(("rapido", "razonamiento"), "opencode/otro-modelo")
