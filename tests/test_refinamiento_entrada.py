"""Entrada del refinamiento (fase 5): los hallazgos del Gate 1 y lo pendiente de la fase 3."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.gates.hallazgos import Severidad
from orchestrator.gates.revision import (
    ARCHIVO_GATE1,
    HallazgoServicio,
    ResultadoGate1,
    ServicioRevisado,
    revisar_servicios,
)
from orchestrator.generation.sistema import (
    ARCHIVO_RESUMEN,
    EntidadGenerada,
    ResultadoSistema,
    ServicioGenerado,
)
from orchestrator.refinement import EstadoRefinamiento
from orchestrator.refinement.entrada import (
    ARCHIVO_REFINAMIENTO,
    HERRAMIENTA_PENDIENTES,
    REGLA_PENDIENTE,
    ErrorEntrada,
    cargar_entrada,
    hallazgos_gate1,
    hallazgos_pendientes,
    refinar_carpeta,
)


def _servicio(nombre: str, *entidades: EntidadGenerada) -> ServicioGenerado:
    return ServicioGenerado(
        servicio=nombre,
        carpeta=nombre,
        puerto=3000,
        base_datos=f"{nombre}_db",
        prefijo=f"/api/{nombre}",
        entidades=list(entidades),
    )


def _entidad(nombre: str, pendientes: list[str]) -> EntidadGenerada:
    return EntidadGenerada(
        nombre=nombre, ruta=f"/api/x/{nombre}", logica="aceptada", pendientes=pendientes
    )


def _sistema(*servicios: ServicioGenerado) -> ResultadoSistema:
    return ResultadoSistema.model_validate(
        {
            "documento": "doc",
            "carpeta": "salida/servicios/doc-20261204-120000",
            "compilado": True,
            "servicios": [s.model_dump() for s in servicios],
        }
    )


def _gate1(*servicios: ServicioRevisado) -> ResultadoGate1:
    return ResultadoGate1(documento="doc", carpeta="doc-20261204-120000", servicios=list(servicios))


def _revisado(nombre: str, **herramientas) -> ServicioRevisado:
    return ServicioRevisado(
        servicio=nombre,
        aprobado=False,
        justificacion="hay hallazgos",
        compila=True,
        herramientas=herramientas,
    )


def _hallazgo_servicio(**campos) -> HallazgoServicio:
    base = {
        "regla": "regla-x",
        "severidad": "media",
        "archivo": "salida/servicios/doc-20261204-120000/usuarios/src/usuario.service.ts",
        "linea": 10,
        "mensaje": "mensaje",
    }
    return HallazgoServicio(**(base | campos))


# --- Gate 1 ---------------------------------------------------------------------------------


def test_cada_hallazgo_del_gate1_pasa_al_modelo_comun_con_su_herramienta_y_sus_cwe():
    gate1 = _gate1(
        _revisado(
            "usuarios",
            semgrep=[_hallazgo_servicio(regla="sqli", severidad="alta", cwe=["CWE-89"])],
            eslint=[_hallazgo_servicio(regla="no-unused-vars", linea=3)],
        )
    )

    hallazgos = hallazgos_gate1(gate1)

    assert [(h.herramienta, h.regla_id, h.severidad, h.cwe) for h in hallazgos] == [
        ("semgrep", "sqli", Severidad.ALTA, ["CWE-89"]),
        ("eslint", "no-unused-vars", Severidad.MEDIA, []),
    ]
    assert hallazgos[0].archivo == "usuarios/src/usuario.service.ts"
    assert hallazgos[1].linea_inicio == 3


def test_se_conserva_la_huella_del_sarif_con_su_servicio_y_si_falta_se_calcula_estable():
    con_huella = _hallazgo_servicio(huella="abc123")
    sin_huella = _hallazgo_servicio(regla="otra")
    gate1 = _gate1(_revisado("usuarios", semgrep=[con_huella], eslint=[sin_huella]))

    primera = hallazgos_gate1(gate1)
    segunda = hallazgos_gate1(gate1)

    assert primera[0].huella == "usuarios:abc123"
    assert len(primera[1].huella) == 32
    assert primera[1].huella == segunda[1].huella


@pytest.mark.parametrize("huella", [None, "misma-huella-del-sarif"])
def test_el_mismo_hallazgo_en_dos_servicios_da_dos_huellas_distintas(huella: str | None):
    hallazgo = _hallazgo_servicio(archivo=None, linea=None, huella=huella)
    gate1 = _gate1(_revisado("usuarios", eslint=[hallazgo]), _revisado("pagos", eslint=[hallazgo]))

    a, b = hallazgos_gate1(gate1)

    assert a.huella != b.huella


def test_una_herramienta_sin_resultado_no_aporta_hallazgos():
    gate1 = _gate1(_revisado("usuarios", trivy_fs="sin resultado (la herramienta no terminó)"))

    assert hallazgos_gate1(gate1) == []


def test_un_gate1_guardado_antes_sin_cwe_ni_huella_se_sigue_leyendo():
    viejo = {
        "documento": "doc",
        "carpeta": "doc-1",
        "servicios": [
            {
                "servicio": "usuarios",
                "aprobado": False,
                "justificacion": "x",
                "compila": True,
                "herramientas": {
                    "eslint": [{"regla": "r", "severidad": "alta", "mensaje": "m"}],
                },
            }
        ],
    }

    hallazgos = hallazgos_gate1(ResultadoGate1.model_validate(viejo))

    assert hallazgos[0].cwe == []
    assert hallazgos[0].huella


def test_revisar_servicios_guarda_los_cwe_y_la_huella_de_cada_hallazgo(tmp_path: Path):
    sarif = tmp_path / "sarif" / "usuarios"
    sarif.mkdir(parents=True)
    (sarif / "semgrep.sarif").write_text(
        json.dumps(
            {
                "version": "2.1.0",
                "runs": [
                    {
                        "tool": {
                            "driver": {
                                "name": "Semgrep OSS",
                                "rules": [
                                    {
                                        "id": "sqli",
                                        "properties": {"tags": ["CWE-89: SQL Injection"]},
                                    }
                                ],
                            }
                        },
                        "results": [
                            {
                                "ruleId": "sqli",
                                "level": "error",
                                "message": {"text": "consulta sin parámetros"},
                                "locations": [
                                    {
                                        "physicalLocation": {
                                            "artifactLocation": {"uri": "src/a.ts"},
                                            "region": {"startLine": 4},
                                        }
                                    }
                                ],
                                "fingerprints": {"matchBasedId/v1": "huella-semgrep"},
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    [revisado] = revisar_servicios(["usuarios"], tmp_path / "sarif", tmp_path / "decisiones")
    [hallazgo] = revisado.herramientas["semgrep"]

    assert hallazgo.cwe == ["CWE-89"]
    assert hallazgo.huella


# --- Pendientes de la fase 3 ----------------------------------------------------------------


def test_cada_pendiente_de_la_logica_es_un_hallazgo_en_el_service_de_su_entidad():
    sistema = _sistema(
        _servicio(
            "citas",
            _entidad("historia_clinica", ["RF-06: falta el rol del usuario autenticado"]),
            _entidad("medico", []),
        )
    )

    [hallazgo] = hallazgos_pendientes(sistema)

    assert hallazgo.herramienta == HERRAMIENTA_PENDIENTES
    assert hallazgo.regla_id == REGLA_PENDIENTE
    assert hallazgo.severidad == Severidad.MEDIA
    assert hallazgo.archivo == "citas/src/historia-clinica.service.ts"
    assert hallazgo.mensaje == "RF-06: falta el rol del usuario autenticado"
    assert hallazgo.cwe == []


def test_dos_pendientes_distintos_tienen_huellas_distintas_y_estables():
    sistema = _sistema(_servicio("citas", _entidad("cita", ["uno", "dos"])))

    a, b = hallazgos_pendientes(sistema)

    assert a.huella != b.huella
    assert [h.huella for h in hallazgos_pendientes(sistema)] == [a.huella, b.huella]


# --- Carpeta de la fase 3 -------------------------------------------------------------------


def _carpeta(tmp_path: Path, *, con_gate1: bool = True) -> Path:
    carpeta = tmp_path / "doc-20261204-120000"
    carpeta.mkdir()
    sistema = _sistema(_servicio("usuarios", _entidad("usuario", ["RF-02: validar el rol"])))
    (carpeta / ARCHIVO_RESUMEN).write_text(sistema.model_dump_json(), encoding="utf-8")
    if con_gate1:
        gate1 = _gate1(
            _revisado(
                "usuarios",
                semgrep=[_hallazgo_servicio(regla="sqli", severidad="critica", cwe=["CWE-89"])],
                eslint=[_hallazgo_servicio(regla="no-unused-vars", severidad="baja")],
            )
        )
        (carpeta / ARCHIVO_GATE1).write_text(gate1.model_dump_json(), encoding="utf-8")
    return carpeta


def test_cargar_entrada_junta_los_dos_origenes_y_los_cuenta(tmp_path: Path):
    entrada = cargar_entrada(_carpeta(tmp_path))

    assert entrada.total == 3
    assert entrada.por_origen == {"gate1": 2, "pendientes": 1}
    assert entrada.servicios == ["usuarios"]


def test_sin_la_fase_4_no_hay_entrada(tmp_path: Path):
    with pytest.raises(ErrorEntrada, match="fase 4"):
        cargar_entrada(_carpeta(tmp_path, con_gate1=False))


def test_sin_la_fase_3_no_hay_entrada(tmp_path: Path):
    with pytest.raises(ErrorEntrada, match="fase 3"):
        cargar_entrada(tmp_path)


def test_un_gate1_que_no_se_puede_leer_se_avisa(tmp_path: Path):
    carpeta = _carpeta(tmp_path)
    (carpeta / ARCHIVO_GATE1).write_text("{no es json", encoding="utf-8")

    with pytest.raises(ErrorEntrada, match="Gate 1"):
        cargar_entrada(carpeta)


def test_refinar_carpeta_prioriza_y_guarda_el_resultado(tmp_path: Path):
    carpeta = _carpeta(tmp_path)

    resultado = refinar_carpeta(carpeta)

    assert resultado.estado == EstadoRefinamiento.LISTO
    assert [p.identificado.hallazgo.regla_id for p in resultado.priorizados] == [
        "sqli",
        REGLA_PENDIENTE,
        "no-unused-vars",
    ]
    assert [p.puesto for p in resultado.priorizados] == [1, 2, 3]
    guardado = json.loads((carpeta / ARCHIVO_REFINAMIENTO).read_text(encoding="utf-8"))
    assert guardado["estado"] == "listo"
    assert guardado["entrada"]["por_origen"] == {"gate1": 2, "pendientes": 1}
    assert len(guardado["priorizados"]) == 3


def test_cli_refinamiento_identificar(tmp_path: Path):
    carpeta = _carpeta(tmp_path)

    resultado = CliRunner().invoke(app, ["refinamiento", "identificar", str(carpeta)])

    assert resultado.exit_code == 0, resultado.output
    assert "3 hallazgos" in resultado.output
    assert "1. [critica] semgrep sqli" in resultado.output
    assert (carpeta / ARCHIVO_REFINAMIENTO).is_file()


def test_cli_refinamiento_identificar_sin_gate1(tmp_path: Path):
    carpeta = _carpeta(tmp_path, con_gate1=False)

    resultado = CliRunner().invoke(app, ["refinamiento", "identificar", str(carpeta)])

    assert resultado.exit_code == 1
    assert "fase 4" in resultado.output
