"""El ejecutor del Gate 1 (orchestrator/gates/ejecucion.py) con un script falso en vez del real.

Comprueba la parte del motor: la salida se lee línea a línea, el código de salida llega tal cual y
cancelar detiene el script sin esperar a que termine. El script real necesita Docker.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from orchestrator.gates.ejecucion import SCRIPT, correr_gate1_servicios


def _raiz(tmp_path: Path, cuerpo: str) -> tuple[Path, Path]:
    raiz = tmp_path / "repo"
    (raiz / "scripts").mkdir(parents=True)
    (raiz / SCRIPT).write_text("#!/usr/bin/env bash\n" + cuerpo, encoding="utf-8", newline="\n")
    carpeta = raiz / "salida" / "servicios" / "doc-1"
    carpeta.mkdir(parents=True)
    return raiz, carpeta


def test_lee_la_salida_linea_a_linea_y_devuelve_el_codigo(tmp_path: Path):
    raiz, carpeta = _raiz(
        tmp_path,
        'echo "carpeta: $1"\necho "=== usuarios 1/7 tsc ==="\necho "::error::algo" >&2\nexit 1\n',
    )
    lineas: list[str] = []

    codigo = correr_gate1_servicios(carpeta, lineas.append, lambda: None, raiz)

    assert codigo == 1
    assert lineas == [
        "carpeta: salida/servicios/doc-1",
        "=== usuarios 1/7 tsc ===",
        "::error::algo",
    ]


def test_un_script_sin_hallazgos_devuelve_cero(tmp_path: Path):
    raiz, carpeta = _raiz(tmp_path, "exit 0\n")
    assert correr_gate1_servicios(carpeta, lambda _: None, lambda: None, raiz) == 0


def test_cancelar_detiene_el_script_aunque_no_escriba_nada(tmp_path: Path):
    raiz, carpeta = _raiz(tmp_path, "echo empieza\nsleep 60\n")
    inicio = time.perf_counter()
    lineas: list[str] = []

    class Cancelada(Exception):
        pass

    def comprobar() -> None:
        if lineas:
            raise Cancelada

    with pytest.raises(Cancelada):
        correr_gate1_servicios(carpeta, lineas.append, comprobar, raiz)

    assert lineas == ["empieza"]
    assert time.perf_counter() - inicio < 20
