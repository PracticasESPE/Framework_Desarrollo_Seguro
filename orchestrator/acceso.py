"""Usuarios, roles, menú y sesiones persistentes del panel."""

import hashlib
import hmac
import secrets
import sqlite3
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterator
from contextlib import closing, contextmanager
from threading import Lock
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

from orchestrator.config import obtener_configuracion

OPERADOR = "operador"
COOKIE_SESION = "framework_sesion"
DURACION_SESION = 12 * 60 * 60
USUARIO = r"^[a-z0-9][a-z0-9._-]{0,63}$"
MINIMO_CLAVE = 12

_ESQUEMA = """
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
    vence INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sesion_vence ON sesion(vence);
"""


class RutaAcceso(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        atender = super().get_route_handler()

        async def atender_sin_credenciales_en_el_error(request: Request) -> Response:
            try:
                return await atender(request)
            except RequestValidationError:
                raise HTTPException(
                    422, "Usuario o contraseña fuera del formato permitido"
                ) from None

        return atender_sin_credenciales_en_el_error


router = APIRouter(prefix="/acceso", tags=["acceso"], route_class=RutaAcceso)
_intentos: deque[float] = deque()
_candado_intentos = Lock()


class Credenciales(BaseModel):
    usuario: str = Field(pattern=USUARIO, max_length=64)
    clave: str = Field(min_length=1, max_length=256)


class OpcionMenu(BaseModel):
    codigo: str
    titulo: str
    url: str | None
    hijos: list["OpcionMenu"] = Field(default_factory=list)


class Sesion(BaseModel):
    usuario: str
    roles: list[str]
    menu: list[OpcionMenu]


@contextmanager
def _base() -> Iterator[sqlite3.Connection]:
    archivo = obtener_configuracion().directorio_salida / "acceso.sqlite3"
    archivo.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(archivo)) as conexion, conexion:
        conexion.row_factory = sqlite3.Row
        conexion.execute("PRAGMA foreign_keys = ON")
        yield conexion


def inicializar_acceso() -> None:
    with _base() as conexion:
        conexion.executescript(_ESQUEMA)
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


