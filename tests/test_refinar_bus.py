"""Refinar (parches del LLM) y bus de eventos: estado refinar, validación y publicación."""

import json

import httpx
import pytest
from pydantic import ValidationError

from orchestrator.gates.hallazgos import Hallazgo, Severidad
from orchestrator.knowledge.base_conocimiento import cargar_base_conocimiento
from orchestrator.refinement import (
    BusEventos,
    ErrorBus,
    ErrorTransicion,
    EstadoRefinamiento,
    MaquinaRefinamiento,
    Parche,
    identificar,
    priorizar,
    refinar,
    seleccionar_control,
)

DIFF = (
    "--- a/app.ts\n+++ b/app.ts\n@@ -1,2 +1,2 @@\n"
    "-const clave = 'x';\n+const clave = process.env.CLAVE;\n"
)


def _hallazgo(huella: str, cwe: list[str]) -> Hallazgo:
    return Hallazgo(
        herramienta="semgrep",
        regla_id=f"regla-{huella}",
        mensaje="secreto en el código",
        severidad=Severidad.ALTA,
        archivo="app.ts",
        cwe=cwe,
        huella=huella,
    )


class ProveedorFalso:
    """Devuelve un parche válido y guarda los prompts que recibe."""

    def __init__(self, parche: Parche | None = None) -> None:
        self.parche = parche or Parche(archivo="app.ts", diff=DIFF, explicacion="quita el secreto")
        self.prompts: list[str] = []

    def generar_estructurado(self, prompt, esquema, nivel="rapido", sistema=None):
        self.prompts.append(prompt)
        return self.parche


@pytest.fixture(scope="module")
def base():
    return cargar_base_conocimiento()


def test_un_parche_sin_diff_unificado_se_rechaza():
    with pytest.raises(ValidationError):
        Parche(archivo="app.ts", diff="solo texto, sin cabeceras", explicacion="no vale")


def test_refinar_pide_al_llm_un_parche_con_el_cwe_y_el_control():
    base = cargar_base_conocimiento()
    seleccion = seleccionar_control(priorizar(identificar([_hallazgo("s", ["CWE-798"])])), base)[0]
    proveedor = ProveedorFalso()

    parche = refinar(seleccion, proveedor)

    assert parche.archivo == "app.ts"
    assert "CWE-798" in proveedor.prompts[0]
    assert "ASVS-V2.10.4" in proveedor.prompts[0]


def test_no_se_refina_un_hallazgo_sin_control(base):
    seleccion = seleccionar_control(priorizar(identificar([_hallazgo("v", [])])), base)[0]

    with pytest.raises(ValueError):
        refinar(seleccion, ProveedorFalso())


def test_la_maquina_llega_a_refinado_y_guarda_los_parches(base):
    maquina = MaquinaRefinamiento()
    maquina.identificar([_hallazgo("s", ["CWE-798"]), _hallazgo("v", [])])
    maquina.priorizar()
    maquina.seleccionar_control(base)

    parches = maquina.refinar(ProveedorFalso())

    assert maquina.estado is EstadoRefinamiento.REFINADO
    assert len(parches) == 1  # solo el hallazgo que tiene control


def test_si_el_llm_falla_el_refinamiento_queda_fallido(base):
    class Roto:
        def generar_estructurado(self, *args, **kwargs):
            raise RuntimeError("sin respuesta")

    maquina = MaquinaRefinamiento()
    maquina.identificar([_hallazgo("s", ["CWE-798"])])
    maquina.priorizar()
    maquina.seleccionar_control(base)

    with pytest.raises(RuntimeError):
        maquina.refinar(Roto())

    assert maquina.estado is EstadoRefinamiento.FALLIDO
    assert maquina.motivo == "sin respuesta"


def test_cada_cambio_de_estado_se_avisa_al_bus(base):
    cambios: list[EstadoRefinamiento] = []
    maquina = MaquinaRefinamiento(al_cambiar=cambios.append)
    maquina.identificar([_hallazgo("s", ["CWE-798"])])
    maquina.priorizar()
    maquina.seleccionar_control(base)
    maquina.refinar(ProveedorFalso())

    assert cambios[-1] is EstadoRefinamiento.REFINADO
    assert EstadoRefinamiento.REFINANDO in cambios
    with pytest.raises(ErrorTransicion):
        maquina.refinar(ProveedorFalso())


def _transporte_rabbit(respuesta_publicar: dict | None = None):
    llamadas: list[httpx.Request] = []

    def manejar(solicitud: httpx.Request) -> httpx.Response:
        llamadas.append(solicitud)
        if solicitud.method == "PUT":
            return httpx.Response(201)
        return httpx.Response(200, json=respuesta_publicar or {"routed": True})

    return llamadas, httpx.MockTransport(manejar)


def test_el_bus_declara_la_cola_y_publica_el_evento_en_json():
    llamadas, transporte = _transporte_rabbit()
    bus = BusEventos(transporte=transporte)

    bus.declarar_cola()
    bus.publicar("estado", {"estado": "refinando"})

    assert llamadas[0].method == "PUT"
    assert llamadas[0].url.raw_path == b"/api/queues/%2F/refinamiento.eventos"
    publicado = json.loads(llamadas[1].content)
    assert publicado["routing_key"] == "refinamiento.eventos"
    evento = json.loads(publicado["payload"])
    assert evento["tipo"] == "estado"
    assert evento["datos"] == {"estado": "refinando"}


def test_el_bus_avisa_si_rabbit_no_encamina_el_evento():
    _, transporte = _transporte_rabbit({"routed": False})
    bus = BusEventos(transporte=transporte)

    with pytest.raises(ErrorBus):
        bus.publicar("estado", {})
