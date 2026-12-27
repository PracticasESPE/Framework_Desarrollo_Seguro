"""Los scripts de los Gates con `GATES_NATIVOS=1`: llaman a las herramientas instaladas.

Las herramientas se simulan con scripts que anotan cómo se las llamó, y `docker` es uno que falla:
en la imagen del motor no existe. Se corre en una carpeta sin `.git`, como `/app` en la imagen.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
_UBICACION = {"physicalLocation": {"artifactLocation": {"uri": "src/a.ts"}}}
SARIF = json.dumps({"runs": [{"results": [{"locations": [_UBICACION]}]}]})

# Cada herramienta anota nombre, carpeta y argumentos, y deja un SARIF donde se lo pidan.
HERRAMIENTA = """#!/usr/bin/env bash
nombre=$(basename "$0")
echo "$nombre | $(basename "$PWD") | $*" >> "$LLAMADAS"
informe='__SARIF__'
anterior=""
for argumento in "$@"; do
  case "$argumento" in --sarif-output=*) echo "$informe" > "${argumento#*=}" ;; esac
  case "$anterior" in --report-path|--output) echo "$informe" > "$argumento" ;; esac
  anterior=$argumento
done
if [ "$nombre" = hadolint ] && [[ "$*" == *sarif* ]]; then echo "$informe"; fi
exit 0
""".replace("__SARIF__", SARIF)
DOCKER = """#!/usr/bin/env bash
echo "docker | $*" >> "$LLAMADAS"
exit 99
"""


def _bash() -> str:
    if os.name != "nt":
        return "bash"
    orden = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True)
    return str(Path(orden.stdout.strip()).parents[2] / "bin" / "bash.exe")


def _escribir(ruta: Path, contenido: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(contenido, encoding="utf-8", newline="\n")
    ruta.chmod(0o755)


class Entorno:
    def __init__(self, base: Path, herramientas: tuple[str, ...]) -> None:
        self.raiz = base / "app"
        self.simulados = base / "simulados"
        self.llamadas_en = base / "llamadas.txt"
        self.cache = base / "cache-trivy"
        for nombre in herramientas:
            _escribir(self.simulados / nombre, HERRAMIENTA)
        _escribir(self.simulados / "docker", DOCKER)

    def correr(self, script: str, carpeta: str) -> subprocess.CompletedProcess:
        ruta = os.pathsep.join([str(self.simulados), str(Path(sys.executable).parent)])
        entorno = os.environ | {
            "PATH": f"{ruta}{os.pathsep}{os.environ['PATH']}",
            "PAUSA": "0",
            "GATES_NATIVOS": "1",
            "DIR_CACHE_TRIVY": self.cache.as_posix(),
            "LLAMADAS": self.llamadas_en.as_posix(),
            "GIT_CEILING_DIRECTORIES": str(self.raiz.parent),
        }
        return subprocess.run(
            [_bash(), f"scripts/{script}", carpeta],
            cwd=self.raiz,
            env=entorno,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def llamadas(self) -> list[str]:
        if not self.llamadas_en.exists():
            return []
        return self.llamadas_en.read_text(encoding="utf-8").splitlines()


# --- Gate 1 -------------------------------------------------------------------------------------


def _gate1(base: Path, herramientas: tuple[str, ...]) -> Entorno:
    entorno = Entorno(base, (*herramientas, "node", "npx", "npm"))
    raiz = entorno.raiz
    for archivo in ("scripts/gate1-servicios.sh", "scripts/gitleaks-servicios.toml"):
        (raiz / archivo).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(RAIZ / archivo, raiz / archivo)
    (raiz / "orchestrator/gates").mkdir(parents=True)
    shutil.copy(RAIZ / "orchestrator/gates/sarif_servicio.py", raiz / "orchestrator/gates")
    _escribir(raiz / "semgrep_rules/propias.yml", "rules: []\n")
    _escribir(raiz / "eslint/node_modules/eslint/bin/eslint.js", "")
    servicio = raiz / "salida/servicios/pedidos"
    _escribir(servicio / ".copier-answers.yml", "")
    _escribir(servicio / "src/a.ts", "export {}\n")
    _escribir(servicio / "src/generated/cliente.ts", "export {}\n")
    # npm escribe este archivo cuando termina de instalar.
    _escribir(servicio / "node_modules/.package-lock.json", "{}\n")
    return entorno


TODAS = ("semgrep", "gitleaks", "trivy", "hadolint")


@pytest.fixture
def gate1(tmp_path) -> tuple[Entorno, subprocess.CompletedProcess]:
    entorno = _gate1(tmp_path, TODAS)
    return entorno, entorno.correr("gate1-servicios.sh", "salida/servicios")


def test_el_gate1_no_llama_a_docker(gate1):
    entorno, resultado = gate1

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert not [linea for linea in entorno.llamadas() if linea.startswith("docker")]


@pytest.mark.parametrize("informe", ["semgrep", "gitleaks", "trivy-fs", "trivy-config", "hadolint"])
def test_cada_herramienta_deja_su_sarif_con_la_ruta_del_servicio(gate1, informe):
    entorno, resultado = gate1

    archivo = entorno.raiz / f"salida/security/sarif/servicios/pedidos/{informe}.sarif"
    assert archivo.is_file(), resultado.stdout + resultado.stderr
    documento = json.loads(archivo.read_text(encoding="utf-8"))
    ubicacion = documento["runs"][0]["results"][0]["locations"][0]["physicalLocation"]
    assert ubicacion["artifactLocation"]["uri"] == "salida/servicios/pedidos/src/a.ts"


@pytest.mark.parametrize(
    ("herramienta", "objetivo"), [("gitleaks", " ."), ("trivy", " ."), ("hadolint", " Dockerfile")]
)
def test_se_analiza_desde_la_carpeta_del_servicio(gate1, herramienta, objetivo):
    entorno, _ = gate1

    llamadas = [x for x in entorno.llamadas() if x.startswith(f"{herramienta} | ")]
    # La descarga de la base de Trivy va antes, desde la raíz: no analiza ningún servicio.
    llamadas = [x for x in llamadas if "--download-db-only" not in x]
    assert llamadas and all(x.startswith(f"{herramienta} | pedidos | ") for x in llamadas)
    assert all(x.endswith(objetivo) for x in llamadas)


def test_semgrep_ve_el_codigo_y_las_reglas_como_con_los_montajes(gate1):
    entorno, _ = gate1

    (llamada,) = [x for x in entorno.llamadas() if x.startswith("semgrep")]
    assert "--config semgrep_rules/" in llamada and llamada.endswith(" src")


def test_la_cache_de_trivy_va_donde_se_le_dice(gate1):
    entorno, _ = gate1

    llamadas = [x for x in entorno.llamadas() if x.startswith("trivy")]
    assert llamadas
    assert all(f"--cache-dir {entorno.cache.as_posix()}" in x for x in llamadas)
    assert not (entorno.raiz / ".trivy-cache").exists()


def test_trivy_config_no_recibe_la_opcion_que_solo_entiende_el_analisis_de_dependencias(gate1):
    """`trivy config --db-repository` termina con «unknown flag» y no deja informe."""
    entorno, _ = gate1

    llamadas = [x for x in entorno.llamadas() if x.startswith("trivy | pedidos | config ")]
    assert llamadas
    assert not [x for x in llamadas if "--db-repository" in x]


def test_con_las_dependencias_instaladas_no_se_reinstala(gate1):
    entorno, _ = gate1

    assert not [x for x in entorno.llamadas() if x.startswith("npm | pedidos | ci ")]


def test_una_instalacion_que_se_quedo_a_medias_se_repite(tmp_path):
    """Sin esto, un corte de red durante `npm ci` dejaba el servicio «sin compilar» para siempre."""
    entorno = _gate1(tmp_path, TODAS)
    (entorno.raiz / "salida/servicios/pedidos/node_modules/.package-lock.json").unlink()

    entorno.correr("gate1-servicios.sh", "salida/servicios")

    assert [x for x in entorno.llamadas() if x.startswith("npm | pedidos | ci ")]


def test_si_npm_ci_falla_se_reintenta(tmp_path):
    entorno = _gate1(tmp_path, TODAS)
    (entorno.raiz / "salida/servicios/pedidos/node_modules/.package-lock.json").unlink()
    _escribir(entorno.simulados / "npm", HERRAMIENTA.replace("exit 0", "exit 1"))

    entorno.correr("gate1-servicios.sh", "salida/servicios")

    assert len([x for x in entorno.llamadas() if x.startswith("npm | pedidos | ci ")]) == 3


def test_si_falta_una_herramienta_el_gate1_no_corre_y_la_nombra(tmp_path):
    entorno = _gate1(tmp_path, ("semgrep", "gitleaks", "trivy"))
    if shutil.which("hadolint"):
        pytest.skip("esta máquina tiene hadolint instalado")

    resultado = entorno.correr("gate1-servicios.sh", "salida/servicios")

    assert resultado.returncode == 2
    assert "Falta hadolint" in resultado.stdout
    assert entorno.llamadas() == []


# --- Gate 2 -------------------------------------------------------------------------------------


@pytest.fixture
def gate2(tmp_path) -> tuple[Entorno, subprocess.CompletedProcess]:
    entorno = Entorno(tmp_path, ("conftest", "npm"))
    raiz = entorno.raiz
    (raiz / "scripts").mkdir(parents=True)
    shutil.copy(RAIZ / "scripts/gate2.sh", raiz / "scripts")
    _escribir(raiz / "spectral/node_modules/.bin/spectral", "#!/usr/bin/env bash\n")
    sistema = raiz / "salida/sistema"
    _escribir(sistema / "docker-compose.yml", "services: {}\n")
    resumen = {"servicios": [{"servicio": "auth", "completo": True}]}
    _escribir(sistema / "sistema.json", json.dumps(resumen))
    (sistema / "auth").mkdir()
    return entorno, entorno.correr("gate2.sh", "salida/sistema")


def test_el_gate2_llama_a_conftest_y_no_a_docker(gate2):
    entorno, resultado = gate2

    llamadas = entorno.llamadas()
    assert any("conftest | app | verify" in x for x in llamadas), (
        resultado.stdout + resultado.stderr
    )
    assert any("conftest | app | test salida/sistema/docker-compose.yml" in x for x in llamadas)
    assert not [x for x in llamadas if x.startswith("docker")]
