"""Security Gate 3 sobre el sistema generado (fase 11, #113).

Reúne lo que dejan las fases 9, 10 y 11 de los seis servicios: los SARIF de Trivy image, ZAP y
Nuclei, los SBOM de Syft y los resúmenes de las pruebas e2e y de contrato. La política es la misma
que la del servicio de referencia (policies/gates/gate3.rego): una sola para todo el sistema.
"""

from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.gates.decision import DecisionGate, evaluar
from orchestrator.gates.excepciones import ErrorExcepciones, cargar_excepciones
from orchestrator.gates.gate3_sistema import entrada_del_sistema
from orchestrator.integration.compose import ErrorIntegracion

RAIZ = Path(__file__).resolve().parents[1]
runner = CliRunner()
con_opa = pytest.mark.skipif(shutil.which("opa") is None, reason="Requiere el ejecutable opa")
SERVICIOS = ("auth", "citas")


def _escribir(ruta: Path, contenido: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(contenido, encoding="utf-8")


def _sarif(*resultados: dict, herramienta: str = "x") -> str:
    return json.dumps(
        {
            "version": "2.1.0",
            "runs": [{"tool": {"driver": {"name": herramienta}}, "results": list(resultados)}],
        }
    )


def _alerta(regla: str, nivel: str, uri: str = "http://citas:3002/api/citas/sede") -> dict:
    return {
        "ruleId": regla,
        "level": nivel,
        "message": {"text": f"Alerta {regla}"},
        "locations": [{"physicalLocation": {"artifactLocation": {"uri": uri}}}],
        "partialFingerprints": {"primaryLocationLineHash": f"{regla}-{uri}"},
    }


def _sistema(carpeta: Path, *nombres: str, incompleto: str | None = None) -> Path:
    servicios = [
        {
            "servicio": nombre,
            "carpeta": nombre,
            "puerto": 3001 + i,
            "base_datos": f"{nombre}_db",
            "prefijo": f"/api/{nombre}",
            "estructura_valida": nombre != incompleto,
        }
        for i, nombre in enumerate(nombres)
    ]
    resumen = {"documento": "d.docx", "carpeta": str(carpeta), "compilado": True}
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "sistema.json").write_text(
        json.dumps(resumen | {"servicios": servicios}), encoding="utf-8"
    )
    return carpeta


def _artefactos(sistema: Path, salida: Path, *servicios: str) -> None:
    """Lo que dejan las fases 9, 10 y 11 cuando todo sale bien."""
    sarif = salida / "security" / "sarif" / "sistema"
    for servicio in servicios:
        _escribir(sarif / "imagenes" / f"{servicio}.sarif", _sarif())
        _escribir(sarif / "dast" / f"{servicio}-zap.sarif", _sarif())
        _escribir(sarif / "dast" / f"{servicio}-nuclei.sarif", _sarif())
        sbom = {"bomFormat": "CycloneDX", "components": [{"name": "express"}]}
        _escribir(salida / "sbom" / "sistema" / f"{servicio}.cdx.json", json.dumps(sbom))
    e2e = {"total": 40, "fallidas": 0, "noVerificadas": 1, "errores500": 0, "sinBorrar": 0}
    _escribir(
        sistema / "e2e" / "reporte" / "resumen.json", json.dumps(e2e | {"archivosConError": 0})
    )
    contrato = {"servicios": [], "operaciones": 30, "errores500": 0, "sin_probar": 0}
    _escribir(sistema / "contrato" / "resumen.json", json.dumps(contrato))


@pytest.fixture
def entorno(tmp_path):
    sistema = _sistema(tmp_path / "sis", *SERVICIOS)
    salida = tmp_path / "salida"
    _artefactos(sistema, salida, *SERVICIOS)
    return sistema, salida


def _entrada(sistema: Path, salida: Path):
    return entrada_del_sistema(sistema, salida)


def _estado(entrada, nombre: str) -> str:
    return next(h["estado"] for h in entrada.datos["herramientas"] if h["nombre"] == nombre)


# --- La entrada -------------------------------------------------------------------------------


