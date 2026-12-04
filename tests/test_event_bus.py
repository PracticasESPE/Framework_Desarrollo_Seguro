"""Event bus de la fase 7 (#84): quién publica y quién escucha, la plantilla y el Compose.

Si C depende de P de forma asíncrona en la arquitectura, C escucha los eventos de P y P publica.
El Compose lleva RabbitMQ solo si algún servicio usa eventos, y debe pasar la política del Gate 2.
"""

import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from orchestrator.architecture.modelo import Arquitectura
from orchestrator.generation.parametros import EventosServicio, parametros_de_arquitectura
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema, ServicioGenerado
from orchestrator.integration.compose import (
    IMAGEN_RABBITMQ,
    VARIABLE_CLAVE_RABBITMQ,
    construir_compose,
    construir_env,
    escribir_integracion,
)
from orchestrator.llm.prompts.especificacion import EspecificacionServicio
from orchestrator.opa import consultar

ARQUITECTURA_DOC1 = Path("docs/adr/entrada/01_tienda_en_linea.arquitectura.json")
POLITICA_COMPOSE = Path("policies/integracion/compose.rego")

con_opa = pytest.mark.skipif(shutil.which("opa") is None, reason="OPA no está instalado")


# --- Quién publica y quién escucha ----------------------------------------------------------------


def test_los_eventos_salen_de_las_dependencias_asincronas():
    arquitectura = Arquitectura.model_validate_json(ARQUITECTURA_DOC1.read_text(encoding="utf-8"))
    eventos = {p.servicio: p.eventos for p in parametros_de_arquitectura(arquitectura).servicios}

    # avisos depende de pedidos y de pagos de forma asíncrona: escucha a los dos.
    assert eventos["avisos"] == EventosServicio(publica=False, consume=("pagos", "pedidos"))
    # pagos escucha a pedidos y, como avisos lo escucha a él, también publica.
    assert eventos["pagos"] == EventosServicio(publica=True, consume=("pedidos",))
    assert eventos["pedidos"] == EventosServicio(publica=True, consume=())
    # catalogo solo tiene una dependencia síncrona (pedidos lo llama): ni publica ni escucha.
    assert eventos["catalogo"] == EventosServicio()
    assert not eventos["catalogo"].usa_eventos


def test_una_dependencia_sincrona_no_es_un_evento():
    arquitectura = Arquitectura.model_validate_json(ARQUITECTURA_DOC1.read_text(encoding="utf-8"))
    sincronas = {
        (s.nombre, d.servicio)
        for s in arquitectura.servicios
        for d in s.depende_de
        if d.tipo == "sincrona"
    }
    eventos = {p.servicio: p.eventos for p in parametros_de_arquitectura(arquitectura).servicios}
    for consumidor, productor in sincronas:
        assert productor not in eventos[consumidor].consume


# --- La especificación de la plantilla ------------------------------------------------------------


def _especificacion(**eventos) -> dict:
    return {
        "servicio": "avisos",
        "base_datos": "avisos_db",
        "puerto": 3006,
        "entidades": [{"nombre": "aviso", "campos": [{"nombre": "mensaje", "tipo": "texto"}]}],
        "eventos": eventos,
    }


def test_la_especificacion_lleva_los_eventos_a_la_plantilla():
    spec = EspecificacionServicio.model_validate(_especificacion(publica=True, consume=["pedidos"]))
    assert spec.para_plantilla()["eventos"] == {"publica": True, "consume": ["pedidos"]}


def test_sin_eventos_la_especificacion_no_publica_ni_escucha():
    datos = _especificacion()
    del datos["eventos"]
    # Sin eventos la clave no se escribe: Copier aplica su valor por defecto.
    assert "eventos" not in EspecificacionServicio.model_validate(datos).para_plantilla()


@pytest.mark.parametrize(
    "eventos",
    [
        {"consume": ["avisos"]},  # escucharse a sí mismo
        {"consume": ["pedidos", "pedidos"]},
        {"consume": ["Pedidos"]},
        {"consume": ["pedidos"], "exchange": "otro"},
    ],
)
def test_la_especificacion_rechaza_eventos_invalidos(eventos):
    with pytest.raises(ValidationError):
        EspecificacionServicio.model_validate(_especificacion(**eventos))


# --- El Compose -----------------------------------------------------------------------------------


def _servicio(nombre: str, puerto: int, eventos: EventosServicio | None = None) -> ServicioGenerado:
    return ServicioGenerado(
        servicio=nombre,
        carpeta=nombre,
        puerto=puerto,
        base_datos=f"{nombre}_db",
        prefijo=f"/api/{nombre}",
        estructura_valida=True,
        eventos=eventos or EventosServicio(),
    )


