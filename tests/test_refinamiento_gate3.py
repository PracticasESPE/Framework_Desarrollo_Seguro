"""Refinamiento a partir del DAST: las alertas que bloquean el Gate 3 vuelven al motor (#113).

El Gate 3 deja `salida/gates/sistema/gate3.json` con la entrada que evaluó OPA. De ahí se toman
las alertas del análisis dinámico (ZAP y Nuclei) y se suman a las del Gate 1 y a lo pendiente de la
lógica. Llegan con otro formato: su ubicación es una ruta de la API y no un archivo, y su huella no
dice de qué servicio es, así que se le antepone el servicio.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.refinement.entrada import (
    ARCHIVO_REFINAMIENTO,
    ErrorEntrada,
    cargar_entrada,
    refinar_carpeta,
)
from tests.test_refinamiento_entrada import _carpeta

runner = CliRunner()


def _alerta(servicio: str, regla: str, severidad: str, ruta: str, cwe: str | None) -> dict:
    return {
        "herramienta": f"zap ({servicio})",
        "regla_id": regla,
        "mensaje": f"Alerta {regla}",
        "severidad": severidad,
        "archivo": ruta,
        "linea_inicio": None,
        "linea_fin": None,
        "cwe": [cwe] if cwe else [],
        "huella": f"zap:zapHallazgo/v1:{regla}{ruta}",
    }


def _gate3(tmp_path: Path, dast: list[dict], imagen: list[dict] | None = None) -> Path:
    archivo = tmp_path / "gate3.json"
    entrada = {"dast": dast, "imagen": imagen or [], "exceptuados": []}
    archivo.write_text(json.dumps({"entrada": entrada, "decision": {}}), encoding="utf-8")
    return archivo


ALTA = _alerta("usuarios", "ZAP-40018", "alta", "api/usuarios/sede", "CWE-89")


def test_las_alertas_del_dast_entran_como_un_tercer_origen(tmp_path):
    gate3 = _gate3(tmp_path, [ALTA, _alerta("usuarios", "ZAP-10021", "media", "api/x", None)])

    entrada = cargar_entrada(_carpeta(tmp_path), gate3)

    assert entrada.por_origen == {"gate1": 2, "pendientes": 1, "gate3": 2}
    assert entrada.total == 5


def test_sin_gate_3_la_entrada_es_la_de_siempre(tmp_path):
    entrada = cargar_entrada(_carpeta(tmp_path))

    assert entrada.por_origen == {"gate1": 2, "pendientes": 1}


def test_la_huella_lleva_el_servicio_y_la_herramienta_no(tmp_path):
    entrada = cargar_entrada(_carpeta(tmp_path), _gate3(tmp_path, [ALTA]))

    dast = next(h for h in entrada.hallazgos if h.herramienta == "zap")

    assert dast.huella == "usuarios:zap:zapHallazgo/v1:ZAP-40018api/usuarios/sede"
    assert dast.cwe == ["CWE-89"] and dast.severidad.value == "alta"


def test_la_misma_alerta_en_dos_servicios_son_dos_hallazgos(tmp_path):
    otra = _alerta("citas", "ZAP-40018", "alta", "api/usuarios/sede", "CWE-89")

    entrada = cargar_entrada(_carpeta(tmp_path), _gate3(tmp_path, [ALTA, otra]))

    huellas = [h.huella for h in entrada.hallazgos if h.herramienta == "zap"]
    assert len(set(huellas)) == 2


def test_solo_se_toma_el_dast_no_las_imagenes(tmp_path):
    imagen = {**ALTA, "herramienta": "trivy image (usuarios)", "regla_id": "CVE-9"}

    entrada = cargar_entrada(_carpeta(tmp_path), _gate3(tmp_path, [], [imagen]))

    assert entrada.por_origen["gate3"] == 0


def test_sin_el_archivo_del_gate_3_se_dice(tmp_path):
    with pytest.raises(ErrorEntrada, match="Gate 3"):
        cargar_entrada(_carpeta(tmp_path), tmp_path / "no-existe.json")


@pytest.mark.parametrize(
    "contenido", ["{no es json", "[]", '{"entrada": {}}', '{"entrada": {"dast": 1}}']
)
def test_un_gate_3_que_no_se_puede_leer_se_avisa(tmp_path, contenido):
    gate3 = tmp_path / "gate3.json"
    gate3.write_text(contenido, encoding="utf-8")

    with pytest.raises(ErrorEntrada, match="Gate 3"):
        cargar_entrada(_carpeta(tmp_path), gate3)


def test_la_alerta_alta_del_dast_se_prioriza_y_queda_guardada(tmp_path):
    carpeta = _carpeta(tmp_path)

    resultado = refinar_carpeta(carpeta, _gate3(tmp_path, [ALTA]))

    herramientas = [p.identificado.hallazgo.herramienta for p in resultado.priorizados]
    assert "zap" in herramientas
    guardado = json.loads((carpeta / ARCHIVO_REFINAMIENTO).read_text(encoding="utf-8"))
    assert guardado["entrada"]["por_origen"]["gate3"] == 1


def test_el_comando_acepta_el_gate_3_y_lo_muestra(tmp_path):
    carpeta = _carpeta(tmp_path)

    resultado = runner.invoke(
        app, ["refinamiento", "identificar", str(carpeta), "--gate3", str(_gate3(tmp_path, [ALTA]))]
    )

    assert resultado.exit_code == 0, resultado.output
    assert "gate3: 1" in resultado.output and "ZAP-40018" in resultado.output


def test_el_comando_sale_con_uno_si_el_gate_3_no_existe(tmp_path):
    carpeta = _carpeta(tmp_path)

    resultado = runner.invoke(
        app, ["refinamiento", "identificar", str(carpeta), "--gate3", str(tmp_path / "no.json")]
    )

    assert resultado.exit_code == 1
    assert "Gate 3" in resultado.output
