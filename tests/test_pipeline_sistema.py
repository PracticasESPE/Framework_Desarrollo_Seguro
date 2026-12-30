"""El job «Pipeline de las fases 1–11»: el sistema generado, levantado, integrado y probado.

Se comprueba la forma del workflow (orden de las fases, gates antes de levantar y evidencias sin
secretos) y que la fase 4 por línea de comandos deje lo que necesita la fase 5.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.gates.revision import HERRAMIENTAS, gate1_del_sistema
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema, ServicioGenerado
from tests.test_gate2_sistema import _bash

RAIZ = Path(__file__).resolve().parents[1]
runner = CliRunner()
con_opa = pytest.mark.skipif(shutil.which("opa") is None, reason="Requiere el ejecutable opa")


def _job() -> dict:
    flujo = yaml.safe_load((RAIZ / ".github/workflows/framework.yml").read_text(encoding="utf-8"))
    return flujo["jobs"]["pipeline-sistema"]


def _posicion(texto: str) -> int:
    ordenes = [paso.get("run", "") for paso in _job()["steps"]]
    return next(i for i, orden in enumerate(ordenes) if texto in orden)


def test_el_job_recorre_las_fases_en_orden():
    nombres = [paso.get("name", "") for paso in _job()["steps"]]
    fases = [n.split(":")[0] for n in nombres if n.startswith("Fase")]

    # La fase 9 tiene dos pasos (las pruebas e2e y las de contrato); la 10 y la 11 van después.
    esperadas = ("1", "2", "3", "4", "5", "6", "7", "8", "7", "9", "9", "10", "11")
    assert fases == [f"Fase {n}" for n in esperadas]


def _paso(prefijo: str) -> dict:
    return next(p for p in _job()["steps"] if p.get("name", "").startswith(prefijo))


def test_el_sistema_solo_se_levanta_si_los_gates_lo_aprueban():
    levantar = _posicion("docker compose up")

    assert _posicion("framework gates servicios") < levantar
    assert _posicion("gates decidir --gate 2 --sistema salida/sistema") < levantar
    # Sin «if», GitHub omite el paso cuando uno anterior falla: nada puede saltarse ese fallo.
    pasos = _job()["steps"][: levantar + 1]
    assert "if" not in pasos[-1]
    assert not [p for p in pasos if "continue-on-error" in p or "--no-bloquear" in p.get("run", "")]


@pytest.mark.parametrize(
    ("salida_del_script", "codigo", "sigue"),
    [
        ("| auth | ESLint | OK | 1 |", 0, True),
        ("| auth | ESLint | HALLAZGOS | 1 |", 1, True),
        ("| auth | Semgrep | ERROR DE LA HERRAMIENTA (código 2) | 3 |", 1, False),
        ("::error::No hay servicios generados", 2, False),
    ],
)
def test_la_fase_4_solo_deja_pasar_hallazgos(tmp_path, salida_del_script, codigo, sigue):
    """Con hallazgos decide OPA; una herramienta caída detiene el job aunque deje un SARIF."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "salida").mkdir()
    simulado = f"echo '{salida_del_script}'\nexit {codigo}\n"
    (tmp_path / "scripts" / "gate1-servicios.sh").write_bytes(simulado.encode("utf-8"))

    resultado = subprocess.run(
        [_bash(), "-e", "-c", _paso("Fase 4")["run"]], cwd=tmp_path, capture_output=True
    )

    assert (resultado.returncode == 0) is sigue


def test_la_decision_del_gate_1_no_se_omite_si_faltan_los_sarif():
    # Con un «if» sobre los SARIF, un Gate 1 que no produjo ninguno dejaría levantar el sistema.
    assert "if" not in _paso("Decisión OPA: Gate 1")


def test_la_fase_5_corre_aunque_opa_rechace_algun_servicio():
    condicion = _paso("Fase 5")["if"]

    assert "!cancelled()" in condicion
    assert "salida/sistema/gate1.json" in condicion


def test_la_integracion_se_prueba_con_el_sistema_levantado():
    levantar = _posicion("docker compose up")

    for prueba in (
        "framework integracion tablas salida/sistema",
        "scripts/probar-realm.mjs salida/sistema",
        "scripts/probar-aislamiento-bd.mjs salida/sistema",
        "scripts/probar-rate-limit.mjs",
    ):
        assert _posicion(prueba) >= levantar, prueba


def test_las_pruebas_e2e_corren_con_el_sistema_levantado_y_antes_de_agotar_el_cupo():
    e2e = _posicion("framework integracion e2e")

    assert _posicion("framework integracion tablas") < e2e < _posicion("probar-rate-limit.mjs")
    assert "npm ci --ignore-scripts" in _paso("Fase 9")["run"]
    assert "continue-on-error" not in _paso("Fase 9")


def test_las_evidencias_no_incluyen_los_secretos_del_sistema():
    subida = next(
        p for p in _job()["steps"] if p.get("uses", "").startswith("actions/upload-artifact")
    )
    rutas = subida["with"]["path"].split()

    assert not any(ruta.rstrip("/") in ("salida", "salida/sistema") for ruta in rutas)
    assert not any(".env" in ruta for ruta in rutas)


