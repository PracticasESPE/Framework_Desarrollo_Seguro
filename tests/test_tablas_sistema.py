"""`framework integracion tablas`: las tablas de cada base del sistema levantado (fase 7).

La imagen final de cada servicio no lleva el CLI de Prisma, así que sin este paso las bases
quedan vacías y la API responde 500. Docker se sustituye por un doble: aquí se comprueba qué se le
pide, no que PostgreSQL funcione (eso lo hace el pipeline con el sistema levantado).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from orchestrator.cli import app
from orchestrator.generation.sistema import ARCHIVO_RESUMEN, ResultadoSistema, ServicioGenerado
from orchestrator.integration.compose import ErrorIntegracion
from orchestrator.integration.tablas import crear_tablas

SQL = 'CREATE TABLE "cita" ("id" TEXT NOT NULL);'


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
    def __init__(self, con_tablas: tuple[str, ...] = (), falla: str = "") -> None:
        self.ordenes: list[tuple[list[str], str | None]] = []
        self.con_tablas = con_tablas
        self.falla = falla

    def __call__(self, orden: list[str], carpeta: Path, entrada: str | None = None):
        self.ordenes.append((orden, entrada))
        texto = " ".join(orden)
        if self.falla and self.falla in texto:
            return subprocess.CompletedProcess(orden, 1, "", "no se pudo")
        salida = ""
        if "information_schema" in texto:
            salida = "3\n" if any(f"{s}-db" in orden for s in self.con_tablas) else "0\n"
        elif "migrate diff" in texto:
            salida = SQL
        return subprocess.CompletedProcess(orden, 0, salida, "")

    def aplicados(self) -> list[str]:
        """Las bases a las que se les envió el SQL."""
        return [next(p for p in o if p.endswith("-db")) for o, entrada in self.ordenes if entrada]


def test_crea_las_tablas_de_cada_servicio(tmp_path):
    docker = DockerSimulado()

    creadas = crear_tablas(_sistema(tmp_path, "auth", "citas"), docker)

    assert creadas == {"auth": True, "citas": True}
    assert docker.aplicados() == ["auth-db", "citas-db"]
    assert [entrada for _, entrada in docker.ordenes if entrada] == [SQL, SQL]


def test_no_toca_una_base_que_ya_tiene_tablas(tmp_path):
    docker = DockerSimulado(con_tablas=("auth",))

    creadas = crear_tablas(_sistema(tmp_path, "auth", "citas"), docker)

    assert creadas == {"auth": False, "citas": True}
    assert docker.aplicados() == ["citas-db"]


def test_el_sql_se_genera_sin_red_desde_la_etapa_de_construccion(tmp_path):
    docker = DockerSimulado()

    crear_tablas(_sistema(tmp_path, "auth"), docker)

    ordenes = [" ".join(orden) for orden, _ in docker.ordenes]
    assert any(o.startswith("docker build") and "--target build" in o for o in ordenes)
    generar = next(o for o in ordenes if "migrate diff" in o)
    assert "--network none" in generar
    assert "--from-empty --to-schema prisma/schema.prisma --script" in generar


@pytest.mark.parametrize(
    "paso", ["information_schema", "docker build", "migrate diff", "--single-transaction"]
)
def test_un_fallo_de_docker_se_informa_con_su_motivo(tmp_path, paso):
    docker = DockerSimulado(falla=paso)

    with pytest.raises(ErrorIntegracion, match="auth.*no se pudo"):
        crear_tablas(_sistema(tmp_path, "auth"), docker)


def test_el_comando_sin_la_fase_3_termina_con_error(tmp_path):
    resultado = CliRunner().invoke(app, ["integracion", "tablas", str(tmp_path)])

    assert resultado.exit_code == 1
    assert "Falta la fase 3" in resultado.output
