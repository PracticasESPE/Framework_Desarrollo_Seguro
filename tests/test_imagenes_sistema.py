"""`framework integracion imagenes`: imágenes finales del sistema, con Trivy y Syft (fase 10).

Docker se sustituye por un doble: aquí se comprueba qué se le pide a cada herramienta y qué se
guarda de lo que responde, no que Trivy o Syft analicen (eso lo hace el pipeline con las imágenes
construidas).
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema, ServicioGenerado
from orchestrator.integration import imagenes
from orchestrator.integration.compose import ErrorIntegracion, construir_compose, leer_servicios
from orchestrator.integration.imagenes import (
    IMAGEN_SYFT,
    IMAGEN_TRIVY,
    Opciones,
    analizar_imagenes,
    imagen_de,
)

RAIZ = Path(__file__).resolve().parents[1]


def _resultado_sarif(regla: str, puntuacion: str) -> dict:
    return {
        "ruleId": regla,
        "message": {"text": f"Paquete vulnerable ({regla})"},
        "locations": [
            {"physicalLocation": {"artifactLocation": {"uri": "usr/lib/x86_64/libc.so.6"}}}
        ],
        "properties": {"security-severity": puntuacion},
    }


def _sarif(*resultados: dict) -> str:
    return json.dumps(
        {
            "version": "2.1.0",
            "runs": [{"tool": {"driver": {"name": "Trivy", "rules": []}}, "results": resultados}],
        }
    )


SARIF_LIMPIO = _sarif()
SARIF_CON_HALLAZGOS = _sarif(
    _resultado_sarif("CVE-2026-0001", "9.8"),
    _resultado_sarif("CVE-2026-0002", "7.5"),
    _resultado_sarif("CVE-2026-0003", "7.1"),
)
SBOM = json.dumps(
    {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "components": [{"name": "express", "version": "5.0.0"}, {"name": "libc6", "version": "2"}],
    }
)


def _sistema(carpeta: Path, *nombres: str) -> Path:
    servicios = [
        ServicioGenerado(
            servicio=nombre,
            carpeta=nombre,
            puerto=3001 + i,
            base_datos=f"{nombre}_db",
            prefijo=f"/api/{nombre}",
            estructura_valida=True,
        )
        for i, nombre in enumerate(nombres)
    ]
    resumen = ResultadoSistema(
        documento="doc", carpeta=str(carpeta), compilado=True, servicios=servicios
    )
    (carpeta / ARCHIVO_RESUMEN).write_text(resumen.model_dump_json(), encoding="utf-8")
    return carpeta


class DockerSimulado:
    """Responde a `compose build`, `image inspect`, `save` y a los `run` de Trivy y de Syft."""

    def __init__(
        self,
        sarif: str = SARIF_LIMPIO,
        sbom: str = SBOM,
        usuario: str = "65532:65532",
        fallan: dict[str, int] | None = None,
    ) -> None:
        self.sarif = sarif
        self.sbom = sbom
        self.usuario = usuario
        self.fallan = fallan or {}  # prefijo de la orden -> código de salida
        self.ordenes: list[list[str]] = []
        self.exportadas: list[Path] = []

    def __call__(self, orden: list[str], carpeta: Path, entorno: dict[str, str]):
        self.ordenes.append(orden)
        texto = " ".join(orden)
        for prefijo, codigo in self.fallan.items():
            if texto.startswith(prefijo):
                return subprocess.CompletedProcess(orden, codigo, "", "falló")
        if orden[:3] == ["docker", "image", "inspect"]:
            ficha = [{"Id": "sha256:" + "a" * 64, "Size": 420_000_000, "Config": self._config()}]
            return subprocess.CompletedProcess(orden, 0, json.dumps(ficha), "")
        if orden[:2] == ["docker", "save"]:
            destino = Path(orden[orden.index("-o") + 1])
            destino.write_bytes(b"tar")
            self.exportadas.append(destino)
            return subprocess.CompletedProcess(orden, 0, "", "")
        if IMAGEN_TRIVY in orden:
            return subprocess.CompletedProcess(orden, 0, self.sarif, "")
        if IMAGEN_SYFT in orden:
            return subprocess.CompletedProcess(orden, 0, self.sbom, "")
        return subprocess.CompletedProcess(orden, 0, "", "")

    def _config(self) -> dict:
        return {"User": self.usuario}

    def corridas(self, imagen: str) -> list[list[str]]:
        return [o for o in self.ordenes if o[:2] == ["docker", "run"] and imagen in o]


@pytest.fixture
def sistema(tmp_path) -> Path:
    carpeta = tmp_path / "sistema"
    carpeta.mkdir()
    return _sistema(carpeta, "citas", "pagos")


def _opciones(tmp_path: Path, con_base: bool = True, **cambios) -> Opciones:
    """Por defecto la caché ya trae la base de Trivy: así cada prueba ve solo lo suyo."""
    cache = tmp_path / "cache"
    if con_base:
        (cache / "db").mkdir(parents=True)
        (cache / "db" / "trivy.db").write_bytes(b"base")
    datos = {
        "sarif": tmp_path / "sarif",
        "sbom": tmp_path / "sbom",
        "informe": tmp_path / "informe",
        "cache": cache,
        "excepciones": None,
    }
    return Opciones(**(datos | cambios))


# --- Qué se construye ------------------------------------------------------------------------


def test_construye_las_imagenes_de_todos_los_servicios_con_compose(sistema, tmp_path):
    docker = DockerSimulado()

    analizar_imagenes(sistema, _opciones(tmp_path), docker)

    assert docker.ordenes[0] == ["docker", "compose", "build", "citas", "pagos"]


def test_si_la_construccion_falla_no_se_analiza_nada(sistema, tmp_path):
    docker = DockerSimulado(fallan={"docker compose build": 1})

    with pytest.raises(ErrorIntegracion, match="no se pudieron construir"):
        analizar_imagenes(sistema, _opciones(tmp_path), docker)

    assert docker.corridas(IMAGEN_TRIVY) == []


def test_el_nombre_de_la_imagen_es_el_que_levanta_el_compose(sistema):
    compose = construir_compose(leer_servicios(sistema))

    for servicio in leer_servicios(sistema):
        assert compose["services"][servicio.servicio]["image"] == imagen_de(servicio.servicio)


# --- Qué se le pide a Trivy y a Syft ---------------------------------------------------------


def test_trivy_analiza_el_archivo_de_cada_imagen_y_pide_sarif_de_altas_y_criticas(
    sistema, tmp_path
):
    docker = DockerSimulado()

    analizar_imagenes(sistema, _opciones(tmp_path), docker)

    citas, pagos = docker.corridas(IMAGEN_TRIVY)
    assert citas[citas.index(IMAGEN_TRIVY) + 1] == "image"
    assert citas[citas.index("--severity") + 1] == "HIGH,CRITICAL"
    assert citas[citas.index("--format") + 1] == "sarif"
    assert "--input" in citas and "--output" not in citas  # el SARIF sale por la salida estándar
    assert citas != pagos  # cada servicio con su propio archivo


def test_la_base_de_trivy_se_baja_una_vez_y_aparte_si_la_cache_no_la_tiene(sistema, tmp_path):
    # Bajada dentro del análisis, el límite de Trivy cortaba la primera ejecución («context
    # deadline exceeded»: la base pesa unos 2 GB) y cada reintento empezaba de cero.
    docker = DockerSimulado()

    analizar_imagenes(sistema, _opciones(tmp_path, con_base=False), docker)

    corridas = docker.corridas(IMAGEN_TRIVY)
    assert len(corridas) == 3  # la bajada y el análisis de cada servicio
    bajada = corridas[0]
    assert "--download-db-only" in bajada
    assert bajada[bajada.index("--timeout") + 1] == "30m"
    assert all("--download-db-only" not in orden for orden in corridas[1:])


def test_con_la_base_en_cache_trivy_no_vuelve_a_bajarla(sistema, tmp_path):
    docker = DockerSimulado()

    analizar_imagenes(sistema, _opciones(tmp_path), docker)

    assert len(docker.corridas(IMAGEN_TRIVY)) == 2
    assert all("--download-db-only" not in orden for orden in docker.corridas(IMAGEN_TRIVY))


def test_si_no_se_puede_bajar_la_base_no_se_analiza_nada(sistema, tmp_path):
    docker = DockerSimulado(fallan={"docker run": 1})

    with pytest.raises(ErrorIntegracion, match="base de datos de Trivy"):
        analizar_imagenes(sistema, _opciones(tmp_path, con_base=False), docker)

    assert not docker.exportadas


def test_trivy_aplica_las_excepciones_con_caducidad_si_existen(sistema, tmp_path):
    excepciones = tmp_path / ".trivyignore.yaml"
    excepciones.write_text("vulnerabilities: []\n", encoding="utf-8")
    docker = DockerSimulado()

    analizar_imagenes(sistema, _opciones(tmp_path, excepciones=excepciones), docker)

    orden = docker.corridas(IMAGEN_TRIVY)[0]
    assert orden[orden.index("--ignorefile") + 1] == "/excepciones.yaml"
    assert f"{excepciones.resolve().as_posix()}:/excepciones.yaml:ro" in orden


def test_sin_archivo_de_excepciones_trivy_no_recibe_la_opcion(sistema, tmp_path):
    docker = DockerSimulado()

    analizar_imagenes(sistema, _opciones(tmp_path), docker)

    assert "--ignorefile" not in docker.corridas(IMAGEN_TRIVY)[0]


def test_syft_pide_cyclonedx_del_mismo_archivo(sistema, tmp_path):
    docker = DockerSimulado()

    analizar_imagenes(sistema, _opciones(tmp_path), docker)

    orden = docker.corridas(IMAGEN_SYFT)[0]
    assert orden[orden.index(IMAGEN_SYFT) + 1] == "docker-archive:/imagen.tar"
    assert orden[orden.index("--output") + 1] == "cyclonedx-json"


def test_las_imagenes_de_las_herramientas_van_fijadas_por_digest():
    for imagen in (IMAGEN_TRIVY, IMAGEN_SYFT):
        assert re.fullmatch(r"[\w./-]+:v?\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", imagen)


def test_las_versiones_son_las_mismas_que_usa_el_gate_3_inicial():
    gate3 = (RAIZ / "scripts" / "gate3.sh").read_text(encoding="utf-8")
    trivy = re.search(r"^TRIVY_IMG=(\S+)", gate3, re.MULTILINE).group(1)
    syft = re.search(r"^SYFT_IMG=(\S+)", gate3, re.MULTILINE).group(1)

    assert IMAGEN_TRIVY.split("@")[0] == trivy
    assert IMAGEN_SYFT.split("@")[0] == syft


def test_los_archivos_exportados_de_las_imagenes_se_borran_al_terminar(sistema, tmp_path):
    docker = DockerSimulado()

    analizar_imagenes(sistema, _opciones(tmp_path), docker)

    assert len(docker.exportadas) == 2
    assert not any(archivo.exists() for archivo in docker.exportadas)


# --- Qué se guarda ---------------------------------------------------------------------------


def test_guarda_un_sarif_y_un_sbom_por_servicio(sistema, tmp_path):
    opciones = _opciones(tmp_path)

    analizar_imagenes(sistema, opciones, DockerSimulado(sarif=SARIF_CON_HALLAZGOS))

    for nombre in ("citas", "pagos"):
        sarif = json.loads((opciones.sarif / f"{nombre}.sarif").read_text(encoding="utf-8"))
        assert sarif["runs"][0]["automationDetails"] == {"id": f"fase10/{nombre}/trivy-image/"}
        sbom = json.loads((opciones.sbom / f"{nombre}.cdx.json").read_text(encoding="utf-8"))
        assert sbom["bomFormat"] == "CycloneDX"


def test_cuenta_las_vulnerabilidades_por_severidad(sistema, tmp_path):
    resumen = analizar_imagenes(
        sistema, _opciones(tmp_path), DockerSimulado(sarif=SARIF_CON_HALLAZGOS)
    )

    citas = resumen.servicios[0]
    assert (citas.criticas, citas.altas) == (1, 2)
    assert citas.componentes == 2


def test_las_vulnerabilidades_no_detienen_la_fase_porque_decide_el_gate_3(sistema, tmp_path):
    resumen = analizar_imagenes(
        sistema, _opciones(tmp_path), DockerSimulado(sarif=SARIF_CON_HALLAZGOS)
    )

    assert resumen.aprobado


def test_escribe_el_resumen_y_el_informe(sistema, tmp_path):
    opciones = _opciones(tmp_path)

    analizar_imagenes(sistema, opciones, DockerSimulado(sarif=SARIF_CON_HALLAZGOS))

    resumen = json.loads((opciones.informe / "resumen.json").read_text(encoding="utf-8"))
    assert [s["servicio"] for s in resumen["servicios"]] == ["citas", "pagos"]
    informe = (opciones.informe / "informe.md").read_text(encoding="utf-8")
    assert "| citas | `citas:dev` |" in informe
    assert "65532:65532" in informe


# --- Cuándo no se aprueba --------------------------------------------------------------------


@pytest.mark.parametrize("usuario", ["", "root", "0", "0:0"])
def test_una_imagen_que_corre_como_root_no_se_aprueba(sistema, tmp_path, usuario):
    resumen = analizar_imagenes(sistema, _opciones(tmp_path), DockerSimulado(usuario=usuario))

    assert not resumen.aprobado
    assert not resumen.servicios[0].sin_privilegios


def test_un_sbom_sin_componentes_no_se_aprueba(sistema, tmp_path):
    vacio = json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.6", "components": []})

    resumen = analizar_imagenes(sistema, _opciones(tmp_path), DockerSimulado(sbom=vacio))

    assert not resumen.aprobado


def test_un_sbom_que_no_es_cyclonedx_es_un_error(sistema, tmp_path):
    with pytest.raises(ErrorIntegracion, match="citas.*CycloneDX"):
        analizar_imagenes(sistema, _opciones(tmp_path), DockerSimulado(sbom='{"spdxVersion": 1}'))


def test_una_salida_de_trivy_que_no_es_sarif_es_un_error(sistema, tmp_path):
    with pytest.raises(ErrorIntegracion, match="citas.*SARIF"):
        analizar_imagenes(sistema, _opciones(tmp_path), DockerSimulado(sarif="no es json"))


def test_si_trivy_no_puede_correr_el_error_dice_que_servicio_fue(sistema, tmp_path):
    docker = DockerSimulado(fallan={"docker run": 1})

    with pytest.raises(ErrorIntegracion, match="citas.*Trivy"):
        analizar_imagenes(sistema, _opciones(tmp_path), docker)


def test_sin_servicios_completos_no_hay_nada_que_construir(tmp_path):
    with pytest.raises(ErrorIntegracion, match="sistema.json"):
        analizar_imagenes(tmp_path, _opciones(tmp_path), DockerSimulado())


# --- El comando ------------------------------------------------------------------------------


def test_el_comando_sale_con_cero_si_la_fase_se_aprueba(sistema, tmp_path, monkeypatch):
    monkeypatch.setattr(imagenes, "_ejecutar", DockerSimulado())

    resultado = CliRunner().invoke(
        app,
        [
            "integracion",
            "imagenes",
            str(sistema),
            "--sarif",
            str(tmp_path / "s"),
            "--sbom",
            str(tmp_path / "b"),
            "--informe",
            str(tmp_path / "i"),
        ],
    )

    assert resultado.exit_code == 0, resultado.output
    assert "citas" in resultado.output and "pagos" in resultado.output


def test_el_comando_sale_con_uno_si_una_imagen_corre_como_root(sistema, tmp_path, monkeypatch):
    monkeypatch.setattr(imagenes, "_ejecutar", DockerSimulado(usuario="root"))

    resultado = CliRunner().invoke(
        app,
        [
            "integracion",
            "imagenes",
            str(sistema),
            "--sarif",
            str(tmp_path / "s"),
            "--sbom",
            str(tmp_path / "b"),
            "--informe",
            str(tmp_path / "i"),
        ],
    )

    assert resultado.exit_code == 1


def test_la_base_de_trivy_tiene_origenes_alternativos_si_el_primero_limita_las_descargas(
    monkeypatch,
):
    """public.ecr.aws contesta «TOOMANYREQUESTS» a veces: Trivy debe poder pasar a otro origen."""
    monkeypatch.delenv("DB_TRIVY", raising=False)

    opciones = imagenes.Opciones(
        sarif=Path("sarif"), sbom=Path("sbom"), informe=Path("informe"), cache=Path("cache")
    )

    orden = imagenes._trivy(opciones, [], ["image"])

    variable = next(a for a in orden if a.startswith("TRIVY_DB_REPOSITORY="))
    origenes = variable.split("=", 1)[1].split(",")
    assert origenes[0].startswith("public.ecr.aws/")
    assert len(origenes) >= 2
    assert all(o.endswith("trivy-db:2") for o in origenes)