def test_cada_herramienta_de_cada_servicio_cuenta_por_separado(entorno):
    entrada = _entrada(*entorno)

    nombres = {h["nombre"] for h in entrada.datos["herramientas"]}

    assert nombres == {
        f"{herramienta} ({servicio})"
        for servicio in SERVICIOS
        for herramienta in ("trivy image", "zap", "nuclei")
    }
    assert {h["estado"] for h in entrada.datos["herramientas"]} == {"ok"}


def test_los_hallazgos_del_dast_y_de_la_imagen_se_separan_y_dicen_de_que_servicio_son(entorno):
    sistema, salida = entorno
    sarif = salida / "security" / "sarif" / "sistema"
    _escribir(sarif / "dast" / "citas-zap.sarif", _sarif(_alerta("40018", "error")))
    _escribir(sarif / "dast" / "auth-nuclei.sarif", _sarif(_alerta("CVE-1", "warning")))
    _escribir(sarif / "imagenes" / "citas.sarif", _sarif(_alerta("CVE-2", "error")))

    datos = _entrada(sistema, salida).datos

    assert [h["herramienta"] for h in datos["dast"]] == ["nuclei (auth)", "zap (citas)"]
    assert [h["herramienta"] for h in datos["imagen"]] == ["trivy image (citas)"]
    assert datos["dast"][1]["severidad"] == "alta"


def test_un_servicio_sin_el_sarif_de_una_herramienta_la_da_por_caida(entorno):
    sistema, salida = entorno
    (salida / "security/sarif/sistema/dast/citas-zap.sarif").unlink()

    entrada = _entrada(sistema, salida)

    assert _estado(entrada, "zap (citas)") == "error"
    assert _estado(entrada, "zap (auth)") == "ok"


def test_un_sarif_vacio_o_ilegible_tampoco_cuenta_como_limpio(entorno):
    sistema, salida = entorno
    sarif = salida / "security/sarif/sistema"
    (sarif / "dast/auth-nuclei.sarif").write_text("", encoding="utf-8")
    (sarif / "imagenes/auth.sarif").write_text("{no es json", encoding="utf-8")

    entrada = _entrada(sistema, salida)

    assert _estado(entrada, "nuclei (auth)") == "error"
    assert _estado(entrada, "trivy image (auth)") == "error"


def test_los_servicios_salen_de_sistema_json_y_no_de_los_archivos(entorno):
    sistema, salida = entorno
    _sistema(sistema, *SERVICIOS, "gestion")  # un servicio más que no produjo ningún reporte

    entrada = _entrada(sistema, salida)

    assert _estado(entrada, "zap (gestion)") == "error"


def test_un_servicio_incompleto_de_la_fase_3_no_entra_en_el_compose_ni_en_el_gate(entorno):
    sistema, salida = entorno
    _sistema(sistema, *SERVICIOS, "gestion", incompleto="gestion")

    entrada = _entrada(sistema, salida)

    assert "zap (gestion)" not in {h["nombre"] for h in entrada.datos["herramientas"]}


def test_el_sbom_exige_uno_valido_por_servicio_con_componentes(entorno):
    sistema, salida = entorno
    assert _entrada(sistema, salida).datos["sbom_generado"] is True

    sbom = salida / "sbom" / "sistema" / "citas.cdx.json"
    sbom.write_text(json.dumps({"bomFormat": "CycloneDX", "components": []}), encoding="utf-8")
    assert _entrada(sistema, salida).datos["sbom_generado"] is False

    sbom.write_text(json.dumps({"bomFormat": "SPDX"}), encoding="utf-8")
    assert _entrada(sistema, salida).datos["sbom_generado"] is False

    sbom.unlink()
    assert _entrada(sistema, salida).datos["sbom_generado"] is False


def test_las_pruebas_suman_las_e2e_y_las_de_contrato(entorno):
    pruebas = _entrada(*entorno).datos["pruebas"]

    assert pruebas == {"total": 70, "fallidas": 0}


