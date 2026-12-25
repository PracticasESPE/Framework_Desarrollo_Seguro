"""`framework integracion contrato`: Schemathesis sobre cada servicio del sistema (fase 9, #102).

Docker se sustituye por un doble: aquí se comprueba qué se le pide a Schemathesis y cómo se lee su
reporte, no que el fuzzing funcione (eso lo hace el pipeline con el sistema levantado).
"""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import subprocess
import threading
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema, ServicioGenerado
from orchestrator.integration import contrato
from orchestrator.integration.compose import ErrorIntegracion
from orchestrator.integration.contrato import (
    IMAGEN_SCHEMATHESIS,
    Opciones,
    probar_contratos,
    resumir_junit,
)
from orchestrator.integration.realm import VIDA_TOKEN_S

CLAVE = "clave-de-prueba-que-no-debe-salir-en-ninguna-orden"
REALM = "sistema-prueba"
RED = "sistema_gateway"


def _junit(*casos: tuple[str, tuple[str, ...]]) -> str:
    """Un reporte JUnit como el de Schemathesis: cada fallo trae sus códigos separados por comas."""
    filas = []
    for nombre, fallos in casos:
        cuerpo = "".join(f'<failure type="failure" message="{f}">detalle</failure>' for f in fallos)
        filas.append(f'<testcase name="{nombre}" time="1.0">{cuerpo}</testcase>')
    return f'<testsuites><testsuite name="schemathesis">{"".join(filas)}</testsuite></testsuites>'


LIMPIO = _junit(("GET /api/citas/cita", ()), ("POST /api/citas/cita", ()))
CON_HALLAZGOS = _junit(
    ("GET /api/citas/cita", ("ST108",)),
    ("POST /api/citas/cita", ("ST103, ST202", "ST108")),
    ("Stateful tests", ("ST108",)),
)
CON_500 = _junit(("GET /api/citas/cita", ("ST101",)), ("POST /api/citas/cita", ("ST102, ST108",)))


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
    (carpeta / ".env").write_text(f"OTRA=1\nKEYCLOAK_PRUEBA_PASSWORD={CLAVE}\n", encoding="utf-8")
    (carpeta / "keycloak").mkdir()
    (carpeta / "keycloak/realm.json").write_text(json.dumps({"realm": REALM}), encoding="utf-8")
    return carpeta


def _contratos(carpeta: Path, *nombres: str) -> Path:
    destino = carpeta / "contratos"
    destino.mkdir()
    for nombre in nombres:
        (destino / f"{nombre}.json").write_text('{"openapi": "3.0.0"}', encoding="utf-8")
    return destino


class DockerSimulado:
    """Responde a `compose ps`, `inspect` y `run`; el `run` deja el reporte donde se le monta."""

    def __init__(self, reportes: dict[str, str] | None = None, codigo: int = 1) -> None:
        self.reportes = reportes or {}
        self.codigo = codigo
        self.ordenes: list[list[str]] = []
        self.entornos: list[dict[str, str]] = []

    def __call__(self, orden: list[str], carpeta: Path, entorno: dict[str, str]):
        self.ordenes.append(orden)
        self.entornos.append(entorno)
        if orden[:3] == ["docker", "compose", "ps"]:
            return subprocess.CompletedProcess(orden, 0, "abc123\n", "")
        if orden[:2] == ["docker", "inspect"]:
            return subprocess.CompletedProcess(orden, 0, f"{RED}\nsistema_citas-datos\n", "")
        return self._correr(orden)

    def _correr(self, orden: list[str]) -> subprocess.CompletedProcess:
        servicio = next(p for p in orden if p.startswith("http://")).split("//")[1].split(":")[0]
        montaje = next(p for p in orden if p.endswith(":/reporte"))
        destino = Path(montaje.rsplit(":/reporte", 1)[0])
        destino.mkdir(parents=True, exist_ok=True)
        (destino / "junit-20261216.xml").write_text(
            self.reportes.get(servicio, LIMPIO), encoding="utf-8"
        )
        return subprocess.CompletedProcess(orden, self.codigo, "consola", "")

    def corridas(self) -> list[list[str]]:
        return [o for o in self.ordenes if o[:2] == ["docker", "run"]]


