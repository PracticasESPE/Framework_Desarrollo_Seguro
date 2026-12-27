"""Realm de Keycloak generado por sistema (fase 7, #86).

Cada sistema tiene su realm y su Keycloak: un cliente de pruebas por servicio con su audiencia,
roles por servicio y un usuario de prueba, sin secretos en el archivo.
"""

import json
import shutil
from pathlib import Path

import pytest

from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema, ServicioGenerado
from orchestrator.integration.compose import (
    IMAGEN_KEYCLOAK,
    ErrorIntegracion,
    construir_compose,
    escribir_integracion,
    leer_servicios,
)
from orchestrator.integration.realm import construir_realm, nombre_de_realm
from orchestrator.opa import consultar

POLITICA_COMPOSE = Path("policies/integracion/compose.rego")
con_opa = pytest.mark.skipif(shutil.which("opa") is None, reason="OPA no está instalado")


def _servicio(nombre: str, puerto: int) -> ServicioGenerado:
    return ServicioGenerado(
        servicio=nombre,
        carpeta=nombre,
        puerto=puerto,
        base_datos=f"{nombre}_db",
        prefijo=f"/api/{nombre}",
        estructura_valida=True,
    )


SERVICIOS = [_servicio("pedidos", 3001), _servicio("avisos", 3002)]


# --- El realm ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("carpeta", "esperado"),
    [
        ("eventos-demo-20261203", "sistema-eventos-demo-20261203"),
        ("eval-03_citas_medicas-20261125-183854", "sistema-eval-03-citas-medicas-20261125-183854"),
        ("Mi Sistema/../ñandú", "sistema-mi-sistema-and"),
        ("___", "sistema-sin-nombre"),
    ],
)
def test_el_nombre_del_realm_solo_lleva_lo_que_admite_una_url(carpeta, esperado):
    assert nombre_de_realm(carpeta) == esperado


def test_el_nombre_del_realm_no_pasa_de_60_caracteres():
    nombre = nombre_de_realm("f4713a6c655b4ab5b0df70fd2ea18dc0-20261124-233831-otra-cosa-larga")
    assert len(nombre) <= 60 and not nombre.endswith("-")


def test_un_cliente_por_servicio_con_su_audiencia():
    realm = construir_realm("demo", SERVICIOS)

    clientes = {c["clientId"]: c for c in realm["clients"]}
    assert set(clientes) == {"pedidos-cli", "avisos-cli"}
    for servicio in ("pedidos", "avisos"):
        cliente = clientes[f"{servicio}-cli"]
        # Solo para pedir tokens en local: público, sin flujo de navegador ni cuenta de servicio.
        assert cliente["publicClient"] is True
        assert cliente["directAccessGrantsEnabled"] is True
        assert cliente["standardFlowEnabled"] is False and cliente["implicitFlowEnabled"] is False
        assert cliente["serviceAccountsEnabled"] is False
        (mapper,) = cliente["protocolMappers"]
        assert mapper["protocolMapper"] == "oidc-audience-mapper"
        assert mapper["config"]["included.custom.audience"] == f"{servicio}-api"
        assert mapper["config"]["access.token.claim"] == "true"


def test_roles_por_servicio_y_un_usuario_de_prueba_con_todos():
    realm = construir_realm("demo", SERVICIOS)

    roles = {r["name"] for r in realm["roles"]["realm"]}
    assert roles == {"pedidos-lectura", "pedidos-escritura", "avisos-lectura", "avisos-escritura"}
    (usuario,) = realm["users"]
    assert usuario["username"] == "prueba"
    assert set(usuario["realmRoles"]) == roles


def test_el_realm_no_lleva_secretos():
    realm = construir_realm("demo", SERVICIOS)

    (credencial,) = realm["users"][0]["credentials"]
    # Keycloak la sustituye con la variable del contenedor al importar.
    assert credencial["value"] == "${KEYCLOAK_PRUEBA_PASSWORD}"
    assert credencial["temporary"] is False
    assert all("secret" not in c for c in realm["clients"])


def test_el_realm_tiene_el_endurecimiento_del_de_desarrollo():
    realm = construir_realm("demo", SERVICIOS)
    desarrollo = json.loads(Path("keycloak/realm-framework.json").read_text(encoding="utf-8"))

    for clave in (
        "sslRequired",
        "registrationAllowed",
        "bruteForceProtected",
        "accessTokenLifespan",
    ):
        assert realm[clave] == desarrollo[clave], clave
    assert "length(12)" in realm["passwordPolicy"]


def test_el_titulo_del_realm_no_admite_caracteres_de_control():
    realm = construir_realm("demo", SERVICIOS, documento="citas\n<script>\x00médicas.docx")
    assert "\n" not in realm["displayName"] and "\x00" not in realm["displayName"]
    assert realm["displayName"].startswith("Sistema generado: citas")


# --- El Compose ----------------------------------------------------------------------------------


