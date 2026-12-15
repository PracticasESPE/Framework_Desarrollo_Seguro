"""Salvaguardas del refinamiento: diff, tsc, Jest y regresión por huellas SARIF."""

from pathlib import Path

import pytest

from orchestrator.gates.hallazgos import Hallazgo, Severidad
from orchestrator.generation.pruebas import ResultadoJest
from orchestrator.refinement import Parche
from orchestrator.refinement.salvaguardas import (
    ErrorDiff,
    aplicar_diff,
    regresiones,
    validar_parche,
)

ORIGINAL = "const a = 1;\nconst clave = 'x';\nexport default a;\n"
DIFF_BUENO = (
    "--- a/app.ts\n+++ b/app.ts\n@@ -1,3 +1,3 @@\n"
    " const a = 1;\n-const clave = 'x';\n+const clave = process.env.CLAVE;\n export default a;\n"
)


def _hallazgo(huella: str) -> Hallazgo:
    return Hallazgo(
        herramienta="semgrep",
        regla_id=f"regla-{huella}",
        mensaje="mensaje de prueba",
        severidad=Severidad.ALTA,
        huella=huella,
    )


def _jest(estados: dict[int, str], error: str | None = None) -> ResultadoJest:
    return ResultadoJest(
        error_de_compilacion=error,
        estados={n: (estado, None) for n, estado in estados.items()},
    )


def test_aplica_un_diff_cuyo_contexto_encaja():
    nuevo = aplicar_diff(ORIGINAL, DIFF_BUENO)

    assert "process.env.CLAVE" in nuevo
    assert "const clave = 'x';" not in nuevo


def test_un_diff_con_contexto_que_no_encaja_no_se_aplica():
    diff = DIFF_BUENO.replace("const a = 1;", "const otra = 2;")

    with pytest.raises(ErrorDiff):
        aplicar_diff(ORIGINAL, diff)


def test_regresiones_solo_cuentan_huellas_que_no_existian_antes():
    antes = [_hallazgo("vieja")]
    despues = [_hallazgo("vieja"), _hallazgo("nueva")]

    nuevos = regresiones(antes, despues)

    assert [h.huella for h in nuevos] == ["nueva"]


def test_rechaza_en_la_salvaguarda_1_si_el_diff_no_aplica(tmp_path: Path):
    (tmp_path / "app.ts").write_text("otro contenido\n", encoding="utf-8")
    parche = Parche(archivo="app.ts", diff=DIFF_BUENO, explicacion="x")

    veredicto = validar_parche(
        tmp_path,
        parche,
        "app.spec.ts",
        [],
        [],
        compilador=lambda _: [],
        ejecutor=lambda *_: _jest({}),
    )

    assert not veredicto.aceptado
    assert veredicto.salvaguarda == 1


def test_rechaza_en_la_salvaguarda_2_si_tsc_falla(tmp_path: Path):
    (tmp_path / "app.ts").write_text(ORIGINAL, encoding="utf-8")
    parche = Parche(archivo="app.ts", diff=DIFF_BUENO, explicacion="x")

    veredicto = validar_parche(
        tmp_path,
        parche,
        "app.spec.ts",
        [],
        [],
        compilador=lambda _: ["app.ts(1,1): error TS1005: fallo"],
        ejecutor=lambda *_: _jest({1: "passed"}),
    )

    assert veredicto.salvaguarda == 2


def test_rechaza_en_la_salvaguarda_3_si_un_caso_de_jest_falla(tmp_path: Path):
    (tmp_path / "app.ts").write_text(ORIGINAL, encoding="utf-8")
    parche = Parche(archivo="app.ts", diff=DIFF_BUENO, explicacion="x")

    veredicto = validar_parche(
        tmp_path,
        parche,
        "app.spec.ts",
        [],
        [],
        compilador=lambda _: [],
        ejecutor=lambda *_: _jest({1: "passed", 2: "failed"}),
    )

    assert veredicto.salvaguarda == 3


def test_rechaza_en_la_salvaguarda_4_si_aparece_una_regresion(tmp_path: Path):
    (tmp_path / "app.ts").write_text(ORIGINAL, encoding="utf-8")
    parche = Parche(archivo="app.ts", diff=DIFF_BUENO, explicacion="x")

    veredicto = validar_parche(
        tmp_path,
        parche,
        "app.spec.ts",
        antes=[_hallazgo("a")],
        despues=[_hallazgo("a"), _hallazgo("nuevo")],
        compilador=lambda _: [],
        ejecutor=lambda *_: _jest({1: "passed"}),
    )

    assert veredicto.salvaguarda == 4
    assert not veredicto.aceptado


def test_acepta_un_parche_que_pasa_las_cuatro_salvaguardas(tmp_path: Path):
    (tmp_path / "app.ts").write_text(ORIGINAL, encoding="utf-8")
    parche = Parche(archivo="app.ts", diff=DIFF_BUENO, explicacion="x")

    veredicto = validar_parche(
        tmp_path,
        parche,
        "app.spec.ts",
        antes=[_hallazgo("a")],
        despues=[_hallazgo("a")],
        compilador=lambda _: [],
        ejecutor=lambda *_: _jest({1: "passed"}),
    )

    assert veredicto.aceptado
    assert veredicto.salvaguarda is None


def test_rechaza_en_la_salvaguarda_5_y_escala_si_el_parche_quita_un_endpoint(tmp_path: Path):
    (tmp_path / "app.ts").write_text(ORIGINAL, encoding="utf-8")
    parche = Parche(archivo="app.ts", diff=DIFF_BUENO, explicacion="x")
    listas = iter([{"GET /pagos", "POST /pagos"}, {"GET /pagos"}])

    veredicto = validar_parche(
        tmp_path,
        parche,
        "app.spec.ts",
        [],
        [],
        compilador=lambda _: [],
        ejecutor=lambda *_: _jest({1: "passed"}),
        endpoints=lambda _: next(listas),
    )

    assert veredicto.salvaguarda == 5
    assert veredicto.escalar
    assert "POST /pagos" in veredicto.motivo


def test_acepta_si_no_se_quita_ningun_endpoint(tmp_path: Path):
    (tmp_path / "app.ts").write_text(ORIGINAL, encoding="utf-8")
    parche = Parche(archivo="app.ts", diff=DIFF_BUENO, explicacion="x")
    lista = {"GET /pagos", "POST /pagos"}

    veredicto = validar_parche(
        tmp_path,
        parche,
        "app.spec.ts",
        [],
        [],
        compilador=lambda _: [],
        ejecutor=lambda *_: _jest({1: "passed"}),
        endpoints=lambda _: lista,
    )

    assert veredicto.aceptado
    assert not veredicto.escalar