@pytest.fixture
def sistema(tmp_path) -> Path:
    return _sistema(tmp_path, "citas", "pagos")


def _opciones(sistema: Path, **cambios) -> Opciones:
    datos = {"contratos": _contratos(sistema, "citas", "pagos"), "salida": sistema / "reporte"}
    return Opciones(**(datos | cambios))


# --- Qué se le pide a Schemathesis ---------------------------------------------------------------


def test_ataca_cada_servicio_por_la_red_del_sistema_y_en_su_puerto(sistema):
    docker = DockerSimulado(codigo=0)

    probar_contratos(sistema, _opciones(sistema), docker)

    citas, pagos = docker.corridas()
    assert ["--network", RED] == citas[citas.index("--network") : citas.index("--network") + 2]
    assert "http://citas:3001" in citas and "http://pagos:3002" in pagos
    assert "/contratos/citas.json" in citas and "/contratos/pagos.json" in pagos


def test_la_clave_viaja_por_el_entorno_y_no_por_la_linea_de_comandos(sistema):
    docker = DockerSimulado(codigo=0)

    probar_contratos(sistema, _opciones(sistema), docker)

    for orden in docker.corridas():
        assert CLAVE not in " ".join(orden)
        assert "FW_CLAVE" in orden  # `-e FW_CLAVE` sin valor: Docker lo toma del entorno
    assert docker.entornos[-1]["FW_CLAVE"] == CLAVE


def test_el_token_se_pide_al_cliente_del_servicio_en_el_keycloak_interno(sistema):
    docker = DockerSimulado(codigo=0)

    probar_contratos(sistema, _opciones(sistema), docker)

    pares = zip(docker.ordenes, docker.entornos, strict=True)
    entorno = next(e for o, e in pares if "pagos" in str(o))
    assert entorno["FW_CLIENT_ID"] == "pagos-cli"
    assert entorno["FW_USUARIO"] == "prueba"
    assert entorno["FW_TOKEN_URL"] == (
        f"http://keycloak:8080/realms/{REALM}/protocol/openid-connect/token"
    )


def test_las_opciones_llegan_a_schemathesis_y_la_semilla_es_fija(sistema):
    docker = DockerSimulado(codigo=0)

    probar_contratos(sistema, _opciones(sistema, ejemplos=4, semilla=7), docker)

    orden = docker.corridas()[0]
    assert orden[orden.index("--max-examples") + 1] == "4"
    assert orden[orden.index("--seed") + 1] == "7"
    assert orden[orden.index("--checks") + 1] == "all"


def test_la_imagen_de_schemathesis_va_fijada_por_digest():
    patron = r"schemathesis/schemathesis:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}"
    assert re.fullmatch(patron, IMAGEN_SCHEMATHESIS)


def test_la_orden_incluye_la_imagen_fijada(sistema):
    docker = DockerSimulado(codigo=0)

    probar_contratos(sistema, _opciones(sistema), docker)

    assert IMAGEN_SCHEMATHESIS in docker.corridas()[0]


def test_en_linux_el_contenedor_corre_con_el_usuario_del_anfitrion(sistema, monkeypatch):
    # La imagen corre como «schemathesis»; la carpeta del reporte es del usuario del runner y no
    # admite escritura de otros: sin esto Schemathesis termina con «Permission denied» (CI, #279).
    monkeypatch.setattr(contrato.os, "getuid", lambda: 1001, raising=False)
    monkeypatch.setattr(contrato.os, "getgid", lambda: 1002, raising=False)
    docker = DockerSimulado(codigo=0)

    probar_contratos(sistema, _opciones(sistema), docker)

    orden = docker.corridas()[0]
    assert orden[orden.index("--user") + 1] == "1001:1002"
    assert orden.index("--user") < orden.index(IMAGEN_SCHEMATHESIS)


def test_sin_usuarios_posix_la_orden_no_pide_usuario(sistema, monkeypatch):
    # Windows no tiene uid: Docker Desktop monta las carpetas con permiso de escritura.
    monkeypatch.delattr(contrato.os, "getuid", raising=False)
    docker = DockerSimulado(codigo=0)

    probar_contratos(sistema, _opciones(sistema), docker)

    assert "--user" not in docker.corridas()[0]


