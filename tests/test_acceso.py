import sqlite3
from contextlib import closing
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from orchestrator import acceso as modulo_acceso
from orchestrator.acceso import COOKIE_SESION, crear_operador, inicializar_acceso
from orchestrator.api import app
from orchestrator.documentos import guardar_documento

CLAVE = "frase-larga-de-prueba"


@pytest.fixture
def acceso(tmp_path, monkeypatch):
    monkeypatch.setenv("DIRECTORIO_SALIDA", str(tmp_path))
    monkeypatch.setenv("DIRECTORIO_DATOS", str(tmp_path / "datos"))
    modulo_acceso.reiniciar_limites()  # los límites de intentos viven en memoria
    crear_operador("ana", CLAVE)
    with TestClient(app, base_url="http://localhost") as cliente:
        yield cliente, tmp_path / "datos" / "acceso.sqlite3"


def test_protege_motor_y_entrega_el_menu_al_operador(acceso):
    cliente, _ = acceso
    assert cliente.get("/salud").status_code == 200
    for ruta in ("/documentos", "/fases", "/configuracion", "/ejecuciones"):
        assert cliente.get(ruta).status_code == 401
    assert cliente.get(f"/ejecuciones/{'a' * 32}/eventos").status_code == 401
    assert cliente.delete(f"/documentos/{'a' * 32}").status_code == 401
    login = cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE})
    assert login.status_code == 200
    assert login.json()["roles"] == ["operador"]
    (padre,) = login.json()["menu"]
    assert padre["url"] is None
    assert [(opcion["titulo"], opcion["url"]) for opcion in padre["hijos"]] == [
        ("Usar el framework", "#/"),
        ("Gestión de documentos", "#/documentos"),
    ]
    assert padre["hijos"][1]["hijos"][0] == {
        "codigo": "archivos_generados",
        "titulo": "Repositorio de archivos",
        "url": "#/documentos/archivos",
        "hijos": [],
    }
    assert "HttpOnly" in login.headers["set-cookie"]
    assert "SameSite=strict" in login.headers["set-cookie"]
    assert cliente.get("/documentos").status_code == 200
    token = cliente.cookies[COOKIE_SESION]
    assert cliente.post("/acceso/logout").status_code == 204
    assert (
        cliente.get("/documentos", headers={"cookie": f"{COOKIE_SESION}={token}"}).status_code
        == 401
    )


def test_actualiza_el_titulo_del_submenu_existente(acceso):
    cliente, archivo = acceso
    with closing(sqlite3.connect(archivo)) as base, base:
        base.execute("""
            UPDATE menu SET titulo = 'Archivos generados' WHERE codigo = 'archivos_generados'
        """)
    inicializar_acceso()
    sesion = cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE})
    submenu = sesion.json()["menu"][0]["hijos"][1]["hijos"]
    assert [opcion["titulo"] for opcion in submenu] == ["Repositorio de archivos"]


def test_lista_solo_las_salidas_existentes_del_documento(acceso):
    cliente, base = acceso
    salida = base.parent.parent
    documento = guardar_documento(b"# Requisitos", "requisitos.md", salida / "documentos")
    url = f"/documentos/{documento.id}/archivos"
    assert cliente.get(url).status_code == 401
    assert cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE}).status_code == 200
    assert cliente.get(url).json() == []
    (salida / "requisitos").mkdir()
    modelo = salida / "requisitos" / f"{documento.id}.modelo_requisitos.json"
    modelo.write_text("{}", encoding="utf-8")
    (salida / "requisitos" / f"{'a' * 32}.modelo_requisitos.json").write_text(
        "{}", encoding="utf-8"
    )
    adr = salida / "arquitectura" / f"{documento.id}.adr"
    adr.mkdir(parents=True)
    assert cliente.get(url).json() == [
        {"ruta": f"{salida.name}/requisitos/{modelo.name}", "fase": 1, "carpeta": False},
        {"ruta": f"{salida.name}/arquitectura/{adr.name}", "fase": 2, "carpeta": True},
    ]
    assert cliente.get(f"/documentos/{'a' * 32}/archivos").status_code == 404


def test_descarga_y_borra_solo_el_elemento_seleccionado(acceso):
    cliente, base = acceso
    salida = base.parent.parent
    documento = guardar_documento(b"# Requisitos", "requisitos.md", salida / "documentos")
    assert cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE}).status_code == 200
    url = f"/documentos/{documento.id}/archivos"
    carpeta = salida / "arquitectura" / f"{documento.id}.adr"
    carpeta.mkdir(parents=True)
    (carpeta / "decision.md").write_text("Decisión", encoding="utf-8")
    (carpeta / ".env").write_text("SECRETO=ejemplo", encoding="utf-8")
    archivo = carpeta.with_suffix(".arquitectura.json")
    archivo.write_text("{}", encoding="utf-8")
    ruta_carpeta = f"{salida.name}/arquitectura/{carpeta.name}"
    ruta_archivo = f"{salida.name}/arquitectura/{archivo.name}"
    vista_archivo = cliente.get(f"{url}/vista", params={"ruta": ruta_archivo})
    assert vista_archivo.json()["texto"] == "{}"
    vista_carpeta = cliente.get(f"{url}/vista", params={"ruta": ruta_carpeta})
    assert vista_carpeta.json()["entradas"] == ["decision.md"]
    base_de_cuentas = {"ruta": "../datos/acceso.sqlite3"}
    assert cliente.get(f"{url}/vista", params=base_de_cuentas).status_code == 404
    descarga = cliente.get(f"{url}/descarga", params={"ruta": ruta_archivo})
    assert descarga.content == b"{}"
    assert "attachment" in descarga.headers["content-disposition"]
    descarga_zip = cliente.get(f"{url}/descarga", params={"ruta": ruta_carpeta})
    assert descarga_zip.status_code == 200
    assert descarga_zip.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(descarga_zip.content)) as zip_:
        assert zip_.namelist() == [f"{carpeta.name}/", f"{carpeta.name}/decision.md"]
    assert cliente.delete(url, params=base_de_cuentas).status_code == 404
    assert cliente.delete(url, params={"ruta": ruta_archivo}).status_code == 200
    assert [item["ruta"] for item in cliente.get(url).json()] == [ruta_carpeta]
    assert cliente.get(f"{url}/descarga", params={"ruta": ruta_archivo}).status_code == 404
    assert cliente.delete(url, params={"ruta": ruta_carpeta}).status_code == 200
    assert cliente.get(url).json() == []
    assert cliente.get("/documentos").json()[0]["id"] == documento.id


