"""Seleccionar control: recupera los controles ASVS de cada hallazgo y el paso de la máquina."""

import pytest

from orchestrator.gates.hallazgos import Hallazgo, Severidad
from orchestrator.knowledge.base_conocimiento import cargar_base_conocimiento
from orchestrator.refinement import (
    ErrorTransicion,
    EstadoRefinamiento,
    MaquinaRefinamiento,
    identificar,
    priorizar,
    seleccionar_control,
)


def _hallazgo(huella: str, cwe: list[str]) -> Hallazgo:
    return Hallazgo(
        herramienta="semgrep",
        regla_id=f"regla-{huella}",
        mensaje="mensaje de prueba",
        severidad=Severidad.ALTA,
        cwe=cwe,
        huella=huella,
    )


@pytest.fixture(scope="module")
def base():
    return cargar_base_conocimiento()


def test_recupera_el_control_que_atiende_el_cwe_del_hallazgo(base):
    prioridades = priorizar(identificar([_hallazgo("secreto", ["CWE-798"])]))

    seleccionados = seleccionar_control(prioridades, base)

    assert seleccionados[0].tiene_control
    assert "ASVS-V2.10.4" in seleccionados[0].controles


def test_un_hallazgo_sin_control_que_lo_atienda_queda_sin_control(base):
    prioridades = priorizar(identificar([_hallazgo("sin-cwe", [])]))

    seleccionados = seleccionar_control(prioridades, base)

    assert not seleccionados[0].tiene_control
    assert seleccionados[0].controles == ()


def test_conserva_el_puesto_y_el_orden_de_la_prioridad(base):
    prioridades = priorizar(identificar([_hallazgo("a", []), _hallazgo("b", ["CWE-798"])]))

    seleccionados = seleccionar_control(prioridades, base)

    assert [s.prioridad.puesto for s in seleccionados] == [1, 2]
    assert [s.huella for s in seleccionados] == [p.identificado.huella for p in prioridades]


def test_la_maquina_pasa_de_listo_a_controlado(base):
    maquina = MaquinaRefinamiento()
    maquina.identificar([_hallazgo("secreto", ["CWE-798"])])
    maquina.priorizar()

    seleccionados = maquina.seleccionar_control(base)

    assert maquina.estado is EstadoRefinamiento.CONTROLADO
    assert seleccionados[0].tiene_control


def test_no_se_selecciona_control_antes_de_priorizar(base):
    maquina = MaquinaRefinamiento()
    maquina.identificar([_hallazgo("secreto", ["CWE-798"])])

    with pytest.raises(ErrorTransicion):
        maquina.seleccionar_control(base)