def _fase_3_y_sarif_limpios(tmp_path: Path) -> tuple[Path, Path]:
    sistema = tmp_path / "sistema"
    (sistema / "auth").mkdir(parents=True)
    servicio = ServicioGenerado(
        servicio="auth",
        carpeta="auth",
        puerto=3001,
        base_datos="auth_db",
        prefijo="/api/auth",
        estructura_valida=True,
    )
    resumen = ResultadoSistema(
        documento="doc", carpeta=str(sistema), compilado=True, servicios=[servicio]
    )
    (sistema / ARCHIVO_RESUMEN).write_text(resumen.model_dump_json(), encoding="utf-8")
    salida = tmp_path / "salida"
    sarif = salida / "security" / "sarif" / "servicios" / "auth"
    sarif.mkdir(parents=True)
    vacio = {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "x"}}, "results": []}]}
    for herramienta in HERRAMIENTAS:
        (sarif / f"{herramienta}.sarif").write_text(json.dumps(vacio), encoding="utf-8")
    (sarif / "compilacion.txt").write_text("ok\n", encoding="utf-8")
    return sistema, salida


def _decision(salida: Path, aprobado: bool) -> None:
    destino = salida / "gates" / "servicios" / "auth" / "gate1.json"
    destino.parent.mkdir(parents=True)
    decision = {"aprobado": aprobado, "justificacion": "motivo", "bloqueantes": []}
    destino.write_text(json.dumps({"decision": decision}), encoding="utf-8")


def _guardar(sistema: Path, salida: Path) -> None:
    sarif = salida / "security" / "sarif" / "servicios"
    gate1_del_sistema(sistema, sarif, salida / "gates" / "servicios")


def test_gate1_json_recoge_la_decision_de_cada_servicio(tmp_path):
    sistema, salida = _fase_3_y_sarif_limpios(tmp_path)
    _decision(salida, aprobado=False)

    _guardar(sistema, salida)

    guardado = json.loads((sistema / "gate1.json").read_text(encoding="utf-8"))
    assert (guardado["documento"], guardado["carpeta"]) == ("doc", "sistema")
    assert [(s["servicio"], s["aprobado"]) for s in guardado["servicios"]] == [("auth", False)]


def test_un_servicio_sin_analizar_no_desaparece_en_silencio(tmp_path):
    sistema, salida = _fase_3_y_sarif_limpios(tmp_path)
    shutil.rmtree(salida / "security" / "sarif" / "servicios" / "auth")

    with pytest.raises(ValueError, match="auth"):
        _guardar(sistema, salida)

    assert not (sistema / "gate1.json").exists()


@con_opa
def test_la_fase_4_deja_el_gate1_json_que_lee_la_fase_5(tmp_path):
    sistema, salida = _fase_3_y_sarif_limpios(tmp_path)

    gate = runner.invoke(
        app, ["gates", "servicios", "--salida", str(salida), "--sistema", str(sistema)]
    )
    fase5 = runner.invoke(app, ["refinamiento", "identificar", str(sistema)])

    assert gate.exit_code == 0, gate.output
    assert fase5.exit_code == 0, fase5.output
    assert (sistema / "refinamiento.json").is_file()


# --- La fase 9 completa, los tiempos y la caché (#104) -----------------------------------------


def test_el_job_se_llama_pipeline_de_las_fases_1_a_11():
    assert _job()["name"] == "Pipeline de las fases 1–11"


def test_las_pruebas_de_contrato_van_con_el_sistema_levantado_y_antes_del_limite_de_peticiones():
    contrato = _posicion("framework integracion contrato")

    assert _posicion("framework integracion tablas") < contrato < _posicion("probar-rate-limit.mjs")
    orden = _job()["steps"][contrato]["run"]
    # Los contratos los deja el Gate 2, que corre antes de levantar el sistema.
    assert "--contratos salida/openapi/sistema" in orden
    assert "continue-on-error" not in _job()["steps"][contrato]


def test_las_pruebas_de_contrato_no_dejan_pasar_un_error_500():
    paso = next(p for p in _job()["steps"] if "framework integracion contrato" in p.get("run", ""))

    # `tee` esconde el código de salida del comando si no se activa pipefail.
    assert "set -o pipefail" in paso["run"]


def test_el_reporte_de_contrato_va_a_las_evidencias():
    subida = next(
        p for p in _job()["steps"] if p.get("uses", "").startswith("actions/upload-artifact")
    )

    assert "salida/sistema/contrato/" in subida["with"]["path"].split()


def test_la_duracion_por_fase_se_escribe_siempre_y_no_hace_fallar_el_job():
    paso = next(p for p in _job()["steps"] if "orchestrator.tiempos_ci" in p.get("run", ""))

    assert "!cancelled()" in paso["if"]
    assert paso["continue-on-error"] is True  # es informativa: un fallo suyo no es del pipeline
    assert "GITHUB_STEP_SUMMARY" in paso["run"]
    assert _job()["permissions"]["actions"] == "read"  # para leer los pasos del job con la API