def test_explora_subdirectorios_y_limita_las_acciones_al_documento(acceso):
    cliente, base = acceso
    salida = base.parent.parent
    documento = guardar_documento(b"# Requisitos", "requisitos.md", salida / "documentos")
    assert cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE}).status_code == 200
    raiz = salida / "arquitectura" / f"{documento.id}.adr"
    subcarpeta = raiz / "decisiones"
    subcarpeta.mkdir(parents=True)
    (subcarpeta / "decision.md").write_text("Decisión", encoding="utf-8")
    (subcarpeta / ".env").write_text("SECRETO=ejemplo", encoding="utf-8")
    ruta_raiz = f"{salida.name}/arquitectura/{raiz.name}"
    ruta_subcarpeta = f"{ruta_raiz}/decisiones"
    ruta_archivo = f"{ruta_subcarpeta}/decision.md"
    url = f"/documentos/{documento.id}/archivos"
    assert cliente.get(url, params={"carpeta": ruta_raiz}).json() == [
        {"ruta": ruta_subcarpeta, "fase": 2, "carpeta": True},
    ]
    assert cliente.get(url, params={"carpeta": ruta_subcarpeta}).json() == [
        {"ruta": ruta_archivo, "fase": 2, "carpeta": False},
    ]
    assert cliente.get(f"{url}/vista", params={"ruta": ruta_archivo}).json()["texto"] == "Decisión"
    assert (
        cliente.get(f"{url}/descarga", params={"ruta": ruta_archivo}).content == "Decisión".encode()
    )
    assert cliente.get(url, params={"carpeta": f"{ruta_raiz}/.."}).status_code == 404
    assert (
        cliente.get(f"{url}/descarga", params={"ruta": f"{ruta_subcarpeta}/.env"}).status_code
        == 404
    )
    assert cliente.delete(url, params={"ruta": ruta_archivo}).status_code == 200
    assert subcarpeta.is_dir()


def test_roles_multiples_y_revocacion_en_sesion_activa(acceso):
    cliente, archivo = acceso
    assert cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE}).status_code == 200
    with closing(sqlite3.connect(archivo)) as base, base:
        base.execute("INSERT INTO rol (nombre) VALUES ('lector')")
        base.execute("""
            INSERT INTO usuario_rol SELECT usuario.id, rol.id FROM usuario CROSS JOIN rol
            WHERE usuario.nombre = 'ana' AND rol.nombre = 'lector'
        """)
    assert cliente.get("/acceso/sesion").json()["roles"] == ["lector", "operador"]
    with closing(sqlite3.connect(archivo)) as base, base:
        base.execute(
            "DELETE FROM usuario_rol WHERE rol_id = (SELECT id FROM rol WHERE nombre = 'operador')"
        )
    assert cliente.get("/acceso/sesion").json()["menu"] == []
    assert cliente.get("/documentos").status_code == 403


def test_menu_admite_tres_niveles_y_rechaza_un_cuarto(acceso):
    cliente, archivo = acceso
    with closing(sqlite3.connect(archivo)) as base, base:
        base.execute("PRAGMA foreign_keys = ON")
        base.execute("""
            INSERT INTO menu (codigo, titulo, padre_id, nivel)
            SELECT 'nivel3', 'Nivel 3', id, 3 FROM menu WHERE codigo = 'usar_framework'
        """)
        base.execute("""
            INSERT INTO rol_menu SELECT rol.id, menu.id FROM rol CROSS JOIN menu
            WHERE rol.nombre = 'operador' AND menu.codigo = 'nivel3'
        """)
        with pytest.raises(sqlite3.IntegrityError):
            base.execute("""
                INSERT INTO menu (codigo, titulo, padre_id, nivel)
                SELECT 'nivel4', 'Nivel 4', id, 4 FROM menu WHERE codigo = 'nivel3'
            """)
    login = cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE})
    assert login.json()["menu"][0]["hijos"][0]["hijos"][0]["titulo"] == "Nivel 3"


def test_credenciales_invalidas_no_se_exponen_y_rechaza_otro_origen(acceso):
    cliente, _ = acceso
    assert (
        cliente.post("/acceso/login", json={"usuario": "ana", "clave": "incorrecta"}).status_code
        == 401
    )
    excesiva = "secreto" * 100
    respuesta = cliente.post("/acceso/login", json={"usuario": "ana", "clave": excesiva})
    assert respuesta.status_code == 422
    assert excesiva not in respuesta.text
    assert (
        cliente.post(
            "/acceso/login",
            json={"usuario": "ana", "clave": CLAVE},
            headers={"origin": "http://localhost:8888"},
        ).status_code
        == 403
    )
