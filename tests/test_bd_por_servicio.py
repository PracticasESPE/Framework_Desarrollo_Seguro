"""Database per Service con redes separadas en el Compose generado (fase 7, #88).

Cada servicio tiene su PostgreSQL (usuario, contraseña y volumen propios) y cada base vive en una
red interna solo con su servicio: ningún otro servicio, ni el gateway, ni Keycloak, ni el broker
llegan a ella, ni por su nombre ni por su IP.
"""

import shutil
from pathlib import Path

import pytest
import yaml

from orchestrator.generation.parametros import EventosServicio
from orchestrator.generation.sistema import ServicioGenerado
from orchestrator.integration.compose import (
    RED_EVENTOS,
    RED_GATEWAY,
    construir_compose,
    red_de_datos,
    variable_clave_bd,
)
from orchestrator.opa import consultar

POLITICA_COMPOSE = Path("policies/integracion/compose.rego")
con_opa = pytest.mark.skipif(shutil.which("opa") is None, reason="OPA no está instalado")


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


SERVICIOS = [
    _servicio("pedidos", 3001, EventosServicio(publica=True)),
    _servicio("avisos", 3002, EventosServicio(consume=("pedidos",))),
    _servicio("catalogo", 3003),
]
NOMBRES = [s.servicio for s in SERVICIOS]
INFRAESTRUCTURA = ("traefik", "gateway-auth", "keycloak", "rabbitmq")


def _miembros(compose: dict, red: str) -> set[str]:
    return {n for n, svc in compose["services"].items() if red in svc.get("networks", [])}


# --- Database per Service ------------------------------------------------------------------------


def test_cada_servicio_tiene_su_base_con_usuario_contrasena_y_volumen_propios():
    servicios = construir_compose(SERVICIOS, "sistema-demo")["services"]

    for nombre in NOMBRES:
        base = servicios[f"{nombre}-db"]["environment"]
        assert base["POSTGRES_USER"] == nombre
        assert base["POSTGRES_DB"] == f"{nombre}_db"
        assert base["POSTGRES_PASSWORD"].startswith(f"${{{variable_clave_bd(nombre)}:?")
        url = servicios[nombre]["environment"]["DATABASE_URL"]
        assert url == (
            f"postgresql://{nombre}:${{{variable_clave_bd(nombre)}}}@{nombre}-db:5432/{nombre}_db"
        )
    volumenes = [servicios[f"{n}-db"]["volumes"][0].split(":")[0] for n in NOMBRES]
    assert len(set(volumenes)) == len(NOMBRES)


def test_ninguna_base_publica_puertos_en_el_equipo():
    servicios = construir_compose(SERVICIOS, "sistema-demo")["services"]
    assert all("ports" not in servicios[f"{n}-db"] for n in NOMBRES)


# --- Redes separadas -----------------------------------------------------------------------------


def test_cada_base_esta_sola_con_su_servicio_en_una_red_interna():
    compose = construir_compose(SERVICIOS, "sistema-demo")

    for nombre in NOMBRES:
        red = red_de_datos(nombre)
        # Interna: sin salida a Internet ni puertos publicados; solo la ven sus miembros.
        assert compose["networks"][red] == {"internal": True}
        assert compose["services"][f"{nombre}-db"]["networks"] == [red]
        assert _miembros(compose, red) == {nombre, f"{nombre}-db"}


def test_un_servicio_no_comparte_red_con_la_base_de_otro():
    compose = construir_compose(SERVICIOS, "sistema-demo")
    servicios = compose["services"]

    for nombre in NOMBRES:
        for otro in NOMBRES:
            if otro != nombre:
                assert not set(servicios[nombre]["networks"]) & set(
                    servicios[f"{otro}-db"]["networks"]
                ), (nombre, otro)


def test_ni_el_gateway_ni_keycloak_ni_el_broker_llegan_a_las_bases():
    compose = construir_compose(SERVICIOS, "sistema-demo")
    redes_de_datos = {red_de_datos(n) for n in NOMBRES}

    for nombre in INFRAESTRUCTURA:
        assert not set(compose["services"][nombre]["networks"]) & redes_de_datos, nombre


