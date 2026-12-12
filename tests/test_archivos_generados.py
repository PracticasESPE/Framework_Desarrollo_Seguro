"""Repositorio de archivos generados: lecturas que no se estorban, archivos de control protegidos,
rutas que no salen de lo del documento y todas las rutas del motor detrás de la sesión.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from orchestrator import archivos_generados
from orchestrator.acceso import exigir_operador
from orchestrator.api import app, registro_ejecuciones
from orchestrator.documentos import DocumentoCargado, guardar_documento
from orchestrator.ejecuciones import RegistroEjecuciones
from orchestrator.generation.sistema import enlazar_directorio
from tests.test_acceso import CLAVE
from tests.test_acceso import acceso as acceso  # fixture compartida

GENERACION = "20261212-120000"


def _sesion_con_documento(acceso) -> tuple[object, Path, DocumentoCargado]:
    cliente, base = acceso
    salida = base.parent.parent
    documento = guardar_documento(b"# Requisitos", "requisitos.md", salida / "documentos")
    assert cliente.post("/acceso/login", json={"usuario": "ana", "clave": CLAVE}).status_code == 200
    return cliente, salida, documento


def _con_generacion(salida: Path, documento: DocumentoCargado) -> Path:
    generacion = salida / "servicios" / f"{documento.id}-{GENERACION}"
    (generacion / "pedidos").mkdir(parents=True)
    (generacion / "pedidos" / "main.ts").write_text("export {}", encoding="utf-8")
    (generacion / "sistema.json").write_text("{}", encoding="utf-8")
    return generacion


def _ruta(salida: Path, *partes: str) -> str:
    return "/".join((salida.name, *partes))


def _ocupar_el_motor(monkeypatch, documento: DocumentoCargado):
    registro = RegistroEjecuciones()
    monkeypatch.setitem(app.dependency_overrides, registro_ejecuciones, lambda: registro)
    soltar = threading.Event()
    registro.iniciar(
        documento.id, lambda ejecucion: soltar.wait(timeout=10), nombre_documento="r.md", fase=3
    )
    return soltar.set


# --- Las lecturas no se estorban ---------------------------------------------------------------


def test_ver_un_archivo_mientras_se_descarga_otra_carpeta(acceso, monkeypatch):
    """Antes, la vista y la descarga reservaban el documento como un borrado: la segunda daba
    409 «Se está borrando este documento» sin que se borrara nada."""
    cliente, salida, documento = _sesion_con_documento(acceso)
    generacion = _con_generacion(salida, documento)
    url = f"/documentos/{documento.id}/archivos"
    carpeta = _ruta(salida, "servicios", generacion.name, "pedidos")
    archivo = f"{carpeta}/main.ts"

    dentro, soltar = threading.Event(), threading.Event()
    armar_zip = archivos_generados._zip_generado

    def zip_lento(ruta):
        dentro.set()
        soltar.wait(timeout=10)
        return armar_zip(ruta)

    monkeypatch.setattr(archivos_generados, "_zip_generado", zip_lento)
    descarga = []
    hilo = threading.Thread(
        target=lambda: descarga.append(cliente.get(f"{url}/descarga", params={"ruta": carpeta})),
        daemon=True,
    )
    hilo.start()
    try:
        assert dentro.wait(timeout=10)
        vista = cliente.get(f"{url}/vista", params={"ruta": archivo})
        segunda = cliente.get(f"{url}/descarga", params={"ruta": archivo})
        assert vista.status_code == 200, vista.text
        assert vista.json()["texto"] == "export {}"
        assert segunda.status_code == 200, segunda.text
    finally:
        soltar.set()
        hilo.join(timeout=10)
    assert descarga[0].status_code == 200


def test_se_puede_ver_y_descargar_mientras_el_motor_procesa_el_documento(acceso, monkeypatch):
    """Leer no cambia nada: solo borrar exige que el motor haya terminado con el documento."""
    cliente, salida, documento = _sesion_con_documento(acceso)
    generacion = _con_generacion(salida, documento)
    url = f"/documentos/{documento.id}/archivos"
    archivo = _ruta(salida, "servicios", generacion.name, "pedidos", "main.ts")
    liberar = _ocupar_el_motor(monkeypatch, documento)
    try:
        assert cliente.get(f"{url}/vista", params={"ruta": archivo}).status_code == 200
        assert cliente.get(f"{url}/descarga", params={"ruta": archivo}).status_code == 200
        assert cliente.delete(url, params={"ruta": archivo}).status_code == 409
        assert (generacion / "pedidos" / "main.ts").is_file()
    finally:
        liberar()


# --- Borrar un archivo suelto no descuadra el documento ------------------------------------------


def test_no_se_borra_el_sistema_json_de_una_generacion(acceso):
    """Ese archivo define cuál es la última generación: sin él, «Borrar generaciones anteriores»
    podría llevarse la más reciente."""
    cliente, salida, documento = _sesion_con_documento(acceso)
    generacion = _con_generacion(salida, documento)
    url = f"/documentos/{documento.id}/archivos"

    respuesta = cliente.delete(
        url, params={"ruta": _ruta(salida, "servicios", generacion.name, "sistema.json")}
    )

    assert respuesta.status_code == 409, respuesta.text
    assert "generación" in respuesta.json()["detail"]
    assert (generacion / "sistema.json").is_file()


def test_se_puede_borrar_una_generacion_entera_y_lo_demas_de_ella(acceso):
    cliente, salida, documento = _sesion_con_documento(acceso)
    generacion = _con_generacion(salida, documento)
    url = f"/documentos/{documento.id}/archivos"
    main = _ruta(salida, "servicios", generacion.name, "pedidos", "main.ts")

    assert cliente.delete(url, params={"ruta": main}).status_code == 200
    assert not (generacion / "pedidos" / "main.ts").exists()
    entera = _ruta(salida, "servicios", generacion.name)
    assert cliente.delete(url, params={"ruta": entera}).status_code == 200
    assert not generacion.exists()


# --- Las rutas no salen de lo que generó el documento ----------------------------------------


def test_renombrar_y_borrar_dejan_constancia_de_quien_lo_hizo(acceso, caplog):
    cliente, salida, documento = _sesion_con_documento(acceso)
    generacion = _con_generacion(salida, documento)
    caplog.set_level(logging.INFO, logger="framework.auditoria")
    url = f"/documentos/{documento.id}"

    assert cliente.patch(url, json={"nombre": "nuevo.md"}).status_code == 200
    ruta = _ruta(salida, "servicios", generacion.name, "pedidos")
    assert cliente.delete(f"{url}/archivos", params={"ruta": ruta}).status_code == 200
    assert cliente.delete(f"{url}/generaciones-anteriores").status_code == 200
    assert cliente.delete(url).status_code == 200

    eventos = [
        json.loads(r.getMessage()) for r in caplog.records if r.name == "framework.auditoria"
    ]
    assert [e["evento"] for e in eventos if "documento" in e] == [
        "documento_renombrado",
        "archivo_borrado",
        "generaciones_borradas",
        "documento_borrado",
    ]
    assert {e["usuario"] for e in eventos} == {"ana"}
    assert {e["documento"] for e in eventos if "documento" in e} == {documento.id}


@pytest.mark.parametrize(
    "construir",
    [
        lambda s, g: "../datos/acceso.sqlite3",
        lambda s, g: f"{s}/servicios/{g}/../../datos/acceso.sqlite3",
        lambda s, g: f"{s}/servicios/{g}/pedidos/../../../datos/acceso.sqlite3",
        lambda s, g: f"{s}/servicios/{g}\\..\\..\\datos\\acceso.sqlite3",
        lambda s, g: f"{s}/servicios/{g}/pedidos/..\\..\\sistema.json",
        lambda s, g: f"/{s}/servicios/{g}/sistema.json",
        lambda s, g: "C:/Windows/win.ini",
        lambda s, g: f"{s}/servicios/{g}/pedidos/main.ts:secreto",
        lambda s, g: f"{s}/servicios/{g}/pedidos/main.ts.",
        lambda s, g: f"{s}/servicios/{g}/pedidos/main.ts ",
        lambda s, g: f"{s}/servicios/{g}/pedidos/node_modules",
        lambda s, g: f"{s}/servicios/{g}/.git/config",
        lambda s, g: f"{s}/servicios/{g}/.env",
        lambda s, g: f"{s}/servicios/{g}/NUL",
        lambda s, g: f"{s}/servicios/{'b' * 32}-{GENERACION}/sistema.json",
        lambda s, g: f"{s}/documentos/{'a' * 32}.json",
    ],
)
def test_una_ruta_que_sale_de_lo_generado_no_se_lee_ni_se_borra(acceso, construir):
    cliente, salida, documento = _sesion_con_documento(acceso)
    generacion = _con_generacion(salida, documento)
    (generacion / ".env").write_text("SECRETO=1", encoding="utf-8")
    url = f"/documentos/{documento.id}/archivos"
    ruta = construir(salida.name, generacion.name)

    for accion in (
        lambda: cliente.get(f"{url}/vista", params={"ruta": ruta}),
        lambda: cliente.get(f"{url}/descarga", params={"ruta": ruta}),
        lambda: cliente.get(url, params={"carpeta": ruta}),
        lambda: cliente.delete(url, params={"ruta": ruta}),
    ):
        assert accion().status_code == 404, ruta
    assert (salida / "datos" / "acceso.sqlite3").is_file()
    assert (generacion / "sistema.json").is_file()
    assert (generacion / ".env").is_file()


def test_los_enlaces_no_se_listan_ni_se_recorren(acceso, tmp_path_factory):
    """El node_modules de cada servicio es un enlace a las dependencias compartidas: ni se ve,
    ni se descarga, ni se entra en él."""
    cliente, salida, documento = _sesion_con_documento(acceso)
    generacion = _con_generacion(salida, documento)
    fuera = tmp_path_factory.mktemp("fuera")
    (fuera / "secreto.txt").write_text("no sale", encoding="utf-8")
    enlazar_directorio(generacion / "pedidos" / "dependencias", fuera)
    url = f"/documentos/{documento.id}/archivos"
    carpeta = _ruta(salida, "servicios", generacion.name, "pedidos")

    hijos = cliente.get(url, params={"carpeta": carpeta}).json()
    assert [hijo["ruta"].rsplit("/", 1)[-1] for hijo in hijos] == ["main.ts"]
    enlace = f"{carpeta}/dependencias"
    assert cliente.get(f"{url}/vista", params={"ruta": enlace}).status_code == 404
    assert cliente.get(f"{url}/vista", params={"ruta": f"{enlace}/secreto.txt"}).status_code == 404
    assert cliente.delete(url, params={"ruta": enlace}).status_code == 404
    zip_ = cliente.get(f"{url}/descarga", params={"ruta": carpeta})
    assert zip_.status_code == 200
    assert b"secreto" not in zip_.content
    assert (fuera / "secreto.txt").read_text(encoding="utf-8") == "no sale"


# --- Todo el motor está detrás de la sesión -------------------------------------------------


PUBLICAS = {"/salud", "/", "/index.html"}


def _depende_de(dependiente, funcion) -> bool:
    return any(sub.call is funcion or _depende_de(sub, funcion) for sub in dependiente.dependencies)


def test_toda_ruta_nueva_exige_la_sesion_salvo_las_publicas():
    """Una ruta que se registre con @app en vez de @motor quedaría pública sin que nada fallara."""
    sin_sesion = [
        f"{', '.join(sorted(ruta.methods))} {ruta.path}"
        for ruta in app.routes
        if isinstance(ruta, APIRoute)
        and ruta.path not in PUBLICAS
        and not ruta.path.startswith("/acceso/")
        and not _depende_de(ruta.dependant, exigir_operador)
    ]
    assert sin_sesion == []