@pytest.fixture
def con_eventos() -> list[ServicioGenerado]:
    return [
        _servicio("pedidos", 3001, EventosServicio(publica=True)),
        _servicio("avisos", 3002, EventosServicio(consume=("pedidos",))),
        _servicio("catalogo", 3003),
    ]


def test_sin_eventos_el_compose_no_lleva_rabbitmq():
    compose = construir_compose([_servicio("usuarios", 3001)])
    assert "rabbitmq" not in compose["services"]
    assert "RABBITMQ_URL" not in compose["services"]["usuarios"]["environment"]
    assert VARIABLE_CLAVE_RABBITMQ not in construir_env([_servicio("usuarios", 3001)], True)


def test_con_eventos_el_compose_lleva_rabbitmq_solo_en_local(con_eventos):
    compose = construir_compose(con_eventos)
    rabbitmq = compose["services"]["rabbitmq"]

    assert rabbitmq["image"] == IMAGEN_RABBITMQ and not IMAGEN_RABBITMQ.endswith(":latest")
    # La consola solo en este equipo; el puerto AMQP no se publica.
    assert rabbitmq["ports"] == ["127.0.0.1:${RABBITMQ_CONSOLA_PORT:-15673}:15672"]
    assert rabbitmq["environment"]["RABBITMQ_DEFAULT_PASS"].startswith("${RABBITMQ_PASSWORD:?")
    assert "no-new-privileges:true" in rabbitmq["security_opt"]
    assert "rabbitmq-datos" in compose["volumes"]


def test_solo_los_servicios_con_eventos_se_conectan_al_broker(con_eventos):
    servicios = construir_compose(con_eventos)["services"]
    url = "amqp://eventos:${RABBITMQ_PASSWORD}@rabbitmq:5672"

    for nombre in ("pedidos", "avisos"):
        assert servicios[nombre]["environment"]["RABBITMQ_URL"] == url
        assert servicios[nombre]["depends_on"]["rabbitmq"] == {"condition": "service_healthy"}
    assert "RABBITMQ_URL" not in servicios["catalogo"]["environment"]
    assert "rabbitmq" not in servicios["catalogo"]["depends_on"]


def test_el_env_lleva_la_contrasena_del_broker(con_eventos):
    real = construir_env(con_eventos, con_secretos=True)
    ejemplo = construir_env(con_eventos, con_secretos=False)

    clave = next(linea for linea in real.splitlines() if linea.startswith("RABBITMQ_PASSWORD="))
    assert len(clave.split("=", 1)[1]) >= 32
    assert "RABBITMQ_PASSWORD=\n" in ejemplo
    assert "RABBITMQ_CONSOLA_PORT=15673" in real


def test_un_env_anterior_recibe_la_contrasena_del_broker(tmp_path, con_eventos):
    resultado = ResultadoSistema(
        documento="doc", carpeta=str(tmp_path), compilado=True, servicios=con_eventos
    )
    (tmp_path / ARCHIVO_RESUMEN).write_text(resultado.model_dump_json(), encoding="utf-8")
    (tmp_path / ".env").write_text("PEDIDOS_DB_PASSWORD=vieja\n", encoding="utf-8")

    escrito = escribir_integracion(tmp_path)

    assert VARIABLE_CLAVE_RABBITMQ in escrito.variables_nuevas
    texto = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "PEDIDOS_DB_PASSWORD=vieja" in texto  # lo anterior no se toca


def test_un_servicio_no_puede_llamarse_como_el_broker(tmp_path):
    from orchestrator.integration.compose import ErrorIntegracion, leer_servicios

    resultado = ResultadoSistema(
        documento="doc",
        carpeta=str(tmp_path),
        compilado=True,
        servicios=[_servicio("rabbitmq", 3001)],
    )
    (tmp_path / ARCHIVO_RESUMEN).write_text(resultado.model_dump_json(), encoding="utf-8")
    with pytest.raises(ErrorIntegracion, match="broker de eventos"):
        leer_servicios(tmp_path)


def test_un_sistema_json_anterior_a_los_eventos_sigue_valiendo(tmp_path):
    """Los sistemas generados antes del 03/12 no tienen «eventos»: se leen sin broker."""
    servicio = _servicio("usuarios", 3001).model_dump(exclude={"eventos", "completo"})
    resultado = ResultadoSistema.model_validate(
        {"documento": "doc", "carpeta": str(tmp_path), "compilado": True, "servicios": [servicio]}
    )
    assert resultado.servicios[0].eventos == EventosServicio()


@con_opa
def test_el_compose_con_eventos_pasa_el_gate_2(con_eventos):
    compose = construir_compose(con_eventos)
    denegados = consultar("data.integracion.compose.deny", compose, POLITICA_COMPOSE)
    avisos = consultar("data.integracion.compose.warn", compose, POLITICA_COMPOSE)

    assert denegados == []
    assert not [a for a in avisos if "rabbitmq" in a and ("healthcheck" in a or "privileges" in a)]
