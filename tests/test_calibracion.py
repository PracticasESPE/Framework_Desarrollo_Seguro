"""Calibración del DAST con objetivos vulnerables a propósito (VAmPI y crAPI, #115).

La verdad (qué vulnerabilidades documenta el objetivo y dónde) se fija antes de mirar el reporte
del escáner. Una vulnerabilidad cuenta como detectada solo si hay una alerta sobre una de sus
operaciones con un CWE de su clase. Una alerta de otro tipo sobre la misma operación es una señal
indirecta: se anota, pero no sube la tasa.
"""

from __future__ import annotations

import pytest

from orchestrator.integration.calibracion import (
    Alerta,
    Verdad,
    Vulnerabilidad,
    alertas_de_nuclei,
    alertas_de_zap,
    cargar_verdad,
    evaluar,
    tabla_de_deteccion,
)
from orchestrator.integration.compose import ErrorIntegracion

SQLI = Vulnerabilidad(
    id="sqli",
    nombre="Inyección SQL",
    categoria="API8:2023",
    operaciones=["GET /users/v1/{username}"],
    cwe=[89],
)
BOLA = Vulnerabilidad(
    id="bola",
    nombre="BOLA",
    categoria="API1:2023",
    operaciones=["GET /books/v1/{book_title}"],
    cwe=[639, 285],
    persiste_en_modo_seguro=False,
)
JWT = Vulnerabilidad(
    id="jwt",
    nombre="JWT con clave débil",
    categoria="API2:2023",
    operaciones=["POST /users/v1/login"],
    cwe=[321],
    persiste_en_modo_seguro=True,
)
VERDAD = Verdad(
    objetivo="vampi", version="x", fuente="https://ejemplo", vulnerabilidades=[SQLI, BOLA, JWT]
)


def _alerta(
    regla="40018", cwe=89, metodo="GET", ruta="/users/v1/name1", riesgo="alta", herramienta="zap"
):
    return Alerta(
        herramienta=herramienta,
        regla=regla,
        nombre=f"Regla {regla}",
        riesgo=riesgo,
        cwe=cwe,
        metodo=metodo,
        ruta=ruta,
    )


def _fila(evaluacion, id_):
    return next(f for f in evaluacion.filas if f.id == id_)


# --- La verdad ----------------------------------------------------------------------------------


def test_se_carga_la_verdad_de_un_yaml(tmp_path):
    archivo = tmp_path / "v.yaml"
    archivo.write_text(
        "objetivo: vampi\nversion: abc\nfuente: https://x\nvulnerabilidades:\n"
        "  - id: sqli\n    nombre: Inyección SQL\n    categoria: API8:2023\n"
        "    operaciones: ['GET /users/v1/{username}']\n    cwe: [89]\n",
        encoding="utf-8",
    )

    verdad = cargar_verdad(archivo)

    assert verdad.objetivo == "vampi"
    assert verdad.vulnerabilidades[0].cwe == [89]
    assert verdad.vulnerabilidades[0].persiste_en_modo_seguro is False


@pytest.mark.parametrize(
    "contenido",
    [
        "no: [valido",
        "objetivo: v\nversion: x\nfuente: y\nvulnerabilidades: []\n",
        "objetivo: v\nversion: x\nfuente: y\nvulnerabilidades:\n"
        "  - {id: a, nombre: A, categoria: C, operaciones: ['sin metodo'], cwe: [1]}\n",
        "objetivo: v\nversion: x\nfuente: y\nvulnerabilidades:\n"
        "  - {id: a, nombre: A, categoria: C, operaciones: ['GET /a'], cwe: [1]}\n"
        "  - {id: a, nombre: B, categoria: C, operaciones: ['GET /b'], cwe: [2]}\n",
    ],
)
def test_una_verdad_mal_formada_es_un_error(tmp_path, contenido):
    archivo = tmp_path / "v.yaml"
    archivo.write_text(contenido, encoding="utf-8")

    with pytest.raises(ErrorIntegracion, match="calibración"):
        cargar_verdad(archivo)


def test_falta_el_archivo_de_la_verdad(tmp_path):
    with pytest.raises(ErrorIntegracion, match="calibración"):
        cargar_verdad(tmp_path / "no-existe.yaml")


# --- Alertas de las herramientas ------------------------------------------------------------------


