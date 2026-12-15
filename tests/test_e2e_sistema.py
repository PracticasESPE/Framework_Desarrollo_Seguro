"""Pruebas end-to-end del sistema generado (#100): los datos de la suite y su escritura.

La suite en sí es JavaScript fijo (templates/pruebas_e2e/); su lógica se prueba con node:test y
su ejecución, contra un sistema levantado en el job «Pipeline de las fases 1–8».
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.generation import RUTA_PLANTILLA, generar_servicio, leer_especificacion
from orchestrator.generation.dependencias import (
    cargar_lista,
    verificar_lock,
    verificar_package_json,
)
from orchestrator.integration.compose import ErrorIntegracion
from orchestrator.integration.e2e import (
    _MARCAS_SENSIBLES,
    RUTA_SUITE,
    construir_casos,
    escribir_e2e,
)

EJEMPLO = RUTA_PLANTILLA / "ejemplos" / "pedidos.yml"


def _sistema(tmp_path: Path, especificacion: dict) -> Path:
    """Genera el servicio y el `sistema.json` que dejaría la fase 3."""
    servicio = especificacion["servicio"]
    generar_servicio(especificacion, tmp_path)
    entidades = [
        {
            "nombre": e["nombre"],
            "ruta": f"/api/{servicio}/{e['nombre'].replace('_', '-')}",
            "logica": "sin_logica",
        }
        for e in especificacion["entidades"]
    ]
    resumen = {
        "documento": "requisitos.docx",
        "carpeta": str(tmp_path),
        "compilado": True,
        "servicios": [
            {
                "servicio": servicio,
                "carpeta": servicio,
                "puerto": especificacion["puerto"],
                "base_datos": especificacion["base_datos"],
                "prefijo": f"/api/{servicio}",
                "entidades": entidades,
                "estructura_valida": True,
                "compila": True,
                "dependencias_permitidas": True,
            }
        ],
    }
    (tmp_path / "sistema.json").write_text(json.dumps(resumen), encoding="utf-8")
    return tmp_path


def _entidades(casos: dict) -> dict[str, dict]:
    return {e["nombre"]: e for e in casos["servicios"][0]["entidades"]}


def _literal(valor: object) -> str:
    """Como lo escriben las macros de la plantilla en TypeScript."""
    if isinstance(valor, str):
        return f"'{valor}'"
    return json.dumps(valor)


@pytest.fixture(scope="module")
def pedidos(tmp_path_factory) -> Path:
    return _sistema(tmp_path_factory.mktemp("sistema"), leer_especificacion(EJEMPLO))


def test_los_valores_coinciden_con_los_de_la_plantilla(pedidos: Path):
    casos = construir_casos(pedidos)
    plantilla = next((pedidos / "pedidos" / "test").glob("*.int-spec.ts")).read_text("utf-8")
    for entidad in casos["servicios"][0]["entidades"]:
        assert entidad["cuerpo"], entidad["nombre"]
        for propiedad, valor in entidad["cuerpo"].items():
            assert f"      {propiedad}: {_literal(valor)}," in plantilla


def test_rutas_cliente_y_referencias(pedidos: Path):
    casos = construir_casos(pedidos)
    servicio = casos["servicios"][0]
    assert servicio["cliente"] == "pedidos-cli"
    linea = _entidades(casos)["linea_pedido"]
    assert linea["ruta"] == "/api/pedidos/linea-pedido"
    assert [r["entidad"] for r in linea["referencias"]] == ["pedido"]
    assert not set(linea["cuerpo"]) & {r["campo"] for r in linea["referencias"]}


def _con_campos(tmp_path: Path, campos: list[dict]) -> dict:
    especificacion = {
        "servicio": "cuentas",
        "base_datos": "cuentas_db",
        "puerto": 3001,
        "entidades": [{"nombre": "cuenta", "campos": campos}],
    }
    return _entidades(construir_casos(_sistema(tmp_path, especificacion)))["cuenta"]


def test_marca_los_sensibles_y_los_unicos(tmp_path: Path):
    cuenta = _con_campos(
        tmp_path,
        [
            {"nombre": "correo", "tipo": "correo", "unico": True},
            {"nombre": "contrasena_hash", "tipo": "texto", "max": 60},
            {"nombre": "intentos", "tipo": "entero", "min": 0, "max": 5},
        ],
    )
    assert cuenta["sensibles"] == ["contrasenaHash"]
    assert [u["campo"] for u in cuenta["unicos"]] == ["correo"]
    # El cambio no toca ni el único ni el sensible: queda el entero, con otro valor válido.
    assert cuenta["cambio"] == {"campo": "intentos", "valor": 1}


def test_sin_campos_cambiables_el_cambio_es_nulo(tmp_path: Path):
    cuenta = _con_campos(tmp_path, [{"nombre": "token_id", "tipo": "uuid"}])
    assert cuenta["cambio"] is None


@pytest.mark.parametrize(
    ("campo", "nuevo"),
    [
        ({"nombre": "nombre", "tipo": "texto", "max": 4}, "Camb"),
        ({"nombre": "activo", "tipo": "booleano"}, False),
        ({"nombre": "precio", "tipo": "decimal", "min": 0, "max": 100}, 1),
        ({"nombre": "dia", "tipo": "fecha"}, "2026-02-20"),
        ({"nombre": "estado", "tipo": "enumeracion", "valores": ["a", "b"]}, "b"),
    ],
)
def test_el_cambio_respeta_el_tipo(tmp_path: Path, campo: dict, nuevo: object):
    assert _con_campos(tmp_path, [campo])["cambio"]["valor"] == nuevo


def test_una_especificacion_alterada_es_un_error_claro(tmp_path: Path):
    sistema = _sistema(tmp_path, leer_especificacion(EJEMPLO))
    respuestas = sistema / "pedidos" / ".copier-answers.yml"
    datos = yaml.safe_load(respuestas.read_text(encoding="utf-8"))
    datos["entidades"][0]["campos"][0]["tipo"] = "inventado"
    respuestas.write_text(yaml.safe_dump(datos), encoding="utf-8")
    with pytest.raises(ErrorIntegracion, match="pedidos"):
        construir_casos(sistema)


def test_escribe_la_suite_y_los_casos(pedidos: Path):
    destino = escribir_e2e(pedidos)
    assert destino == pedidos / "e2e"
    for archivo in ("package.json", "package-lock.json", "sistema.e2e.test.js", "sondeo.js"):
        assert (destino / archivo).is_file(), archivo
    casos = json.loads((destino / "casos.json").read_text(encoding="utf-8"))
    assert casos == construir_casos(pedidos)
    # Las pruebas de la propia suite se quedan en el repositorio.
    assert not (destino / "pruebas").exists()
    assert not (destino / "node_modules").exists()


def test_regenerar_conserva_las_dependencias_instaladas(pedidos: Path):
    instalada = escribir_e2e(pedidos) / "node_modules" / "instalada.txt"
    instalada.parent.mkdir(exist_ok=True)
    instalada.write_text("ok", encoding="utf-8")
    escribir_e2e(pedidos)
    assert instalada.read_text(encoding="utf-8") == "ok"


def test_el_comando_sin_sistema_sale_con_error(tmp_path: Path):
    resultado = CliRunner().invoke(app, ["integracion", "e2e", str(tmp_path)])
    assert resultado.exit_code == 1
    assert "Falta la fase 3" in resultado.output


def test_la_suite_solo_usa_dependencias_permitidas():
    lista = cargar_lista()
    paquete = json.loads((RUTA_SUITE / "package.json").read_text(encoding="utf-8"))
    candado = json.loads((RUTA_SUITE / "package-lock.json").read_text(encoding="utf-8"))
    assert set(paquete["devDependencies"]) == {"jest", "supertest"}
    assert verificar_package_json(paquete, lista) == []
    assert verificar_lock(candado, lista) == []


def test_un_decimal_sin_hueco_para_sumar_uno_cambia_al_maximo(tmp_path: Path):
    cuenta = _con_campos(tmp_path, [{"nombre": "tasa", "tipo": "decimal", "min": 0, "max": 0.5}])
    assert cuenta["cambio"] == {"campo": "tasa", "valor": 0.5}


def test_un_rango_de_un_solo_valor_no_se_puede_cambiar(tmp_path: Path):
    cuenta = _con_campos(tmp_path, [{"nombre": "fijo", "tipo": "entero", "min": 3, "max": 3}])
    assert cuenta["cambio"] is None


def test_las_marcas_sensibles_son_las_de_la_plantilla():
    copier = (RUTA_PLANTILLA / "copier.yml").read_text(encoding="utf-8")
    declaradas = re.search(r"marcas_sensibles = \[([^\]]*)\]", copier).group(1)
    assert tuple(re.findall(r"'([^']+)'", declaradas)) == _MARCAS_SENSIBLES


def test_los_valores_de_todos_los_tipos_coinciden_con_la_plantilla(tmp_path: Path):
    especificacion = leer_especificacion(RUTA_PLANTILLA / "ejemplos" / "todos-los-tipos.yml")
    # Sin «_» en el nombre: la fase 7 todavía no integra esos servicios.
    especificacion |= {"servicio": "historia", "base_datos": "historia_db"}
    sistema = _sistema(tmp_path, especificacion)
    carpeta = sistema / especificacion["servicio"] / "test"
    plantilla = next(carpeta.glob("*.int-spec.ts")).read_text(encoding="utf-8")
    for entidad in construir_casos(sistema)["servicios"][0]["entidades"]:
        for propiedad, valor in entidad["cuerpo"].items():
            assert f"      {propiedad}: {_literal(valor)}," in plantilla


def test_las_rutas_no_salen_de_sistema_json(tmp_path: Path):
    """Una ruta como «@otro-host/…» mandaría las pruebas, y su veredicto, a otro servidor."""
    sistema = _sistema(tmp_path, leer_especificacion(EJEMPLO))
    resumen = sistema / "sistema.json"
    datos = json.loads(resumen.read_text(encoding="utf-8"))
    datos["servicios"][0]["entidades"][0]["ruta"] = "@atacante.example/api/pedidos/pedido"
    resumen.write_text(json.dumps(datos), encoding="utf-8")
    assert _entidades(construir_casos(sistema))["pedido"]["ruta"] == "/api/pedidos/pedido"


def test_un_servicio_llamado_e2e_no_se_sobrescribe(tmp_path: Path):
    especificacion = leer_especificacion(EJEMPLO) | {"servicio": "e2e", "base_datos": "e2e_db"}
    sistema = _sistema(tmp_path, especificacion)
    with pytest.raises(ErrorIntegracion, match="e2e"):
        escribir_e2e(sistema)


def test_un_limite_que_no_es_un_numero_es_un_error_claro(tmp_path: Path):
    sistema = _sistema(tmp_path, leer_especificacion(EJEMPLO))
    respuestas = sistema / "pedidos" / ".copier-answers.yml"
    datos = yaml.safe_load(respuestas.read_text(encoding="utf-8"))
    total = next(c for c in datos["entidades"][0]["campos"] if c["nombre"] == "total")
    total["min"] = "5"
    respuestas.write_text(yaml.safe_dump(datos), encoding="utf-8")
    with pytest.raises(ErrorIntegracion, match="pedidos"):
        construir_casos(sistema)
