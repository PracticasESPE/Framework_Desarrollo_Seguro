"""`framework respaldo`: copia del repositorio, de Neo4j y de los volúmenes (#106).

Git y Docker se sustituyen por un doble que anota las órdenes y deja los archivos que dejarían.
Aquí se comprueba qué se les pide y qué queda en la carpeta del respaldo; que Neo4j se vuelva a
cargar de verdad se comprobó a mano con un volcado real (docs/respaldo.md).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orchestrator import respaldo
from orchestrator.cli import app
from orchestrator.respaldo import ErrorRespaldo, Opciones, crear_respaldo, verificar_respaldo

RAIZ = Path(__file__).resolve().parent.parent
COMMIT = "9f2c1ab4e6d0c8a1b2c3d4e5f60718293a4b5c6d"
AHORA = datetime(2026, 12, 18, 21, 30)


def _montaje(orden: list[str]) -> Path | None:
    """La carpeta del anfitrión que la orden monta en /respaldo."""
    for parte in orden:
        if parte.endswith(":/respaldo"):
            return Path(parte.rsplit(":/respaldo", 1)[0])
    return None


class Simulado:
    """Responde como git y docker, y deja los archivos que cada orden dejaría."""

    def __init__(self, sucio: bool = False, falla: str = "", imagenes: str = "") -> None:
        self.ordenes: list[list[str]] = []
        self.sucio = sucio
        self.falla = falla
        self.imagenes = imagenes
        self.presentes = set(imagenes.split())

    def __call__(self, orden: list[str], carpeta: Path) -> subprocess.CompletedProcess:
        self.ordenes.append(orden)
        texto = " ".join(orden)
        if self.falla and self.falla in texto:
            return subprocess.CompletedProcess(orden, 1, "", "falló a propósito")
        return subprocess.CompletedProcess(orden, 0, self._salida(orden, texto), "")

    def _salida(self, orden: list[str], texto: str) -> str:
        if orden[:2] == ["git", "rev-parse"]:
            return "main\n" if "--abbrev-ref" in orden else f"{COMMIT}\n"
        if orden[:2] == ["git", "status"]:
            return " M orchestrator/cli.py\n" if self.sucio else ""
        if "config --images" in texto:
            return "\n".join(self.imagenes.split()) + "\n"
        if orden[:3] == ["docker", "image", "inspect"]:
            return "[]" if orden[3] in self.presentes else ""
        self._dejar_archivos(orden)
        return ""

    def _dejar_archivos(self, orden: list[str]) -> None:
        if orden[:3] == ["git", "bundle", "create"]:
            Path(orden[3]).write_bytes(b"bundle")
        elif orden[:2] == ["docker", "save"]:
            Path(orden[orden.index("-o") + 1]).write_bytes(b"imagenes")
        elif (carpeta := _montaje(orden)) is not None and "neo4j-admin" in orden:
            (carpeta / "neo4j.dump").write_bytes(b"volcado")
        elif carpeta is not None and "tar" in orden:
            (carpeta / orden[orden.index("czf") + 1].rsplit("/", 1)[1]).write_bytes(b"volumen")

    def con(self, *fragmentos: str) -> list[list[str]]:
        return [o for o in self.ordenes if all(f in " ".join(o) for f in fragmentos)]


@pytest.fixture
def destino(tmp_path) -> Path:
    return tmp_path / "respaldos"


def _crear(destino: Path, doble: Simulado, **cambios):
    return crear_respaldo(RAIZ, Opciones(destino=destino, **cambios), doble, lambda: AHORA)


# --- Qué queda en el respaldo --------------------------------------------------------------------


def test_deja_el_repositorio_el_volcado_de_neo4j_y_los_dos_volumenes(destino):
    resultado = _crear(destino, Simulado())

    assert resultado.carpeta.name == "respaldo-20261218-2130-9f2c1ab"
    nombres = {a.name for a in resultado.carpeta.iterdir()}
    assert {"repositorio.bundle", "neo4j.dump", "salida.tar.gz", "datos.tar.gz"} <= nombres
    assert {"MANIFIESTO.json", "LEEME.md"} <= nombres


def test_el_manifiesto_trae_commit_rama_y_sha256_de_cada_archivo(destino):
    carpeta = _crear(destino, Simulado()).carpeta

    manifiesto = json.loads((carpeta / "MANIFIESTO.json").read_text(encoding="utf-8"))

    assert manifiesto["commit"] == COMMIT
    assert manifiesto["rama"] == "main"
    assert manifiesto["fecha"] == "2026-12-18T21:30:00"
    esperado = hashlib.sha256(b"volcado").hexdigest()
    assert manifiesto["archivos"]["neo4j.dump"] == {"sha256": esperado, "bytes": 7}


def test_el_manifiesto_avisa_si_hay_cambios_sin_commit_que_el_bundle_no_lleva(destino):
    carpeta = _crear(destino, Simulado(sucio=True)).carpeta

    manifiesto = json.loads((carpeta / "MANIFIESTO.json").read_text(encoding="utf-8"))

    assert manifiesto["cambios_sin_commit"] is True
    assert "sin commit" in (carpeta / "LEEME.md").read_text(encoding="utf-8")


def test_el_env_no_se_copia_y_el_leeme_dice_donde_guardarlo(destino):
    carpeta = _crear(destino, Simulado()).carpeta

    assert not any(".env" in a.name for a in carpeta.iterdir())
    leeme = (carpeta / "LEEME.md").read_text(encoding="utf-8")
    assert ".env" in leeme and "gestor de contraseñas" in leeme


def test_el_leeme_avisa_de_los_secretos_que_si_van_dentro_de_los_volumenes(destino):
    leeme = (_crear(destino, Simulado()).carpeta / "LEEME.md").read_text(encoding="utf-8")

    assert "de cada sistema generado" in leeme  # el .env de cada sistema va dentro de salida
    assert "No los subas" in leeme


def test_el_leeme_explica_como_restaurar_cada_parte(destino):
    leeme = (_crear(destino, Simulado()).carpeta / "LEEME.md").read_text(encoding="utf-8")

    for pista in ("git clone", "database load neo4j", "framework respaldo verificar"):
        assert pista in leeme


# --- Neo4j ---------------------------------------------------------------------------------------


def test_neo4j_se_apaga_para_volcar_y_se_vuelve_a_encender(destino):
    doble = Simulado()

    _crear(destino, doble)

    textos = [" ".join(o) for o in doble.ordenes]
    parar = next(i for i, t in enumerate(textos) if "stop neo4j" in t)
    volcar = next(i for i, t in enumerate(textos) if "neo4j-admin" in t)
    encender = next(i for i, t in enumerate(textos) if "start neo4j" in t)
    assert parar < volcar < encender


def test_si_el_volcado_falla_neo4j_se_vuelve_a_encender_igual(destino):
    doble = Simulado(falla="neo4j-admin")

    with pytest.raises(ErrorRespaldo, match="neo4j"):
        _crear(destino, doble)

    assert doble.con("start neo4j")


def test_si_neo4j_no_vuelve_a_encender_se_avisa_en_voz_alta(destino):
    doble = Simulado(falla="start neo4j")

    with pytest.raises(ErrorRespaldo, match="volver a encender"):
        _crear(destino, doble)


# --- Volúmenes e imágenes ------------------------------------------------------------------------


def test_los_volumenes_no_llevan_lo_que_npm_reconstruye(destino):
    doble = Simulado()

    _crear(destino, doble)

    for orden in doble.con("czf"):
        assert "--exclude=node_modules" in orden and "--exclude=.dependencias" in orden


def test_sin_la_opcion_no_se_guardan_imagenes(destino):
    doble = Simulado(imagenes="neo4j:5.26 framework-geo:local")

    carpeta = _crear(destino, doble).carpeta

    assert not doble.con("docker save")
    assert not (carpeta / "imagenes.tar").exists()


def test_con_la_opcion_se_guardan_solo_las_imagenes_que_existen_aqui(destino):
    doble = Simulado(imagenes="neo4j:5.26 framework-geo:local")
    doble.presentes = {"neo4j:5.26"}

    carpeta = _crear(destino, doble, con_imagenes=True).carpeta

    (guardar,) = doble.con("docker save")
    assert "neo4j:5.26" in guardar and "framework-geo:local" not in guardar
    manifiesto = json.loads((carpeta / "MANIFIESTO.json").read_text(encoding="utf-8"))
    assert manifiesto["imagenes"] == ["neo4j:5.26"]
    assert manifiesto["imagenes_ausentes"] == ["framework-geo:local"]


# --- Errores -------------------------------------------------------------------------------------


def test_no_pisa_un_respaldo_que_ya_existe(destino):
    _crear(destino, Simulado())

    with pytest.raises(ErrorRespaldo, match="ya existe"):
        _crear(destino, Simulado())


def test_si_git_falla_dice_cual_fue_el_paso(destino):
    with pytest.raises(ErrorRespaldo, match="repositorio"):
        _crear(destino, Simulado(falla="git bundle"))


# --- Verificar -----------------------------------------------------------------------------------


def test_un_respaldo_intacto_se_verifica(destino):
    carpeta = _crear(destino, Simulado()).carpeta

    assert verificar_respaldo(carpeta) == []


def test_verificar_detecta_un_archivo_alterado_y_uno_que_falta(destino):
    carpeta = _crear(destino, Simulado()).carpeta
    (carpeta / "neo4j.dump").write_bytes(b"alterado")
    (carpeta / "datos.tar.gz").unlink()

    problemas = verificar_respaldo(carpeta)

    assert any("neo4j.dump" in p and "no coincide" in p for p in problemas)
    assert any("datos.tar.gz" in p and "falta" in p for p in problemas)


def test_verificar_una_carpeta_sin_manifiesto_lo_dice(tmp_path):
    with pytest.raises(ErrorRespaldo, match="MANIFIESTO"):
        verificar_respaldo(tmp_path)


# --- El comando y el repositorio -----------------------------------------------------------------


def test_el_comando_crea_y_luego_verifica(destino, monkeypatch):
    llamadas = []

    def crear(raiz, opciones, *args):
        llamadas.append(opciones)
        carpeta = destino / "respaldo-x"
        carpeta.mkdir(parents=True)
        return respaldo.ResultadoRespaldo(carpeta=carpeta, archivos=["neo4j.dump"])

    monkeypatch.setattr(respaldo, "crear_respaldo", crear)
    monkeypatch.setattr(respaldo, "verificar_respaldo", lambda carpeta: [])

    resultado = CliRunner().invoke(
        app, ["respaldo", "crear", "--destino", str(destino), "--con-imagenes"]
    )

    assert resultado.exit_code == 0, resultado.output
    assert llamadas[0].con_imagenes is True
    assert "respaldo-x" in resultado.output


def test_el_comando_falla_con_codigo_1_si_el_respaldo_no_se_puede_crear(destino, monkeypatch):
    def crear(*args):
        raise ErrorRespaldo("no hay Docker")

    monkeypatch.setattr(respaldo, "crear_respaldo", crear)

    resultado = CliRunner().invoke(app, ["respaldo", "crear", "--destino", str(destino)])

    assert resultado.exit_code == 1
    assert "no hay Docker" in resultado.output and "Traceback" not in resultado.output


def test_los_respaldos_no_se_suben_a_git():
    ignorado = (RAIZ / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert "respaldo/" in ignorado  # llevan las cuentas del panel y los documentos de los clientes
