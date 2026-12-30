"""`framework integracion calibrar`: ZAP y Nuclei contra un objetivo vulnerable a propósito (#115).

Docker y las herramientas se sustituyen por un doble: aquí se comprueba qué se les pide, con qué
credenciales, que el objetivo siempre se baje y cómo se evalúa lo que devuelven. Que ZAP o Nuclei
encuentren algo lo mide la propia calibración, con el objetivo levantado.
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.integration import calibracion_objetivos
from orchestrator.integration import calibrar as modulo
from orchestrator.integration.calibracion import CARPETA_DE_VERDADES
from orchestrator.integration.calibrar import Destino, Opciones, Vigilante, calibrar, reevaluar
from orchestrator.integration.compose import ErrorIntegracion
from orchestrator.integration.dast import (
    IMAGEN_NUCLEI,
    IMAGEN_ZAP,
    PLANTILLAS_NUCLEI,
    VECTORES_INYECTABLES,
)

TOKEN = "eyJhbGciOiJIUzI1NiJ9.cuerpo-del-token.firma"
CONTRATO = {"openapi": "3.0.1", "servers": [{"url": "http://objetivo:5000"}], "paths": {}}
ZAP_SQLI = json.dumps(
    {
        "site": [
            {
                "alerts": [
                    {
                        "pluginid": "40018",
                        "alert": "SQL Injection",
                        "riskcode": "3",
                        "cweid": "89",
                        "instances": [{"method": "GET", "uri": "http://objetivo:5000/users/v1/a"}],
                    }
                ]
            }
        ]
    }
)
ARRANQUE_FALLIDO = "ERROR Terminating ZAP, unable to start the main proxy.\nAddress already in use"
ZAP_LIMPIO = json.dumps({"site": [{"alerts": []}]})


class ObjetivoFalso:
    nombre = "vampi"

    def __init__(self, modos=("vulnerable", "seguro")) -> None:
        self.modos = modos
        self.levantados: list[str] = []
        self.bajados = 0

    def levantar(self, modo: str) -> Destino:
        self.levantados.append(modo)
        return Destino(
            red="red-de-prueba", url="http://objetivo:5000", sitio="objetivo:5000", token=TOKEN,
            contrato=CONTRATO,
        )  # fmt: skip

    def esta_vivo(self) -> bool:
        return True

    def reiniciar(self) -> None:
        pass

    def bajar(self) -> None:
        self.bajados += 1


class Herramientas:
    def __init__(
        self, zap=ZAP_SQLI, estado_de_zap=0, consola="", sin_reporte=False, fallos_de_arranque=0
    ) -> None:
        self.fallos_de_arranque = fallos_de_arranque
        self.zap, self.estado_de_zap, self.consola, self.sin_reporte = (
            zap, estado_de_zap, consola, sin_reporte,
        )  # fmt: skip
        self.ordenes: list[list[str]] = []
        self.entornos: list[dict[str, str]] = []

    def __call__(self, orden: list[str], carpeta: Path, entorno: dict[str, str]):
        self.ordenes.append(orden)
        self.entornos.append(entorno)
        if orden[0] == "git":
            etiqueta = PLANTILLAS_NUCLEI + "\n" if "describe" in orden else ""
            return subprocess.CompletedProcess(orden, 0, etiqueta, "")
        if IMAGEN_ZAP in orden:
            return self._zap(orden)
        return self._nuclei(orden)

    def _montaje(self, orden: list[str], sufijo: str) -> Path:
        montaje = next(p for p in orden if p.endswith(sufijo))
        return Path(montaje.rsplit(sufijo, 1)[0])

    def _zap(self, orden: list[str]):
        if self.fallos_de_arranque > 0:
            self.fallos_de_arranque -= 1
            return subprocess.CompletedProcess(orden, 3, ARRANQUE_FALLIDO, "")
        if not self.sin_reporte:
            carpeta = self._montaje(orden, ":/zap/wrk:rw")
            (carpeta / "zap.json").write_text(self.zap, encoding="utf-8")
        return subprocess.CompletedProcess(orden, self.estado_de_zap, "zap", "")

    def _nuclei(self, orden: list[str]):
        carpeta = self._montaje(orden, ":/out")
        (carpeta / "nuclei.jsonl").write_text("", encoding="utf-8")
        return subprocess.CompletedProcess(orden, 0, self.consola, "")

    def corridas(self, imagen: str) -> list[list[str]]:
        return [o for o in self.ordenes if o[:2] == ["docker", "run"] and imagen in o]


@pytest.fixture
def opciones(tmp_path):
    return Opciones(salida=tmp_path / "calibracion", plantillas=tmp_path / "plantillas")


def test_calibra_cada_modo_del_objetivo(opciones):
    objetivo = ObjetivoFalso()

    resultado = calibrar(objetivo, opciones, Herramientas())

    assert objetivo.levantados == ["vulnerable", "seguro"]
    assert objetivo.bajados == 2
    assert resultado.evaluaciones["vulnerable"].detectadas == 1
    assert resultado.evaluaciones["seguro"].falsos_positivos == ["zap 40018 (alta) GET /users/v1/a"]


def test_un_objetivo_sin_modo_seguro_solo_se_calibra_una_vez(opciones):
    objetivo = ObjetivoFalso(modos=("vulnerable",))

    resultado = calibrar(objetivo, opciones, Herramientas())

    assert list(resultado.evaluaciones) == ["vulnerable"]
    assert "sin modo seguro" in resultado.tabla


def test_deja_la_tabla_y_las_evaluaciones_en_la_salida(opciones):
    calibrar(ObjetivoFalso(), opciones, Herramientas())

    carpeta = opciones.salida / "vampi"
    tabla = (carpeta / "tasa-de-deteccion.md").read_text(encoding="utf-8")
    evaluacion = json.loads((carpeta / "vulnerable" / "evaluacion.json").read_text("utf-8"))
    assert "| Inyección SQL |" in tabla
    assert evaluacion["modo"] == "vulnerable"
    assert (carpeta / "vulnerable" / "zap" / "zap.json").is_file()


def test_zap_ataca_el_contrato_del_objetivo_con_la_configuracion_de_la_fase_11(opciones):
    herramientas = Herramientas()

    calibrar(ObjetivoFalso(modos=("vulnerable",)), opciones, herramientas)

    (orden,) = herramientas.corridas(IMAGEN_ZAP)
    assert orden[orden.index("--network") + 1] == "red-de-prueba"
    assert "zap-reglas.conf" in orden and "--hook=/zap/wrk/zap-hook.py" in orden
    trabajo = opciones.salida / "vampi" / "vulnerable" / "zap"
    assert json.loads((trabajo / "openapi-dast.json").read_text("utf-8")) == CONTRATO
    assert (trabajo / "zap-hook.py").is_file()


def test_zap_usa_los_vectores_de_la_fase_11_o_los_que_se_pidan(opciones):
    herramientas = Herramientas()
    calibrar(ObjetivoFalso(modos=("vulnerable",)), opciones, herramientas)
    por_defecto = herramientas.corridas(IMAGEN_ZAP)[0]
    assert f"scanner.injectable={VECTORES_INYECTABLES}" in por_defecto[-1]

    pedidos = Herramientas()
    antes = Opciones(salida=opciones.salida / "antes", plantillas=opciones.plantillas, vectores=35)
    calibrar(ObjetivoFalso(modos=("vulnerable",)), antes, pedidos)

    assert "scanner.injectable=35" in pedidos.corridas(IMAGEN_ZAP)[0][-1]


def test_si_zap_no_arranca_por_un_puerto_ocupado_se_reintenta_una_vez(opciones):
    herramientas = Herramientas(fallos_de_arranque=1)

    calibrar(ObjetivoFalso(modos=("vulnerable",)), opciones, herramientas)

    assert len(herramientas.corridas(IMAGEN_ZAP)) == 2


def test_un_arranque_fallido_que_se_repite_es_un_error(opciones):
    with pytest.raises(ErrorIntegracion, match="ZAP no terminó bien"):
        calibrar(ObjetivoFalso(modos=("vulnerable",)), opciones, Herramientas(fallos_de_arranque=2))


def test_el_token_viaja_por_el_entorno_y_no_por_la_linea_de_comandos(opciones):
    herramientas = Herramientas()

    calibrar(ObjetivoFalso(modos=("vulnerable",)), opciones, herramientas)

    assert not any(TOKEN in " ".join(o) for o in herramientas.ordenes)
    zap = herramientas.entornos[herramientas.ordenes.index(herramientas.corridas(IMAGEN_ZAP)[0])]
    assert zap["ZAP_ACCESS_TOKEN"] == TOKEN and zap["ZAP_SITIO"] == "objetivo:5000"


def test_nuclei_ataca_el_objetivo_con_las_plantillas_fijadas(opciones):
    herramientas = Herramientas()

    calibrar(ObjetivoFalso(modos=("vulnerable",)), opciones, herramientas)

    (orden,) = herramientas.corridas(IMAGEN_NUCLEI)
    assert orden[orden.index("-u") + 1] == "http://objetivo:5000"
    assert f"{opciones.plantillas.resolve().as_posix()}:/root/nuclei-templates:ro" in orden


def test_baja_el_objetivo_aunque_el_escaneo_falle(opciones):
    objetivo = ObjetivoFalso()

    with pytest.raises(ErrorIntegracion, match="ZAP no terminó bien"):
        calibrar(objetivo, opciones, Herramientas(estado_de_zap=3))

    assert objetivo.bajados == 1 and objetivo.levantados == ["vulnerable"]


def test_un_zap_sin_reporte_no_cuenta_como_limpio(opciones):
    with pytest.raises(ErrorIntegracion, match="no dejó su reporte"):
        calibrar(ObjetivoFalso(), opciones, Herramientas(sin_reporte=True))


def test_un_nuclei_que_abandona_el_objetivo_no_cuenta_como_limpio(opciones):
    consola = "Skipped objetivo:5000 from target list as found unresponsive 30 times"

    with pytest.raises(ErrorIntegracion, match="Nuclei abandonó"):
        calibrar(ObjetivoFalso(), opciones, Herramientas(consola=consola))


def test_sin_alertas_la_tasa_es_cero_y_no_hay_error(opciones):
    resultado = calibrar(ObjetivoFalso(), opciones, Herramientas(zap=ZAP_LIMPIO))

    assert resultado.evaluaciones["vulnerable"].detectadas == 0


# --- Reevaluar lo ya guardado --------------------------------------------------------------------


def test_reevaluar_da_lo_mismo_sin_volver_a_atacar(opciones):
    atacado = calibrar(ObjetivoFalso(), opciones, Herramientas())

    resultado = reevaluar("vampi", ("vulnerable", "seguro"), opciones)

    assert resultado.evaluaciones == atacado.evaluaciones
    assert resultado.tabla == atacado.tabla


def test_reevaluar_aplica_la_verdad_de_hoy_a_los_reportes_guardados(opciones, tmp_path):
    calibrar(ObjetivoFalso(modos=("vulnerable",)), opciones, Herramientas())
    verdades = tmp_path / "verdades"
    verdades.mkdir()
    texto = (CARPETA_DE_VERDADES / "vampi.yaml").read_text(encoding="utf-8")
    (verdades / "vampi.yaml").write_text(texto.replace("cwe: [89]", "cwe: [90]"), "utf-8")

    resultado = reevaluar("vampi", ("vulnerable",), replace(opciones, verdades=verdades))

    assert resultado.evaluaciones["vulnerable"].detectadas == 0


def test_reevaluar_sin_reportes_guardados_es_un_error(opciones):
    with pytest.raises(ErrorIntegracion, match="No hay reportes"):
        reevaluar("vampi", ("vulnerable",), opciones)


# --- El vigilante ---------------------------------------------------------------------------------


class ObjetivoQueSeCuelga(ObjetivoFalso):
    def __init__(self, respuestas: list[bool]) -> None:
        super().__init__()
        self.respuestas = respuestas
        self.reinicios = 0

    def esta_vivo(self) -> bool:
        return self.respuestas.pop(0) if self.respuestas else True

    def reiniciar(self) -> None:
        self.reinicios += 1


def _esperar(condicion, segundos=3.0) -> bool:
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.01)
    return False


def test_el_vigilante_reinicia_un_objetivo_que_deja_de_responder():
    objetivo = ObjetivoQueSeCuelga([True, False, True])

    with Vigilante(objetivo, intervalo_s=0.01) as vigilante:
        assert _esperar(lambda: objetivo.reinicios == 1)

    assert vigilante.reinicios == 1


def test_el_vigilante_no_hace_nada_si_el_objetivo_responde():
    objetivo = ObjetivoQueSeCuelga([])

    with Vigilante(objetivo, intervalo_s=0.01) as vigilante:
        time.sleep(0.1)

    assert vigilante.reinicios == 0 and objetivo.reinicios == 0


def test_el_vigilante_se_detiene_al_salir():
    objetivo = ObjetivoQueSeCuelga([False] * 1000)

    with Vigilante(objetivo, intervalo_s=0.01):
        pass
    antes = objetivo.reinicios
    time.sleep(0.1)

    assert objetivo.reinicios == antes


# --- El comando -----------------------------------------------------------------------------------


def _comando(monkeypatch, tmp_path, herramientas, *extra):
    monkeypatch.setattr(calibracion_objetivos, "objetivo_llamado", lambda *a: ObjetivoFalso())
    monkeypatch.setattr(modulo, "_ejecutar", herramientas)
    argumentos = ["integracion", "calibrar", "vampi", "--salida", str(tmp_path / "salida")]
    argumentos += ["--plantillas", str(tmp_path / "plantillas"), *extra]
    return CliRunner().invoke(app, argumentos)


def test_el_comando_muestra_la_tabla_y_donde_quedo(monkeypatch, tmp_path):
    resultado = _comando(monkeypatch, tmp_path, Herramientas())

    assert resultado.exit_code == 0, resultado.output
    assert "| Inyección SQL |" in resultado.output and "Detectadas: 1 de 9" in resultado.output
    assert "tasa-de-deteccion.md" in resultado.output


def test_el_comando_sale_con_uno_si_la_calibracion_falla(monkeypatch, tmp_path):
    resultado = _comando(monkeypatch, tmp_path, Herramientas(estado_de_zap=3))

    assert resultado.exit_code == 1
    assert "ZAP no terminó bien" in resultado.output


def test_el_comando_solo_evalua_lo_guardado_con_solo_evaluar(monkeypatch, tmp_path):
    _comando(monkeypatch, tmp_path, Herramientas())
    herramientas = Herramientas()

    resultado = _comando(monkeypatch, tmp_path, herramientas, "--solo-evaluar")

    assert resultado.exit_code == 0, resultado.output
    assert "Detectadas: 1 de 9" in resultado.output
    assert herramientas.ordenes == []  # ni docker ni git
