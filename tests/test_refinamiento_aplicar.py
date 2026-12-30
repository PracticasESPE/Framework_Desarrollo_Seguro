"""Aplicación de parches validados (fases 5 y 6): solo se escribe lo que pasa la validación."""

from __future__ import annotations

from pathlib import Path

from orchestrator.gates.hallazgos import Hallazgo
from orchestrator.refinement.aplicar import validar_y_aplicar_parche
from orchestrator.refinement.refinar import Parche
from orchestrator.refinement.salvaguardas import Veredicto


def _parche(archivo: str = "src/usuario.ts") -> Parche:
    diff = f"--- a/{archivo}\n+++ b/{archivo}\n@@ -1 +1 @@\n-hola\n+adios\n"
    return Parche(archivo=archivo, diff=diff, explicacion="cambia el saludo")


def _servicio(tmp_path: Path) -> Path:
    carpeta = tmp_path / "usuarios"
    (carpeta / "src").mkdir(parents=True)
    (carpeta / "src" / "usuario.ts").write_text("hola\n", encoding="utf-8")
    return carpeta


def _sin_hallazgos(carpeta: Path, nombre: str) -> list[Hallazgo]:
    return []


def test_parche_aceptado_se_escribe_en_el_servicio(tmp_path: Path) -> None:
    carpeta = _servicio(tmp_path)

    def validador(copia: Path, parche: Parche, archivo: str, antes, despues, endpoints=None):
        (copia / parche.archivo).write_text("adios\n", encoding="utf-8")
        return Veredicto(aceptado=True, motivo="pasa las salvaguardas 1 a 5")

    veredicto = validar_y_aplicar_parche(
        carpeta,
        "usuarios",
        _parche(),
        [],
        evaluador=_sin_hallazgos,
        validador=validador,
    )

    assert veredicto.aceptado
    assert (carpeta / "src" / "usuario.ts").read_text(encoding="utf-8") == "adios\n"


def test_parche_rechazado_no_toca_el_servicio(tmp_path: Path) -> None:
    carpeta = _servicio(tmp_path)

    def validador(copia: Path, parche: Parche, archivo: str, antes, despues, endpoints=None):
        (copia / parche.archivo).write_text("adios\n", encoding="utf-8")
        return Veredicto.rechazo(3, "casos de Jest fallidos: ['x']")

    veredicto = validar_y_aplicar_parche(
        carpeta,
        "usuarios",
        _parche(),
        [],
        evaluador=_sin_hallazgos,
        validador=validador,
    )

    assert not veredicto.aceptado
    assert (carpeta / "src" / "usuario.ts").read_text(encoding="utf-8") == "hola\n"


def test_diff_que_no_aplica_se_rechaza_sin_validar(tmp_path: Path) -> None:
    carpeta = _servicio(tmp_path)
    llamadas: list[str] = []

    def validador(*args, **kwargs):
        llamadas.append("validador")
        raise AssertionError("no debe validarse un diff que no aplica")

    parche = Parche(
        archivo="src/usuario.ts",
        diff="--- a/src/usuario.ts\n+++ b/src/usuario.ts\n@@ -1 +1 @@\n-otra cosa\n+x\n",
        explicacion="el texto no existe",
    )

    veredicto = validar_y_aplicar_parche(
        carpeta,
        "usuarios",
        parche,
        [],
        evaluador=_sin_hallazgos,
        validador=validador,
    )

    assert not veredicto.aceptado
    assert llamadas == []
    assert (carpeta / "src" / "usuario.ts").read_text(encoding="utf-8") == "hola\n"
