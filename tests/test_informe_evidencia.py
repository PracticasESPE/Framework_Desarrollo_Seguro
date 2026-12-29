"""Informe de evidencia: datos del sistema y de sus gates, y el HTML generado."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.report.datos import construir_informe
from orchestrator.report.informe import generar_informe, renderizar_informe

SARIF_UN_HALLAZGO = {
    "version": "2.1.0",
    "runs": [
        {
            "tool": {
                "driver": {
                    "name": "ESLint",
                    "rules": [
                        {"id": "no-eval", "defaultConfiguration": {"level": "error"}},
                    ],
                }
            },
            "results": [
                {
                    "ruleId": "no-eval",
                    "level": "error",
                    "message": {"text": "uso de eval"},
                    "locations": [
                        {
                            "physicalLocation": {
                                "artifactLocation": {"uri": "src/a.ts"},
                                "region": {"startLine": 3},
                            }
                        }
                    ],
                }
            ],
        }
    ],
}


def _sistema(carpeta: Path) -> Path:
    ruta = carpeta / "sistema.json"
    ruta.write_text(
        json.dumps(
            {
                "documento": "requisitos_biblioteca.docx",
                "compilado": True,
                "servicios": [
                    {
                        "servicio": "usuarios",
                        "puerto": 3001,
                        "entidades": [
                            {"nombre": "socio", "logica": "aceptada", "requisitos": ["RF-02"]},
                            {"nombre": "cuenta", "logica": "sin_logica", "requisitos": []},
                        ],
                    },
                    {
                        "servicio": "catalogo",
                        "puerto": 3002,
                        "entidades": [{"nombre": "libro", "logica": "aceptada"}],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    return ruta


def test_datos_cuentan_entidades_y_hallazgos_por_servicio(tmp_path: Path) -> None:
    sistema = _sistema(tmp_path)
    sarif = tmp_path / "sarif"
    (sarif / "usuarios").mkdir(parents=True)
    (sarif / "usuarios" / "eslint.sarif").write_text(
        json.dumps(SARIF_UN_HALLAZGO), encoding="utf-8"
    )
    # «catalogo» no tiene carpeta SARIF: debe quedar sin datos, no como «sin hallazgos».

    informe = construir_informe(sistema, sarif)

    usuarios, catalogo = informe.servicios
    assert usuarios.sarif_disponible is True
    assert usuarios.total_hallazgos == 1
    assert usuarios.hallazgos_por_herramienta == {"eslint": 1}
    assert usuarios.entidades_sin_logica == ["cuenta"]
    assert catalogo.sarif_disponible is False
    assert catalogo.total_hallazgos == 0
    assert informe.entidades_con_logica == 2
    assert informe.total_entidades == 3


def test_el_html_muestra_resumen_pendientes_y_escapa_valores(tmp_path: Path) -> None:
    sistema = _sistema(tmp_path)
    informe = construir_informe(sistema, tmp_path / "sin-sarif")

    html = renderizar_informe(informe)

    assert "Informe de evidencia" in html
    assert "2 de 3" in html  # entidades con lógica
    assert "cuenta" in html  # entidad pendiente
    assert "sin datos (no hay SARIF)" in html  # ausencia de SARIF visible

    # Un valor con HTML debe salir escapado.
    informe.documento = "<script>alert(1)</script>"
    assert "<script>alert(1)</script>" not in renderizar_informe(informe)


def test_generar_crea_el_archivo_html(tmp_path: Path) -> None:
    sistema = _sistema(tmp_path)
    informe = construir_informe(sistema, tmp_path / "sin-sarif")
    destino = tmp_path / "salida" / "informe.html"

    ruta = generar_informe(informe, destino)

    assert ruta == destino
    assert destino.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_cli_informe_generar(tmp_path: Path) -> None:
    sistema = _sistema(tmp_path)
    destino = tmp_path / "informe.html"

    resultado = CliRunner().invoke(
        app,
        [
            "informe",
            "generar",
            str(sistema),
            "--sarif",
            str(tmp_path / "sin-sarif"),
            "--salida",
            str(destino),
        ],
    )

    assert resultado.exit_code == 0, resultado.output
    assert destino.is_file()
    assert "entidades con lógica: 2/3" in resultado.output
