"""El hook de ZAP mantiene vigente la cabecera Authorization durante todo el escaneo (fase 11).

El token de Keycloak vive 5 minutos y un escaneo de ZAP dura bastante más: sin renovarlo, el
servicio contesta 401 (`ERR_JWT_EXPIRED`) a casi todo lo que ZAP prueba después.
"""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path
from urllib.parse import parse_qs

import pytest

RAIZ = Path(__file__).resolve().parents[1]
URL = "http://keycloak:8080/realms/r/protocol/openid-connect/token"


@pytest.fixture
def hook(tmp_path, monkeypatch):
    especificacion = importlib.util.spec_from_file_location("zap_hook", RAIZ / "dast/zap-hook.py")
    modulo = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(modulo)
    monkeypatch.setattr(modulo, "AVISO", tmp_path / "token-sin-renovar")
    monkeypatch.setattr(modulo.time, "sleep", lambda _s: None)
    monkeypatch.setenv("ZAP_TOKEN_URL", URL)
    monkeypatch.setenv("ZAP_CLIENT_ID", "citas-cli")
    monkeypatch.setenv("ZAP_SITIO", "citas:3001")
    monkeypatch.setenv("ZAP_ACCESS_TOKEN", "acceso-0")
    monkeypatch.setenv("ZAP_REFRESH_TOKEN", "refresco-0")
    return modulo


class ZapFalso:
    def __init__(self) -> None:
        self.eventos: list[tuple] = []
        self.replacer = self

    def add_rule(self, **datos):
        self.eventos.append(("alta", datos["description"], datos["replacement"], datos))

    def remove_rule(self, description):
        self.eventos.append(("baja", description))


class Respuesta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _keycloak(hook, monkeypatch, *respuestas):
    peticiones = []
    pendientes = list(respuestas)

    def abrir(peticion, timeout):
        peticiones.append((peticion.full_url, parse_qs(peticion.data.decode())))
        siguiente = pendientes.pop(0)
        if isinstance(siguiente, Exception):
            raise siguiente
        return Respuesta(json.dumps(siguiente).encode())

    monkeypatch.setattr(hook.urllib.request, "urlopen", abrir)
    return peticiones


def test_al_empezar_pone_el_token_inicial_en_todas_las_peticiones(hook):
    zap = ZapFalso()

    sesion = hook.empezar(zap)

    alta = zap.eventos[0]
    assert alta[:3] == ("alta", "token-0", "Bearer acceso-0")
    assert alta[3]["matchtype"] == "REQ_HEADER" and alta[3]["matchstring"] == "Authorization"
    assert alta[3]["initiators"] == ""  # el spider, el escaneo activo y el pasivo
    assert alta[3]["url"] == r"^http://citas:3001/.*"  # el token no sale hacia otros sitios
    assert sesion.refresco == "refresco-0"


def test_renovar_pide_un_token_nuevo_con_el_refresco_y_sin_la_clave(hook, monkeypatch):
    peticiones = _keycloak(hook, monkeypatch, {"access_token": "acceso-1", "refresh_token": "r-1"})
    zap = ZapFalso()
    sesion = hook.empezar(zap)

    assert hook.renovar(zap, sesion) is True

    url, datos = peticiones[0]
    assert url == URL
    assert datos == {
        "grant_type": ["refresh_token"],
        "client_id": ["citas-cli"],
        "refresh_token": ["refresco-0"],
    }
    assert sesion.refresco == "r-1"  # Keycloak puede entregar uno nuevo en cada renovación


def test_la_regla_nueva_entra_antes_de_quitar_la_vieja_para_no_dejar_peticiones_sin_cabecera(
    hook, monkeypatch
):
    _keycloak(hook, monkeypatch, {"access_token": "acceso-1", "refresh_token": "r-1"})
    zap = ZapFalso()
    sesion = hook.empezar(zap)

    hook.renovar(zap, sesion)

    assert [e[:3] if e[0] == "alta" else e for e in zap.eventos] == [
        ("alta", "token-0", "Bearer acceso-0"),
        ("alta", "token-1", "Bearer acceso-1"),
        ("baja", "token-0"),
    ]


def test_si_keycloak_falla_reintenta_y_si_no_puede_deja_el_aviso(hook, monkeypatch):
    peticiones = _keycloak(hook, monkeypatch, OSError("caído"), OSError("caído"), OSError("caído"))
    zap = ZapFalso()
    sesion = hook.empezar(zap)

    assert hook.renovar(zap, sesion) is False

    assert len(peticiones) == hook.INTENTOS
    assert hook.AVISO.is_file()  # el motor lo lee: un escaneo con token vencido no es válido
    assert [e[0] for e in zap.eventos] == ["alta"]  # la regla anterior se queda


def test_un_fallo_pasajero_se_recupera_sin_dejar_aviso(hook, monkeypatch):
    _keycloak(hook, monkeypatch, OSError("caído"), {"access_token": "a", "refresh_token": "r"})
    sesion = hook.empezar(ZapFalso())

    assert hook.renovar(ZapFalso(), sesion) is True

    assert not hook.AVISO.exists()


def test_el_intervalo_es_menor_que_la_vida_del_token(hook):
    assert 0 < hook.INTERVALO_S < 300