def test_cada_servicio_esta_en_la_red_del_gateway_y_en_la_de_su_base():
    servicios = construir_compose(SERVICIOS, "sistema-demo")["services"]

    assert servicios["pedidos"]["networks"] == [RED_GATEWAY, red_de_datos("pedidos"), RED_EVENTOS]
    assert servicios["avisos"]["networks"] == [RED_GATEWAY, red_de_datos("avisos"), RED_EVENTOS]
    # catalogo no usa eventos: tampoco ve al broker.
    assert servicios["catalogo"]["networks"] == [RED_GATEWAY, red_de_datos("catalogo")]
    for nombre in ("traefik", "gateway-auth", "keycloak"):
        assert servicios[nombre]["networks"] == [RED_GATEWAY]


def test_el_broker_solo_comparte_red_con_los_servicios_que_usan_eventos():
    compose = construir_compose(SERVICIOS, "sistema-demo")

    assert compose["services"]["rabbitmq"]["networks"] == [RED_EVENTOS]
    assert _miembros(compose, RED_EVENTOS) == {"rabbitmq", "pedidos", "avisos"}
    # La consola de RabbitMQ se publica en 127.0.0.1: su red no puede ser interna.
    assert compose["networks"][RED_EVENTOS] == {}


def test_sin_eventos_no_hay_red_del_broker():
    compose = construir_compose([_servicio("catalogo", 3003)], "sistema-demo")
    assert set(compose["networks"]) == {RED_GATEWAY, red_de_datos("catalogo")}


def test_todas_las_redes_usadas_estan_declaradas():
    compose = construir_compose(SERVICIOS, "sistema-demo")
    usadas = {r for svc in compose["services"].values() for r in svc["networks"]}
    assert usadas == set(compose["networks"])


# --- Gate 2 (Conftest/OPA) -----------------------------------------------------------------------


def _deny(compose: dict) -> list[str]:
    return consultar("data.integracion.compose.deny", compose, POLITICA_COMPOSE)


def _warn(compose: dict) -> list[str]:
    return consultar("data.integracion.compose.warn", compose, POLITICA_COMPOSE)


@con_opa
def test_el_compose_generado_pasa_el_gate_2_sin_avisos_de_bases():
    compose = construir_compose(SERVICIOS, "sistema-demo")

    assert _deny(compose) == []
    assert not [a for a in _warn(compose) if "no es interna" in a]


@con_opa
def test_el_gate_2_bloquea_una_red_compartida_con_la_base_de_otro():
    # Como era antes de #88: todos los contenedores en una sola red.
    compose = construir_compose(SERVICIOS, "sistema-demo")
    for svc in compose["services"].values():
        svc["networks"] = ["red"]
    compose["networks"] = {"red": {}}

    denegados = [d for d in _deny(compose) if "Database per Service" in d]

    # Cada servicio ve las bases de los otros dos, y cada base, las otras dos bases.
    assert len(denegados) == 2 * len(NOMBRES) * (len(NOMBRES) - 1)
    assert any(
        d.startswith("[avisos] comparte la red 'red' con la base 'pedidos-db'") for d in denegados
    )


@con_opa
def test_el_gate_2_bloquea_tambien_la_red_por_defecto():
    # Sin `networks`, Compose pone a todos en la red «default».
    compose = construir_compose(SERVICIOS[:2], "sistema-demo")
    for svc in compose["services"].values():
        del svc["networks"]
    del compose["networks"]

    assert any("'default' con la base 'avisos-db'" in d for d in _deny(compose))


@con_opa
def test_el_gate_2_avisa_si_la_red_de_una_base_no_es_interna():
    compose = construir_compose(SERVICIOS, "sistema-demo")
    compose["networks"][red_de_datos("catalogo")] = {}

    avisos = [a for a in _warn(compose) if "no es interna" in a]
    assert avisos == [
        "[catalogo-db] la red 'catalogo-datos' no es interna (internal: true): "
        "la base podría salir a Internet"
    ]


@con_opa
@pytest.mark.parametrize("archivo", ["docker-compose.dev.yml", "docker-compose.dast.yml"])
def test_las_reglas_nuevas_no_bloquean_los_compose_del_repositorio(archivo):
    # Tienen una sola base y ningún otro servicio con base propia: nada que aislar entre servicios.
    compose = yaml.safe_load(Path(archivo).read_text(encoding="utf-8"))
    assert not [d for d in _deny(compose) if "Database per Service" in d]