# --- Qué se concluye del reporte -----------------------------------------------------------------


def test_cuenta_las_operaciones_los_hallazgos_por_codigo_y_los_errores_500(tmp_path):
    archivo = tmp_path / "junit.xml"
    archivo.write_text(CON_HALLAZGOS, encoding="utf-8")

    resultado = resumir_junit("citas", archivo)

    assert resultado.operaciones == 2  # «Stateful tests» no es una operación
    assert resultado.con_hallazgos == 2
    assert resultado.hallazgos == {"ST108": 3, "ST103": 1, "ST202": 1}
    assert resultado.errores500 == 0


def test_los_codigos_st101_y_st102_son_errores_500(tmp_path):
    archivo = tmp_path / "junit.xml"
    archivo.write_text(CON_500, encoding="utf-8")

    resultado = resumir_junit("citas", archivo)

    assert resultado.errores500 == 2
    assert not resultado.aprobado


def test_los_hallazgos_de_conformidad_no_son_un_error_del_comando(sistema):
    docker = DockerSimulado({"citas": CON_HALLAZGOS}, codigo=1)

    resumen = probar_contratos(sistema, _opciones(sistema), docker)

    assert resumen.errores500 == 0
    assert resumen.aprobado
    assert resumen.hallazgos["ST108"] == 3


def test_un_error_500_en_un_servicio_deja_el_sistema_sin_aprobar(sistema):
    docker = DockerSimulado({"pagos": CON_500}, codigo=1)

    resumen = probar_contratos(sistema, _opciones(sistema), docker)

    assert resumen.errores500 == 2
    assert not resumen.aprobado
    assert [s.servicio for s in resumen.servicios if not s.aprobado] == ["pagos"]


def test_escribe_el_resumen_y_el_informe_con_cada_servicio(sistema):
    docker = DockerSimulado({"citas": CON_HALLAZGOS}, codigo=1)
    opciones = _opciones(sistema)

    probar_contratos(sistema, opciones, docker)

    resumen = json.loads((opciones.salida / "resumen.json").read_text(encoding="utf-8"))
    assert resumen["errores500"] == 0 and resumen["operaciones"] == 4
    informe = (opciones.salida / "informe.md").read_text(encoding="utf-8")
    assert "citas" in informe and "pagos" in informe and "ST108" in informe
    assert CLAVE not in informe


# --- Cuando no se puede probar -------------------------------------------------------------------


def test_sin_el_contrato_de_un_servicio_dice_cual_falta_y_no_llama_a_docker(sistema):
    docker = DockerSimulado()
    opciones = _opciones(sistema)
    (opciones.contratos / "pagos.json").unlink()

    with pytest.raises(ErrorIntegracion, match=r"pagos\.json"):
        probar_contratos(sistema, opciones, docker)

    assert docker.ordenes == []


def test_sin_el_sistema_levantado_lo_dice(sistema):
    def sin_contenedor(orden, carpeta, entorno):
        return subprocess.CompletedProcess(orden, 0, "\n", "")

    with pytest.raises(ErrorIntegracion, match="levanta"):
        probar_contratos(sistema, _opciones(sistema), sin_contenedor)


def test_si_schemathesis_no_puede_correr_se_nombra_el_motivo(sistema):
    docker = DockerSimulado(codigo=2)

    with pytest.raises(ErrorIntegracion, match=r"citas.*código 2"):
        probar_contratos(sistema, _opciones(sistema), docker)


def test_sin_la_clave_de_pruebas_en_el_env_lo_dice(sistema):
    (sistema / ".env").write_text("OTRA=1\n", encoding="utf-8")

    with pytest.raises(ErrorIntegracion, match="KEYCLOAK_PRUEBA_PASSWORD"):
        probar_contratos(sistema, _opciones(sistema), DockerSimulado())


# --- El proveedor de token -----------------------------------------------------------------------


def test_el_proveedor_de_token_se_renueva_antes_de_que_venza_el_token():
    fuente = (contrato.RUTA_PRUEBAS / "auth_keycloak.py").read_text(encoding="utf-8")
    constantes = {
        n.targets[0].id: n.value.value
        for n in ast.parse(fuente).body
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
    }
    assert 0 < constantes["RENOVAR_CADA_S"] < VIDA_TOKEN_S