def test_zap_da_una_alerta_por_operacion_afectada():
    reporte = {
        "site": [
            {
                "alerts": [
                    {
                        "pluginid": "40018",
                        "alert": "SQL Injection",
                        "riskcode": "3",
                        "cweid": "89",
                        "instances": [
                            {"method": "GET", "uri": "http://vampi:5000/users/v1/a%27?x=1"},
                            {"method": "GET", "uri": "http://vampi:5000/users/v1/b"},
                            {"method": "POST", "uri": "http://vampi:5000/users/v1/register"},
                        ],
                    }
                ]
            }
        ]
    }

    alertas = alertas_de_zap(reporte)

    assert {(a.metodo, a.ruta) for a in alertas} == {
        ("GET", "/users/v1/a%27"),
        ("GET", "/users/v1/b"),
        ("POST", "/users/v1/register"),
    }
    assert all(a.regla == "40018" and a.cwe == 89 and a.riesgo == "alta" for a in alertas)


def test_zap_sin_cwe_queda_sin_cwe():
    reporte = {
        "site": [
            {
                "alerts": [
                    {
                        "pluginid": "10111",
                        "alert": "Authentication Request Identified",
                        "riskcode": "0",
                        "cweid": "-1",
                        "instances": [{"method": "POST", "uri": "http://v/login"}],
                    }
                ]
            }
        ]
    }

    (alerta,) = alertas_de_zap(reporte)

    assert alerta.cwe is None and alerta.riesgo == "informativa"


def test_nuclei_da_una_alerta_por_coincidencia():
    filas = [
        {
            "template-id": "swagger-api",
            "info": {
                "name": "Swagger UI",
                "severity": "info",
                "classification": {"cwe-id": ["cwe-200"]},
            },
            "matched-at": "http://vampi:5000/ui/?a=1",
            "request": "GET /ui/ HTTP/1.1\r\nHost: vampi",
        }
    ]

    (alerta,) = alertas_de_nuclei(filas)

    assert (alerta.herramienta, alerta.regla, alerta.cwe) == ("nuclei", "swagger-api", 200)
    assert (alerta.metodo, alerta.ruta, alerta.riesgo) == ("GET", "/ui/", "informativa")


def test_nuclei_sin_clasificacion_no_tiene_cwe():
    filas = [
        {
            "template-id": "x",
            "info": {"name": "X", "severity": "high"},
            "matched-at": "http://v/a",
        }
    ]

    (alerta,) = alertas_de_nuclei(filas)

    assert alerta.cwe is None and alerta.metodo == "GET" and alerta.riesgo == "alta"


# --- Evaluación -----------------------------------------------------------------------------------


def test_una_alerta_con_el_cwe_esperado_sobre_la_operacion_detecta():
    evaluacion = evaluar(VERDAD, [_alerta()], "vulnerable")

    fila = _fila(evaluacion, "sqli")
    assert fila.resultado == "detectada"
    assert fila.alertas == ["zap 40018 (alta) GET /users/v1/name1"]
    assert (evaluacion.detectadas, evaluacion.total) == (1, 3)


def test_la_plantilla_de_la_ruta_acepta_cualquier_valor_pero_no_otros_segmentos():
    otra = _alerta(ruta="/users/v1/name1/email")  # PUT/GET con un segmento más: otra operación

    assert _fila(evaluar(VERDAD, [otra], "vulnerable"), "sqli").resultado == "no detectada"


def test_otro_metodo_no_es_la_misma_operacion():
    assert (
        _fila(evaluar(VERDAD, [_alerta(metodo="POST")], "vulnerable"), "sqli").resultado
        == "no detectada"
    )


def test_una_alerta_de_otro_cwe_sobre_la_operacion_es_una_senal_indirecta():
    alerta = _alerta(regla="100000", cwe=388, riesgo="alta")

    evaluacion = evaluar(VERDAD, [alerta], "vulnerable")

    assert _fila(evaluacion, "sqli").resultado == "señal indirecta"
    assert evaluacion.detectadas == 0 and evaluacion.indirectas == 1


def test_una_alerta_informativa_no_es_una_senal():
    alerta = _alerta(regla="10111", cwe=None, riesgo="informativa")

    assert _fila(evaluar(VERDAD, [alerta], "vulnerable"), "sqli").resultado == "no detectada"