@pytest.mark.parametrize(
    ("archivo", "cambio", "fallidas"),
    [
        ("e2e/reporte/resumen.json", {"fallidas": 2}, 2),
        ("e2e/reporte/resumen.json", {"errores500": 3}, 3),
        ("e2e/reporte/resumen.json", {"archivosConError": 1}, 1),
        ("contrato/resumen.json", {"errores500": 4}, 4),
        ("contrato/resumen.json", {"sin_probar": 5}, 5),
    ],
)
def test_un_fallo_de_la_fase_9_cuenta_como_prueba_fallida(entorno, archivo, cambio, fallidas):
    sistema, salida = entorno
    ruta = sistema / archivo
    ruta.write_text(json.dumps(json.loads(ruta.read_text("utf-8")) | cambio), encoding="utf-8")

    assert _entrada(sistema, salida).datos["pruebas"]["fallidas"] == fallidas


@pytest.mark.parametrize("archivo", ["e2e/reporte/resumen.json", "contrato/resumen.json"])
def test_si_falta_el_resultado_de_la_fase_9_no_hay_datos_de_pruebas(entorno, archivo):
    sistema, salida = entorno
    (sistema / archivo).unlink()

    assert "pruebas" not in _entrada(sistema, salida).datos


def test_un_resumen_de_pruebas_a_medias_no_se_da_por_bueno(entorno):
    sistema, salida = entorno
    _escribir(sistema / "e2e/reporte/resumen.json", json.dumps({"total": 10}))

    assert "pruebas" not in _entrada(sistema, salida).datos


def test_sin_la_fase_3_no_hay_nada_que_decidir(tmp_path):
    with pytest.raises(ErrorIntegracion, match="sistema.json"):
        entrada_del_sistema(tmp_path / "vacio", tmp_path / "salida")


# --- La decisión con OPA ----------------------------------------------------------------------


def _decidir(entorno) -> DecisionGate:
    return evaluar(_entrada(*entorno))


@con_opa
def test_el_sistema_limpio_aprueba_el_gate_3(entorno):
    decision = _decidir(entorno)

    assert decision.aprobado, decision.justificacion
    assert decision.gate == 3


@con_opa
def test_una_alta_del_dast_en_un_servicio_rechaza_el_sistema_y_dice_cual(entorno):
    sistema, salida = entorno
    sarif = salida / "security/sarif/sistema/dast/citas-zap.sarif"
    sarif.write_text(_sarif(_alerta("40018", "error")), encoding="utf-8")

    decision = _decidir(entorno)

    assert not decision.aprobado
    assert [b.regla for b in decision.bloqueantes] == ["gate3.dast"]
    assert "zap (citas)" in decision.bloqueantes[0].motivo


@con_opa
def test_una_critica_en_la_imagen_de_un_servicio_rechaza_el_sistema(entorno):
    sistema, salida = entorno
    sarif = salida / "security/sarif/sistema/imagenes/auth.sarif"
    sarif.write_text(_sarif(_alerta("CVE-9", "error")), encoding="utf-8")

    decision = _decidir(entorno)

    assert [b.regla for b in decision.bloqueantes] == ["gate3.imagen"]
    assert "trivy image (auth)" in decision.bloqueantes[0].motivo


@con_opa
def test_las_medias_y_bajas_no_bloquean_pero_quedan_como_aviso(entorno):
    sistema, salida = entorno
    sarif = salida / "security/sarif/sistema/dast/auth-zap.sarif"
    sarif.write_text(_sarif(_alerta("10021", "warning")), encoding="utf-8")

    decision = _decidir(entorno)

    assert decision.aprobado
    assert len(decision.advertencias) == 1


@con_opa
def test_una_herramienta_caida_de_un_servicio_rechaza_el_sistema(entorno):
    sistema, salida = entorno
    (salida / "security/sarif/sistema/dast/citas-nuclei.sarif").unlink()

    decision = _decidir(entorno)

    assert [b.regla for b in decision.bloqueantes] == ["gate3.herramienta_caida"]
    assert "nuclei (citas)" in decision.bloqueantes[0].motivo


@con_opa
def test_un_error_500_de_las_pruebas_rechaza_el_sistema(entorno):
    sistema, salida = entorno
    ruta = sistema / "contrato/resumen.json"
    ruta.write_text(json.dumps({"operaciones": 30, "errores500": 1, "sin_probar": 0}), "utf-8")

    decision = _decidir(entorno)

    assert [b.regla for b in decision.bloqueantes] == ["gate3.pruebas"]