def test_el_proveedor_no_lleva_ninguna_clave_escrita():
    # La contraseña solo se lee del entorno, en token_keycloak.py, y el proveedor no la toca.
    fuente = (contrato.RUTA_PRUEBAS / "token_keycloak.py").read_text(encoding="utf-8")
    assert 'os.environ["FW_CLAVE"]' in fuente
    proveedor = (contrato.RUTA_PRUEBAS / "auth_keycloak.py").read_text(encoding="utf-8")
    assert "os.environ" not in proveedor


# --- El comando ----------------------------------------------------------------------------------


def _resumen(errores500: int, sin_probar: int = 0):
    return contrato.ResumenContrato(
        servicios=[
            contrato.ResultadoServicio(
                servicio="citas",
                operaciones=2,
                con_hallazgos=1,
                errores500=errores500,
                sin_probar=sin_probar,
            )
        ]
    )


@pytest.mark.parametrize(
    ("errores500", "sin_probar", "salida"), [(0, 0, 0), (3, 0, 1), (0, 2, 1), (1, 1, 1)]
)
def test_el_comando_sale_con_1_con_errores_500_o_con_operaciones_sin_probar(
    sistema, monkeypatch, errores500, sin_probar, salida
):
    monkeypatch.setattr(
        contrato, "probar_contratos", lambda *a, **k: _resumen(errores500, sin_probar)
    )

    resultado = CliRunner().invoke(app, ["integracion", "contrato", str(sistema)])

    assert resultado.exit_code == salida, resultado.output
    assert "errores 500" in resultado.output.lower()
    assert "sin probar" in resultado.output.lower()


def test_el_comando_muestra_el_error_de_integracion_sin_traza(sistema, monkeypatch):
    def falla(*args, **kwargs):
        raise ErrorIntegracion("Falta el contrato de pagos")

    monkeypatch.setattr(contrato, "probar_contratos", falla)

    resultado = CliRunner().invoke(app, ["integracion", "contrato", str(sistema)])

    assert resultado.exit_code == 1
    assert "Falta el contrato de pagos" in resultado.output
    assert "Traceback" not in resultado.output


def test_un_reporte_que_declara_entidades_xml_se_rechaza(tmp_path):
    archivo = tmp_path / "junit.xml"
    archivo.write_text(
        '<!DOCTYPE x [<!ENTITY a "aaaa">]><testsuites><testcase name="GET /a"/></testsuites>',
        encoding="utf-8",
    )

    with pytest.raises(ErrorIntegracion, match="entidades"):
        resumir_junit("citas", archivo)


# --- Varios servicios a la vez -------------------------------------------------------------------


class DockerQueEsperaALosDemas(DockerSimulado):
    """Cada corrida espera a que otra empiece: solo avanzan si de verdad corren a la vez."""

    def __init__(self) -> None:
        super().__init__(codigo=0)
        self.cita = threading.Barrier(2, timeout=10)

    def _correr(self, orden):
        self.cita.wait()
        return super()._correr(orden)


def test_con_paralelo_los_servicios_corren_a_la_vez_y_el_resumen_conserva_su_orden(sistema):
    docker = DockerQueEsperaALosDemas()

    resumen = probar_contratos(sistema, _opciones(sistema, paralelo=2), docker)

    assert [s.servicio for s in resumen.servicios] == ["citas", "pagos"]
    assert len(docker.corridas()) == 2


def test_el_comando_pasa_el_paralelo_a_las_opciones(sistema, monkeypatch):
    recibidas = []

    def probar(carpeta, opciones, *args):
        recibidas.append(opciones)
        return _resumen(0)

    monkeypatch.setattr(contrato, "probar_contratos", probar)

    CliRunner().invoke(app, ["integracion", "contrato", str(sistema), "--paralelo", "3"])

    assert recibidas[0].paralelo == 3
    assert recibidas[0].ejemplos == 10  # el valor por defecto sigue siendo el mismo


def test_el_comando_rechaza_un_paralelo_menor_que_1(sistema):
    resultado = CliRunner().invoke(
        app, ["integracion", "contrato", str(sistema), "--paralelo", "0"]
    )

    assert resultado.exit_code != 0
    assert "No such option" not in resultado.output  # la opción existe y valida su rango


