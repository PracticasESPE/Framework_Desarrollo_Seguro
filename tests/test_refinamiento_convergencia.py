"""Bucle del refinamiento hasta aprobar el Gate 1 (10/12): convergencia, aprobación y límite."""

from types import SimpleNamespace

from orchestrator.gates.hallazgos import Hallazgo, Severidad
from orchestrator.refinement import EstadoRefinamiento
from orchestrator.refinement.convergencia import refinar_hasta_aprobar


def _hallazgo(huella: str) -> Hallazgo:
    return Hallazgo(
        herramienta="semgrep",
        regla_id=f"regla-{huella}",
        mensaje="mensaje de prueba",
        severidad=Severidad.ALTA,
        cwe=["CWE-89"],
        huella=huella,
    )


class IteracionFalsa:
    """Imita correr_iteracion: devuelve un resultado y guarda cada llamada."""

    def __init__(self, estado=EstadoRefinamiento.REFINADO, motivo=None) -> None:
        self.llamadas: list[int] = []
        self.estado = estado
        self.motivo = motivo

    def __call__(self, **kwargs):
        self.llamadas.append(kwargs["numero"])
        return SimpleNamespace(estado=self.estado, motivo=self.motivo)


def _correr(hallazgos, evaluar, ejecutar=None, maximo=5):
    return refinar_hasta_aprobar(
        ejecucion_id="ej-bucle",
        hallazgos=hallazgos,
        base=None,
        proveedor=None,
        evaluar=evaluar,
        abrir_sesion=None,
        max_iteraciones=maximo,
        ejecutar=ejecutar or IteracionFalsa(),
    )


def test_aprueba_cuando_el_gate_1_ya_no_tiene_hallazgos():
    ejecutar = IteracionFalsa()

    resultado = _correr([_hallazgo("a"), _hallazgo("b")], lambda n: [], ejecutar)

    assert resultado.aprobado is True
    assert ejecutar.llamadas == [1]
    assert resultado.motivo == "el Gate 1 no tiene hallazgos"


def test_se_detiene_por_convergencia_si_la_iteracion_no_cambia_los_hallazgos():
    ejecutar = IteracionFalsa()
    constantes = [_hallazgo("a")]

    resultado = _correr([_hallazgo("a")], lambda n: constantes, ejecutar)

    assert resultado.aprobado is False
    assert ejecutar.llamadas == [1]
    assert resultado.motivo.startswith("convergencia")


def test_sigue_iterando_mientras_el_gate_cambia_y_aprueba_al_final():
    ejecutar = IteracionFalsa()
    secuencia = iter([[_hallazgo("b")], []])

    resultado = _correr([_hallazgo("a")], lambda n: next(secuencia), ejecutar)

    assert resultado.aprobado is True
    assert ejecutar.llamadas == [1, 2]


def test_se_detiene_al_llegar_al_maximo_de_iteraciones():
    contador = {"n": 0}

    def cambia_siempre(_n):
        contador["n"] += 1
        return [_hallazgo(f"h{contador['n']}")]

    ejecutar = IteracionFalsa()
    resultado = _correr([_hallazgo("inicial")], cambia_siempre, ejecutar, maximo=3)

    assert resultado.aprobado is False
    assert ejecutar.llamadas == [1, 2, 3]
    assert "máximo de 3" in resultado.motivo


def test_una_iteracion_fallida_detiene_el_bucle_con_el_motivo():
    ejecutar = IteracionFalsa(estado=EstadoRefinamiento.FALLIDO, motivo="el proveedor no respondió")

    resultado = _correr([_hallazgo("a")], lambda n: [_hallazgo("b")], ejecutar)

    assert resultado.aprobado is False
    assert ejecutar.llamadas == [1]
    assert "el proveedor no respondió" in resultado.motivo


def test_sin_hallazgos_al_empezar_ya_esta_aprobado_sin_iterar():
    ejecutar = IteracionFalsa()

    resultado = _correr([], lambda n: [], ejecutar)

    assert resultado.aprobado is True
    assert ejecutar.llamadas == []
