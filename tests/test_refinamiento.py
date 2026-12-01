"""Refinamiento: identificar, priorizar y la máquina de estados (fases 5 y 6)."""

import pytest

from orchestrator.gates.hallazgos import Hallazgo, Severidad
from orchestrator.refinement import (
    ErrorTransicion,
    EstadoRefinamiento,
    MaquinaRefinamiento,
    identificar,
    priorizar,
)
from orchestrator.refinement.identificar import SIN_CWE


def _hallazgo(
    huella: str, severidad: Severidad, cwe: list[str] | None = None
) -> Hallazgo:
    return Hallazgo(
        herramienta="semgrep",
        regla_id=f"regla-{huella}",
        mensaje="mensaje de prueba",
        severidad=severidad,
        cwe=cwe or [],
        huella=huella,
    )


def test_identificar_asocia_cada_hallazgo_con_sus_cwe_ordenados_y_sin_repetir():
    hallazgos = [_hallazgo("a", Severidad.ALTA, ["CWE-89", "CWE-20", "CWE-89"])]

    identificados = identificar(hallazgos)

    assert identificados[0].cwe == ("CWE-20", "CWE-89")
    assert identificados[0].huella == "a"


def test_un_hallazgo_sin_cwe_se_identifica_como_sin_cwe_y_no_se_descarta():
    identificados = identificar([_hallazgo("b", Severidad.MEDIA)])

    assert len(identificados) == 1
    assert identificados[0].cwe == (SIN_CWE,)


def test_priorizar_ordena_por_severidad_y_luego_por_numero_de_cwe():
    identificados = identificar(
        [
            _hallazgo("media-1", Severidad.MEDIA, ["CWE-1"]),
            _hallazgo("critica", Severidad.CRITICA),
            _hallazgo("alta-2", Severidad.ALTA, ["CWE-1", "CWE-2"]),
            _hallazgo("alta-1", Severidad.ALTA, ["CWE-3"]),
        ]
    )

    prioridades = priorizar(identificados)

    assert [p.identificado.huella for p in prioridades] == [
        "critica",
        "alta-2",
        "alta-1",
        "media-1",
    ]
    assert [p.puesto for p in prioridades] == [1, 2, 3, 4]


def test_priorizar_desempata_por_huella_para_que_el_orden_sea_estable():
    identificados = identificar(
        [_hallazgo("z", Severidad.ALTA), _hallazgo("a", Severidad.ALTA)]
    )

    assert [p.identificado.huella for p in priorizar(identificados)] == ["a", "z"]


def test_la_maquina_recorre_los_pasos_en_orden():
    maquina = MaquinaRefinamiento()
    assert maquina.estado is EstadoRefinamiento.PENDIENTE

    maquina.identificar([_hallazgo("a", Severidad.ALTA)])
    assert maquina.estado is EstadoRefinamiento.PRIORIZANDO

    maquina.priorizar()
    assert maquina.estado is EstadoRefinamiento.LISTO
    assert [p.puesto for p in maquina.priorizados] == [1]


def test_no_se_puede_priorizar_antes_de_identificar():
    with pytest.raises(ErrorTransicion):
        MaquinaRefinamiento().priorizar()


def test_no_se_puede_identificar_dos_veces():
    maquina = MaquinaRefinamiento()
    maquina.identificar([])

    with pytest.raises(ErrorTransicion):
        maquina.identificar([])


def test_un_refinamiento_terminado_no_admite_mas_cambios():
    maquina = MaquinaRefinamiento()
    maquina.identificar([])
    maquina.priorizar()

    with pytest.raises(ErrorTransicion):
        maquina.fallar("tarde")


def test_fallar_guarda_el_motivo_y_no_se_puede_reanudar():
    maquina = MaquinaRefinamiento()
    maquina.identificar([])

    maquina.fallar("la herramienta no respondió")

    assert maquina.estado is EstadoRefinamiento.FALLIDO
    assert maquina.motivo == "la herramienta no respondió"
    with pytest.raises(ErrorTransicion):
        maquina.priorizar()