def test_sin_alertas_nada_se_detecta():
    evaluacion = evaluar(VERDAD, [], "vulnerable")

    assert evaluacion.detectadas == 0 and all(
        f.resultado == "no detectada" for f in evaluacion.filas
    )


def test_las_alertas_medias_o_mas_que_ninguna_vulnerabilidad_explica_se_listan_aparte():
    fuera = _alerta(regla="10202", cwe=352, ruta="/otra", riesgo="media")
    baja = _alerta(regla="10036", cwe=497, ruta="/otra", riesgo="baja")

    evaluacion = evaluar(VERDAD, [fuera, baja], "vulnerable")

    assert evaluacion.sin_explicacion == ["zap 10202 (media) GET /otra"]


def test_una_alerta_media_o_mas_sobre_una_operacion_documentada_pero_de_otra_clase_no_se_explica():
    # Una inyección SQL (CWE-89) en la operación del BOLA: no es la vulnerabilidad de esa operación.
    ajena = _alerta(ruta="/books/v1/titulo")

    evaluacion = evaluar(VERDAD, [ajena], "vulnerable")

    assert evaluacion.sin_explicacion == ["zap 40018 (alta) GET /books/v1/titulo"]
    assert _fila(evaluacion, "bola").resultado == "señal indirecta"


def test_la_alerta_que_detecta_una_vulnerabilidad_no_queda_sin_explicar():
    assert evaluar(VERDAD, [_alerta()], "vulnerable").sin_explicacion == []


def test_en_modo_seguro_detectar_lo_corregido_es_un_falso_positivo():
    evaluacion = evaluar(VERDAD, [_alerta()], "seguro")

    assert evaluacion.falsos_positivos == ["zap 40018 (alta) GET /users/v1/name1"]


def test_en_modo_seguro_una_clase_corregida_es_falso_positivo_en_cualquier_operacion():
    # La inyección SQL está corregida en el modo seguro: una alerta de SQLi en otra ruta es falsa.
    en_otra_ruta = _alerta(ruta="/books/v1/titulo")

    evaluacion = evaluar(VERDAD, [en_otra_ruta], "seguro")

    assert evaluacion.falsos_positivos == ["zap 40018 (alta) GET /books/v1/titulo"]


def test_en_modo_seguro_una_alerta_baja_de_una_clase_corregida_no_cuenta():
    baja = _alerta(riesgo="baja")

    assert evaluar(VERDAD, [baja], "seguro").falsos_positivos == []


def test_en_modo_seguro_lo_que_persiste_no_es_falso_positivo():
    alerta = _alerta(regla="x", cwe=321, metodo="POST", ruta="/users/v1/login")

    evaluacion = evaluar(VERDAD, [alerta], "seguro")

    assert _fila(evaluacion, "jwt").resultado == "detectada"
    assert evaluacion.falsos_positivos == []


def test_las_alertas_repetidas_se_cuentan_una_vez():
    evaluacion = evaluar(VERDAD, [_alerta(), _alerta()], "vulnerable")

    assert _fila(evaluacion, "sqli").alertas == ["zap 40018 (alta) GET /users/v1/name1"]


# --- La tabla -------------------------------------------------------------------------------------


def test_la_tabla_muestra_cada_vulnerabilidad_y_la_tasa():
    vulnerable = evaluar(VERDAD, [_alerta()], "vulnerable")
    seguro = evaluar(VERDAD, [], "seguro")

    tabla = tabla_de_deteccion(vulnerable, seguro)

    assert "| Inyección SQL |" in tabla and "detectada" in tabla
    assert "1 de 3" in tabla and "33 %" in tabla
    assert "Falsos positivos en modo seguro: 0" in tabla
    assert "Alertas medias o altas sin vulnerabilidad documentada que las explique: 0" in tabla


def test_la_tabla_lista_los_falsos_positivos_del_modo_seguro():
    seguro = evaluar(VERDAD, [_alerta(ruta="/books/v1/titulo")], "seguro")

    tabla = tabla_de_deteccion(evaluar(VERDAD, [], "vulnerable"), seguro)

    assert "Falsos positivos en modo seguro: 1" in tabla
    assert "- zap 40018 (alta) GET /books/v1/titulo" in tabla


def test_la_tabla_sin_control_lo_dice():
    tabla = tabla_de_deteccion(evaluar(VERDAD, [], "vulnerable"), None)

    assert "sin modo seguro" in tabla
