"""Cambiar el nombre de un documento, borrarlo con lo que generó y borrar generaciones anteriores.

El LLM se simula como en test_ejecuciones_fase3. La trazabilidad en Neo4j no se toca nunca.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

from orchestrator import limpieza
from orchestrator.ejecuciones import DocumentoEnBorrado, RegistroEjecuciones
from orchestrator.generation.sistema import enlazar_directorio
from tests.test_ejecuciones_fase3 import _fase_1_y_2, _lanzar
from tests.test_ejecuciones_fase3 import entorno as entorno  # fixture compartida

pytestmark = pytest.mark.usefixtures("acceso_motor_simulado")

# --- Cambiar el nombre -------------------------------------------------------------------------


def _renombrar(entorno, nombre: str, id_documento: str | None = None):
    id_documento = id_documento or entorno["documento"].id
    return entorno["cliente"].patch(f"/documentos/{id_documento}", json={"nombre": nombre})


def test_cambiar_el_nombre_solo_cambia_la_ficha(entorno):
    original = entorno["documento"]
    respuesta = _renombrar(entorno, "  Tienda en línea v2.md ")

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["nombre"] == "Tienda en línea v2.md"
    assert respuesta.json()["id"] == original.id
    listado = entorno["cliente"].get("/documentos").json()
    assert [d["nombre"] for d in listado] == ["Tienda en línea v2.md"]
    # El archivo guardado conserva el nombre que generó el servidor.
    assert (entorno["documentos"] / f"{original.id}.md").is_file()


def test_el_nombre_nuevo_se_limpia_como_al_cargar(entorno):
    respuesta = _renombrar(entorno, "..\\..\\otra\\carpeta/req\x07uisitos.md")
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["nombre"] == "requisitos.md"


@pytest.mark.parametrize(
    "nombre",
    [
        "requisitos.pdf",  # el formato sale de la extensión: no puede cambiar
        "requisitos",
        "   ",
        "",
        "x" * 300 + ".md",
    ],
)
def test_cambiar_el_nombre_rechaza(entorno, nombre: str):
    respuesta = _renombrar(entorno, nombre)
    assert respuesta.status_code == 422, respuesta.text
    assert entorno["cliente"].get("/documentos").json()[0]["nombre"] == "requisitos.md"


def test_cambiar_el_nombre_de_un_documento_que_no_existe(entorno):
    assert _renombrar(entorno, "otro.md", "0" * 32).status_code == 404
    # El id solo admite 32 hexadecimales: lo demás no llega a tocar el disco (CWE-22).
    respuesta = entorno["cliente"].patch("/documentos/..%5C..%5Cotro", json={"nombre": "a.md"})
    assert respuesta.status_code == 422, respuesta.text


# --- Espacio y borrado -------------------------------------------------------------------------


def _con_dos_generaciones(entorno) -> list[Path]:
    _fase_1_y_2(entorno)
    _lanzar(entorno)
    _lanzar(entorno)
    return sorted(entorno["servicios"].glob(f"{entorno['documento'].id}-*"))


def _espacio(entorno) -> dict:
    respuesta = entorno["cliente"].get(f"/documentos/{entorno['documento'].id}/espacio")
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


def test_espacio_de_un_documento_recien_cargado(entorno):
    espacio = _espacio(entorno)
    assert espacio["generaciones"] == 0
    assert espacio["generaciones_anteriores"] == 0
    assert espacio["bytes_anteriores"] == 0
    assert espacio["bytes"] >= entorno["documento"].tamano


def test_espacio_cuenta_las_generaciones_anteriores_de_la_fase_3(entorno):
    generaciones = _con_dos_generaciones(entorno)
    assert len(generaciones) == 2
    espacio = _espacio(entorno)
    assert espacio["generaciones"] == 2
    assert espacio["generaciones_anteriores"] == 1
    assert 0 < espacio["bytes_anteriores"] < espacio["bytes"]


def test_borrar_generaciones_anteriores_deja_solo_la_ultima(entorno):
    anterior, ultima = _con_dos_generaciones(entorno)
    estado_antes = entorno["cliente"].get(f"/documentos/{entorno['documento'].id}/estado").json()

    respuesta = entorno["cliente"].delete(
        f"/documentos/{entorno['documento'].id}/generaciones-anteriores"
    )

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["borradas"] == 1
    assert respuesta.json()["bytes_liberados"] > 0
    assert not anterior.exists()
    assert ultima.is_dir()
    estado = entorno["cliente"].get(f"/documentos/{entorno['documento'].id}/estado").json()
    assert estado == estado_antes
    assert _espacio(entorno)["generaciones_anteriores"] == 0


def test_borrar_el_documento_quita_todo_lo_que_genero(entorno):
    _con_dos_generaciones(entorno)
    otro = _otro_documento(entorno)
    id_documento = entorno["documento"].id

    respuesta = entorno["cliente"].delete(f"/documentos/{id_documento}")

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["bytes_liberados"] > 0
    for carpeta in ("documentos", "requisitos", "arquitectura", "servicios"):
        assert not list(entorno[carpeta].glob(f"{id_documento}*")), carpeta
    assert [d["id"] for d in entorno["cliente"].get("/documentos").json()] == [otro]
    assert entorno["cliente"].get(f"/documentos/{id_documento}/estado").status_code == 404
    # El otro documento sigue intacto.
    assert entorno["cliente"].get(f"/documentos/{otro}/estado").status_code == 200
    assert not (entorno["documentos"].parent / limpieza.PAPELERA).exists() or not any(
        (entorno["documentos"].parent / limpieza.PAPELERA).iterdir()
    )


def test_si_un_archivo_no_se_puede_mover_no_se_borra_nada(entorno, monkeypatch):
    """Un archivo abierto en otro programa: lo ya movido vuelve a su sitio y la API dice 409."""
    _con_dos_generaciones(entorno)
    id_documento = entorno["documento"].id
    papelera = entorno["documentos"].parent / limpieza.PAPELERA
    antes = _todo_lo_del_documento(entorno, id_documento)
    mover = os.replace
    a_la_papelera = []

    def mover_o_fallar(origen, destino):
        if Path(destino).is_relative_to(papelera):
            a_la_papelera.append(origen)
            if len(a_la_papelera) == 2:
                raise PermissionError("en uso")
        mover(origen, destino)

    monkeypatch.setattr(limpieza.os, "replace", mover_o_fallar)
    respuesta = entorno["cliente"].delete(f"/documentos/{id_documento}")
    monkeypatch.undo()

    assert respuesta.status_code == 409, respuesta.text
    assert "ciérralo" in respuesta.json()["detail"]
    assert _todo_lo_del_documento(entorno, id_documento) == antes
    assert entorno["cliente"].get(f"/documentos/{id_documento}/estado").status_code == 200
    assert not any(papelera.iterdir())


def test_lo_que_no_vuelve_a_su_sitio_se_conserva_en_la_papelera(entorno, monkeypatch):
    """Si además falla devolver algo, no se borra: queda en una carpeta .pendiente que ningún
    borrado posterior vacía."""
    generaciones = _con_dos_generaciones(entorno)
    id_documento = entorno["documento"].id
    papelera = entorno["documentos"].parent / limpieza.PAPELERA
    mover = os.replace
    hacia = []

    def mover_o_fallar(origen, destino):
        if Path(destino).is_relative_to(papelera):
            hacia.append(origen)
            if len(hacia) == 2:
                raise PermissionError("en uso")
        elif Path(origen).is_relative_to(papelera):
            raise PermissionError("el antivirus lo tiene abierto")
        mover(origen, destino)

    monkeypatch.setattr(limpieza.os, "replace", mover_o_fallar)
    respuesta = entorno["cliente"].delete(f"/documentos/{id_documento}")
    monkeypatch.undo()

    assert respuesta.status_code == 409, respuesta.text
    assert ".papelera" in respuesta.json()["detail"]
    conservadas = list(papelera.glob(f"*{limpieza.PENDIENTE}/*-{generaciones[0].name}"))
    assert len(conservadas) == 1, list(papelera.rglob("*"))
    # Borrar otro documento vacía la papelera, pero no lo que quedó pendiente.
    otro = _otro_documento(entorno)
    assert entorno["cliente"].delete(f"/documentos/{otro}").status_code == 200
    assert conservadas[0].is_dir()


def test_un_fallo_que_no_es_un_archivo_abierto_no_lo_dice(entorno, monkeypatch):
    def fallar(origen, destino):
        raise OSError(18, "Los archivos están en discos distintos")

    monkeypatch.setattr(limpieza.os, "replace", fallar)
    respuesta = entorno["cliente"].delete(f"/documentos/{entorno['documento'].id}")
    monkeypatch.undo()

    assert respuesta.status_code == 409, respuesta.text
    assert "ciérralo" not in respuesta.json()["detail"]


def _todo_lo_del_documento(entorno, id_documento: str) -> list[Path]:
    return sorted(
        ruta
        for carpeta in ("documentos", "requisitos", "arquitectura", "servicios")
        for ruta in entorno[carpeta].glob(f"{id_documento}*")
    )


def test_sin_generaciones_no_hay_anteriores_que_borrar(entorno):
    respuesta = entorno["cliente"].delete(
        f"/documentos/{entorno['documento'].id}/generaciones-anteriores"
    )
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json() == {"bytes_liberados": 0, "borradas": 0}


def test_sin_una_generacion_completa_no_se_borra_ninguna(entorno):
    """«La última se conserva»: si ninguna dejó su sistema.json, no hay una última que conservar."""
    generaciones = _con_dos_generaciones(entorno)
    for carpeta in generaciones:
        (carpeta / "sistema.json").unlink()

    respuesta = entorno["cliente"].delete(
        f"/documentos/{entorno['documento'].id}/generaciones-anteriores"
    )

    assert respuesta.json()["borradas"] == 0
    assert all(carpeta.is_dir() for carpeta in generaciones)


@pytest.mark.parametrize("ruta", ["espacio", "generaciones-anteriores"])
def test_espacio_y_anteriores_de_un_documento_que_no_existe(entorno, ruta: str):
    metodo = entorno["cliente"].get if ruta == "espacio" else entorno["cliente"].delete
    assert metodo(f"/documentos/{'0' * 32}/{ruta}").status_code == 404


def test_borrar_un_documento_que_no_existe(entorno):
    assert entorno["cliente"].delete(f"/documentos/{'0' * 32}").status_code == 404
    respuesta = entorno["cliente"].delete("/documentos/..%5C..%5Csalida")
    assert respuesta.status_code == 422, respuesta.text


def test_no_se_borra_un_documento_mientras_el_motor_lo_procesa(entorno):
    _fase_1_y_2(entorno)
    liberar = _ocupar_el_motor(entorno)
    try:
        id_documento = entorno["documento"].id
        assert entorno["cliente"].delete(f"/documentos/{id_documento}").status_code == 409
        respuesta = entorno["cliente"].delete(f"/documentos/{id_documento}/generaciones-anteriores")
        assert respuesta.status_code == 409
        assert (entorno["documentos"] / f"{id_documento}.json").is_file()
    finally:
        liberar()


def test_borrar_el_documento_olvida_sus_ejecuciones_terminadas(entorno):
    _fase_1_y_2(entorno)
    _lanzar(entorno)
    assert entorno["cliente"].get("/ejecuciones").json()
    entorno["cliente"].delete(f"/documentos/{entorno['documento'].id}")
    assert entorno["cliente"].get("/ejecuciones").json() == []


def _en_otro_hilo(funcion) -> bool:
    """True si la función termina enseguida (no se quedó esperando un candado)."""
    hilo = threading.Thread(target=funcion, daemon=True)
    hilo.start()
    hilo.join(timeout=2)
    return not hilo.is_alive()


def _esperar_fin(ejecucion) -> None:
    limite = time.monotonic() + 5
    while not ejecucion.terminada and time.monotonic() < limite:
        time.sleep(0.01)
    assert ejecucion.terminada


def test_mientras_se_borra_el_motor_sigue_respondiendo():
    """El borrado reserva el documento, pero no retiene el candado del registro mientras mueve
    archivos: listar, consultar o arrancar otro documento no esperan a que termine."""
    registro = RegistroEjecuciones()
    with registro.sin_ejecutar("a" * 32):
        assert _en_otro_hilo(registro.listar)
        assert _en_otro_hilo(lambda: registro.obtener("x"))
        with pytest.raises(DocumentoEnBorrado):
            registro.iniciar("a" * 32, lambda ejecucion: None)
        otra, _ = registro.iniciar("b" * 32, lambda ejecucion: None)
    _esperar_fin(otra)


def test_al_terminar_el_borrado_se_libera_la_reserva_aunque_falle():
    registro = RegistroEjecuciones()
    with pytest.raises(OSError), registro.sin_ejecutar("a" * 32):
        raise OSError("disco lleno")
    ejecucion, _ = registro.iniciar("a" * 32, lambda ejecucion: None)
    _esperar_fin(ejecucion)


def test_no_se_lanza_una_fase_de_un_documento_que_se_esta_borrando(entorno, monkeypatch):
    _fase_1_y_2(entorno)
    dentro = threading.Event()
    soltar = threading.Event()
    tamano = limpieza.tamano

    def tamano_lento(ruta):
        dentro.set()
        soltar.wait(timeout=10)
        return tamano(ruta)

    monkeypatch.setattr(limpieza, "tamano", tamano_lento)
    id_documento = entorno["documento"].id
    borrado = threading.Thread(
        target=lambda: entorno["cliente"].delete(f"/documentos/{id_documento}"), daemon=True
    )
    borrado.start()
    try:
        assert dentro.wait(timeout=10)
        respuesta = entorno["cliente"].post(
            "/ejecuciones", json={"documento": id_documento, "fase": 2}
        )
        assert respuesta.status_code == 409, respuesta.text
        assert "borrando" in respuesta.json()["detail"]
    finally:
        soltar.set()
        borrado.join(timeout=10)


def test_la_lista_no_falla_si_se_borra_una_ficha_mientras_se_lee(entorno, monkeypatch):
    otro = _otro_documento(entorno)
    leer = Path.read_bytes

    def leer_o_desaparecer(ruta):
        if ruta.name == f"{entorno['documento'].id}.json":
            raise FileNotFoundError(ruta)
        return leer(ruta)

    monkeypatch.setattr(Path, "read_bytes", leer_o_desaparecer)
    respuesta = entorno["cliente"].get("/documentos")
    monkeypatch.undo()

    assert respuesta.status_code == 200, respuesta.text
    assert [d["id"] for d in respuesta.json()] == [otro]


def test_el_tamano_de_algo_que_desaparece_mientras_se_mide_es_cero(tmp_path: Path, monkeypatch):
    carpeta = tmp_path / "generacion"
    carpeta.mkdir()

    def desaparecer(ruta):
        raise FileNotFoundError(ruta)

    monkeypatch.setattr(Path, "iterdir", desaparecer)
    assert limpieza.tamano(carpeta) == 0


# --- Peticiones que cambian algo desde otra web (DNS rebinding) --------------------------------


def test_no_se_borra_desde_una_web_ajena_aunque_resuelva_a_127_0_0_1(entorno):
    """Con DNS rebinding, malo.example pasa a resolver a 127.0.0.1 y el navegador lo trata
    como el mismo origen: la cabecera Origin delata que la petición viene de otra web."""
    id_documento = entorno["documento"].id
    cabeceras = {"Origin": "http://malo.example:8000", "Host": "malo.example:8000"}

    respuesta = entorno["cliente"].delete(f"/documentos/{id_documento}", headers=cabeceras)
    renombrar = entorno["cliente"].patch(
        f"/documentos/{id_documento}", json={"nombre": "x.md"}, headers=cabeceras
    )

    assert respuesta.status_code == 403, respuesta.text
    assert renombrar.status_code == 403, renombrar.text
    assert respuesta.headers["X-Content-Type-Options"] == "nosniff"
    assert (entorno["documentos"] / f"{id_documento}.json").is_file()


@pytest.mark.parametrize(
    ("origen", "host"),
    [
        ("http://127.0.0.1:5173", "127.0.0.1:5173"),  # el proxy de Vite en desarrollo
        ("http://127.0.0.1:8000", "127.0.0.1:8000"),  # el dashboard compilado, mismo origen
        ("http://localhost:8000", "localhost:8000"),
        ("http://[::1]:8000", "[::1]:8000"),
        ("http://192.168.1.20:8000", "192.168.1.20:8000"),  # con --host 0.0.0.0, por IP
        (None, "testserver"),  # la CLI, curl y los clientes que no son un navegador
    ],
)
def test_desde_el_dashboard_y_sin_navegador_se_puede_cambiar(entorno, origen, host):
    cabeceras = {"Host": host} | ({"Origin": origen} if origen else {})
    respuesta = entorno["cliente"].patch(
        f"/documentos/{entorno['documento'].id}", json={"nombre": "otro.md"}, headers=cabeceras
    )
    assert respuesta.status_code == 200, respuesta.text


def test_una_ip_ajena_como_origen_no_vale(entorno):
    cabeceras = {"Origin": "http://192.168.1.20:8000", "Host": "127.0.0.1:8000"}
    respuesta = entorno["cliente"].delete(
        f"/documentos/{entorno['documento'].id}", headers=cabeceras
    )
    assert respuesta.status_code == 403, respuesta.text


# --- Borrado que no sigue enlaces --------------------------------------------------------------


def test_borrar_un_arbol_quita_el_enlace_y_no_lo_que_hay_detras(tmp_path: Path):
    compartidas = tmp_path / "compartidas"
    (compartidas / "paquete").mkdir(parents=True)
    (compartidas / "paquete" / "index.js").write_text("// compartido", encoding="utf-8")
    servicio = tmp_path / "servicio"
    (servicio / "src").mkdir(parents=True)
    (servicio / "src" / "main.ts").write_text("// servicio", encoding="utf-8")
    enlazar_directorio(servicio / "node_modules", compartidas)

    limpieza.borrar_arbol(servicio)

    assert not servicio.exists()
    assert (compartidas / "paquete" / "index.js").read_text(encoding="utf-8") == "// compartido"


def test_el_tamano_no_cuenta_lo_que_hay_detras_de_un_enlace(tmp_path: Path):
    compartidas = tmp_path / "compartidas"
    compartidas.mkdir()
    (compartidas / "grande.bin").write_bytes(b"x" * 10_000)
    servicio = tmp_path / "servicio"
    servicio.mkdir()
    (servicio / "a.txt").write_bytes(b"y" * 10)
    enlazar_directorio(servicio / "node_modules", compartidas)

    assert limpieza.tamano(servicio) == 10


@pytest.mark.skipif(
    os.name != "nt", reason="los archivos de solo lectura bloquean el borrado en Windows"
)
def test_borrar_un_arbol_con_archivos_de_solo_lectura(tmp_path: Path):
    carpeta = tmp_path / "servicio"
    carpeta.mkdir()
    archivo = carpeta / "bloqueado.txt"
    archivo.write_text("x", encoding="utf-8")
    archivo.chmod(0o444)
    limpieza.borrar_arbol(carpeta)
    assert not carpeta.exists()


# --- Auxiliares --------------------------------------------------------------------------------


def _otro_documento(entorno) -> str:
    from orchestrator.documentos import guardar_documento

    otro = guardar_documento(
        b"# Otro\n\nEl sistema permite registrar citas.", "otro.md", entorno["documentos"]
    )
    return otro.id


def _ocupar_el_motor(entorno):
    """Arranca una ejecución del documento que no termina hasta que se libera."""
    from orchestrator.api import app, registro_ejecuciones

    registro = app.dependency_overrides[registro_ejecuciones]()
    soltar = threading.Event()

    def trabajo(ejecucion):
        soltar.wait(timeout=10)

    registro.iniciar(entorno["documento"].id, trabajo, nombre_documento="requisitos.md", fase=3)
    return soltar.set


# --- Recargar la página mientras el motor trabaja ----------------------------------------------


def test_una_ejecucion_recien_creada_ya_dice_que_fase_lanzo(entorno):
    """Antes del primer evento, `fase_actual` es null: al recargar justo entonces el dashboard
    tomaba cualquier ejecución por la fase 1 y la pista no la marcaba en curso."""
    _fase_1_y_2(entorno)
    liberar = _ocupar_el_motor(entorno)
    try:
        en_curso = entorno["cliente"].get("/ejecuciones", params={"estado": "en_curso"}).json()
        assert [(e["fase"], e["fase_actual"]) for e in en_curso] == [(3, None)]
        estado = entorno["cliente"].get(f"/documentos/{entorno['documento'].id}/estado").json()
        assert {f["fase"]: f["estado"] for f in estado["fases"]}[3] == "en_curso"
    finally:
        liberar()


def test_la_creacion_responde_la_fase_pedida(entorno):
    _fase_1_y_2(entorno)
    id_ejecucion, _ = _lanzar(entorno)
    assert entorno["cliente"].get(f"/ejecuciones/{id_ejecucion}").json()["fase"] == 3
