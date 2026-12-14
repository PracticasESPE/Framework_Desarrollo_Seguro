"""Registro de cada iteración del refinamiento: nodo Iteracion en Neo4j y aviso por Telegram."""

from orchestrator.refinement import EstadoRefinamiento, MaquinaRefinamiento
from orchestrator.refinement.iteraciones import (
    CONSULTA_REGISTRO,
    correr_iteracion,
    registrar_iteracion,
    texto_aviso,
)


class SesionFalsa:
    def __init__(self, fallo: Exception | None = None) -> None:
        self.llamadas: list[tuple[str, dict]] = []
        self.fallo = fallo

    def run(self, consulta: str, **parametros) -> None:
        if self.fallo is not None:
            raise self.fallo
        self.llamadas.append((consulta, parametros))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_el_nodo_iteracion_se_identifica_por_ejecucion_y_numero():
    sesion = SesionFalsa()
    maquina = MaquinaRefinamiento()

    registrar_iteracion(sesion, "ej-1", 2, maquina)

    consulta, parametros = sesion.llamadas[0]
    assert consulta == CONSULTA_REGISTRO
    assert "MERGE (i:Iteracion {ejecucion_id: $ejecucion_id, numero: $numero})" in consulta
    assert parametros["ejecucion_id"] == "ej-1"
    assert parametros["numero"] == 2
    assert parametros["estado"] == str(EstadoRefinamiento.PENDIENTE)


def test_el_aviso_dice_el_resultado_y_el_motivo_si_fallo():
    maquina = MaquinaRefinamiento()
    maquina.identificar([])  # desde PENDIENTE no se puede fallar directamente
    maquina.fallar("el proveedor no respondió")

    texto = texto_aviso("ej-abcdef123", 1, maquina)

    assert "iteración 1" in texto
    assert "Estado: fallido" in texto
    assert "Motivo: el proveedor no respondió" in texto


def test_una_iteracion_sin_hallazgos_se_registra_y_se_avisa():
    sesion = SesionFalsa()
    avisos: list[str] = []

    resultado = correr_iteracion(
        ejecucion_id="ej-2",
        numero=1,
        hallazgos=[],
        base=None,
        proveedor=None,
        abrir_sesion=lambda: sesion,
        avisar=avisos.append,
    )

    assert resultado.estado is EstadoRefinamiento.REFINADO
    assert resultado.parches == 0
    assert resultado.registrada is True
    assert resultado.avisada is True
    assert len(avisos) == 1 and "Estado: refinado" in avisos[0]


def test_si_neo4j_falla_la_iteracion_sigue_y_se_avisa_del_error():
    sesion = SesionFalsa(fallo=RuntimeError("Neo4j no responde"))
    avisos: list[str] = []

    resultado = correr_iteracion(
        ejecucion_id="ej-3",
        numero=1,
        hallazgos=[],
        base=None,
        proveedor=None,
        abrir_sesion=lambda: sesion,
        avisar=avisos.append,
    )

    assert resultado.registrada is False
    assert resultado.error_grafo == "Neo4j no responde"
    assert resultado.avisada is True
    assert resultado.estado is EstadoRefinamiento.REFINADO


def test_si_el_aviso_falla_el_resultado_lo_dice_sin_detener_la_iteracion():
    def aviso_roto(_texto: str) -> None:
        raise OSError("sin red")

    resultado = correr_iteracion(
        ejecucion_id="ej-4",
        numero=1,
        hallazgos=[],
        base=None,
        proveedor=None,
        abrir_sesion=None,
        avisar=aviso_roto,
    )

    assert resultado.avisada is False
    assert resultado.registrada is False  # sin sesión no se registra
    assert resultado.estado is EstadoRefinamiento.REFINADO
