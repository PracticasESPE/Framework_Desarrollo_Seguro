"""Matriz de trazabilidad, métricas y PDF del informe de evidencia.

Las pruebas unitarias no usan Neo4j. La de integración registra el sistema de citas médicas con
Neo4j levantado y NEO4J_INTEGRACION=1.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from orchestrator.architecture import ResultadoCiclo
from orchestrator.config import obtener_configuracion
from orchestrator.generation.trazabilidad import EnlaceServicio, registrar_trazabilidad
from orchestrator.ingest import ModeloRequisitos
from orchestrator.ingest.requisito import Etiqueta
from orchestrator.knowledge import (
    ErrorGrafo,
    conectar,
    crear_ejecucion,
    registrar_requisitos,
)
from orchestrator.knowledge.base_conocimiento import cargar_base_conocimiento
from orchestrator.knowledge.registro import registrar_decisiones
from orchestrator.report.datos import construir_informe
from orchestrator.report.evidencia import (
    controles_por_etiqueta,
    leer_evidencia,
    registrar_evidencia,
)
from orchestrator.report.informe import renderizar_informe
from orchestrator.report.matriz import Cobertura, FilaMatriz, Matriz, consultar_matriz
from orchestrator.report.metricas import calcular_metricas
from orchestrator.report.pdf import ErrorPdf, generar_pdf
from tests.test_registro import DriverSimulado

CITAS = Path("evaluation/resultados/sprint4/fases_1_4/03_citas_medicas")
PENDIENTE = {"archivo": "a/src/x.service.ts", "detalle": "RF-01: falta"}
PRUEBA = {"id": "e2e:a", "tipo": "e2e", "servicio": "a", "total": 3, "fallidas": 0}


def _fila(**campos) -> FilaMatriz:
    return FilaMatriz(**{"id": "RF-01", "tipo": "funcional", "texto": "Reservar", **campos})


def _escribir(ruta: Path, datos: object) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos), encoding="utf-8")


def _sistema(carpeta: Path, nombre: str = "sistema") -> Path:
    sistema = carpeta / nombre
    _escribir(
        sistema / "sistema.json",
        {
            "documento": "citas.docx",
            "carpeta": "salida/sistema",
            "compilado": True,
            "uso_llm": {"groq": {"tokens_entrada": 10, "tokens_salida": 5}},
            "servicios": [
                {
                    "servicio": "citas",
                    "carpeta": "citas",
                    "puerto": 3001,
                    "base_datos": "citas_db",
                    "prefijo": "/api/citas",
                    "compila": True,
                    "entidades": [
                        {
                            "nombre": "nota_consulta",
                            "ruta": "/api/citas/nota-consulta",
                            "logica": "aceptada",
                            "requisitos": ["RF-01"],
                            "pendientes": ["Validar permisos (RF-02, RF-03). Ver RF-02."],
                            "intentos_logica": 1,
                        },
                        {
                            "nombre": "sede",
                            "ruta": "/api/citas/sede",
                            "logica": "sin_logica",
                            "requisitos": ["RF-09"],
                        },
                    ],
                }
            ],
        },
    )
    return sistema


def _gate(numero: int, hallazgos: list[dict], **entrada) -> dict:
    return {
        "entrada": {"hallazgos": hallazgos, **entrada},
        "decision": {"gate": numero, "aprobado": True, "justificacion": "bien"},
    }


@pytest.mark.parametrize(
    ("campos", "esperada"),
    [
        ({"archivos": ["a"], "servicios": ["a"]}, Cobertura.IMPLEMENTADO),
        ({"archivos": ["a"], "pendientes": [PENDIENTE]}, Cobertura.PARCIAL),
        # Un pendiente sin lógica no es un avance.
        ({"servicios": ["a"], "pendientes": [PENDIENTE]}, Cobertura.PENDIENTE),
        ({"servicios": ["a"]}, Cobertura.ASIGNADO),
        ({"transversal": True}, Cobertura.TRANSVERSAL),
        ({}, Cobertura.SIN_ASIGNAR),
    ],
)
def test_cobertura_de_un_requisito(campos, esperada) -> None:
    assert _fila(**campos).cobertura is esperada


def test_trazado_exige_decision_y_servicio() -> None:
    matriz = Matriz(
        ejecucion_id="ej",
        filas=[
            _fila(decisiones=["D-01"], servicios=["a"]),
            _fila(decisiones=["D-01"], transversal=True),
            _fila(servicios=["a"]),
            _fila(decisiones=["D-01"]),
        ],
    )
    assert matriz.trazados == 2
    assert sum(matriz.por_cobertura.values()) == 4


def test_cada_etiqueta_tiene_controles_que_existen() -> None:
    controles = {c.id for c in cargar_base_conocimiento().controles}
    mapa = controles_por_etiqueta()
    assert {c for lista in mapa.values() for c in lista} <= controles
    assert set(mapa) <= set(Etiqueta.__args__)


def test_evidencia_enlaza_solo_la_logica_aceptada(tmp_path: Path) -> None:
    evidencia = leer_evidencia(_sistema(tmp_path))
    archivo = "citas/src/nota-consulta.service.ts"
    assert [(e.requisito, e.archivo) for e in evidencia.implementados] == [("RF-01", archivo)]
    # Un pendiente que nombra dos requisitos cuenta para los dos, una vez cada uno.
    assert [p.requisito for p in evidencia.pendientes] == ["RF-02", "RF-03"]
    assert evidencia.pruebas == []


def test_evidencia_lee_las_pruebas_y_no_cuenta_las_omitidas(tmp_path: Path) -> None:
    sistema = _sistema(tmp_path)
    casos = [
        {"ancestorTitles": ["citas sede"], "status": "passed"},
        {"ancestorTitles": ["citas"], "status": "failed"},
        {"ancestorTitles": ["citas"], "status": "pending"},
        {"ancestorTitles": ["otro"], "status": "passed"},
    ]
    _escribir(sistema / "e2e/reporte/jest.json", {"testResults": [{"assertionResults": casos}]})
    servicio = {"servicio": "citas", "operaciones": 9, "errores500": 1, "sin_probar": 2}
    _escribir(sistema / "contrato/resumen.json", {"servicios": [servicio]})
    pruebas = {p.id: (p.total, p.fallidas) for p in leer_evidencia(sistema).pruebas}
    assert pruebas == {"e2e:citas": (2, 1), "contrato:citas": (9, 3)}


def test_registrar_avisa_de_los_enlaces_que_no_encontraron_su_nodo(tmp_path: Path) -> None:
    evidencia = leer_evidencia(_sistema(tmp_path))
    resumen = registrar_evidencia(DriverSimulado(), "ej", evidencia, [])
    assert resumen.perdidos == {"implementados": 1, "pendientes": 2}


def test_consultar_una_ejecucion_que_no_existe() -> None:
    with pytest.raises(ErrorGrafo, match="No existe"):
        consultar_matriz(DriverSimulado(existe=False), "ej")


def test_metricas_sin_gates_quedan_sin_datos_y_no_en_cero(tmp_path: Path) -> None:
    metricas = calcular_metricas(_sistema(tmp_path), tmp_path)
    assert metricas.seguridad.gates == []
    assert metricas.seguridad.iniciales is None
    assert metricas.seguridad.riesgo_residual is None
    assert metricas.calidad.pruebas is None
    assert metricas.arquitectura.requisitos_trazados_pct is None
    assert metricas.eficiencia.tokens == 15


def test_metricas_de_seguridad_cuentan_lo_exceptuado_como_riesgo(tmp_path: Path) -> None:
    alta, media = {"severidad": "alta"}, {"severidad": "media"}
    _escribir(tmp_path / "gates/servicios/citas/gate1.json", _gate(1, [alta] * 4 + [media]))
    _escribir(
        tmp_path / "gates/sistema/gate3.json", _gate(3, [], dast=[], imagen=[], exceptuados=[alta])
    )
    seguridad = calcular_metricas(_sistema(tmp_path), tmp_path).seguridad
    assert (seguridad.iniciales, seguridad.riesgo_residual) == (4, 1)
    assert seguridad.reduccion_pct == 75.0


def test_metricas_leen_la_duracion_del_pipeline(tmp_path: Path) -> None:
    tabla = "| Fase | Duración |\n| Fase 4 | 2 min 46 s | éxito |\n| **Total** | **9 min** | |"
    (tmp_path / "integracion").mkdir()
    (tmp_path / "integracion/tiempos.md").write_text(tabla, encoding="utf-8")
    eficiencia = calcular_metricas(_sistema(tmp_path), tmp_path).eficiencia
    assert eficiencia.duracion == {"Fase 4": "2 min 46 s", "Total": "9 min"}


def test_el_informe_muestra_la_matriz_y_escapa_el_texto(tmp_path: Path) -> None:
    sistema = _sistema(tmp_path)
    informe = construir_informe(sistema / "sistema.json", tmp_path)
    assert "sin una ejecución de Neo4j" in renderizar_informe(informe)
    informe.matriz = Matriz(
        ejecucion_id="ej-1",
        filas=[_fila(texto="<img src=x>", servicios=["a"], pruebas=[PRUEBA])],
    )
    informe.metricas = calcular_metricas(sistema, tmp_path, matriz=informe.matriz)
    html = renderizar_informe(informe)
    assert "&lt;img src=x&gt;" in html and "<img" not in html
    assert "e2e:a: 3/3" in html
    assert "ningún gate dejó su decisión" in html


def test_el_informe_avisa_si_la_logica_es_de_otra_ejecucion(tmp_path: Path) -> None:
    propio = construir_informe(_sistema(tmp_path) / "sistema.json", tmp_path)
    ajeno = construir_informe(_sistema(tmp_path, "regenerado") / "sistema.json", tmp_path)
    assert propio.avisos == []
    assert "se volvieron a generar" in ajeno.avisos[0]


def test_pdf_sin_las_librerias_explica_que_hacer(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "weasyprint", None)
    with pytest.raises(ErrorPdf, match="Pango"):
        generar_pdf("<p>x</p>", tmp_path / "a.pdf")


def test_pdf_real(tmp_path: Path) -> None:
    try:
        ruta = generar_pdf("<h1>Informe</h1>", tmp_path / "a.pdf")
    except ErrorPdf:
        pytest.skip("este equipo no tiene Pango")
    assert ruta.read_bytes().startswith(b"%PDF")


@pytest.mark.integracion
@pytest.mark.skipif(os.environ.get("NEO4J_INTEGRACION") != "1", reason="necesita Neo4j real")
def test_matriz_de_citas_medicas_en_neo4j() -> None:
    modelo = ModeloRequisitos.model_validate_json(
        (CITAS / "requisitos-docx.modelo_requisitos.json").read_bytes()
    )
    ciclo = ResultadoCiclo.model_validate_json(
        (CITAS / "requisitos-docx.intentos.json").read_bytes()
    )
    evidencia = leer_evidencia(CITAS)
    arquitectura = ciclo.final.arquitectura
    archivos = {e.archivo for e in [*evidencia.implementados, *evidencia.pendientes]}
    enlaces = [
        EnlaceServicio(
            servicio=s.nombre,
            carpeta=s.nombre,
            requisitos=tuple(s.requisitos),
            archivos=tuple(a.split("/", 1)[1] for a in archivos if a.startswith(f"{s.nombre}/")),
        )
        for s in arquitectura.servicios
    ]
    config = obtener_configuracion()
    db = config.neo4j_database
    driver = conectar(config)
    ejecucion_id = crear_ejecucion(driver, documento="citas", base_datos=db)
    try:
        registrar_requisitos(driver, ejecucion_id, modelo, base_datos=db)
        registrar_decisiones(driver, ejecucion_id, ciclo, base_datos=db)
        registrar_trazabilidad(driver, ejecucion_id, enlaces, base_datos=db)
        for _ in range(2):  # la segunda vez no duplica nada
            resumen = registrar_evidencia(
                driver, ejecucion_id, evidencia, arquitectura.transversales, base_datos=db
            )
        matriz = consultar_matriz(driver, ejecucion_id, db)
    finally:
        driver.execute_query(
            "MATCH (n {ejecucion_id: $id}) DETACH DELETE n", {"id": ejecucion_id}, database_=db
        )
        driver.execute_query(
            "MATCH (e:Ejecucion {id: $id}) DETACH DELETE e", {"id": ejecucion_id}, database_=db
        )
        driver.close()

    assert resumen.perdidos == {}
    filas = {f.id: f for f in matriz.filas}
    assert len(filas) == len(modelo.requisitos)
    assert filas["RF-14"].archivos == [
        "historia/src/diagnostico.service.ts",
        "historia/src/historia-clinica.service.ts",
    ]
    assert filas["RF-03"].decisiones == ["D-01", "D-02", "D-05"]
    assert "ASVS-V3.5.3" in filas["RF-03"].controles
    assert filas["RNF-03"].cobertura is Cobertura.TRANSVERSAL
