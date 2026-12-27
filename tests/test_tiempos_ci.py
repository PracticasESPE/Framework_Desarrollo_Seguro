"""La duración por fase del pipeline (#104): se calcula con los pasos que GitHub informa del job."""

from __future__ import annotations

import io
import json
import re

import pytest

from orchestrator import tiempos_ci
from orchestrator.tiempos_ci import duracion_texto, tabla_de_fases


def _paso(nombre: str, segundos: int, conclusion: str = "success", inicio: int = 0) -> dict:
    """Un paso como lo da la API de GitHub: con la hora de inicio y la de fin."""

    def hora(s: int) -> str:
        return f"2026-12-17T10:{s // 60:02d}:{s % 60:02d}Z"

    return {
        "name": nombre,
        "conclusion": conclusion,
        "started_at": hora(inicio),
        "completed_at": hora(inicio + segundos),
    }


@pytest.mark.parametrize(
    ("segundos", "texto"),
    [(0, "0 s"), (11, "11 s"), (60, "1 min"), (454, "7 min 34 s"), (3725, "62 min 5 s")],
)
def test_la_duracion_se_escribe_para_una_persona(segundos, texto):
    assert duracion_texto(segundos) == texto


def test_los_pasos_de_una_misma_fase_se_suman():
    pasos = [
        _paso("Fase 4: Security Gate 1 sobre cada servicio", 149),
        _paso("Fase 7: Compose de integración", 5),
        _paso("Fase 7: Sistema levantado e integrado", 117),
    ]

    tabla = tabla_de_fases(pasos)

    assert "| Fase 4 | 2 min 29 s | éxito |" in tabla
    assert "| Fase 7 | 2 min 2 s | éxito |" in tabla


def test_la_decision_de_opa_de_un_gate_cuenta_en_su_fase():
    pasos = [
        _paso("Fase 4: Security Gate 1 sobre cada servicio", 100),
        _paso("Decisión OPA: Gate 1 de cada servicio", 20),
        _paso("Fase 8: Security Gate 2 sobre el sistema generado", 30),
        _paso("Decisión OPA: Gate 2 del sistema", 5),
    ]

    tabla = tabla_de_fases(pasos)

    assert "| Fase 4 | 2 min | éxito |" in tabla
    assert "| Fase 8 | 35 s | éxito |" in tabla


def test_las_fases_salen_en_orden_numerico_y_no_alfabetico():
    pasos = [_paso(f"Fase {n}: algo", 1) for n in (10, 9, 2, 11, 1)]

    filas = [x for x in tabla_de_fases(pasos).splitlines() if re.match(r"\| Fase \d+ ", x)]

    assert [f.split("|")[1].strip() for f in filas] == [f"Fase {n}" for n in (1, 2, 9, 10, 11)]


def test_una_fase_con_un_paso_fallido_figura_como_fallo():
    pasos = [
        _paso("Fase 9: Pruebas e2e por el gateway", 60, "failure"),
        _paso("Fase 9: Pruebas de contrato", 0, "skipped"),
    ]

    assert "| Fase 9 | 1 min | falló |" in tabla_de_fases(pasos)


def test_una_fase_cuyos_pasos_se_omitieron_figura_como_omitida():
    pasos = [_paso("Fase 6: Refinamiento iterativo", 0, "skipped")]

    assert "| Fase 6 | 0 s | omitida |" in tabla_de_fases(pasos)


def test_lo_que_no_es_una_fase_va_en_una_sola_fila_y_el_total_suma_todo():
    pasos = [
        _paso("Descargar el repositorio", 5),
        _paso("Preparar uv", 10),
        _paso("Fase 1: Extracción", 20),
    ]

    tabla = tabla_de_fases(pasos)

    assert "| Preparación y comprobaciones | 15 s | |" in tabla
    assert "| **Total** | **35 s** | |" in tabla


def test_un_paso_sin_terminar_no_cuenta():
    en_curso = {
        "name": "Duración por fase",
        "conclusion": None,
        "started_at": "x",
        "completed_at": None,
    }

    tabla = tabla_de_fases([_paso("Fase 1: Extracción", 20), en_curso])

    assert "**20 s**" in tabla


def test_sin_pasos_no_inventa_una_tabla():
    assert tabla_de_fases([]) == ""


def test_lee_el_job_de_la_entrada_estandar(monkeypatch, capsys):
    job = {"name": "Pipeline", "steps": [_paso("Fase 1: Extracción", 20)]}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(job)))

    tiempos_ci.main()

    assert "| Fase 1 | 20 s | éxito |" in capsys.readouterr().out


def test_una_entrada_que_no_es_un_job_dice_que_pasa(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("no es json"))

    with pytest.raises(SystemExit) as salida:
        tiempos_ci.main()

    assert salida.value.code == 1
    assert "no se pudo leer" in capsys.readouterr().err.lower()