def test_la_duracion_se_pide_al_job_por_su_ejecutor_y_no_por_su_nombre():
    """Si se renombra el job, la tabla no debe quedarse vacía en silencio."""
    paso = next(p for p in _job()["steps"] if "orchestrator.tiempos_ci" in p.get("run", ""))

    assert "RUNNER_NAME" in paso["run"]
    assert "Pipeline de las fases" not in paso["run"]


def test_la_caché_de_npm_y_la_de_trivy_van_despues_de_generar_los_servicios():
    pasos = _job()["steps"]
    cachés = {
        p["with"]["path"]: i
        for i, p in enumerate(pasos)
        if p.get("uses", "").startswith("actions/cache")
    }
    generar = _posicion("framework servicio generar")

    assert cachés["~/.npm"] > generar  # su clave sale de los package-lock.json generados
    assert cachés[".trivy-cache"] < _posicion("scripts/gate1-servicios.sh")
    clave = pasos[cachés["~/.npm"]]["with"]["key"]
    assert "hashFiles('salida/sistema/*/package-lock.json')" in clave


def test_el_job_cabe_en_su_limite_con_las_pruebas_de_contrato():
    # Medido en la última ejecución verde: 19 min sin contrato. El contrato añade unos 10 min y el
    # límite deja margen para una ejecución lenta de GitHub, sin dejar colgado un job roto.
    assert 50 <= _job()["timeout-minutes"] <= 60


def test_la_fase_10_construye_y_analiza_las_imagenes_con_el_sistema_ya_probado():
    posicion = _posicion("framework integracion imagenes salida/sistema")
    paso = _job()["steps"][posicion]

    assert _posicion("framework integracion contrato") < posicion
    assert paso["name"].startswith("Fase 10")
    assert "set -o pipefail" in paso["run"]  # `tee` esconde el código de salida si no se activa
    assert "continue-on-error" not in paso


def test_las_evidencias_de_la_fase_10_van_al_artefacto_y_al_resumen():
    pasos = _job()["steps"]
    subida = next(p for p in pasos if p.get("uses", "").startswith("actions/upload-artifact"))
    rutas = subida["with"]["path"].split()

    # Los SARIF de las imágenes van dentro de salida/security/sarif/sistema/, que ya se sube.
    assert "salida/security/sarif/sistema/" in rutas
    assert "salida/sbom/sistema/" in rutas
    assert "salida/imagenes/" in rutas
    assert any("salida/imagenes/informe.md" in p.get("run", "") for p in pasos)


def test_los_sarif_de_las_imagenes_se_publican_con_una_categoria_cada_uno():
    publicar = next(
        p for p in _job()["steps"] if p.get("with", {}).get("sarif_file", "").endswith("/imagenes")
    )

    assert publicar["uses"].startswith("github/codeql-action/upload-sarif")
    assert publicar["with"]["sarif_file"] == "salida/security/sarif/sistema/imagenes"
    # Sin «category»: cada SARIF trae la suya en runAutomationDetails.id (fase10/<servicio>/...).
    assert "category" not in publicar["with"]


def test_la_fase_11_ataca_los_servicios_con_las_imagenes_ya_analizadas():
    posicion = _posicion("framework integracion dast salida/sistema")
    paso = _job()["steps"][posicion]

    assert _posicion("framework integracion imagenes") < posicion
    assert paso["name"].startswith("Fase 11")
    assert "set -o pipefail" in paso["run"]
    assert "continue-on-error" not in paso


def test_las_evidencias_de_la_fase_11_van_al_artefacto_y_al_resumen():
    pasos = _job()["steps"]
    subida = next(p for p in pasos if p.get("uses", "").startswith("actions/upload-artifact"))

    assert "salida/dast/" in subida["with"]["path"].split()
    assert any("salida/dast/informe.md" in p.get("run", "") for p in pasos)


def test_los_sarif_del_dast_se_publican_con_la_categoria_que_trae_cada_uno():
    publicar = next(
        p for p in _job()["steps"] if p.get("with", {}).get("sarif_file", "").endswith("/dast")
    )

    assert publicar["uses"].startswith("github/codeql-action/upload-sarif")
    assert publicar["with"]["sarif_file"] == "salida/security/sarif/sistema/dast"
    assert "category" not in publicar["with"]


def test_la_verificacion_de_las_evidencias_corre_tras_el_informe_y_antes_de_subir_el_artefacto():
    pasos = _job()["steps"]
    nombres = [p.get("name", "") for p in pasos]
    verificacion = next(i for i, n in enumerate(nombres) if n.startswith("Verificación de las"))

    informe = next(i for i, n in enumerate(nombres) if n.startswith("Informe de evidencia"))
    # Después del Gate 3 y del informe de evidencia: el manifiesto tiene que cubrirlo todo.
    assert nombres.index("Decisión OPA: Gate 3 del sistema") < informe < verificacion
    assert verificacion < nombres.index("Guardar las evidencias como artefacto")
    assert "framework integracion entregable salida" in pasos[verificacion]["run"]
    # Corre aunque una fase haya fallado y no se puede ignorar su resultado.
    assert "!cancelled()" in pasos[verificacion]["if"]
    assert "continue-on-error" not in pasos[verificacion]
