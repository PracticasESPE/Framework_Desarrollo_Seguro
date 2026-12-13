"""Gate 2 sobre el sistema generado (fase 8).

scripts/gate2.sh ejecuta Spectral y Conftest (en CI, job `pipeline-sistema`); aquí se prueba lo que
hace el motor con sus resultados: exigir el contrato OpenAPI de cada servicio del sistema y
guardar la decisión aparte de la del servicio de referencia. Las que llaman a OPA se saltan sin
el ejecutable `opa`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.gates.decision import DecisionGate, construir_entrada
from orchestrator.gates.integracion import contratos_del_sistema
from orchestrator.generation.logica import (
    DATABASE_URL_DE_COMPILACION,
    PARECE_SECRETO,
    PREFIJOS_DE_COMPILACION,
    VARIABLES_DE_COMPILACION,
)
from orchestrator.integration.compose import ErrorIntegracion

RAIZ = Path(__file__).resolve().parents[1]
runner = CliRunner()
con_opa = pytest.mark.skipif(shutil.which("opa") is None, reason="Requiere el ejecutable opa")


def _sistema(carpeta: Path, *nombres: str, incompleto: str | None = None) -> Path:
    """Un sistema.json mínimo de la fase 3 con los servicios dados."""
    servicios = [
        {
            "servicio": nombre,
            "carpeta": nombre,
            "puerto": 3001 + i,
            "base_datos": f"{nombre}_db",
            "prefijo": f"/api/{nombre}",
            "estructura_valida": nombre != incompleto,
        }
        for i, nombre in enumerate(nombres)
    ]
    resumen = {"documento": "d.docx", "carpeta": str(carpeta), "compilado": False}
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "sistema.json").write_text(
        json.dumps(resumen | {"servicios": servicios}), encoding="utf-8"
    )
    return carpeta


def _escribir(ruta: Path, contenido: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(contenido, encoding="utf-8")


def _artefactos(salida: Path, *servicios: str) -> None:
    """Lo que deja scripts/gate2.sh: un contrato por servicio y los SARIF sin hallazgos."""
    for servicio in servicios:
        _escribir(salida / "openapi" / "sistema" / f"{servicio}.json", '{"openapi": "3.0.0"}')
    vacio = {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "x"}}, "results": []}]}
    for archivo in ("spectral.sarif", "conftest.sarif"):
        _escribir(salida / "security" / "sarif" / "sistema" / archivo, json.dumps(vacio))


def test_se_exige_un_contrato_por_cada_servicio_completo(tmp_path):
    sistema = _sistema(tmp_path / "sis", "auth", "citas", "pagos", incompleto="pagos")

    contratos = contratos_del_sistema(sistema, tmp_path / "salida")

    carpeta = tmp_path / "salida" / "openapi" / "sistema"
    assert contratos == [carpeta / "auth.json", carpeta / "citas.json"]


def test_sin_la_fase_3_no_hay_nada_que_revisar(tmp_path):
    with pytest.raises(ErrorIntegracion, match="Falta la fase 3"):
        contratos_del_sistema(tmp_path, tmp_path / "salida")


def test_el_contrato_de_un_servicio_no_vale_por_el_de_otro(tmp_path):
    _artefactos(tmp_path, "auth")
    carpeta = tmp_path / "openapi" / "sistema"

    completo = construir_entrada(2, tmp_path, contratos=[carpeta / "auth.json"])
    a_medias = construir_entrada(
        2, tmp_path, contratos=[carpeta / "auth.json", carpeta / "citas.json"]
    )

    assert completo.datos["contrato_ok"] is True
    assert a_medias.datos["contrato_ok"] is False


def test_una_lista_de_contratos_vacia_falla_de_forma_segura(tmp_path):
    assert construir_entrada(2, tmp_path, contratos=[]).datos["contrato_ok"] is False


def _decidir(sistema: Path, salida: Path):
    argumentos = ["gates", "decidir", "--gate", "2", "--sistema", str(sistema)]
    return runner.invoke(app, [*argumentos, "--salida", str(salida), "--sin-grafo"])


@con_opa
def test_decision_del_sistema_aparte_de_la_de_referencia(tmp_path, monkeypatch):
    monkeypatch.setenv("DIRECTORIO_SALIDA", str(tmp_path / "salida"))
    sistema = _sistema(tmp_path / "sis", "auth", "citas")
    _artefactos(tmp_path / "salida", "auth", "citas")

    resultado = _decidir(sistema, tmp_path / "salida")

    assert resultado.exit_code == 0, resultado.output
    assert (tmp_path / "salida" / "gates" / "sistema" / "gate2.json").is_file()
    assert not (tmp_path / "salida" / "gates" / "gate2.json").exists()


@con_opa
def test_un_servicio_sin_contrato_rechaza_el_sistema(tmp_path, monkeypatch):
    monkeypatch.setenv("DIRECTORIO_SALIDA", str(tmp_path / "salida"))
    sistema = _sistema(tmp_path / "sis", "auth", "citas")
    _artefactos(tmp_path / "salida", "auth")

    resultado = _decidir(sistema, tmp_path / "salida")

    assert resultado.exit_code == 1
    assert "gate2.contrato" in resultado.output


def test_la_opcion_sistema_es_solo_del_gate_2(tmp_path):
    argumentos = ["gates", "decidir", "--gate", "1", "--sistema", str(tmp_path), "--sin-grafo"]

    resultado = runner.invoke(app, argumentos)

    assert resultado.exit_code == 2


def _job_del_sistema() -> dict:
    flujo = yaml.safe_load((RAIZ / ".github/workflows/framework.yml").read_text(encoding="utf-8"))
    return flujo["jobs"]["pipeline-sistema"]


def test_el_pipeline_aplica_el_gate_2_al_sistema_generado():
    ordenes = "\n".join(paso.get("run", "") for paso in _job_del_sistema()["steps"])

    assert "framework integracion compose salida/sistema" in ordenes
    assert "bash scripts/gate2.sh salida/sistema" in ordenes
    assert "gates decidir --gate 2 --sistema salida/sistema" in ordenes


def test_las_evidencias_no_incluyen_los_secretos_del_sistema():
    """La fase 7 escribe un .env con contraseñas en la carpeta del sistema: no se sube."""
    subida = next(
        paso
        for paso in _job_del_sistema()["steps"]
        if paso.get("uses", "").startswith("actions/upload-artifact")
    )
    rutas = subida["with"]["path"].split()

    assert "salida/security/sarif/sistema/" in rutas
    assert not any(ruta.rstrip("/") in ("salida", "salida/sistema") for ruta in rutas)
    assert not any(".env" in ruta for ruta in rutas)


# --- scripts/gate2.sh con la carpeta de un sistema ----------------------------------------------

# npm simulado: «openapi» escribe el contrato; para «roto» además falla, como si fallara al cerrar.
NPM_SIMULADO = """#!/usr/bin/env bash
if [ "$1" = ci ]; then touch instalado.txt; fi
[ "$1 $3" = "run openapi" ] || exit 0
env > "$(pwd)/entorno.txt"
echo '{"openapi": "3.0.0"}' > "$5"
case "$PWD" in */roto) exit 1 ;; esac
"""


def _bash() -> str:
    """El de Git en Windows: el primero del PATH puede ser el de WSL."""
    if os.name != "nt":
        return "bash"
    # <Git>/mingw64/libexec/git-core, con cualquiera de los git.exe que haya en el PATH.
    orden = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True)
    return str(Path(orden.stdout.strip()).parents[2] / "bin" / "bash.exe")


def _ejecutable(ruta: Path, contenido: str) -> None:
    _escribir(ruta, contenido)
    ruta.chmod(0o755)


@pytest.fixture
def repo(tmp_path) -> Path:
    """Un repositorio aparte con el script: nunca se toca salida/ del proyecto."""
    carpeta = tmp_path / "repo"
    (carpeta / "scripts").mkdir(parents=True)
    shutil.copy(RAIZ / "scripts" / "gate2.sh", carpeta / "scripts" / "gate2.sh")
    subprocess.run(["git", "init", "--quiet"], cwd=carpeta, check=True)
    _ejecutable(carpeta / "spectral/node_modules/.bin/spectral", "#!/usr/bin/env bash\n")
    _ejecutable(tmp_path / "simulados" / "npm", NPM_SIMULADO)
    _ejecutable(tmp_path / "simulados" / "docker", "#!/usr/bin/env bash\n")
    return carpeta


def _sistema_generado(repo: Path, *nombres: str, incompleto: str | None = None) -> Path:
    sistema = _sistema(repo / "salida" / "sistema", *nombres, incompleto=incompleto)
    resumen = json.loads((sistema / "sistema.json").read_text(encoding="utf-8"))
    for servicio in resumen["servicios"]:
        servicio["completo"] = servicio["servicio"] != incompleto
        _escribir(sistema / servicio["carpeta"] / ".copier-answers.yml", "")
    _escribir(sistema / "sistema.json", json.dumps(resumen))
    _escribir(sistema / "docker-compose.yml", "services: {}\n")
    return sistema


def _gate2(repo: Path, *argumentos: str, **entorno: str) -> subprocess.CompletedProcess:
    ruta = f"{repo.parent / 'simulados'}{os.pathsep}{os.environ['PATH']}"
    return subprocess.run(
        [_bash(), "scripts/gate2.sh", *argumentos],
        cwd=repo,
        env=os.environ | {"PATH": ruta, "PAUSA": "0"} | entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def test_un_servicio_del_sistema_sin_carpeta_no_pasa_inadvertido(repo):
    sistema = _sistema_generado(repo, "auth", "pagos")
    shutil.rmtree(sistema / "pagos")

    resultado = _gate2(repo, "salida/sistema")

    assert resultado.returncode == 1
    assert "| Generar el contrato OpenAPI de pagos | ERROR" in resultado.stdout
    assert (repo / "salida/openapi/sistema/auth.json").is_file()


def test_solo_se_analiza_lo_que_entra_en_el_compose(repo):
    _sistema_generado(repo, "auth", "pagos", incompleto="pagos")

    resultado = _gate2(repo, "salida/sistema")

    assert "contrato OpenAPI de auth" in resultado.stdout
    assert "contrato OpenAPI de pagos" not in resultado.stdout


def test_un_contrato_a_medias_no_cuenta(repo):
    _sistema_generado(repo, "roto")

    resultado = _gate2(repo, "salida/sistema")

    assert resultado.returncode == 1
    assert not (repo / "salida/openapi/sistema/roto.json").exists()


def test_el_codigo_generado_no_recibe_las_claves_del_entorno(repo):
    sistema = _sistema_generado(repo, "auth")
    # Solo entra lo permitido: un secreto cuyo nombre no lo parece tampoco pasa.
    secretos = {
        "GROQ_API_KEY": "falso-1",
        "NPM_CONFIG__AUTH_TOKEN": "falso-2",
        "DATABASE_URL": "postgresql://u:falso-3@host/db",
        "RABBITMQ_URL": "amqp://u:falso-4@host",
        "SMTP_PWD": "falso-5",
    }

    _gate2(repo, "salida/sistema", **secretos)

    entorno = (sistema / "auth" / "entorno.txt").read_text(encoding="utf-8", errors="replace")
    assert "PATH=" in entorno
    assert f"DATABASE_URL={DATABASE_URL_DE_COMPILACION}" in entorno
    assert "falso-" not in entorno


def test_el_gate_y_la_fase_3_dejan_pasar_las_mismas_variables():
    script = (RAIZ / "scripts" / "gate2.sh").read_text(encoding="utf-8")

    def lista(nombre: str) -> set[str]:
        return set(re.search(rf'^{nombre}="([^"]*)"', script, re.MULTILINE).group(1).split())

    assert lista("VARIABLES_PERMITIDAS") == VARIABLES_DE_COMPILACION
    assert lista("PREFIJOS_PERMITIDOS") == set(PREFIJOS_DE_COMPILACION)
    assert lista("PARECE_SECRETO") == set(PARECE_SECRETO)
    assert f"DATABASE_URL={DATABASE_URL_DE_COMPILACION}" in script


def test_una_instalacion_a_medias_se_repite(repo):
    """npm escribe node_modules/.package-lock.json al terminar: sin él, la carpeta no sirve."""
    sistema = _sistema_generado(repo, "auth", "citas")
    (sistema / "auth" / "node_modules").mkdir()
    _escribir(sistema / "citas" / "node_modules" / ".package-lock.json", "{}")

    _gate2(repo, "salida/sistema")

    assert (sistema / "auth" / "instalado.txt").exists()
    assert not (sistema / "citas" / "instalado.txt").exists()


@pytest.mark.parametrize("argumento", ["salida/sistema", "no/existe", ".."])
def test_una_ejecucion_que_no_empieza_no_deja_resultados_anteriores(repo, argumento):
    viejos = [
        repo / "salida/openapi/sistema/auth.json",
        repo / "salida/security/sarif/sistema/spectral.sarif",
        repo / "salida/security/sarif/sistema/conftest.sarif",
        repo / "salida/gates/sistema/gate2.json",
    ]
    for viejo in viejos:
        _escribir(viejo, "{}")

    resultado = _gate2(repo, argumento)

    assert resultado.returncode == 2, resultado.stdout
    assert not [v for v in viejos if v.exists()]


@pytest.mark.parametrize(
    ("archivo", "contenido"),
    [
        ("compose.yaml", "services: {}\n"),
        ("compose.yml", "services: {}\n"),
        ("docker-compose.yaml", "services: {}\n"),
        ("docker-compose.override.yml", "services: {}\n"),
        ("compose.override.yaml", "services: {}\n"),
        (".env", "CLAVE_FALSA=1\nCOMPOSE_FILE=otro.yml\n"),
        (".env", "export COMPOSE_ENV_FILES=otro.env\n"),
        (".env", "\ufeffCOMPOSE_FILE=otro.yml\n"),
        (".env", "compose_file=otro.yml\n"),
    ],
)
def test_no_se_aprueba_un_compose_distinto_del_que_se_arranca(repo, archivo, contenido):
    """`docker compose up` cargaría estos archivos y Conftest no los revisa."""
    sistema = _sistema_generado(repo, "auth")
    _escribir(sistema / archivo, contenido)

    resultado = _gate2(repo, "salida/sistema")

    assert resultado.returncode == 2, resultado.stdout
    assert "::error::" in resultado.stdout
    assert "otro." not in resultado.stdout


def test_el_env_del_sistema_con_sus_variables_no_detiene_el_gate(repo):
    sistema = _sistema_generado(repo, "auth")
    _escribir(sistema / ".env", "# COMPOSE_FILE=otro.yml\nPOSTGRES_PASSWORD_AUTH=falsa\n")

    resultado = _gate2(repo, "salida/sistema")

    assert "contrato OpenAPI de auth" in resultado.stdout


def test_la_carpeta_del_sistema_admite_otras_formas_de_escribirla(repo):
    sistema = _sistema_generado(repo, "auth")

    resultado = _gate2(repo, str(sistema))

    assert "contrato OpenAPI de auth" in resultado.stdout
    assert "No existe" not in resultado.stdout


# --- Registro en Neo4j --------------------------------------------------------------------------


def test_la_decision_del_sistema_no_pisa_la_de_referencia_en_el_grafo(tmp_path, monkeypatch):
    monkeypatch.setenv("DIRECTORIO_SALIDA", str(tmp_path / "salida"))
    _escribir(tmp_path / "salida" / "gates" / "ejecucion.json", '{"ejecucion_id": "del-pipeline"}')
    registradas = []

    class Driver:
        def close(self):
            pass

    decision = DecisionGate(
        gate=2,
        aprobado=True,
        bloqueantes=[],
        advertencias=[],
        criterios=[],
        conteo={},
        justificacion="",
    )
    monkeypatch.setattr("orchestrator.gates.decision.evaluar", lambda entrada: decision)
    monkeypatch.setattr("orchestrator.knowledge.conectar", lambda config: Driver())
    monkeypatch.setattr(
        "orchestrator.knowledge.crear_ejecucion", lambda d, documento, base_datos: "nueva"
    )
    monkeypatch.setattr("orchestrator.knowledge.registrar_hallazgos", lambda *a, **k: None)
    monkeypatch.setattr(
        "orchestrator.knowledge.registrar_resultado_gate",
        lambda d, ejecucion, decision, base_datos: registradas.append(ejecucion),
    )
    sistema = _sistema(tmp_path / "sis", "auth")
    argumentos = ["gates", "decidir", "--gate", "2", "--sistema", str(sistema), "--grafo"]

    resultado = runner.invoke(app, [*argumentos, "--salida", str(tmp_path / "salida")])

    assert resultado.exit_code == 0, resultado.output
    assert registradas == ["nueva"]
    guardada = (tmp_path / "salida" / "gates" / "ejecucion.json").read_text(encoding="utf-8")
    assert "del-pipeline" in guardada
