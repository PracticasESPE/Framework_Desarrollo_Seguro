"""Inicio de sesión: límites de intentos, sesiones, alta de cuentas, CSRF y registro de eventos."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from contextlib import closing

import pytest
from typer.testing import CliRunner

from orchestrator import acceso as modulo_acceso
from orchestrator.acceso import COOKIE_SESION, MINIMO_CLAVE, crear_operador
from orchestrator.cli import app as cli
from orchestrator.documentos import guardar_documento
from tests.test_acceso import CLAVE
from tests.test_acceso import acceso as acceso  # fixture compartida

INTENTOS_POR_MINUTO = 20
INTENTOS_POR_USUARIO = 10


def _entrar(cliente) -> None:
    respuesta = cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE})
    assert respuesta.status_code == 200, respuesta.text


# --- Límite de intentos --------------------------------------------------------------------------


def _con_reloj(monkeypatch) -> list[float]:
    reloj = [1000.0]
    monkeypatch.setattr(modulo_acceso.time, "monotonic", lambda: reloj[0])
    return reloj


def test_demasiados_intentos_desde_un_cliente_dan_429_y_se_recupera(acceso, monkeypatch):
    cliente, _ = acceso
    reloj = _con_reloj(monkeypatch)

    # Un usuario distinto en cada intento: solo cuenta el límite del cliente.
    codigos = [
        cliente.post("/acceso/login", json={"usuario": f"nadie{n}", "clave": "incorrecta"})
        for n in range(INTENTOS_POR_MINUTO)
    ]
    assert {r.status_code for r in codigos} == {401}
    bloqueado = cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE})
    assert bloqueado.status_code == 429
    assert "un minuto" in bloqueado.json()["detail"]

    reloj[0] += 61
    assert cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE}).status_code == 200


def test_quien_adivina_la_clave_de_una_cuenta_se_frena_aunque_cambie_de_cliente(
    acceso, monkeypatch
):
    cliente, _ = acceso
    reloj = _con_reloj(monkeypatch)
    mala = {"usuario": "ana", "clave": "incorrecta"}

    codigos = [
        cliente.post("/acceso/login", json=mala).status_code for _ in range(INTENTOS_POR_USUARIO)
    ]
    assert set(codigos) == {401}
    # Con la clave buena también: el límite es de la cuenta, no depende de acertar.
    assert cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE}).status_code == 429
    # Otra cuenta no queda bloqueada por los fallos de la primera.
    otra = cliente.post("/acceso/login", json={"usuario": "beto", "clave": "incorrecta"})
    assert otra.status_code == 401

    reloj[0] += 61
    assert cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE}).status_code == 200


def test_el_limite_no_acumula_nombres_de_usuario_sin_fin(monkeypatch):
    from orchestrator import limite_intentos
    from orchestrator.limite_intentos import LimiteIntentos

    reloj = [0.0]
    monkeypatch.setattr(limite_intentos.time, "monotonic", lambda: reloj[0])
    limite = LimiteIntentos(maximo=1, ventana_s=60)
    for n in range(limite_intentos.CLAVES_ANTES_DE_BARRER + 10):
        assert limite.registrar(f"usuario{n}")
    reloj[0] += 61
    limite.registrar("otro")
    assert len(limite._intentos) == 1


def test_un_login_rechazado_no_dice_si_el_usuario_existe(acceso):
    cliente, _ = acceso
    existente = cliente.post("/acceso/login", json={"usuario": "ana", "clave": "incorrecta"})
    inexistente = cliente.post("/acceso/login", json={"usuario": "nadie", "clave": "incorrecta"})
    assert existente.status_code == inexistente.status_code == 401
    assert existente.json() == inexistente.json()


# --- Sesiones ------------------------------------------------------------------------------------


def test_una_sesion_vencida_deja_de_valer(acceso):
    cliente, base = acceso
    _entrar(cliente)
    assert cliente.get("/documentos").status_code == 200
    with closing(sqlite3.connect(base)) as conexion, conexion:
        conexion.execute("UPDATE sesion SET vence = 0")
    assert cliente.get("/documentos").status_code == 401
    assert cliente.get("/acceso/sesion").status_code == 401


def test_iniciar_sesion_otra_vez_cambia_el_token_y_anula_el_anterior(acceso):
    cliente, base = acceso
    _entrar(cliente)
    primero = cliente.cookies[COOKIE_SESION]
    _entrar(cliente)
    segundo = cliente.cookies[COOKIE_SESION]
    assert primero != segundo
    with closing(sqlite3.connect(base)) as conexion:
        (sesiones,) = conexion.execute("SELECT COUNT(*) FROM sesion").fetchone()
    assert sesiones == 1


def test_el_token_no_se_guarda_en_claro(acceso):
    cliente, base = acceso
    _entrar(cliente)
    token = cliente.cookies[COOKIE_SESION]
    with closing(sqlite3.connect(base)) as conexion:
        guardados = [bytes(fila[0]) for fila in conexion.execute("SELECT token FROM sesion")]
    assert token.encode() not in guardados


def test_una_sesion_sin_uso_durante_una_hora_deja_de_valer(acceso):
    cliente, base = acceso
    _entrar(cliente)
    with closing(sqlite3.connect(base)) as conexion, conexion:
        conexion.execute("UPDATE sesion SET ultimo_uso = ?", (int(time.time()) - 3601,))
    assert cliente.get("/documentos").status_code == 401


def test_usar_la_sesion_renueva_su_ultimo_uso(acceso):
    cliente, base = acceso
    _entrar(cliente)
    antes = int(time.time()) - 1800
    with closing(sqlite3.connect(base)) as conexion, conexion:
        conexion.execute("UPDATE sesion SET ultimo_uso = ?", (antes,))
    assert cliente.get("/documentos").status_code == 200
    with closing(sqlite3.connect(base)) as conexion:
        (ultimo,) = conexion.execute("SELECT ultimo_uso FROM sesion").fetchone()
    assert ultimo > antes


def test_el_panel_de_cada_puerto_tiene_su_propia_cookie(acceso):
    """Las cookies no distinguen puertos: dos paneles en 127.0.0.1 se pisarían la sesión."""
    from fastapi.testclient import TestClient

    from orchestrator.api import app

    cliente, _ = acceso
    login = {"usuario": "ana", "clave": CLAVE}
    with TestClient(app, base_url="http://localhost:8001") as panel_docker:
        assert panel_docker.post("/acceso/login", json=login).status_code == 200
        assert "framework_sesion_8001" in panel_docker.cookies
    # La cookie del 8001 no vale para el panel local, que aún no inició sesión.
    token = panel_docker.cookies["framework_sesion_8001"]
    anonimo = cliente.get("/documentos", headers={"cookie": f"framework_sesion_8001={token}"})
    assert anonimo.status_code == 401


# --- Dónde se guardan las cuentas ----------------------------------------------------------------


def test_las_cuentas_no_viven_dentro_de_salida(acceso):
    cliente, base = acceso
    salida = base.parent.parent
    assert base.parent != salida
    assert base.is_file()
    assert not (salida / "acceso.sqlite3").exists()


def test_una_base_antigua_dentro_de_salida_se_mueve_y_conserva_las_cuentas(tmp_path, monkeypatch):
    monkeypatch.setenv("DIRECTORIO_SALIDA", str(tmp_path / "salida"))
    monkeypatch.setenv("DIRECTORIO_DATOS", str(tmp_path / "datos"))
    (tmp_path / "salida").mkdir()
    antigua = tmp_path / "salida" / "acceso.sqlite3"
    with closing(sqlite3.connect(antigua)) as conexion, conexion:
        conexion.executescript(_ESQUEMA_ANTERIOR)
        conexion.execute("INSERT INTO usuario VALUES (1, 'ana', x'00', x'00')")

    modulo_acceso.inicializar_acceso()

    nueva = tmp_path / "datos" / "acceso.sqlite3"
    assert nueva.is_file()
    assert not antigua.exists()
    with closing(sqlite3.connect(nueva)) as conexion:
        assert conexion.execute("SELECT nombre FROM usuario").fetchall() == [("ana",)]
        columnas = [fila[1] for fila in conexion.execute("PRAGMA table_info(sesion)")]
    assert "ultimo_uso" in columnas


_ESQUEMA_ANTERIOR = """
CREATE TABLE usuario (id INTEGER PRIMARY KEY, nombre TEXT NOT NULL UNIQUE,
                      sal BLOB NOT NULL, clave BLOB NOT NULL);