@con_opa
def test_sin_resultados_de_la_fase_9_el_sistema_no_se_aprueba(entorno):
    sistema, salida = entorno
    (sistema / "e2e/reporte/resumen.json").unlink()

    assert not _decidir(entorno).aprobado


# --- Las excepciones con caducidad -------------------------------------------------------------

HOY = date(2026, 12, 29)
HUELLA = "zap:zapHallazgo/v1:cf20234d1d560ce800b550ac760cacee"


def _excepcion(**cambios) -> dict:
    datos = {
        "huella": HUELLA,
        "servicio": "citas",
        "regla": "ZAP-40018",
        "ubicacion": "api/citas/sede",
        "motivo": "Falso positivo: el payload se guarda como texto y la repetición da 409.",
        "caduca": "2027-01-28",
    }
    return datos | cambios


def _archivo(tmp_path: Path, *excepciones: dict) -> Path:
    archivo = tmp_path / "excepciones.yaml"
    archivo.write_text(yaml.safe_dump({"excepciones": list(excepciones)}), encoding="utf-8")
    return archivo


def _alta_de_zap(entorno, servicio: str = "citas") -> None:
    _sistema, salida = entorno
    resultado = _alerta("ZAP-40018", "error", "api/citas/sede")
    resultado["partialFingerprints"] = {"zapHallazgo/v1": "cf20234d1d560ce800b550ac760cacee"}
    sarif = salida / f"security/sarif/sistema/dast/{servicio}-zap.sarif"
    sarif.write_text(_sarif(resultado, herramienta="zap"), encoding="utf-8")


def _con(entorno, archivo: Path, hoy: date = HOY):
    sistema, salida = entorno
    return entrada_del_sistema(sistema, salida, excepciones=cargar_excepciones(archivo, hoy))


def test_una_excepcion_vigente_saca_la_alerta_del_bloqueo_y_la_deja_a_la_vista(entorno, tmp_path):
    _alta_de_zap(entorno)

    datos = _con(entorno, _archivo(tmp_path, _excepcion())).datos

    assert datos["dast"] == []
    [exceptuado] = datos["exceptuados"]
    assert exceptuado["huella"] == HUELLA and exceptuado["caduca"] == "2027-01-28"
    assert "texto" in exceptuado["motivo"] and exceptuado["herramienta"] == "zap (citas)"


@con_opa
def test_con_la_excepcion_vigente_se_aprueba_y_la_alerta_queda_como_aviso(entorno, tmp_path):
    _alta_de_zap(entorno)

    decision = evaluar(_con(entorno, _archivo(tmp_path, _excepcion())))

    assert decision.aprobado, decision.justificacion
    [aviso] = decision.advertencias
    assert aviso.regla == "gate3.excepcion" and "2027-01-28" in aviso.motivo


@con_opa
def test_al_caducar_la_excepcion_la_alerta_vuelve_a_bloquear(entorno, tmp_path):
    _alta_de_zap(entorno)
    archivo = _archivo(tmp_path, _excepcion(caduca="2027-01-28"))

    decision = evaluar(_con(entorno, archivo, hoy=date(2027, 1, 29)))

    assert [b.regla for b in decision.bloqueantes] == ["gate3.dast"]


def test_el_ultimo_dia_de_la_excepcion_todavia_vale(entorno, tmp_path):
    _alta_de_zap(entorno)
    archivo = _archivo(tmp_path, _excepcion(caduca="2027-01-28"))

    assert _con(entorno, archivo, hoy=date(2027, 1, 28)).datos["dast"] == []


def test_la_excepcion_de_un_servicio_no_vale_para_la_misma_huella_en_otro(entorno, tmp_path):
    _alta_de_zap(entorno, servicio="auth")

    datos = _con(entorno, _archivo(tmp_path, _excepcion(servicio="citas"))).datos

    assert len(datos["dast"]) == 1 and datos["exceptuados"] == []