def _derivar_clave(clave: str, sal: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", clave.encode(), sal, 600_000)


def crear_operador(usuario: str, clave: str) -> None:
    """Provisiona una cuenta de operador."""
    datos = Credenciales(usuario=usuario, clave=clave)
    if len(datos.clave) < MINIMO_CLAVE:
        raise ValueError(f"La contraseña debe tener al menos {MINIMO_CLAVE} caracteres.")
    sal = secrets.token_bytes(16)
    derivada = _derivar_clave(datos.clave, sal)
    inicializar_acceso()
    with _base() as conexion:
        nuevo = conexion.execute(
            "INSERT INTO usuario (nombre, sal, clave) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
            (datos.usuario, sal, derivada),
        )
        if not nuevo.rowcount:
            raise ValueError("Ese usuario ya existe.")
        conexion.execute(
            "INSERT INTO usuario_rol SELECT ?, id FROM rol WHERE nombre = ?",
            (nuevo.lastrowid, OPERADOR),
        )


def _sesion(conexion: sqlite3.Connection, usuario_id: int, nombre: str) -> Sesion:
    roles = conexion.execute(
        """
        SELECT rol.nombre FROM rol JOIN usuario_rol ON rol.id = usuario_rol.rol_id
        WHERE usuario_rol.usuario_id = ? ORDER BY rol.nombre
    """,
        (usuario_id,),
    )
    filas = conexion.execute(
        """
        WITH RECURSIVE visibles(id) AS (
            SELECT rol_menu.menu_id FROM rol_menu
            JOIN usuario_rol USING (rol_id) WHERE usuario_rol.usuario_id = ?
            UNION
            SELECT menu.padre_id FROM menu JOIN visibles USING (id) WHERE menu.padre_id IS NOT NULL
        )
        SELECT menu.id, menu.codigo, menu.titulo, menu.padre_id,
               CASE WHEN EXISTS (
                   SELECT 1 FROM rol_menu JOIN usuario_rol USING (rol_id)
                   WHERE rol_menu.menu_id = menu.id AND usuario_rol.usuario_id = ?
               ) THEN menu.url END AS url
        FROM menu JOIN visibles USING (id) ORDER BY menu.nivel, menu.orden, menu.id
    """,
        (usuario_id, usuario_id),
    )
    raices: list[OpcionMenu] = []
    opciones: dict[int, OpcionMenu] = {}
    for fila in filas:
        opcion = OpcionMenu(codigo=fila["codigo"], titulo=fila["titulo"], url=fila["url"])
        opciones[fila["id"]] = opcion
        padre = opciones.get(fila["padre_id"])
        (padre.hijos if padre else raices).append(opcion)
    return Sesion(usuario=nombre, roles=[rol["nombre"] for rol in roles], menu=raices)


def comprobar_origen(request: Request) -> None:
    origen = request.headers.get("origin")
    if origen is not None and (
        urlsplit(origen).scheme != request.url.scheme
        or urlsplit(origen).netloc != request.url.netloc
    ):
        raise HTTPException(403, "Petición rechazada: viene de otro sitio web")


def _token(request: Request) -> bytes | None:
    token = request.cookies.get(COOKIE_SESION, "")
    if len(token) != 43 or not token.isascii():
        return None
    return hashlib.sha256(token.encode()).digest()


@router.get("/sesion")
def sesion_actual(request: Request) -> Sesion:
    token = _token(request)
    if token is None:
        raise HTTPException(401, "Inicia sesión para continuar")
    with _base() as conexion:
        usuario = conexion.execute(
            """
            SELECT usuario.id, usuario.nombre FROM usuario
            JOIN sesion ON usuario.id = sesion.usuario_id
            WHERE sesion.token = ? AND sesion.vence > ?
        """,
            (token, int(time.time())),
        ).fetchone()
        if usuario is None:
            raise HTTPException(401, "Inicia sesión para continuar")
        return _sesion(conexion, usuario["id"], usuario["nombre"])


def exigir_operador(request: Request, sesion: Annotated[Sesion, Depends(sesion_actual)]) -> None:
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        comprobar_origen(request)
    if OPERADOR not in sesion.roles:
        raise HTTPException(403, "Esta operación requiere el rol operador")


@router.post("/login")
def iniciar_sesion(datos: Credenciales, request: Request, respuesta: Response) -> Sesion:
    comprobar_origen(request)
    with _candado_intentos:
        momento = time.monotonic()
        while _intentos and _intentos[0] <= momento - 60:
            _intentos.popleft()
        if len(_intentos) >= 20:
            raise HTTPException(429, "Demasiados intentos. Intenta de nuevo en un minuto.")
        _intentos.append(momento)
    with _base() as conexion:
        usuario = conexion.execute(
            "SELECT id, sal, clave FROM usuario WHERE nombre = ?", (datos.usuario,)
        ).fetchone()
        derivada = _derivar_clave(datos.clave, usuario["sal"] if usuario else bytes(16))
        if usuario is None or not hmac.compare_digest(derivada, usuario["clave"]):
            raise HTTPException(401, "Usuario o contraseña incorrectos")
        token = secrets.token_urlsafe(32)
        ahora = int(time.time())
        conexion.execute("DELETE FROM sesion WHERE vence <= ?", (ahora,))
        if (previo := _token(request)) is not None:
            conexion.execute("DELETE FROM sesion WHERE token = ?", (previo,))
        conexion.execute(
            "INSERT INTO sesion VALUES (?, ?, ?)",
            (hashlib.sha256(token.encode()).digest(), usuario["id"], ahora + DURACION_SESION),
        )
        sesion = _sesion(conexion, usuario["id"], datos.usuario)
    respuesta.set_cookie(
        COOKIE_SESION,
        token,
        max_age=DURACION_SESION,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="strict",
    )
    return sesion


@router.post("/logout", status_code=204)
def cerrar_sesion(request: Request, respuesta: Response) -> None:
    comprobar_origen(request)
    if (token := _token(request)) is not None:
        with _base() as conexion:
            conexion.execute("DELETE FROM sesion WHERE token = ?", (token,))
    respuesta.delete_cookie(COOKIE_SESION, httponly=True, samesite="strict")