CREATE TABLE sesion (token BLOB PRIMARY KEY, usuario_id INTEGER NOT NULL, vence INTEGER NOT NULL);
"""


# --- Registro de eventos -------------------------------------------------------------------------


def _eventos(caplog) -> list[dict]:
    return [json.loads(r.getMessage()) for r in caplog.records if r.name == "framework.auditoria"]


def test_el_registro_deja_constancia_de_los_accesos_sin_guardar_secretos(acceso, caplog):
    cliente, _ = acceso
    caplog.set_level(logging.INFO, logger="framework.auditoria")
    cliente.post("/acceso/login", json={"usuario": "ana", "clave": "clave-incorrecta-0"})
    _entrar(cliente)
    token = cliente.cookies[COOKIE_SESION]
    cliente.post("/acceso/logout")

    eventos = _eventos(caplog)
    assert [e["evento"] for e in eventos] == ["login_fallido", "login_correcto", "logout"]
    assert eventos[0]["usuario_probado"] == "ana"
    assert eventos[1]["usuario"] == "ana"
    texto = caplog.text
    assert CLAVE not in texto
    assert "clave-incorrecta-0" not in texto
    assert token not in texto


def test_el_registro_anota_cuando_se_bloquea_un_login(acceso, caplog):
    cliente, _ = acceso
    caplog.set_level(logging.INFO, logger="framework.auditoria")
    for _ in range(INTENTOS_POR_USUARIO + 1):
        cliente.post("/acceso/login", json={"usuario": "ana", "clave": "incorrecta"})
    assert _eventos(caplog)[-1]["evento"] == "login_bloqueado"


# --- CSRF con una sesión válida ------------------------------------------------------------------


def test_con_sesion_valida_una_peticion_desde_otro_sitio_no_cambia_nada(acceso):
    cliente, base = acceso
    _entrar(cliente)
    documento = guardar_documento(b"# R", "requisitos.md", base.parent.parent / "documentos")
    ajeno = {"origin": "http://malo.example"}

    renombrar = cliente.patch(f"/documentos/{documento.id}", json={"nombre": "x.md"}, headers=ajeno)
    borrar = cliente.delete(f"/documentos/{documento.id}", headers=ajeno)

    assert renombrar.status_code == borrar.status_code == 403
    assert cliente.get("/documentos").json()[0]["nombre"] == "requisitos.md"
    propio = {"origin": "http://localhost"}
    assert cliente.delete(f"/documentos/{documento.id}", headers=propio).status_code == 200


# --- Documentación interactiva -------------------------------------------------------------------


def test_la_documentacion_de_la_api_exige_sesion(acceso):
    cliente, _ = acceso
    for ruta in ("/docs", "/openapi.json", "/redoc", "/docs/oauth2-redirect"):
        assert cliente.get(ruta).status_code in (401, 404), ruta
    assert cliente.get("/openapi.json").status_code == 401
    _entrar(cliente)
    assert cliente.get("/docs").status_code == 200
    assert cliente.get("/openapi.json").json()["info"]["title"]


def test_swagger_se_carga_de_una_version_fija_con_huella_y_una_politica_propia(acceso):
    cliente, _ = acceso
    _entrar(cliente)
    respuesta = cliente.get("/docs")
    html = respuesta.text
    assert "swagger-ui-dist@5.36.0/swagger-ui-bundle.js" in html
    assert html.count('integrity="sha384-') == 2  # el script y la hoja de estilos
    assert 'crossorigin="anonymous"' in html
    assert "fastapi.tiangolo.com" not in html
    politica = respuesta.headers["content-security-policy"]
    assert "default-src 'none'" in politica
    assert "'unsafe-inline'" not in politica.split("style-src")[0]  # los scripts, sin inline
    assert "'sha256-" in politica  # el único script en línea queda fijado por su huella
    assert "frame-ancestors 'none'" in politica


# --- Alta de cuentas ---------------------------------------------------------------------------


@pytest.mark.parametrize("clave", ["a", "corta", "x" * (MINIMO_CLAVE - 1)])
def test_no_se_crea_una_cuenta_con_una_clave_corta(acceso, clave):
    with pytest.raises(ValueError, match=str(MINIMO_CLAVE)):
        crear_operador("beto", clave)


def test_no_se_crea_una_cuenta_con_la_clave_vacia(acceso):
    with pytest.raises(ValueError):
        crear_operador("beto", "")


@pytest.mark.parametrize("usuario", ["", "Ana", "ana maria", "../ana", "a" * 65, "-ana"])
def test_no_se_crea_una_cuenta_con_un_nombre_fuera_de_formato(acceso, usuario):
    with pytest.raises(ValueError):
        crear_operador(usuario, "una-frase-larga-de-prueba")


def test_no_se_crea_dos_veces_el_mismo_usuario(acceso):
    with pytest.raises(ValueError, match="ya existe"):
        crear_operador("ana", "otra-frase-larga-de-prueba")


def test_el_comando_crea_una_cuenta_que_puede_entrar(acceso):
    cliente, _ = acceso
    ejecutar = CliRunner().invoke
    clave = "frase-larga-para-beto"
    resultado = ejecutar(cli, ["acceso", "crear-operador", "beto"], input=f"{clave}\n{clave}\n")
    assert resultado.exit_code == 0, resultado.output
    assert "Cuenta de operador creada" in resultado.output
    assert clave not in resultado.output
    entrada = cliente.post("/acceso/login", json={"usuario": "beto", "clave": clave})
    assert entrada.status_code == 200


def test_el_comando_rechaza_una_clave_corta_sin_mostrarla(acceso):
    corta = "corta123"
    resultado = CliRunner().invoke(
        cli, ["acceso", "crear-operador", "beto"], input=f"{corta}\n{corta}\n"
    )
    assert resultado.exit_code == 1
    assert str(MINIMO_CLAVE) in resultado.output
    assert corta not in resultado.output