def test_las_excepciones_solo_valen_para_el_dast_no_para_las_imagenes(entorno, tmp_path):
    sistema, salida = entorno
    resultado = _alerta("CVE-9", "error")
    resultado["partialFingerprints"] = {"zapHallazgo/v1": "cf20234d1d560ce800b550ac760cacee"}
    sarif = salida / "security/sarif/sistema/imagenes/citas.sarif"
    sarif.write_text(_sarif(resultado, herramienta="zap"), encoding="utf-8")

    datos = _con(entorno, _archivo(tmp_path, _excepcion())).datos

    assert len(datos["imagen"]) == 1


def test_sin_archivo_de_excepciones_no_se_exceptua_nada(entorno, tmp_path):
    _alta_de_zap(entorno)

    datos = _con(entorno, tmp_path / "no-existe.yaml").datos

    assert len(datos["dast"]) == 1 and datos["exceptuados"] == []


@pytest.mark.parametrize(
    ("cambio", "error"),
    [
        ({"motivo": ""}, "motivo"),
        ({"motivo": "   "}, "motivo"),
        ({"huella": ""}, "huella"),
        ({"caduca": "mañana"}, "caduca"),
        ({"caduca": "2027-04-01"}, "90 días"),  # más de 90 días: ya no es una excepción temporal
        ({"servicio": ""}, "servicio"),
    ],
)
def test_una_excepcion_mal_formada_se_rechaza_y_no_se_aplica_a_medias(tmp_path, cambio, error):
    archivo = _archivo(tmp_path, _excepcion(**cambio))

    with pytest.raises(ErrorExcepciones, match=error):
        cargar_excepciones(archivo, HOY)


def test_un_archivo_que_no_es_yaml_o_sin_la_clave_se_rechaza(tmp_path):
    archivo = tmp_path / "e.yaml"
    for contenido in ("excepciones: [", "- huella: x", "otra: 1"):
        archivo.write_text(contenido, encoding="utf-8")
        with pytest.raises(ErrorExcepciones):
            cargar_excepciones(archivo, HOY)


def test_el_archivo_del_proyecto_es_valido_y_cubre_las_alertas_de_citas_y_gestion():
    excepciones = cargar_excepciones(RAIZ / "dast" / "excepciones.yaml", HOY)

    por_servicio = {(e.servicio, e.huella.split(":")[-1]) for e in excepciones.entradas}

    assert por_servicio == {
        ("citas", "cf20234d1d560ce800b550ac760cacee"),
        ("citas", "71e35ed66e0a637f188ef9ad109a43f5"),
        ("citas", "6378765f3cba7beb8e87a8f8ab24800c"),
        ("citas", "e2768e504536eaa292e5e4538e8e207f"),
        # Con el vector de la ruta de la URL (#115) ZAP también lo da en gestion.
        ("gestion", "3e1c3c2eb3e54ed433e4471a6dee3f77"),
    }


# --- El comando -------------------------------------------------------------------------------


def _argumentos_del_gate_3(sistema: Path, salida: Path, *extra: str) -> list[str]:
    argumentos = ["gates", "decidir", "--gate", "3", "--sistema", str(sistema)]
    return [*argumentos, "--salida", str(salida), "--sin-grafo", *extra]


def _comando(sistema: Path, salida: Path):
    return runner.invoke(app, _argumentos_del_gate_3(sistema, salida))


@con_opa
def test_el_comando_decide_el_gate_3_del_sistema_aparte_del_de_referencia(entorno, monkeypatch):
    sistema, salida = entorno
    monkeypatch.setenv("DIRECTORIO_SALIDA", str(salida))

    resultado = _comando(sistema, salida)

    assert resultado.exit_code == 0, resultado.output
    assert (salida / "gates" / "sistema" / "gate3.json").is_file()
    assert not (salida / "gates" / "gate3.json").exists()


@con_opa
def test_el_comando_sale_con_uno_si_el_gate_3_rechaza(entorno, monkeypatch):
    sistema, salida = entorno
    monkeypatch.setenv("DIRECTORIO_SALIDA", str(salida))
    sarif = salida / "security/sarif/sistema/dast/citas-zap.sarif"
    sarif.write_text(_sarif(_alerta("40018", "error")), encoding="utf-8")

    resultado = _comando(sistema, salida)

    assert resultado.exit_code == 1
    assert "gate3.dast" in resultado.output


