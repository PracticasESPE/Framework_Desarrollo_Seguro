"""Retroalimentación: DecisionValidada para las decisiones de arquitectura aceptadas por OPA (09/12)."""

from types import SimpleNamespace

from orchestrator.knowledge.decisiones_validadas import (
    CONSULTA_VALIDADAS,
    registrar_decisiones_validadas,
)


class DriverFalso:
    def __init__(self, validadas: int = 0) -> None:
        self.validadas = validadas
        self.llamadas: list[tuple[str, dict, str]] = []

    def execute_query(self, consulta, parametros, database_):
        self.llamadas.append((consulta, parametros, database_))
        registros = [{"validadas": self.validadas}] if self.validadas else []
        return SimpleNamespace(records=registros)


def test_solo_toma_decisiones_de_arquitectura_aceptadas_por_opa():
    assert "tipo: 'arquitectura', estado: 'aceptada'" in CONSULTA_VALIDADAS
    assert "rechazo" not in CONSULTA_VALIDADAS and "patron" not in CONSULTA_VALIDADAS


def test_el_identificador_se_compone_con_la_ejecucion_para_ser_unico():
    assert "$ejecucion_id + ':' + d.id" in CONSULTA_VALIDADAS


def test_volver_a_correrlo_no_duplica_porque_usa_merge():
    assert CONSULTA_VALIDADAS.count("MERGE (v:DecisionValidada") == 1
    assert "CREATE (v" not in CONSULTA_VALIDADAS


def test_devuelve_cuantas_decisiones_quedaron_validadas_y_usa_la_base_indicada():
    driver = DriverFalso(validadas=5)

    total = registrar_decisiones_validadas(driver, "ej-1", base_datos="neo4j")

    assert total == 5
    consulta, parametros, base = driver.llamadas[0]
    assert parametros["ejecucion_id"] == "ej-1"
    assert base == "neo4j"


def test_sin_decisiones_aceptadas_devuelve_cero():
    assert registrar_decisiones_validadas(DriverFalso(validadas=0), "ej-2") == 0
