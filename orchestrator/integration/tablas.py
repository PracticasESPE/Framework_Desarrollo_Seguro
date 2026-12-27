"""Crea las tablas de cada base del sistema levantado (fase 7).

La imagen final de cada servicio es distroless y solo lleva las dependencias de producción: no
puede crear su esquema. El SQL lo genera Prisma desde la etapa de construcción de la misma imagen,
sin red ni base de datos, y se aplica dentro del contenedor de su PostgreSQL. Las bases siguen sin
puertos publicados y no se usa ninguna contraseña.

Solo crea el esquema en bases vacías: cambiar uno que ya existe es cosa de las migraciones.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path

from orchestrator.generation.sistema import ServicioGenerado
from orchestrator.integration.compose import ErrorIntegracion, leer_servicios

ESPERA_DE_CONSTRUCCION_S = 900
# Prisma solo necesita la variable para cargar su configuración: no se conecta.
URL_FICTICIA = "postgresql://esquema:esquema@localhost:5432/esquema"
_PSQL = 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
CONTAR_TABLAS = (
    f"{_PSQL} -tAc \"SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'\""
)
APLICAR_SQL = f"{_PSQL} -q --single-transaction"

Ejecutar = Callable[[list[str], Path, str | None], subprocess.CompletedProcess]


def _ejecutar(
    orden: list[str], carpeta: Path, entrada: str | None = None
) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            orden,
            cwd=carpeta,
            input=entrada,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=ESPERA_DE_CONSTRUCCION_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ErrorIntegracion(f"no se pudo ejecutar Docker: {error}") from error


def _salida(servicio: str, resultado: subprocess.CompletedProcess) -> str:
    if resultado.returncode != 0:
        motivo = (resultado.stderr or resultado.stdout or "").strip()[-500:]
        raise ErrorIntegracion(f"tablas de {servicio}: {motivo}")
    return resultado.stdout


def _sql_del_esquema(s: ServicioGenerado, carpeta: Path, ejecutar: Ejecutar) -> str:
    imagen = f"{s.servicio}:esquema"
    construir = ["docker", "build", "--quiet", "--target", "build", "-t", imagen, f"./{s.carpeta}"]
    _salida(s.servicio, ejecutar(construir, carpeta, None))
    generar = ["docker", "run", "--rm", "--network", "none", "-e", f"DATABASE_URL={URL_FICTICIA}"]
    generar += [imagen, "npx", "--no-install", "prisma", "migrate", "diff"]
    generar += ["--from-empty", "--to-schema", "prisma/schema.prisma", "--script"]
    return _salida(s.servicio, ejecutar(generar, carpeta, None))


def _en_la_base(s: ServicioGenerado, comando: str) -> list[str]:
    return ["docker", "compose", "exec", "-T", f"{s.servicio}-db", "sh", "-c", comando]


def crear_tablas(carpeta: Path, ejecutar: Ejecutar = _ejecutar) -> dict[str, bool]:
    """Por servicio: True si se crearon sus tablas, False si su base ya tenía."""
    creadas: dict[str, bool] = {}
    for s in leer_servicios(carpeta):
        contar = ejecutar(_en_la_base(s, CONTAR_TABLAS), carpeta, None)
        vacia = _salida(s.servicio, contar).strip() == "0"
        if vacia:
            sql = _sql_del_esquema(s, carpeta, ejecutar)
            _salida(s.servicio, ejecutar(_en_la_base(s, APLICAR_SQL), carpeta, sql))
        creadas[s.servicio] = vacia
    return creadas
