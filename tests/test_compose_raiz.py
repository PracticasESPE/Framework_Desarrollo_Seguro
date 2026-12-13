"""El docker-compose.yml de la raíz no debe arrancar con secretos vacíos.

Compose rellena `${X:-}` con una cadena vacía sin avisar: Neo4j, RabbitMQ o Keycloak arrancarían
sin contraseña o con la de fábrica. En los servicios que siempre arrancan, `${X:?mensaje}` falla
antes de levantar nada. Los de los perfiles (dast, benchmark) reciben sus valores de su propio
script, así que pueden quedar con valor por defecto.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
import yaml

from orchestrator.opa import consultar

COMPOSE = Path(__file__).resolve().parent.parent / "docker-compose.yml"
POLITICA = COMPOSE.parent / "policies" / "integracion" / "compose.rego"
con_opa = pytest.mark.skipif(shutil.which("opa") is None, reason="OPA no está instalado")
SECRETO_VACIO = re.compile(r"\$\{(\w*(?:PASSWORD|USER|ADMIN)\w*):-\}")


def _servicios_que_siempre_arrancan(texto: str) -> dict[str, dict]:
    servicios = yaml.safe_load(texto)["services"]
    return {nombre: datos for nombre, datos in servicios.items() if "profiles" not in datos}


def secretos_vacios_por_servicio(texto: str) -> dict[str, list[str]]:
    """Variables de contraseña, usuario o administrador con valor vacío por defecto."""
    encontrados: dict[str, list[str]] = {}
    for nombre, datos in _servicios_que_siempre_arrancan(texto).items():
        entorno = datos.get("environment") or {}
        valores = entorno.values() if isinstance(entorno, dict) else entorno
        variables = [v for valor in valores for v in SECRETO_VACIO.findall(str(valor))]
        if variables:
            encontrados[nombre] = variables
    return encontrados


def test_los_servicios_que_siempre_arrancan_exigen_sus_contrasenas():
    assert secretos_vacios_por_servicio(COMPOSE.read_text(encoding="utf-8")) == {}


def test_la_comprobacion_detecta_una_contrasena_vacia_por_defecto():
    """Sin esto, la prueba anterior pasaría aunque la expresión no detectara nada."""
    texto = """
services:
  neo4j:
    environment:
      NEO4J_AUTH: neo4j/${NEO4J_PASSWORD:-}
  rabbitmq:
    environment:
      RABBITMQ_DEFAULT_PASS: ${RABBITMQ_PASSWORD:-}
  keycloak:
    environment:
      - KC_BOOTSTRAP_ADMIN_PASSWORD=${KEYCLOAK_ADMIN_PASSWORD:-}
  dast-db:
    profiles: [dast]
    environment:
      POSTGRES_PASSWORD: ${DAST_DB_PASSWORD:-}
"""
    assert secretos_vacios_por_servicio(texto) == {
        "neo4j": ["NEO4J_PASSWORD"],
        "rabbitmq": ["RABBITMQ_PASSWORD"],
        "keycloak": ["KEYCLOAK_ADMIN_PASSWORD"],
    }


def test_los_servicios_de_los_perfiles_dependen_de_su_script():
    """Los perfiles no exigen nada al arrancar los demás, pero tampoco se levantan solos."""
    servicios = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    de_perfil = {n for n, d in servicios.items() if "profiles" in d}
    assert {"benchmark-db"} <= de_perfil
    assert any(nombre.startswith("dast-") for nombre in de_perfil)


def _servicios() -> dict[str, dict]:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]


def test_el_motor_no_recibe_las_contrasenas_de_los_demas_servicios():
    """El motor ejecuta código generado por el LLM: solo ve lo que usa, no el .env entero."""
    for nombre in ("api", "conocimiento"):
        servicio = _servicios()[nombre]
        assert "env_file" not in servicio, nombre
        ajenas = [
            variable
            for variable in servicio["environment"]
            if re.search(r"RABBITMQ|KEYCLOAK|USUARIOS_DB|BENCHMARK|DAST", variable)
        ]
        assert ajenas == [], nombre
        assert "GROQ_API_KEY" in servicio["environment"]  # lo que sí usa, sigue llegando


def test_el_motor_arranca_sin_privilegios_anadidos():
    for nombre in ("api", "conocimiento"):
        servicio = _servicios()[nombre]
        assert servicio["cap_drop"] == ["ALL"], nombre
        assert "no-new-privileges:true" in servicio["security_opt"], nombre
        assert servicio["pids_limit"] > 0, nombre


def test_las_cuentas_del_panel_viven_en_su_propio_volumen_y_no_en_salida():
    texto = COMPOSE.read_text(encoding="utf-8")
    compose = yaml.safe_load(texto)
    volumenes = _servicios()["api"]["volumes"]
    assert "datos:/app/datos" in volumenes
    assert "datos" in compose["volumes"]
    assert "salida:/app/salida" in volumenes


def test_las_imagenes_de_terceros_van_fijadas_por_digest():
    sin_fijar = [
        f"{nombre}: {datos['image']}"
        for nombre, datos in _servicios().items()
        if "image" in datos
        and not datos["image"].startswith(("framework-geo:", "${IMAGEN"))
        and "@sha256:" not in datos["image"]
    ]
    assert sin_fijar == []


def test_las_imagenes_base_del_dockerfile_van_fijadas_por_digest():
    dockerfile = (COMPOSE.parent / "Dockerfile").read_text(encoding="utf-8")
    bases = re.findall(r"(?m)^FROM (\S+)", dockerfile)
    assert bases and all("@sha256:" in base for base in bases), bases


@con_opa
def test_el_compose_de_la_raiz_no_incumple_ninguna_politica():
    """Gate 2, políticas de integración v2: se evalúa la política real, no una copia."""
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert consultar("data.integracion.compose.deny", compose, POLITICA) == []


def test_solo_keycloak_en_start_dev_escribe_en_su_sistema_de_archivos():
    escriben = {n for n, d in _servicios().items() if d.get("read_only") is not True}
    assert escriben == {"keycloak", "dast-keycloak"}
