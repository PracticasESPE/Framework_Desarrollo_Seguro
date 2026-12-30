"""Verificación de las evidencias del pipeline: SARIF, SBOM y entregable (#117).

Que el pipeline termine en verde no dice que sus evidencias sirvan: un SARIF vacío, un SBOM sin
componentes o un secreto dentro del artefacto pasarían sin que nadie lo viera. Aquí se comprueba
que la verificación los detecte, con las evidencias que dejan las fases 4, 8, 9, 10 y 11.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.gates.revision import HERRAMIENTAS
from orchestrator.integration import entregable
from orchestrator.integration.compose import ErrorIntegracion
from orchestrator.integration.entregable import (
    CARPETAS_DEL_ARTEFACTO,
    MAXIMO_DE_RESULTADOS,
    verificar_entregable,
)
from tests.test_gate3_sistema import _sistema

RAIZ = Path(__file__).resolve().parents[1]
SERVICIOS = ("auth", "citas")
CLAVE = "clave-aleatoria-del-gateway-0123456789"
runner = CliRunner()


def _sarif(herramienta: str = "ZAP", resultados: int = 0) -> str:
    corrida = {
        "tool": {"driver": {"name": herramienta}},
        "results": [{"ruleId": f"R{i}", "message": {"text": "x"}} for i in range(resultados)],
    }
    return json.dumps({"version": "2.1.0", "runs": [corrida]})


def _escribir(ruta: Path, texto: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto, encoding="utf-8")


def _evidencias(salida: Path, servicios=SERVICIOS) -> None:
    """Lo que dejan las fases cuando todo sale bien."""
    sarif = salida / "security" / "sarif"
    sbom = {"bomFormat": "CycloneDX", "specVersion": "1.6", "components": [{"name": "express"}]}
    for servicio in servicios:
        for herramienta in HERRAMIENTAS:
            _escribir(sarif / "servicios" / servicio / f"{herramienta}.sarif", _sarif(herramienta))
        _escribir(sarif / "sistema" / "imagenes" / f"{servicio}.sarif", _sarif("Trivy"))
        _escribir(sarif / "sistema" / "dast" / f"{servicio}-zap.sarif", _sarif("ZAP"))
        _escribir(sarif / "sistema" / "dast" / f"{servicio}-nuclei.sarif", _sarif("Nuclei"))
        _escribir(salida / "sbom" / "sistema" / f"{servicio}.cdx.json", json.dumps(sbom))
    _escribir(sarif / "sistema" / "spectral.sarif", _sarif("Spectral"))
    _escribir(sarif / "sistema" / "conftest.sarif", _sarif("Conftest"))
    for carpeta in ("imagenes", "dast"):
        _escribir(salida / carpeta / "resumen.json", json.dumps({"servicios": []}))
        _escribir(salida / carpeta / "informe.md", f"# Informe de {carpeta}\n")
    aprobado = json.dumps({"decision": {"aprobado": True, "justificacion": "ok"}})
    _escribir(salida / "gates" / "sistema" / "gate2.json", aprobado)
    _escribir(salida / "gates" / "sistema" / "gate3.json", aprobado)
    _escribir(salida / "informe" / "informe_evidencia.html", "<h1>Informe</h1>")
    (salida / "informe" / "informe_evidencia.pdf").write_bytes(b"%PDF-1.7\n")
    sistema = salida / "sistema"
    _escribir(sistema / "gate1.json", json.dumps({"servicios": []}))
    _escribir(sistema / "docker-compose.yml", "services: {}\n")
    _escribir(sistema / "e2e" / "reporte" / "resumen.json", json.dumps({"total": 3}))
    _escribir(sistema / "contrato" / "resumen.json", json.dumps({"operaciones": 3}))
    _escribir(sistema / ".env", f"GATEWAY_COOKIE_SECRET={CLAVE}\nGATEWAY_HTTP_PORT=8088\n")


@pytest.fixture
def salida(tmp_path):
    destino = tmp_path / "salida"
    _sistema(destino / "sistema", *SERVICIOS)
    _evidencias(destino)
    return destino


def _fallas(salida: Path) -> list[str]:
    return [
        f"{c.area}: {c.elemento}"
        for c in verificar_entregable(salida).comprobaciones
        if c.estado == "falla"
    ]


def test_con_todas_las_evidencias_la_verificacion_aprueba(salida):
    verificacion = verificar_entregable(salida)

    assert verificacion.aprobado
    assert verificacion.servicios == list(SERVICIOS)
    assert [c for c in verificacion.comprobaciones if c.estado != "ok"] == []


def test_un_servicio_sin_el_sarif_de_una_herramienta_de_la_fase_11_es_una_falla(salida):
    (salida / "security/sarif/sistema/dast/citas-nuclei.sarif").unlink()

    assert _fallas(salida) == ["SARIF de la fase 11: citas-nuclei.sarif"]


@pytest.mark.parametrize(
    ("contenido", "motivo"),
    [
        ("", "vacío"),
        ("{no es json", "JSON"),
        (json.dumps({"version": "2.0.0", "runs": [{}]}), "versión"),
        (json.dumps({"version": "2.1.0", "runs": []}), "sin corridas"),
        (json.dumps({"version": "2.1.0", "runs": [{"tool": {}}]}), "herramienta"),
    ],
)
def test_un_sarif_que_github_no_aceptaria_es_una_falla(salida, contenido, motivo):
    _escribir(salida / "security/sarif/sistema/spectral.sarif", contenido)

    comprobacion = next(
        c for c in verificar_entregable(salida).comprobaciones if c.elemento == "spectral.sarif"
    )

    assert comprobacion.estado == "falla"
    assert motivo in comprobacion.detalle


def test_un_sarif_con_mas_resultados_de_los_que_github_admite_es_una_falla(salida):
    _escribir(
        salida / "security/sarif/sistema/conftest.sarif",
        _sarif("Conftest", MAXIMO_DE_RESULTADOS + 1),
    )

    assert _fallas(salida) == ["SARIF de la fase 8: conftest.sarif"]


def test_un_sarif_demasiado_grande_comprimido_es_una_falla(salida, monkeypatch):
    monkeypatch.setattr(entregable, "MAXIMO_COMPRIMIDO", 100)
    ruido = json.dumps(
        {
            "version": "2.1.0",
            "runs": [{"tool": {"driver": {"name": "x"}}}],
            "r": [str(i * 7919) for i in range(300)],
        }
    )
    _escribir(salida / "security/sarif/sistema/conftest.sarif", ruido)

    assert len(gzip.compress(ruido.encode())) > 100
    assert _fallas(salida) == ["SARIF de la fase 8: conftest.sarif"]


@pytest.mark.parametrize(
    "sbom",
    [
        {"bomFormat": "SPDX", "specVersion": "1.6", "components": [{"name": "a"}]},
        {"bomFormat": "CycloneDX", "components": [{"name": "a"}]},
        {"bomFormat": "CycloneDX", "specVersion": "1.6", "components": []},
    ],
)
def test_un_sbom_que_no_es_cyclonedx_o_esta_vacio_es_una_falla(salida, sbom):
    _escribir(salida / "sbom/sistema/auth.cdx.json", json.dumps(sbom))

    assert _fallas(salida) == ["SBOM (CycloneDX): auth.cdx.json"]


def test_falta_el_sbom_de_un_servicio(salida):
    (salida / "sbom/sistema/citas.cdx.json").unlink()

    assert _fallas(salida) == ["SBOM (CycloneDX): citas.cdx.json"]


def test_una_decision_de_gate_rechazada_es_una_falla(salida):
    rechazo = json.dumps({"decision": {"aprobado": False, "justificacion": "altas"}})
    _escribir(salida / "gates/sistema/gate3.json", rechazo)

    assert _fallas(salida) == ["Decisiones de OPA: gate3.json"]


def test_el_informe_de_evidencia_debe_existir_y_el_pdf_ser_un_pdf(salida):
    (salida / "informe/informe_evidencia.html").unlink()
    _escribir(salida / "informe/informe_evidencia.pdf", "esto no es un PDF")

    assert _fallas(salida) == [
        "Informe de evidencia: informe/informe_evidencia.html",
        "Informe de evidencia: informe/informe_evidencia.pdf",
    ]


def test_el_gate_1_sin_una_herramienta_es_advertencia_y_no_falla(salida):
    """Lo decide OPA (la herramienta caída cuenta ahí); la verificación solo lo deja a la vista."""
    (salida / "security/sarif/servicios/auth/hadolint.sarif").unlink()

    verificacion = verificar_entregable(salida)

    assert verificacion.aprobado
    avisos = [c for c in verificacion.comprobaciones if c.estado == "advertencia"]
    assert [c.elemento for c in avisos] == ["auth/hadolint.sarif"]


def test_un_gate_1_con_un_sarif_roto_si_es_una_falla(salida):
    _escribir(salida / "security/sarif/servicios/auth/semgrep.sarif", "{roto")

    assert _fallas(salida) == ["SARIF del Gate 1: auth/semgrep.sarif"]


def test_un_secreto_del_env_dentro_de_las_evidencias_es_una_falla(salida):
    _escribir(salida / "dast/citas/zap.log", f"conectando con {CLAVE}\n")

    fallas = _fallas(salida)

    assert fallas == ["Secretos: dast/citas/zap.log"]
    # El informe nombra el archivo y la variable, nunca el valor.
    comprobacion = next(
        c
        for c in verificar_entregable(salida).comprobaciones
        if c.area == "Secretos" and c.estado == "falla"
    )
    assert CLAVE not in comprobacion.detalle
    assert "GATEWAY_COOKIE_SECRET" in comprobacion.detalle


def test_un_token_jwt_dentro_de_las_evidencias_es_una_falla(salida):
    jwt = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJwcnVlYmEifQ.firmafirmafirmafirma"
    _escribir(
        salida / "dast/auth/nuclei.jsonl", json.dumps({"request": f"Authorization: Bearer {jwt}"})
    )

    assert _fallas(salida) == ["Secretos: dast/auth/nuclei.jsonl"]


def test_un_env_dentro_de_las_carpetas_del_artefacto_es_una_falla(salida):
    _escribir(salida / "dast" / ".env", "X=1\n")

    assert _fallas(salida) == ["Secretos: dast/.env"]


def test_el_manifiesto_lista_cada_archivo_con_su_sha256(salida):
    verificacion = verificar_entregable(salida)

    por_ruta = {a.ruta: a for a in verificacion.archivos}
    datos = (salida / "sbom/sistema/auth.cdx.json").read_bytes()
    assert por_ruta["sbom/sistema/auth.cdx.json"].sha256 == hashlib.sha256(datos).hexdigest()
    assert por_ruta["sbom/sistema/auth.cdx.json"].bytes == len(datos)
    # El .env del sistema no es una evidencia: no entra en el manifiesto.
    assert not [ruta for ruta in por_ruta if ruta.endswith(".env")]
    assert "sistema/docker-compose.yml" in por_ruta


def test_escribir_deja_el_manifiesto_y_un_informe_legible(salida, tmp_path):
    verificacion = verificar_entregable(salida)
    destino = tmp_path / "entregable"

    entregable.escribir_verificacion(verificacion, destino)

    manifiesto = json.loads((destino / "manifiesto.json").read_text(encoding="utf-8"))
    assert manifiesto["aprobado"] is True
    assert len(manifiesto["archivos"]) == len(verificacion.archivos)
    informe = (destino / "informe.md").read_text(encoding="utf-8")
    assert "Entregable: APROBADO" in informe
    assert "SBOM (CycloneDX)" in informe
    assert CLAVE not in informe + json.dumps(manifiesto)


def test_sin_sistema_json_no_se_sabe_que_servicios_verificar(tmp_path):
    with pytest.raises(ErrorIntegracion, match="sistema.json"):
        verificar_entregable(tmp_path)


def test_la_linea_de_comandos_sale_con_1_si_hay_fallas(salida):
    (salida / "sbom/sistema/auth.cdx.json").unlink()

    resultado = runner.invoke(app, ["integracion", "entregable", str(salida)])

    assert resultado.exit_code == 1
    assert "RECHAZADO" in resultado.output
    assert (salida / "entregable" / "manifiesto.json").is_file()


def test_la_linea_de_comandos_aprueba_con_todo(salida):
    resultado = runner.invoke(app, ["integracion", "entregable", str(salida)])

    assert resultado.exit_code == 0, resultado.output
    assert "APROBADO" in resultado.output


def test_el_artefacto_del_workflow_sube_lo_que_la_verificacion_revisa():
    """Si el workflow dejara de subir una carpeta, la verificación revisaría algo que no llega."""
    flujo = yaml.safe_load((RAIZ / ".github/workflows/framework.yml").read_text(encoding="utf-8"))
    job = flujo["jobs"]["pipeline-sistema"]
    paso = next(p for p in job["steps"] if p.get("name") == "Guardar las evidencias como artefacto")
    subidas = {linea.strip().removeprefix("salida/") for linea in paso["with"]["path"].splitlines()}

    assert set(CARPETAS_DEL_ARTEFACTO) | {"entregable/"} == subidas
    assert paso["with"]["name"] == "pipeline-fases-1-11"