@con_opa
def test_el_comando_aplica_las_excepciones_del_proyecto_a_las_alertas_de_citas(
    entorno, monkeypatch
):
    sistema, salida = entorno
    monkeypatch.setenv("DIRECTORIO_SALIDA", str(salida))
    resultado = _alerta("ZAP-40018", "error", "api/citas/sede")
    resultado["partialFingerprints"] = {"zapHallazgo/v1": "e2768e504536eaa292e5e4538e8e207f"}
    sarif = salida / "security/sarif/sistema/dast/citas-zap.sarif"
    sarif.write_text(_sarif(resultado, herramienta="zap"), encoding="utf-8")

    salida_del_comando = _comando(sistema, salida)

    assert salida_del_comando.exit_code == 0, salida_del_comando.output
    assert "Advertencias" in salida_del_comando.output


@con_opa
def test_el_comando_con_otro_archivo_de_excepciones_no_aplica_las_del_proyecto(
    entorno, monkeypatch, tmp_path
):
    sistema, salida = entorno
    monkeypatch.setenv("DIRECTORIO_SALIDA", str(salida))
    resultado = _alerta("ZAP-40018", "error", "api/citas/sede")
    resultado["partialFingerprints"] = {"zapHallazgo/v1": "e2768e504536eaa292e5e4538e8e207f"}
    sarif = salida / "security/sarif/sistema/dast/citas-zap.sarif"
    sarif.write_text(_sarif(resultado, herramienta="zap"), encoding="utf-8")
    vacio = tmp_path / "vacio.yaml"
    vacio.write_text("excepciones: []\n", encoding="utf-8")

    argumentos = ["--excepciones", str(vacio)]
    resultado_cli = runner.invoke(app, _argumentos_del_gate_3(sistema, salida, *argumentos))

    assert resultado_cli.exit_code == 1
    assert "gate3.dast" in resultado_cli.output


def test_un_archivo_de_excepciones_mal_formado_detiene_el_comando_sin_decidir(
    entorno, monkeypatch, tmp_path
):
    sistema, salida = entorno
    monkeypatch.setenv("DIRECTORIO_SALIDA", str(salida))
    roto = tmp_path / "roto.yaml"
    roto.write_text(yaml.safe_dump({"excepciones": [_excepcion(motivo="")]}), encoding="utf-8")

    resultado = runner.invoke(
        app, _argumentos_del_gate_3(sistema, salida, "--excepciones", str(roto))
    )

    assert resultado.exit_code == 1
    assert "motivo" in resultado.output
    assert not (salida / "gates" / "sistema" / "gate3.json").exists()


def test_el_gate_1_sigue_sin_revisar_un_sistema(tmp_path):
    argumentos = ["gates", "decidir", "--gate", "1", "--sistema", str(tmp_path), "--sin-grafo"]

    assert runner.invoke(app, argumentos).exit_code == 2


# --- El pipeline ------------------------------------------------------------------------------


def _job() -> dict:
    flujo = yaml.safe_load((RAIZ / ".github/workflows/framework.yml").read_text(encoding="utf-8"))
    return flujo["jobs"]["pipeline-sistema"]


def test_el_pipeline_decide_el_gate_3_despues_del_dast_y_antes_de_apagar_el_sistema():
    pasos = _job()["steps"]
    ordenes = [p.get("run", "") for p in pasos]
    decision = next(i for i, o in enumerate(ordenes) if "gates decidir --gate 3 --sistema" in o)
    dast = next(i for i, o in enumerate(ordenes) if "framework integracion dast" in o)

    assert dast < decision
    assert pasos[decision]["name"].startswith("Decisión OPA: Gate 3")
    assert "--sin-grafo" in ordenes[decision]
    assert pasos[decision].get("continue-on-error") is not True


def test_la_decision_del_gate_3_llega_al_resumen_y_al_artefacto():
    pasos = _job()["steps"]
    subida = next(p for p in pasos if p.get("uses", "").startswith("actions/upload-artifact"))

    assert "salida/gates/" in subida["with"]["path"].split()