def test_el_compose_lleva_el_keycloak_del_sistema_solo_en_local():
    compose = construir_compose(SERVICIOS, "sistema-demo")
    keycloak = compose["services"]["keycloak"]

    assert keycloak["image"] == IMAGEN_KEYCLOAK and not IMAGEN_KEYCLOAK.endswith(":latest")
    assert keycloak["command"] == ["start-dev", "--import-realm"]
    assert keycloak["ports"] == ["127.0.0.1:${KEYCLOAK_PORT:-8180}:8080"]
    assert keycloak["volumes"] == ["./keycloak/realm.json:/opt/keycloak/data/import/realm.json:ro"]
    entorno = keycloak["environment"]
    assert entorno["KC_BOOTSTRAP_ADMIN_PASSWORD"].startswith("${KEYCLOAK_ADMIN_PASSWORD:?")
    assert entorno["KEYCLOAK_PRUEBA_PASSWORD"].startswith("${KEYCLOAK_PRUEBA_PASSWORD:?")
    assert entorno["KC_HOSTNAME"] == "http://localhost:${KEYCLOAK_PORT:-8180}"
    assert keycloak["cap_drop"] == ["ALL"]
    assert keycloak["security_opt"] == ["no-new-privileges:true"]
    assert "healthcheck" in keycloak


def test_cada_servicio_valida_el_emisor_del_sistema_y_descarga_las_claves_por_dentro():
    servicios = construir_compose(SERVICIOS, "sistema-demo")["services"]

    for nombre in ("pedidos", "avisos"):
        entorno = servicios[nombre]["environment"]
        assert (
            entorno["KEYCLOAK_ISSUER"]
            == "http://localhost:${KEYCLOAK_PORT:-8180}/realms/sistema-demo"
        )
        assert entorno["KEYCLOAK_JWKS_URI"] == (
            "http://keycloak:8080/realms/sistema-demo/protocol/openid-connect/certs"
        )
        assert entorno["KEYCLOAK_AUDIENCE"] == f"{nombre}-api"
        # Ya no hace falta salir al Keycloak del equipo.
        assert "extra_hosts" not in servicios[nombre]


def test_escribir_genera_el_realm_con_el_nombre_de_la_carpeta(tmp_path):
    carpeta = tmp_path / "citas-20261203"
    carpeta.mkdir()
    resultado = ResultadoSistema(
        documento="citas.docx", carpeta=str(carpeta), compilado=True, servicios=SERVICIOS
    )
    (carpeta / ARCHIVO_RESUMEN).write_text(resultado.model_dump_json(), encoding="utf-8")

    escrito = escribir_integracion(carpeta)

    realm = json.loads((carpeta / "keycloak/realm.json").read_text(encoding="utf-8"))
    assert escrito.realm == realm["realm"] == "sistema-citas-20261203"
    assert realm["displayName"] == "Sistema generado: citas.docx"
    assert "keycloak/realm.json" in escrito.archivos
    texto_env = (carpeta / ".env").read_text(encoding="utf-8")
    for variable in ("KEYCLOAK_ADMIN_PASSWORD", "KEYCLOAK_PRUEBA_PASSWORD"):
        (linea,) = [x for x in texto_env.splitlines() if x.startswith(f"{variable}=")]
        assert len(linea.split("=", 1)[1]) >= 32
    # La contraseña real va en .env, nunca en el realm.
    clave = next(x for x in texto_env.splitlines() if x.startswith("KEYCLOAK_PRUEBA_PASSWORD="))
    assert clave.split("=", 1)[1] not in (carpeta / "keycloak/realm.json").read_text(
        encoding="utf-8"
    )


def test_un_servicio_no_puede_llamarse_como_el_servidor_de_identidad(tmp_path):
    resultado = ResultadoSistema(
        documento="doc",
        carpeta=str(tmp_path),
        compilado=True,
        servicios=[_servicio("keycloak", 3001)],
    )
    (tmp_path / ARCHIVO_RESUMEN).write_text(resultado.model_dump_json(), encoding="utf-8")
    with pytest.raises(ErrorIntegracion, match="servidor de identidad"):
        leer_servicios(tmp_path)


@con_opa
def test_el_compose_con_keycloak_pasa_el_gate_2():
    compose = construir_compose(SERVICIOS, "sistema-demo")
    denegados = consultar("data.integracion.compose.deny", compose, POLITICA_COMPOSE)
    avisos = consultar("data.integracion.compose.warn", compose, POLITICA_COMPOSE)

    assert denegados == []
    # Los avisos de Keycloak vienen de start-dev, documentado (fuera de alcance): el modo en sí y
    # que por él no puede ir en solo lectura.
    de_keycloak = [a for a in avisos if a.startswith("[keycloak]") and "digest" not in a]
    assert len(de_keycloak) == 2, de_keycloak
    assert any("modo start-dev" in a for a in de_keycloak)
    assert any("escribe en su sistema de archivos" in a for a in de_keycloak)
