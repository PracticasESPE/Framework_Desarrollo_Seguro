"""Cómo se levantan VAmPI y crAPI para la calibración (#115).

Docker, git y el objetivo se sustituyen por dobles: aquí se comprueba qué se le pide a Docker,
cómo se obtiene el token y que lo que se baja es solo lo que se levantó.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from orchestrator.integration.calibracion_objetivos import (
    IMAGEN_VAMPI,
    IMAGENES_DE_CRAPI,
    Crapi,
    Vampi,
    objetivo_llamado,
)
from orchestrator.integration.compose import ErrorIntegracion

TOKEN = "token-de-prueba-que-no-sale-en-ninguna-orden"


class Docker:
    def __init__(self) -> None:
        self.ordenes: list[list[str]] = []
        self.entornos: list[dict[str, str]] = []

    def __call__(self, orden: list[str], carpeta: Path, entorno: dict[str, str]):
        self.ordenes.append(orden)
        self.entornos.append(entorno)
        if orden[:2] == ["docker", "port"]:
            return subprocess.CompletedProcess(orden, 0, "127.0.0.1:49153\n[::]:49153\n", "")
        return subprocess.CompletedProcess(orden, 0, "", "")

    def con(self, *palabras: str) -> list[list[str]]:
        return [o for o in self.ordenes if all(p in o for p in palabras)]


class Servidor:
    """Contesta como VAmPI y como crAPI, y apunta lo que se le pidió."""

    def __init__(self, vivo_tras: int = 0) -> None:
        self.pedidas: list[tuple[str, str, object]] = []
        self.sin_responder = vivo_tras

    def __call__(self, metodo: str, url: str, cuerpo: object = None, timeout: float = 10.0):
        self.pedidas.append((metodo, url, cuerpo))
        if self.sin_responder > 0:
            self.sin_responder -= 1
            raise ErrorIntegracion("sin respuesta")
        if url.endswith("/users/v1/login"):
            return 200, {"auth_token": TOKEN}
        if url.endswith("/identity/api/auth/login"):
            return 200, {"token": TOKEN}
        if url.endswith("/openapi.json"):
            return 200, {"openapi": "3.0.1", "servers": [{"url": "/"}], "paths": {}}
        return 200, {}


def _vampi(docker=None, servidor=None):
    docker = docker or Docker()
    servidor = servidor or Servidor()
    return Vampi(docker, servidor, esperar=lambda s: None), docker, servidor


# --- VAmPI ----------------------------------------------------------------------------------------


def test_vampi_se_levanta_con_la_imagen_fijada_y_en_modo_vulnerable():
    vampi, docker, _ = _vampi()

    vampi.levantar("vulnerable")

    (corrida,) = docker.con("run", IMAGEN_VAMPI)
    assert "vulnerable=1" in corrida and "tokentimetolive=3600" in corrida
    assert "@sha256:" in IMAGEN_VAMPI
    assert corrida[corrida.index("-p") + 1] == "127.0.0.1::5000"  # solo desde esta máquina


def test_vampi_en_modo_seguro_se_levanta_con_vulnerable_cero():
    vampi, docker, _ = _vampi()

    vampi.levantar("seguro")

    assert "vulnerable=0" in docker.con("run", IMAGEN_VAMPI)[0]


def test_vampi_entrega_el_destino_con_el_token_y_el_contrato_apuntando_a_la_red():
    vampi, _, _ = _vampi()

    destino = vampi.levantar("vulnerable")

    assert destino.token == TOKEN
    assert destino.sitio == "calib-vampi:5000" and destino.url == "http://calib-vampi:5000"
    assert destino.red == "calib-vampi"
    assert destino.contrato["servers"] == [{"url": "http://calib-vampi:5000"}]


def test_vampi_puebla_la_base_antes_de_iniciar_sesion():
    vampi, _, servidor = _vampi()

    vampi.levantar("vulnerable")

    rutas = [url.rsplit(":49153", 1)[1] for _, url, _ in servidor.pedidas]
    assert rutas.index("/createdb") < rutas.index("/users/v1/login")


def test_vampi_espera_a_que_el_objetivo_conteste():
    vampi, _, servidor = _vampi(servidor=Servidor(vivo_tras=3))

    vampi.levantar("vulnerable")

    assert sum(1 for m, u, _ in servidor.pedidas if u.endswith(":49153/")) == 4


def test_vampi_que_nunca_contesta_es_un_error():
    vampi, _, _ = _vampi(servidor=Servidor(vivo_tras=10_000))

    with pytest.raises(ErrorIntegracion, match="no respondió"):
        vampi.levantar("vulnerable")


def test_vampi_se_reinicia_y_vuelve_a_poblar_la_base():
    vampi, docker, servidor = _vampi()
    vampi.levantar("vulnerable")
    servidor.pedidas.clear()

    vampi.reiniciar()

    assert docker.con("restart", "calib-vampi")
    assert any(url.endswith("/createdb") for _, url, _ in servidor.pedidas)


def test_vampi_esta_vivo_segun_conteste_o_no():
    vampi, _, servidor = _vampi()
    vampi.levantar("vulnerable")

    assert vampi.esta_vivo() is True
    servidor.sin_responder = 1
    assert vampi.esta_vivo() is False


def test_vampi_baja_solo_su_contenedor_y_su_red():
    vampi, docker, _ = _vampi()
    vampi.levantar("vulnerable")

    vampi.bajar()

    assert docker.ordenes[-2:] == [
        ["docker", "rm", "-f", "calib-vampi"],
        ["docker", "network", "rm", "calib-vampi"],
    ]


def test_el_token_no_viaja_en_ninguna_orden_de_docker():
    vampi, docker, _ = _vampi()

    vampi.levantar("vulnerable")

    assert not any(TOKEN in " ".join(o) for o in docker.ordenes)


# --- crAPI ----------------------------------------------------------------------------------------


def _crapi(tmp_path):
    docker, servidor = Docker(), Servidor()
    crapi = Crapi(tmp_path, docker, servidor, esperar=lambda s: None)
    fuente = tmp_path / "crapi-fuente"
    (fuente / "openapi-spec").mkdir(parents=True)
    (fuente / "deploy" / "docker").mkdir(parents=True)
    (fuente / "deploy" / "docker" / "docker-compose.yml").write_text("services: {}", "utf-8")
    (fuente / "openapi-spec" / "crapi-openapi-spec.json").write_text(
        '{"openapi":"3.0.1","servers":[{"url":"http://localhost:8888"}],"paths":{}}',
        encoding="utf-8",
    )
    return crapi, docker, servidor


def test_crapi_se_levanta_sin_tls_y_sin_el_chatbot(tmp_path):
    crapi, docker, _ = _crapi(tmp_path)

    crapi.levantar("vulnerable")

    assert not docker.con("clone")  # la fuente ya estaba
    (arriba,) = docker.con("up")
    assert "calib-crapi" in arriba and "crapi-web" in arriba and "--wait" in arriba
    assert "crapi-chatbot" not in arriba  # necesita la clave de un LLM
    assert docker.entornos[docker.ordenes.index(arriba)]["TLS_ENABLED"] == "false"


def test_crapi_clona_la_version_fijada_si_no_la_tiene(tmp_path):
    docker, servidor = Docker(), Servidor()
    crapi = Crapi(tmp_path, docker, servidor, esperar=lambda s: None)

    with pytest.raises(ErrorIntegracion):  # el doble de git no crea nada: falta el contrato
        crapi.levantar("vulnerable")

    (clon,) = docker.con("clone")
    assert clon[clon.index("--branch") + 1] == "v1.1.6" and "--depth" in clon


def test_crapi_publica_solo_un_puerto_propio_para_no_chocar_con_otros_proyectos(tmp_path):
    """El compose de crAPI publica el 8025 (mailhog), el 8443 y otros: en una máquina con otros
    proyectos suelen estar ocupados y `up` falla. Solo hace falta la web, en un puerto propio."""
    crapi, docker, servidor = _crapi(tmp_path)

    crapi.levantar("vulnerable")

    (arriba,) = docker.con("up")
    archivos = [arriba[i + 1] for i, p in enumerate(arriba) if p == "-f"]
    assert len(archivos) == 2 and archivos[1].endswith("docker-compose.calibracion.yml")
    override = Path(archivos[1]).read_text(encoding="utf-8")
    assert "!reset" in override and "127.0.0.1:18888:80" in override
    # nginx no arranca si no resuelve el chatbot, que no se levanta (pide la clave de un LLM)
    assert "crapi-chatbot" in override
    assert all(":18888/" in url for _, url, _ in servidor.pedidas)


def test_crapi_usa_rutas_absolutas_porque_git_y_compose_corren_en_su_carpeta(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    docker = Docker()
    crapi = Crapi(Path("calibracion/crapi"), docker, Servidor(), esperar=lambda s: None)

    with pytest.raises(ErrorIntegracion):  # el doble de git no crea el clon
        crapi.levantar("vulnerable")

    (clon,) = docker.con("clone")
    assert Path(clon[-1]).is_absolute() and Path(clon[-1]).parent.name == "crapi"


def test_crapi_usa_imagenes_fijadas_por_su_contenido(tmp_path):
    """El compose de crAPI usa `latest`: sin fijar el digest, dos calibraciones no compararían lo
    mismo."""
    crapi, docker, _ = _crapi(tmp_path)

    crapi.levantar("vulnerable")

    (arriba,) = docker.con("up")
    override = Path([arriba[i + 1] for i, p in enumerate(arriba) if p == "-f"][1]).read_text(
        "utf-8"
    )
    for servicio in ("crapi-identity", "crapi-community", "crapi-workshop", "crapi-web", "mailhog"):
        assert f"  {servicio}:\n    image: " in override
    assert override.count("@sha256:") == len(IMAGENES_DE_CRAPI) == 7


def test_crapi_registra_un_usuario_y_entrega_su_token(tmp_path):
    crapi, _, servidor = _crapi(tmp_path)

    destino = crapi.levantar("vulnerable")

    assert destino.token == TOKEN
    assert any(
        m == "POST" and u.endswith("/identity/api/auth/signup") for m, u, _ in servidor.pedidas
    )
    assert destino.contrato["servers"] == [{"url": "http://crapi-web:80"}]
    assert destino.sitio == "crapi-web:80" and destino.red == "calib-crapi_default"


def test_crapi_baja_su_proyecto_con_sus_volumenes(tmp_path):
    crapi, docker, _ = _crapi(tmp_path)
    crapi.levantar("vulnerable")

    crapi.bajar()

    (abajo,) = docker.con("down")
    assert "calib-crapi" in abajo and "-v" in abajo


def test_crapi_no_tiene_modo_seguro(tmp_path):
    assert _crapi(tmp_path)[0].modos == ("vulnerable",)


# --- Elegir el objetivo ---------------------------------------------------------------------------


def test_se_elige_el_objetivo_por_su_nombre(tmp_path):
    assert objetivo_llamado("vampi", tmp_path, Docker()).nombre == "vampi"
    assert objetivo_llamado("crapi", tmp_path, Docker()).nombre == "crapi"


def test_un_objetivo_desconocido_es_un_error(tmp_path):
    with pytest.raises(ErrorIntegracion, match="vampi, crapi"):
        objetivo_llamado("dvwa", tmp_path, Docker())
