"""Base SQLite de las cuentas del panel: esquema, conexión y datos iniciales (rol y menú)."""

import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager

from orchestrator.config import obtener_configuracion

OPERADOR = "operador"
NOMBRE_BASE = "acceso.sqlite3"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuario (
    id INTEGER PRIMARY KEY,
    nombre TEXT NOT NULL UNIQUE,
    sal BLOB NOT NULL,
    clave BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS rol (
    id INTEGER PRIMARY KEY,
    nombre TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS usuario_rol (
    usuario_id INTEGER NOT NULL REFERENCES usuario(id) ON DELETE CASCADE,
    rol_id INTEGER NOT NULL REFERENCES rol(id) ON DELETE CASCADE,
    PRIMARY KEY (usuario_id, rol_id)
);
CREATE TABLE IF NOT EXISTS menu (
    id INTEGER PRIMARY KEY,
    codigo TEXT NOT NULL UNIQUE,
    titulo TEXT NOT NULL,
    url TEXT,
    orden INTEGER NOT NULL DEFAULT 0,
    padre_id INTEGER,
    nivel INTEGER NOT NULL DEFAULT 1 CHECK (nivel BETWEEN 1 AND 3),
    nivel_padre INTEGER GENERATED ALWAYS AS (nivel - 1) STORED,
    CHECK ((nivel = 1) = (padre_id IS NULL)),
    UNIQUE (id, nivel),
    FOREIGN KEY (padre_id, nivel_padre) REFERENCES menu(id, nivel)
);
CREATE TABLE IF NOT EXISTS rol_menu (
    rol_id INTEGER NOT NULL REFERENCES rol(id) ON DELETE CASCADE,
    menu_id INTEGER NOT NULL REFERENCES menu(id) ON DELETE CASCADE,
    PRIMARY KEY (rol_id, menu_id)
);
CREATE TABLE IF NOT EXISTS sesion (
    token BLOB PRIMARY KEY,
    usuario_id INTEGER NOT NULL REFERENCES usuario(id) ON DELETE CASCADE,
    vence INTEGER NOT NULL,
    ultimo_uso INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS sesion_vence ON sesion(vence);
"""


@contextmanager
def base() -> Iterator[sqlite3.Connection]:
    """Conexión a la base de cuentas, fuera de `salida/`: esa carpeta la lee y la escribe el
    código que genera el LLM en la fase 3, y las cuentas no deben estar a su alcance."""
    config = obtener_configuracion()
    archivo = config.directorio_datos / NOMBRE_BASE
    archivo.parent.mkdir(parents=True, exist_ok=True)
    anterior = config.directorio_salida / NOMBRE_BASE
    if not archivo.exists() and anterior.is_file():
        shutil.move(anterior, archivo)  # las versiones previas la guardaban en salida/
    with closing(sqlite3.connect(archivo)) as conexion, conexion:
        conexion.row_factory = sqlite3.Row
        conexion.execute("PRAGMA foreign_keys = ON")
        yield conexion


def _anadir_ultimo_uso(conexion: sqlite3.Connection) -> None:
    """Bases creadas antes de la caducidad por inactividad: sus sesiones piden iniciar otra vez."""
    columnas = {fila["name"] for fila in conexion.execute("PRAGMA table_info(sesion)")}
    if "ultimo_uso" not in columnas:
        conexion.execute("ALTER TABLE sesion ADD COLUMN ultimo_uso INTEGER NOT NULL DEFAULT 0")


def inicializar_acceso() -> None:
    with base() as conexion:
        conexion.executescript(ESQUEMA)
        _anadir_ultimo_uso(conexion)
        creado = conexion.execute("INSERT OR IGNORE INTO rol (nombre) VALUES (?)", (OPERADOR,))
        if creado.rowcount:
            conexion.execute(
                "INSERT OR IGNORE INTO menu (codigo, titulo) VALUES ('framework', 'Framework')"
            )
            conexion.execute("""
                INSERT OR IGNORE INTO menu (codigo, titulo, url, orden, padre_id, nivel)
                SELECT 'usar_framework', 'Usar el framework', '#/', 1, id, 2
                FROM menu WHERE codigo = 'framework'
                UNION ALL
                SELECT 'gestion_documentos', 'Gestión de documentos', '#/documentos', 2, id, 2
                FROM menu WHERE codigo = 'framework'
            """)
            conexion.execute(
                """
                INSERT OR IGNORE INTO rol_menu
                SELECT rol.id, menu.id FROM rol CROSS JOIN menu
                WHERE rol.nombre = ?
                  AND menu.codigo IN ('framework', 'usar_framework', 'gestion_documentos')
            """,
                (OPERADOR,),
            )
        submenu = conexion.execute(
            """
            INSERT OR IGNORE INTO menu (codigo, titulo, url, orden, padre_id, nivel)
            SELECT 'archivos_generados', 'Repositorio de archivos',
                   '#/documentos/archivos', 1, id, 3
            FROM menu WHERE codigo = 'gestion_documentos'
            RETURNING id, padre_id
            """
        ).fetchone()
        if submenu:
            conexion.execute(
                "INSERT INTO rol_menu SELECT rol_id, ? FROM rol_menu WHERE menu_id = ?",
                (submenu["id"], submenu["padre_id"]),
            )
        conexion.execute("""
            UPDATE menu SET titulo = 'Repositorio de archivos'
            WHERE codigo = 'archivos_generados' AND titulo = 'Archivos generados'
        """)
