"""El banco donde la fase 6 prueba una corrección: una copia del servicio con tsc, Jest y ESLint.

Las tres herramientas se simulan; la copia y el enlace a node_modules son de verdad.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from orchestrator.generation.logica import ErrorLogica
from orchestrator.refinement.banco import abrir_banco

ARCHIVO = "src/receta.service.ts"
REGLA = "@typescript-eslint/no-unused-vars"
SOBRA = (REGLA, "'sobra' is assigned a value but never used.")


def _aviso(regla: str, mensaje: str) -> dict:
    return {"severity": 2, "ruleId": regla, "message": mensaje}


class Herramientas:
    """Hace de tsc, Jest y ESLint según lo que diga el archivo en la copia."""

    def __init__(self, tsc: str = "", jest: int = 0, avisos: dict[str, list] | None = None) -> None:
        self.tsc, self.jest = tsc, jest
        self.avisos = avisos or {}
        self.carpetas: list[Path] = []

    def __call__(self, argumentos, carpeta: Path, tiempo_s: int):
        self.carpetas.append(carpeta)
        orden = " ".join(argumentos)
        if "tsc" in orden:
            return subprocess.CompletedProcess(argumentos, 2 if self.tsc else 0, self.tsc, "")
        if "jest" in orden:
            return subprocess.CompletedProcess(argumentos, self.jest, "", "  ● una prueba › falla")
        contenido = (carpeta / ARCHIVO).read_text(encoding="utf-8").strip()
        salida = json.dumps([{"messages": self.avisos.get(contenido, [])}])
        return subprocess.CompletedProcess(argumentos, 0, salida, "")


@pytest.fixture
def servicio(tmp_path: Path) -> Path:
    carpeta = tmp_path / "recetas"
    (carpeta / "src" / "generated" / "prisma").mkdir(parents=True)
    (carpeta / "node_modules" / "typescript").mkdir(parents=True)
    (carpeta / "dist").mkdir()
    (carpeta / ARCHIVO).write_text("original", encoding="utf-8")
    return carpeta


@pytest.fixture
def raiz(tmp_path: Path) -> Path:
    binario = tmp_path / "raiz" / "eslint" / "node_modules" / "eslint" / "bin"
    binario.mkdir(parents=True)
    (binario / "eslint.js").write_text("", encoding="utf-8")
    return tmp_path / "raiz"


def _probar(servicio, raiz, herramientas, contenido="nuevo", por_corregir=()) -> list[str]:
    with abrir_banco(servicio, raiz=raiz, ejecutar=herramientas) as banco:
        assert banco.problemas_previos() == []
        return banco.probar(ARCHIVO, contenido, list(por_corregir))


def test_lo_que_compila_pasa_las_pruebas_y_corrige_el_aviso_vale(servicio, raiz):
    herramientas = Herramientas(avisos={"original": [_aviso(*SOBRA)]})

    assert _probar(servicio, raiz, herramientas, por_corregir=[SOBRA]) == []


def test_todo_corre_en_una_copia_que_desaparece(servicio, raiz):
    herramientas = Herramientas()

    _probar(servicio, raiz, herramientas)

    assert (servicio / ARCHIVO).read_text(encoding="utf-8") == "original"
    assert all(c != servicio and not c.exists() for c in herramientas.carpetas)
    assert (servicio / "node_modules" / "typescript").is_dir()


def test_la_copia_usa_las_dependencias_del_servicio_y_no_trae_lo_compilado(servicio, raiz):
    with abrir_banco(servicio, raiz=raiz, ejecutar=Herramientas()) as banco:
        assert (banco.copia / "node_modules" / "typescript").is_dir()
        assert not (banco.copia / "dist").exists()


def test_entre_dos_pruebas_la_copia_vuelve_a_estar_como_el_servicio(servicio, raiz):
    with abrir_banco(servicio, raiz=raiz, ejecutar=Herramientas()) as banco:
        banco.probar(ARCHIVO, "nuevo", [])
        assert (banco.copia / ARCHIVO).read_text(encoding="utf-8") == "original"


def test_no_vale_si_deja_de_compilar(servicio, raiz):
    with abrir_banco(servicio, raiz=raiz, ejecutar=(herramientas := Herramientas())) as banco:
        assert banco.problemas_previos() == []
        herramientas.tsc = "src/receta.service.ts(3,5): error TS2304: Cannot find name 'x'."
        problemas = banco.probar(ARCHIVO, "nuevo", [])

    assert len(problemas) == 1 and "no compila" in problemas[0] and "TS2304" in problemas[0]


def test_no_vale_si_fallan_las_pruebas(servicio, raiz):
    with abrir_banco(servicio, raiz=raiz, ejecutar=(herramientas := Herramientas())) as banco:
        assert banco.problemas_previos() == []
        herramientas.jest = 1
        problemas = banco.probar(ARCHIVO, "nuevo", [])

    assert len(problemas) == 1 and "fallan las pruebas" in problemas[0]


def test_no_vale_si_el_aviso_sigue(servicio, raiz):
    avisos = {"original": [_aviso(*SOBRA)], "nuevo": [_aviso(*SOBRA)]}

    problemas = _probar(servicio, raiz, Herramientas(avisos=avisos), por_corregir=[SOBRA])

    assert len(problemas) == 1 and "ESLint sigue" in problemas[0]


def test_no_vale_si_trae_un_error_nuevo(servicio, raiz):
    avisos = {"nuevo": [_aviso("no-eval", "eval can be harmful.")]}

    problemas = _probar(servicio, raiz, Herramientas(avisos=avisos))

    assert len(problemas) == 1 and "error nuevo" in problemas[0] and "no-eval" in problemas[0]


def test_un_error_que_ya_estaba_y_no_se_pidio_corregir_no_la_bloquea(servicio, raiz):
    viejo = _aviso("no-empty", "Empty block statement.")
    avisos = {"original": [viejo], "nuevo": [viejo]}

    assert _probar(servicio, raiz, Herramientas(avisos=avisos)) == []


@pytest.mark.parametrize(
    ("herramientas", "motivo"),
    [
        (Herramientas(tsc="src/a.ts(1,1): error TS1005: ';' expected."), "ya no compilaba"),
        (Herramientas(jest=1), "ya fallaban"),
    ],
)
def test_si_el_servicio_ya_estaba_roto_se_dice(servicio, raiz, herramientas, motivo):
    with abrir_banco(servicio, raiz=raiz, ejecutar=herramientas) as banco:
        (problema,) = banco.problemas_previos()

    assert motivo in problema


def test_sin_el_eslint_del_framework_se_dice_como_instalarlo(servicio, tmp_path):
    with abrir_banco(servicio, raiz=tmp_path / "otra", ejecutar=Herramientas()) as banco:
        (problema,) = banco.problemas_previos()

    assert "Gate 1" in problema


def test_si_una_herramienta_no_se_puede_ejecutar_la_propuesta_no_vale(servicio, raiz):
    herramientas = Herramientas()

    def rota(argumentos, carpeta, tiempo_s):
        raise ErrorLogica("No se pudo ejecutar")

    with abrir_banco(servicio, raiz=raiz, ejecutar=herramientas) as banco:
        assert banco.problemas_previos() == []
        banco.ejecutar = rota
        problemas = banco.probar(ARCHIVO, "nuevo", [])

    assert len(problemas) == 1 and "no se pudo" in problemas[0].lower()


def test_si_no_se_pueden_instalar_las_dependencias_se_dice(servicio, raiz, monkeypatch):
    def sin_red(_carpeta: Path) -> None:
        raise ErrorLogica("npm ci falló: ENOTFOUND")

    monkeypatch.setattr("orchestrator.refinement.banco.preparar", sin_red)
    herramientas = Herramientas()

    with abrir_banco(servicio, raiz=raiz, ejecutar=herramientas) as banco:
        previos = banco.problemas_previos()

    assert previos == [
        "No se pudieron instalar las dependencias de este servicio: comprueba Node.js y la red"
    ]
