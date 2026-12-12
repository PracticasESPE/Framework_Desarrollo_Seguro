"""Usuarios, roles, menú y sesiones persistentes del panel."""

import hashlib
import hmac
import json
import logging
import secrets
import sqlite3
import time
from collections.abc import Awaitable, Callable
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

from orchestrator.acceso_bd import OPERADOR, base, inicializar_acceso
from orchestrator.limite_intentos import LimiteIntentos

COOKIE_SESION = "framework_sesion"
DURACION_SESION = 12 * 60 * 60
INACTIVIDAD_MAXIMA = 60 * 60
ACTUALIZAR_USO_CADA = 60
USUARIO = r"^[a-z0-9][a-z0-9._-]{0,63}$"
MINIMO_CLAVE = 12
INTENTOS_POR_MINUTO_Y_CLIENTE = 20
INTENTOS_POR_MINUTO_Y_USUARIO = 10

auditoria = logging.getLogger("framework.auditoria")


def activar_registro_de_auditoria() -> None:
    """Uvicorn solo configura sus registros: sin esto, los INFO de auditoría se perderían."""
    if not auditoria.handlers:
        manejador = logging.StreamHandler()
        manejador.setFormatter(logging.Formatter("%(asctime)s %(name)s %(message)s"))
        auditoria.addHandler(manejador)
    auditoria.setLevel(logging.INFO)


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
_limite_por_cliente = LimiteIntentos(INTENTOS_POR_MINUTO_Y_CLIENTE)
_limite_por_usuario = LimiteIntentos(INTENTOS_POR_MINUTO_Y_USUARIO)


def reiniciar_limites() -> None:
    _limite_por_cliente.reiniciar()
    _limite_por_usuario.reiniciar()


def auditar(request: Request, evento: str, **datos: object) -> None:
    """Deja una línea JSON por evento de seguridad. Nunca recibe contraseñas ni tokens."""
    cliente = request.client.host if request.client else None
    registro = {"evento": evento, "usuario": getattr(request.state, "usuario", None)}
    auditoria.info(json.dumps({**registro, **datos, "cliente": cliente}, ensure_ascii=False))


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
    with base() as conexion:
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


def _nombre_cookie(request: Request) -> str:
    """Las cookies no distinguen puertos: el panel de Docker (8001) y el local (8000) pisarían la
    sesión del otro si se llamaran igual."""
    puerto = request.url.port
    return f"{COOKIE_SESION}_{puerto}" if puerto else COOKIE_SESION


def _token(request: Request) -> bytes | None:
    token = request.cookies.get(_nombre_cookie(request), "")
    if len(token) != 43 or not token.isascii():
        return None
    return hashlib.sha256(token.encode()).digest()


@router.get("/sesion")
def sesion_actual(request: Request) -> Sesion:
    token = _token(request)
    if token is None:
        raise HTTPException(401, "Inicia sesión para continuar")
    ahora = int(time.time())
    with base() as conexion:
        usuario = conexion.execute(
            """
            SELECT usuario.id, usuario.nombre FROM usuario
            JOIN sesion ON usuario.id = sesion.usuario_id
            WHERE sesion.token = ? AND sesion.vence > ? AND sesion.ultimo_uso > ?
        """,
            (token, ahora, ahora - INACTIVIDAD_MAXIMA),
        ).fetchone()
        if usuario is None:
            raise HTTPException(401, "Inicia sesión para continuar")
        conexion.execute(
            "UPDATE sesion SET ultimo_uso = ? WHERE token = ? AND ultimo_uso < ?",
            (ahora, token, ahora - ACTUALIZAR_USO_CADA),
        )
        request.state.usuario = usuario["nombre"]
        return _sesion(conexion, usuario["id"], usuario["nombre"])


def exigir_operador(request: Request, sesion: Annotated[Sesion, Depends(sesion_actual)]) -> None:
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        comprobar_origen(request)
    if OPERADOR not in sesion.roles:
        raise HTTPException(403, "Esta operación requiere el rol operador")


def _limitar_intentos(request: Request, usuario: str) -> None:
    cliente = request.client.host if request.client else ""
    if not (_limite_por_cliente.registrar(cliente) and _limite_por_usuario.registrar(usuario)):
        auditar(request, "login_bloqueado", usuario_probado=usuario)
        raise HTTPException(429, "Demasiados intentos. Intenta de nuevo en un minuto.")


@router.post("/login")
def iniciar_sesion(datos: Credenciales, request: Request, respuesta: Response) -> Sesion:
    comprobar_origen(request)
    _limitar_intentos(request, datos.usuario)
    with base() as conexion:
        usuario = conexion.execute(
            "SELECT id, sal, clave FROM usuario WHERE nombre = ?", (datos.usuario,)
        ).fetchone()
        derivada = _derivar_clave(datos.clave, usuario["sal"] if usuario else bytes(16))
        if usuario is None or not hmac.compare_digest(derivada, usuario["clave"]):
            auditar(request, "login_fallido", usuario_probado=datos.usuario)
            raise HTTPException(401, "Usuario o contraseña incorrectos")
        token = secrets.token_urlsafe(32)
        ahora = int(time.time())
        conexion.execute("DELETE FROM sesion WHERE vence <= ?", (ahora,))
        if (previo := _token(request)) is not None:
            conexion.execute("DELETE FROM sesion WHERE token = ?", (previo,))
        conexion.execute(
            "INSERT INTO sesion (token, usuario_id, vence, ultimo_uso) VALUES (?, ?, ?, ?)",
            (
                hashlib.sha256(token.encode()).digest(),
                usuario["id"],
                ahora + DURACION_SESION,
                ahora,
            ),
        )
        sesion = _sesion(conexion, usuario["id"], datos.usuario)
    request.state.usuario = datos.usuario
    auditar(request, "login_correcto")
    respuesta.set_cookie(
        _nombre_cookie(request),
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
        with base() as conexion:
            conexion.execute("DELETE FROM sesion WHERE token = ?", (token,))
        auditar(request, "logout")
    respuesta.delete_cookie(_nombre_cookie(request), httponly=True, samesite="strict")