# --- Lo que no se pudo probar --------------------------------------------------------------------

SIN_TOKEN = (
    '<testsuites><testsuite name="schemathesis">'
    '<testcase name="GET /api/citas/cita"/>'
    '<testcase name="POST /api/citas/cita"><error type="error">Authentication Error: 400</error>'
    "</testcase></testsuite></testsuites>"
)


def test_una_operacion_que_no_se_pudo_probar_se_cuenta_aparte_y_no_es_un_hallazgo(tmp_path):
    archivo = tmp_path / "junit.xml"
    archivo.write_text(SIN_TOKEN, encoding="utf-8")

    resultado = resumir_junit("citas", archivo)

    assert resultado.sin_probar == 1
    assert resultado.hallazgos == {}  # no es ST108 ni nada del contrato: no se llegó a probar
    assert resultado.con_hallazgos == 0


def test_con_operaciones_sin_probar_el_sistema_no_queda_aprobado_aunque_no_haya_500(sistema):
    docker = DockerSimulado({"citas": SIN_TOKEN}, codigo=1)

    resumen = probar_contratos(sistema, _opciones(sistema), docker)

    assert resumen.errores500 == 0
    assert resumen.sin_probar == 1
    assert not resumen.aprobado


def test_el_informe_dice_cuantas_operaciones_quedaron_sin_probar(sistema):
    docker = DockerSimulado({"citas": SIN_TOKEN}, codigo=1)
    opciones = _opciones(sistema)

    probar_contratos(sistema, opciones, docker)

    informe = (opciones.salida / "informe.md").read_text(encoding="utf-8")
    assert "Sin probar" in informe and "NO aprobado" in informe


# --- El token se reintenta -----------------------------------------------------------------------


def _token_keycloak():
    ruta = contrato.RUTA_PRUEBAS / "token_keycloak.py"
    especificacion = importlib.util.spec_from_file_location("token_keycloak", ruta)
    modulo = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(modulo)
    return modulo


class Respuesta:
    def __init__(self, estado: int, cuerpo: dict | None = None) -> None:
        self.status_code = estado
        self._cuerpo = cuerpo or {}
        self.text = json.dumps(self._cuerpo)

    def json(self) -> dict:
        return self._cuerpo


@pytest.fixture
def entorno_de_token(monkeypatch):
    for nombre, valor in {
        "FW_TOKEN_URL": "http://keycloak:8080/token",
        "FW_CLIENT_ID": "citas-cli",
        "FW_USUARIO": "prueba",
        "FW_CLAVE": CLAVE,
    }.items():
        monkeypatch.setenv(nombre, valor)


def test_el_token_se_pide_una_sola_vez_si_funciona(entorno_de_token):
    esperas, pedidos = [], []

    def post(url, data, timeout):
        pedidos.append(data)
        return Respuesta(200, {"access_token": "t"})

    token = _token_keycloak().pedir_token(post, esperas.append)

    assert token == "t" and len(pedidos) == 1 and esperas == []
    assert pedidos[0]["client_id"] == "citas-cli" and pedidos[0]["grant_type"] == "password"


def test_si_keycloak_bloquea_un_momento_al_usuario_se_espera_y_se_reintenta(entorno_de_token):
    esperas = []
    respuestas = iter([Respuesta(400), Respuesta(400), Respuesta(200, {"access_token": "t"})])

    token = _token_keycloak().pedir_token(lambda *a, **k: next(respuestas), esperas.append)

    assert token == "t" and len(esperas) == 2


def test_las_esperas_suman_mas_que_el_bloqueo_de_keycloak():
    """El realm bloquea 60 s tras los fallos (waitIncrementSeconds): hay que aguantar más."""
    assert sum(_token_keycloak().ESPERAS_S) > 60


def test_si_keycloak_nunca_responde_bien_falla_con_el_estado_y_sin_la_clave(entorno_de_token):
    esperas = []

    with pytest.raises(RuntimeError, match="400") as error:
        _token_keycloak().pedir_token(lambda *a, **k: Respuesta(400), esperas.append)

    assert CLAVE not in str(error.value)
    assert len(esperas) == len(_token_keycloak().ESPERAS_S)
