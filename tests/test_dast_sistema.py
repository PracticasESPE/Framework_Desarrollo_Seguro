"""`framework integracion dast`: ZAP autenticado y Nuclei sobre cada servicio del sistema (fase 11).

Docker, git y node se sustituyen por un doble: aquí se comprueba qué se le pide a cada herramienta,
con qué credenciales y qué se guarda de lo que responde, no que ZAP o Nuclei ataquen (eso lo hace
el pipeline con el sistema levantado).
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema, ServicioGenerado
from orchestrator.integration import dast
from orchestrator.integration.compose import ErrorIntegracion
from orchestrator.integration.dast import (
    IMAGEN_NUCLEI,
    IMAGEN_ZAP,
    PLANTILLAS_NUCLEI,
    VECTOR_RUTA_DE_LA_URL,
    VECTORES_INYECTABLES,
    VECTORES_POR_DEFECTO_DE_ZAP,
    Opciones,
    probar_dast,
)

RAIZ = Path(__file__).resolve().parents[1]
CLAVE = "clave-de-prueba-que-no-debe-salir-en-ninguna-orden"
TOKEN = "eyJhbGciOiJSUzI1NiJ9.cuerpo-del-token.firma"
REALM = "sistema-prueba"
RED = "sistema_gateway"

ZAP_JSON = json.dumps(
    {
        "site": [
            {
                "alerts": [
                    {"riskcode": "3", "name": "SQL Injection"},
                    {"riskcode": "2", "name": "Cabecera ausente"},
                    {"riskcode": "2", "name": "Otra cabecera"},
                    {"riskcode": "1", "name": "Aviso"},
                    {"riskcode": "0", "name": "Informativa"},
                ]
            }
        ]
    }
)
ARRANQUE_FALLIDO = "ERROR Terminating ZAP, unable to start the main proxy.\nAddress already in use"
ZAP_LIMPIO = json.dumps({"site": [{"alerts": []}]})
SARIF_VACIO = {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "ZAP"}}, "results": []}]}
COINCIDENCIAS = "\n".join(
    json.dumps({"template-id": f"t{i}", "info": {"severity": s}})
    for i, s in enumerate(["critical", "high", "medium", "medium", "low"])
)
SARIF_NUCLEI = json.dumps(
    {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "Nuclei"}}, "results": []}]}
)
CONTRATO = {
    "openapi": "3.0.0",
    "servers": [{"url": "http://localhost:3000"}],
    "paths": {"/api/{x}/cita/{id}": {"get": {}}, "/api/{x}/cita": {"get": {}, "post": {}}},
}


def _sistema(carpeta: Path, *nombres: str) -> Path:
    servicios = [
        ServicioGenerado(
            servicio=nombre,
            carpeta=nombre,
            puerto=3001 + i,
            base_datos=f"{nombre}_db",
            prefijo=f"/api/{nombre}",
            estructura_valida=True,
        )
        for i, nombre in enumerate(nombres)
    ]
    resumen = ResultadoSistema(
        documento="doc", carpeta=str(carpeta), compilado=True, servicios=servicios
    )
    (carpeta / ARCHIVO_RESUMEN).write_text(resumen.model_dump_json(), encoding="utf-8")
    (carpeta / ".env").write_text(f"KEYCLOAK_PRUEBA_PASSWORD={CLAVE}\n", encoding="utf-8")
    (carpeta / "keycloak").mkdir()
    (carpeta / "keycloak/realm.json").write_text(json.dumps({"realm": REALM}), encoding="utf-8")
    return carpeta


class Simulado:
    """Responde a `compose ps/exec`, `inspect`, `git`, `node` y a los `run` de ZAP y de Nuclei."""

    def __init__(
        self,
        zap: str = ZAP_JSON,
        coincidencias: str = "",
        estado: str = "200",
        sarif_de_nuclei: str | None = None,
        consola_de_nuclei: str = "",
        etiqueta: str = PLANTILLAS_NUCLEI,
        token_sin_renovar: bool = False,
        fallos_de_arranque: int = 0,
        motivo_del_fallo: str = ARRANQUE_FALLIDO,
    ) -> None:
        self.token_sin_renovar = token_sin_renovar
        self.fallos_de_arranque, self.motivo_del_fallo = fallos_de_arranque, motivo_del_fallo
        self.zap, self.coincidencias, self.estado = zap, coincidencias, estado
        self.sarif_de_nuclei = sarif_de_nuclei
        self.consola_de_nuclei = consola_de_nuclei
        self.etiqueta = etiqueta
        self.ordenes: list[list[str]] = []
        self.entornos: list[dict[str, str]] = []
        self.cabeceras: list[str] = []

    def __call__(self, orden: list[str], carpeta: Path, entorno: dict[str, str]):
        self.ordenes.append(orden)
        self.entornos.append(entorno)
        if orden[:3] == ["docker", "compose", "ps"]:
            return subprocess.CompletedProcess(orden, 0, "abc123\n", "")
        if orden[:2] == ["docker", "inspect"]:
            return subprocess.CompletedProcess(orden, 0, f"{RED}\n", "")
        if orden[:3] == ["docker", "compose", "exec"]:
            return subprocess.CompletedProcess(orden, 0, self.estado, "")
        if orden[0] == "git":
            return self._git(orden)
        if orden[0] == "node":
            Path(orden[3]).write_text(json.dumps(SARIF_VACIO), encoding="utf-8")
            return subprocess.CompletedProcess(orden, 0, "", "")
        return self._correr(orden)

    def _git(self, orden: list[str]):
        if "describe" in orden:
            return subprocess.CompletedProcess(orden, 0, self.etiqueta + "\n", "")
        return subprocess.CompletedProcess(orden, 0, "", "")

    def _montaje(self, orden: list[str], sufijo: str) -> Path:
        montaje = next(p for p in orden if p.endswith(sufijo))
        return Path(montaje.rsplit(sufijo, 1)[0])

    def _correr(self, orden: list[str]):
        if IMAGEN_ZAP in orden:
            if self.fallos_de_arranque > 0:
                self.fallos_de_arranque -= 1
                return subprocess.CompletedProcess(orden, 3, self.motivo_del_fallo, "")
            carpeta = self._montaje(orden, ":/zap/wrk:rw")
            if self.zap:
                (carpeta / "zap.json").write_text(self.zap, encoding="utf-8")
            if self.token_sin_renovar:  # lo deja el hook de ZAP si Keycloak no renovó el token
                (carpeta / "token-sin-renovar").write_text("x", encoding="utf-8")
            return subprocess.CompletedProcess(orden, 0, "zap", "")
        carpeta = self._montaje(orden, ":/out")
        cabecera = self._montaje(orden, ":/cabecera.txt:ro")
        self.cabeceras.append(cabecera.read_text(encoding="utf-8"))
        (carpeta / "nuclei.jsonl").write_text(self.coincidencias, encoding="utf-8")
        if self.sarif_de_nuclei:
            (carpeta / "nuclei.sarif").write_text(self.sarif_de_nuclei, encoding="utf-8")
        return subprocess.CompletedProcess(orden, 0, self.consola_de_nuclei, "")

    def corridas(self, imagen: str) -> list[list[str]]:
        return [o for o in self.ordenes if o[:2] == ["docker", "run"] and imagen in o]


@pytest.fixture(autouse=True)
def token_simulado(monkeypatch):
    llamadas: list[str] = []

    def pedir(url: str, servicio: str, clave: str) -> str:
        llamadas.append(f"{servicio}|{url}|{clave}")
        return f"{TOKEN}.{servicio}"

    def sesion(url: str, servicio: str, clave: str) -> dict[str, str]:
        return {
            "access_token": pedir(url, servicio, clave),
            "refresh_token": f"refresco.{servicio}",
        }

    monkeypatch.setattr(dast, "pedir_token", pedir)
    monkeypatch.setattr(dast, "pedir_sesion", sesion)
    return llamadas


@pytest.fixture
def sistema(tmp_path) -> Path:
    carpeta = tmp_path / "sistema"
    carpeta.mkdir()
    return _sistema(carpeta, "citas", "pagos")


def _opciones(sistema: Path, **cambios) -> Opciones:
    contratos = sistema.parent / "contratos"
    contratos.mkdir(exist_ok=True)
    for nombre in ("citas", "pagos"):
        (contratos / f"{nombre}.json").write_text(json.dumps(CONTRATO), encoding="utf-8")
    plantillas = sistema.parent / "plantillas"
    plantillas.mkdir(exist_ok=True)
    (plantillas / ".nuclei-ignore").write_text("dos\n", encoding="utf-8")
    datos = {
        "contratos": contratos,
        "salida": sistema.parent / "dast",
        "sarif": sistema.parent / "sarif",
        "plantillas": plantillas,
    }
    return Opciones(**(datos | cambios))


# --- A quién y por dónde se ataca --------------------------------------------------------------


def test_zap_ataca_cada_servicio_por_la_red_del_sistema_y_con_su_puerto(sistema):
    docker = Simulado()
    opciones = _opciones(sistema)

    probar_dast(sistema, opciones, docker)

    citas, pagos = docker.corridas(IMAGEN_ZAP)
    assert citas[citas.index("--network") + 1] == RED
    # El token solo se envía al servicio atacado: el hook lo restringe a su host y puerto.
    sitios = {e["ZAP_SITIO"] for e in docker.entornos if "ZAP_SITIO" in e}
    assert sitios == {"citas:3001", "pagos:3002"}
    contrato = json.loads((opciones.salida / "pagos" / "openapi-dast.json").read_text("utf-8"))
    assert contrato["servers"] == [{"url": "http://pagos:3002"}]


def test_el_contrato_original_no_se_modifica(sistema):
    opciones = _opciones(sistema)

    probar_dast(sistema, opciones, Simulado())

    original = json.loads((opciones.contratos / "citas.json").read_text(encoding="utf-8"))
    assert original["servers"] == [{"url": "http://localhost:3000"}]


def test_nuclei_ataca_cada_servicio_directamente(sistema):
    docker = Simulado()

    probar_dast(sistema, _opciones(sistema), docker)

    citas, pagos = docker.corridas(IMAGEN_NUCLEI)
    assert citas[citas.index("-u") + 1] == "http://citas:3001"
    assert pagos[pagos.index("-u") + 1] == "http://pagos:3002"


# --- Con qué credenciales ----------------------------------------------------------------------


def test_el_token_se_pide_al_keycloak_del_sistema_con_el_cliente_de_cada_servicio(
    sistema, token_simulado
):
    probar_dast(sistema, _opciones(sistema), Simulado())

    llamadas = sorted(token_simulado)
    # Dos por servicio: el de ZAP puede estar por caducar tras sus 4 minutos, Nuclei pide uno nuevo.
    assert [c.split("|")[0] for c in llamadas] == ["citas", "citas", "pagos", "pagos"]
    assert llamadas[0].split("|")[1].endswith(f"/realms/{REALM}/protocol/openid-connect/token")
    assert llamadas[0].split("|")[2] == CLAVE


def test_el_token_no_aparece_en_ninguna_linea_de_comandos(sistema):
    docker = Simulado()

    probar_dast(sistema, _opciones(sistema), docker)

    for orden in docker.ordenes:
        assert TOKEN not in " ".join(orden)
    for orden in docker.ordenes:
        assert "refresco.citas" not in " ".join(orden)
    zap = next(e for e in docker.entornos if "ZAP_ACCESS_TOKEN" in e)
    assert zap["ZAP_ACCESS_TOKEN"] == f"{TOKEN}.citas"
    assert zap["ZAP_REFRESH_TOKEN"] == "refresco.citas"
    assert any(e.get("TOKEN") == f"{TOKEN}.citas" for e in docker.entornos)  # la comprobación
    assert docker.cabeceras[0] == f"Authorization: Bearer {TOKEN}.citas\n"  # Nuclei, por archivo


def test_antes_de_escanear_se_comprueba_que_el_servicio_acepta_el_token(sistema):
    docker = Simulado()

    probar_dast(sistema, _opciones(sistema), docker)

    comprobacion = next(o for o in docker.ordenes if o[:3] == ["docker", "compose", "exec"])
    assert "citas" in comprobacion and "TOKEN" in comprobacion
    assert docker.ordenes.index(comprobacion) < docker.ordenes.index(docker.corridas(IMAGEN_ZAP)[0])


@pytest.mark.parametrize("estado", ["401", "403"])
def test_si_el_servicio_rechaza_el_token_no_se_escanea_nada(sistema, estado):
    # Sin autenticación solo se vería 401 y el reporte saldría «limpio» sin haber probado nada.
    docker = Simulado(estado=estado)

    with pytest.raises(ErrorIntegracion, match="citas.*rechaz"):
        probar_dast(sistema, _opciones(sistema), docker)

    assert docker.corridas(IMAGEN_ZAP) == [] and docker.corridas(IMAGEN_NUCLEI) == []


# --- Qué se le pide a ZAP ----------------------------------------------------------------------


def test_zap_usa_la_politica_completa_y_acota_el_escaneo_activo(sistema):
    docker = Simulado()
    opciones = _opciones(sistema)

    probar_dast(sistema, opciones, docker)

    orden = docker.corridas(IMAGEN_ZAP)[0]
    assert orden[orden.index(IMAGEN_ZAP) + 1] == "zap-api-scan.py"
    assert orden[orden.index("-c") + 1] == "zap-reglas.conf"
    assert "scanner.maxScanDurationInMins=4" in orden[orden.index("-z") + 1]
    # Sin «-silent» ZAP se actualiza al arrancar: reemplaza add-ons con el escaneo en marcha (y a
    # veces no llega a abrir su API) y deja de ser el mismo ZAP que fijó el digest.
    assert "-silent" in orden[orden.index("-z") + 1].split()
    assert (opciones.salida / "citas" / "zap-reglas.conf").is_file()


def test_zap_prueba_tambien_los_parametros_de_la_ruta(sistema):
    """Con los vectores por defecto (35) ZAP no inyecta en `/{id}`: la calibración con VAmPI no
    encontró su inyección SQL, que está en un parámetro de la ruta, hasta sumar el 16."""
    docker = Simulado()

    probar_dast(sistema, _opciones(sistema), docker)

    orden = docker.corridas(IMAGEN_ZAP)[0]
    assert "scanner.injectable=51" in orden[orden.index("-z") + 1]
    assert VECTORES_INYECTABLES == VECTORES_POR_DEFECTO_DE_ZAP + VECTOR_RUTA_DE_LA_URL


def test_zap_renueva_el_token_con_un_hook_porque_el_escaneo_dura_mas_que_el_token(sistema):
    docker = Simulado()
    opciones = _opciones(sistema)

    probar_dast(sistema, opciones, docker)

    orden = docker.corridas(IMAGEN_ZAP)[0]
    assert "--hook=/zap/wrk/zap-hook.py" in orden
    assert (opciones.salida / "citas" / "zap-hook.py").is_file()
    assert not any("ZAP_AUTH_HEADER" in " ".join(o) for o in docker.ordenes)
    entorno = next(e for e in docker.entornos if "ZAP_TOKEN_URL" in e)
    # Dentro de la red de Docker Keycloak es «keycloak:8080»; el emisor del token es el mismo.
    assert entorno["ZAP_TOKEN_URL"] == (
        f"http://keycloak:8080/realms/{REALM}/protocol/openid-connect/token"
    )
    assert entorno["ZAP_CLIENT_ID"] == "citas-cli"


def test_si_zap_no_arranca_por_un_puerto_ocupado_se_reintenta_una_vez(sistema):
    # La imagen de ZAP elige un puerto al azar que puede coincidir con uno efímero en uso.
    docker = Simulado(fallos_de_arranque=1)

    resumen = probar_dast(sistema, _opciones(sistema), docker)

    assert len(docker.corridas(IMAGEN_ZAP)) == 3  # un servicio lo repite, el otro no
    assert [s.servicio for s in resumen.servicios] == ["citas", "pagos"]


def test_el_reintento_de_zap_es_uno_solo(sistema):
    with pytest.raises(ErrorIntegracion, match="citas.*ZAP.*3"):
        probar_dast(sistema, _opciones(sistema), Simulado(fallos_de_arranque=2))


def test_un_error_de_zap_distinto_al_del_puerto_no_se_reintenta(sistema):
    docker = Simulado(fallos_de_arranque=1, motivo_del_fallo="ERROR: otra cosa")

    with pytest.raises(ErrorIntegracion, match="ZAP"):
        probar_dast(sistema, _opciones(sistema), docker)

    assert len(docker.corridas(IMAGEN_ZAP)) == 1


def test_si_el_token_no_se_pudo_renovar_el_escaneo_no_vale(sistema):
    # Con el token vencido el servicio contesta 401 a casi todo: el reporte saldría «limpio».
    with pytest.raises(ErrorIntegracion, match="citas.*renov"):
        probar_dast(sistema, _opciones(sistema), Simulado(token_sin_renovar=True))


def test_la_salida_de_zap_se_guarda_como_evidencia(sistema):
    opciones = _opciones(sistema)

    probar_dast(sistema, opciones, Simulado())

    assert (opciones.salida / "citas" / "zap.log").read_text(encoding="utf-8").strip() == "zap"


@pytest.mark.skipif(os.name == "nt", reason="Los permisos POSIX no aplican en Windows")
def test_la_carpeta_de_zap_admite_escritura_del_usuario_del_contenedor(sistema):
    opciones = _opciones(sistema)

    probar_dast(sistema, opciones, Simulado())

    assert (opciones.salida / "citas").stat().st_mode & 0o777 == 0o777


def test_sin_reporte_de_zap_es_un_error_y_no_un_resultado_limpio(sistema):
    with pytest.raises(ErrorIntegracion, match="citas.*ZAP"):
        probar_dast(sistema, _opciones(sistema), Simulado(zap=""))


def test_el_reporte_de_zap_se_convierte_a_sarif_con_su_categoria(sistema):
    docker = Simulado()
    opciones = _opciones(sistema)

    probar_dast(sistema, opciones, docker)

    conversion = next(o for o in docker.ordenes if o[0] == "node")
    assert conversion[1].endswith("zap-a-sarif.mjs") and conversion[4].endswith("zap-reglas.conf")
    sarif = json.loads((opciones.sarif / "citas-zap.sarif").read_text(encoding="utf-8"))
    assert sarif["runs"][0]["automationDetails"] == {"id": "fase11/citas/zap/"}


def test_cuenta_las_alertas_de_zap_por_riesgo(sistema):
    resumen = probar_dast(sistema, _opciones(sistema), Simulado())

    citas = resumen.servicios[0]
    assert (citas.zap_altas, citas.zap_medias, citas.zap_bajas, citas.zap_informativas) == (
        1,
        2,
        1,
        1,
    )


# --- Qué se le pide a Nuclei -------------------------------------------------------------------


def test_nuclei_usa_las_plantillas_fijadas_sin_actualizar_ni_abandonar_el_objetivo(sistema):
    docker = Simulado()
    opciones = _opciones(sistema)

    probar_dast(sistema, opciones, docker)

    orden = docker.corridas(IMAGEN_NUCLEI)[0]
    assert "-duc" in orden and "-nmhe" in orden
    assert f"{opciones.plantillas.resolve().as_posix()}:/root/nuclei-templates:ro" in orden
    assert orden[orden.index("-tags") + 1] == "cve,misconfig,exposure,panel"
    assert orden[orden.index("-severity") + 1] == "low,medium,high,critical"


def test_si_nuclei_abandona_el_objetivo_no_cuenta_como_limpio(sistema):
    consola = "[INF] Skipped citas:3001 from target list as found unresponsive permanently"

    with pytest.raises(ErrorIntegracion, match="citas.*abandon"):
        probar_dast(sistema, _opciones(sistema), Simulado(consola_de_nuclei=consola))


def test_sin_coincidencias_deja_un_sarif_de_nuclei_sin_resultados(sistema):
    opciones = _opciones(sistema)

    probar_dast(sistema, opciones, Simulado())

    sarif = json.loads((opciones.sarif / "pagos-nuclei.sarif").read_text(encoding="utf-8"))
    assert sarif["runs"][0]["tool"]["driver"]["name"] == "Nuclei"
    assert sarif["runs"][0]["results"] == []
    assert sarif["runs"][0]["automationDetails"] == {"id": "fase11/pagos/nuclei/"}


def test_con_coincidencias_cuenta_por_severidad_y_copia_el_sarif_de_nuclei(sistema):
    opciones = _opciones(sistema)

    resumen = probar_dast(
        sistema, opciones, Simulado(coincidencias=COINCIDENCIAS, sarif_de_nuclei=SARIF_NUCLEI)
    )

    citas = resumen.servicios[0]
    assert citas.nuclei == {"critical": 1, "high": 1, "medium": 2, "low": 1}
    assert (opciones.sarif / "citas-nuclei.sarif").is_file()


def test_las_plantillas_se_descargan_solo_si_falta_la_version_fijada(sistema):
    docker = Simulado(etiqueta="v0.0.1")

    probar_dast(sistema, _opciones(sistema), docker)

    clon = next(o for o in docker.ordenes if o[:2] == ["git", "-c"] or "clone" in o)
    assert PLANTILLAS_NUCLEI in clon and "--depth" in clon


def test_con_las_plantillas_ya_descargadas_no_se_vuelve_a_clonar(sistema):
    docker = Simulado()

    probar_dast(sistema, _opciones(sistema), docker)

    assert not [o for o in docker.ordenes if "clone" in o]


# --- Fijación de versiones ---------------------------------------------------------------------


def test_las_imagenes_de_las_herramientas_van_fijadas_por_digest():
    for imagen in (IMAGEN_ZAP, IMAGEN_NUCLEI):
        assert re.fullmatch(r"[\w./-]+:v?\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", imagen)


def test_las_versiones_son_las_mismas_que_usa_el_gate_3_inicial():
    gate3 = (RAIZ / "scripts" / "gate3.sh").read_text(encoding="utf-8")
    for nombre, imagen in (("ZAP_IMG", IMAGEN_ZAP), ("NUCLEI_IMG", IMAGEN_NUCLEI)):
        fijada = re.search(rf"^{nombre}=(\S+)", gate3, re.MULTILINE).group(1)
        assert imagen.split("@")[0] == fijada
    assert re.search(rf"^NUCLEI_PLANTILLAS={PLANTILLAS_NUCLEI}\b", gate3, re.MULTILINE)


# --- Qué se guarda y cuándo falla --------------------------------------------------------------


def test_escribe_el_resumen_y_el_informe_sin_el_token(sistema):
    opciones = _opciones(sistema)

    probar_dast(sistema, opciones, Simulado(coincidencias=COINCIDENCIAS))

    resumen = json.loads((opciones.salida / "resumen.json").read_text(encoding="utf-8"))
    assert [s["servicio"] for s in resumen["servicios"]] == ["citas", "pagos"]
    informe = (opciones.salida / "informe.md").read_text(encoding="utf-8")
    assert "| citas |" in informe and "| pagos |" in informe
    assert TOKEN not in informe and CLAVE not in informe


def test_las_alertas_no_detienen_la_fase_porque_decide_el_gate_3(sistema):
    resumen = probar_dast(sistema, _opciones(sistema), Simulado(coincidencias=COINCIDENCIAS))

    assert resumen.servicios[0].zap_altas == 1  # y aun así termina


def test_sin_el_contrato_de_un_servicio_dice_cual_falta_y_no_llama_a_docker(sistema):
    opciones = _opciones(sistema)
    (opciones.contratos / "pagos.json").unlink()
    docker = Simulado()

    with pytest.raises(ErrorIntegracion, match="pagos.json"):
        probar_dast(sistema, opciones, docker)

    assert docker.ordenes == []


def test_sin_el_sistema_levantado_lo_dice(sistema):
    class SinKeycloak(Simulado):
        def __call__(self, orden, carpeta, entorno):
            if orden[:3] == ["docker", "compose", "ps"]:
                return subprocess.CompletedProcess(orden, 0, "", "")
            return super().__call__(orden, carpeta, entorno)

    with pytest.raises(ErrorIntegracion, match="no está levantado"):
        probar_dast(sistema, _opciones(sistema), SinKeycloak())


def test_si_un_servicio_falla_no_se_empieza_a_atacar_a_los_pendientes(sistema):
    # Sin esto, un fallo al empezar se descubre minutos después, cuando ya se atacó al resto.
    docker = Simulado(estado="401")

    with pytest.raises(ErrorIntegracion, match="citas"):
        probar_dast(sistema, _opciones(sistema, paralelo=1), docker)

    assert not any("pagos" in orden for orden in docker.ordenes)


def test_el_error_del_token_dice_lo_que_respondio_keycloak(monkeypatch):
    from urllib.error import HTTPError

    from orchestrator.integration import entorno

    cuerpo = io.BytesIO(b'{"error":"invalid_grant","error_description":"Account disabled"}')

    def rechazar(*_args, **_kwargs):
        raise HTTPError("http://kc", 400, "Bad Request", {}, cuerpo)

    monkeypatch.setattr(entorno, "urlopen", rechazar)

    with pytest.raises(ErrorIntegracion, match="invalid_grant.*Account disabled") as error:
        entorno.pedir_token("http://kc/token", "auth", CLAVE)

    assert CLAVE not in str(error.value)


def test_los_tokens_del_mismo_usuario_no_se_piden_a_la_vez(monkeypatch):
    # Keycloak rechaza con «Invalid user credentials» los inicios de sesión simultáneos del mismo
    # usuario y cada rechazo cuenta para el bloqueo por fuerza bruta: se piden de uno en uno.
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    from orchestrator.integration import entorno

    activas, maximo = 0, 0
    cerrojo = threading.Lock()

    class Respuesta(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def abrir(*_args, **_kwargs):
        nonlocal activas, maximo
        with cerrojo:
            activas += 1
            maximo = max(maximo, activas)
        time.sleep(0.05)
        with cerrojo:
            activas -= 1
        return Respuesta(b'{"access_token": "t", "refresh_token": "r"}')

    monkeypatch.setattr(entorno, "urlopen", abrir)

    with ThreadPoolExecutor(6) as grupo:
        tokens = list(
            grupo.map(lambda i: entorno.pedir_token("http://kc", f"s{i}", CLAVE), range(6))
        )

    assert tokens == ["t"] * 6
    assert maximo == 1


def test_se_puede_repetir_solo_un_servicio(sistema):
    docker = Simulado()

    resumen = probar_dast(sistema, _opciones(sistema, servicios=("pagos",)), docker)

    assert [s.servicio for s in resumen.servicios] == ["pagos"]
    assert len(docker.corridas(IMAGEN_ZAP)) == 1


def test_un_servicio_que_no_existe_dice_cuales_hay_y_no_llama_a_docker(sistema):
    docker = Simulado()

    with pytest.raises(ErrorIntegracion, match="inexistente.*citas, pagos"):
        probar_dast(sistema, _opciones(sistema, servicios=("inexistente",)), docker)

    assert docker.ordenes == []


def test_los_servicios_pueden_probarse_a_la_vez(sistema):
    docker = Simulado()

    resumen = probar_dast(sistema, _opciones(sistema, paralelo=2), docker)

    assert [s.servicio for s in resumen.servicios] == ["citas", "pagos"]


# --- El comando --------------------------------------------------------------------------------


def _argumentos(sistema: Path, opciones: Opciones) -> list[str]:
    return [
        "integracion",
        "dast",
        str(sistema),
        "--contratos",
        str(opciones.contratos),
        "--salida",
        str(opciones.salida),
        "--sarif",
        str(opciones.sarif),
        "--plantillas",
        str(opciones.plantillas),
    ]


def test_el_comando_muestra_el_resultado_de_cada_servicio(sistema, monkeypatch):
    opciones = _opciones(sistema)
    monkeypatch.setattr(dast, "_ejecutar", Simulado(coincidencias=COINCIDENCIAS))

    resultado = CliRunner().invoke(app, _argumentos(sistema, opciones))

    assert resultado.exit_code == 0, resultado.output
    assert "citas" in resultado.output and "pagos" in resultado.output


def test_el_comando_sale_con_uno_si_el_servicio_rechaza_el_token(sistema, monkeypatch):
    opciones = _opciones(sistema)
    monkeypatch.setattr(dast, "_ejecutar", Simulado(estado="401"))

    resultado = CliRunner().invoke(app, _argumentos(sistema, opciones))

    assert resultado.exit_code == 1
    assert "rechaz" in resultado.output
