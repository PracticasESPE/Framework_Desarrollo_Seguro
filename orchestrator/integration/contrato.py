"""Fase 9: pruebas de contrato y fuzzing del sistema generado, con Schemathesis (#102).

Schemathesis lee el contrato OpenAPI de cada servicio y genera cientos de casos, con datos válidos
e inválidos, para comprobar que las respuestas cumplen el contrato y que no hay errores 500. Corre
en un contenedor de la red del propio sistema y ataca cada servicio directamente, con un token de
su cliente de pruebas en Keycloak: por el gateway, el límite de peticiones (100 por minuto)
contestaría 429 a casi todo y el reporte mediría al gateway, no al servicio.

El criterio de paso del plan es «cero errores 500». También impide el «aprobado» que una operación
quede sin probar (por ejemplo, si no se consiguió un token): sería un hueco que no se ve. Los demás
hallazgos (respuestas fuera del contrato, estados sin documentar) se reportan, no bloquean.
La contraseña del usuario de pruebas viaja por el entorno del contenedor, nunca por la línea de
comandos ni en un archivo.
"""

from __future__ import annotations

import json
import os
import subprocess
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, computed_field

from orchestrator.generation.sistema import ServicioGenerado
from orchestrator.integration.compose import (
    PUERTO_KEYCLOAK,
    RED_GATEWAY,
    SERVICIO_KEYCLOAK,
    ErrorIntegracion,
    leer_servicios,
)
from orchestrator.integration.realm import USUARIO_PRUEBA, VARIABLE_CLAVE_PRUEBA, cliente_de

# El digest fija el contenido de la imagen: la etiqueta, sola, se puede mover.
IMAGEN_SCHEMATHESIS = (
    "schemathesis/schemathesis:4.36.5"
    "@sha256:99257264f68626e01d55a07478fc8a58f4f6a4a09d1899c1ddc5a98fb3239ba4"
)
RUTA_PRUEBAS = Path(__file__).resolve().parents[2] / "templates" / "pruebas_contrato"
EJEMPLOS_POR_DEFECTO = 10
# Fija: una ejecución se puede repetir y dar lo mismo.
SEMILLA_POR_DEFECTO = 20261216
ESPERA_POR_SERVICIO_S = 30 * 60
# Schemathesis termina con 0 sin hallazgos y con 1 si los hay; 2 o más es que no pudo correr.
CODIGOS_CON_REPORTE = (0, 1)
# not_a_server_error: un 5xx para una petición que el servicio debía atender o rechazar con 4xx.
CODIGOS_ERROR_500 = ("ST101", "ST102")
PRUEBA_ENCADENADA = "Stateful tests"

LEYENDA = {
    "ST101": "Error 500 del servidor",
    "ST102": "Error 500 con un Content-Type no declarado",
    "ST103": "Código de estado que el contrato no documenta",
    "ST105": "Content-Type de la respuesta que el contrato no documenta",
    "ST108": "La respuesta no cumple el esquema del contrato",
    "ST202": "Petición válida según el contrato, rechazada",
    "ST203": "Se aceptó una petición sin una cabecera obligatoria",
    "ST204": "Respuesta incorrecta a un método que el contrato no declara",
    "ST401": "Se aceptó una petición sin autenticación o con una inválida",
}

Ejecutar = Callable[[list[str], Path, dict[str, str]], subprocess.CompletedProcess]


@dataclass(frozen=True)
class Opciones:
    contratos: Path  # los {servicio}.json que deja el Gate 2
    salida: Path  # dónde quedan los reportes
    ejemplos: int = EJEMPLOS_POR_DEFECTO
    semilla: int = SEMILLA_POR_DEFECTO
    paralelo: int = 1  # servicios que se prueban a la vez: cada uno es un contenedor aparte


@dataclass(frozen=True)
class Contexto:
    """Lo que no cambia de un servicio a otro."""

    red: str
    realm: str
    clave: str
    opciones: Opciones
    ejecutar: Ejecutar


class ResultadoServicio(BaseModel):
    servicio: str
    operaciones: int
    con_hallazgos: int
    errores500: int
    sin_probar: int = 0  # operaciones que Schemathesis no llegó a probar (error de la prueba)
    hallazgos: dict[str, int] = {}

    @computed_field
    @property
    def aprobado(self) -> bool:
        return self.errores500 == 0 and self.sin_probar == 0


class ResumenContrato(BaseModel):
    servicios: list[ResultadoServicio]

    @computed_field
    @property
    def operaciones(self) -> int:
        return sum(s.operaciones for s in self.servicios)

    @computed_field
    @property
    def errores500(self) -> int:
        return sum(s.errores500 for s in self.servicios)

    @computed_field
    @property
    def sin_probar(self) -> int:
        return sum(s.sin_probar for s in self.servicios)

    @computed_field
    @property
    def hallazgos(self) -> dict[str, int]:
        total: Counter[str] = Counter()
        for servicio in self.servicios:
            total.update(servicio.hallazgos)
        return dict(total.most_common())

    @computed_field
    @property
    def aprobado(self) -> bool:
        return self.errores500 == 0 and self.sin_probar == 0


def _ejecutar(orden: list[str], carpeta: Path, entorno: dict[str, str]):
    try:
        return subprocess.run(
            orden,
            cwd=carpeta,
            env=os.environ | entorno,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=ESPERA_POR_SERVICIO_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ErrorIntegracion(f"no se pudo ejecutar Docker: {error}") from error


# --- Lo que hay que saber del sistema ------------------------------------------------------------


def _variables(carpeta: Path) -> dict[str, str]:
    archivo = carpeta / ".env"
    if not archivo.is_file():
        raise ErrorIntegracion(f"Falta {archivo}: levanta antes el sistema (fase 7).")
    lineas = archivo.read_text(encoding="utf-8").splitlines()
    pares = (linea.split("=", 1) for linea in lineas if "=" in linea)
    return {clave.strip(): valor.strip() for clave, valor in pares if not clave.startswith("#")}


def _clave_de_pruebas(carpeta: Path) -> str:
    clave = _variables(carpeta).get(VARIABLE_CLAVE_PRUEBA, "")
    if not clave:
        raise ErrorIntegracion(f"Falta {VARIABLE_CLAVE_PRUEBA} en el .env del sistema.")
    return clave


def _realm(carpeta: Path) -> str:
    archivo = carpeta / "keycloak" / "realm.json"
    try:
        return json.loads(archivo.read_text(encoding="utf-8"))["realm"]
    except (OSError, ValueError, KeyError) as error:
        raise ErrorIntegracion(f"No se pudo leer el realm de {archivo}: {error}") from error


def _contrato_de(servicio: ServicioGenerado, contratos: Path) -> Path:
    archivo = contratos / f"{servicio.servicio}.json"
    if not archivo.is_file():
        raise ErrorIntegracion(f"Falta el contrato {archivo.name} en {contratos}: pasa el Gate 2.")
    return archivo


def _red_del_sistema(carpeta: Path, ejecutar: Ejecutar) -> str:
    """La red del gateway del sistema levantado: el nombre lleva el del proyecto de Compose."""
    ps = ejecutar(["docker", "compose", "ps", "-q", SERVICIO_KEYCLOAK], carpeta, {})
    contenedor = ps.stdout.strip()
    if ps.returncode != 0 or not contenedor:
        raise ErrorIntegracion("El sistema no está levantado: levanta antes el Docker Compose.")
    plantilla = "{{range $nombre, $_ := .NetworkSettings.Networks}}{{$nombre}}\n{{end}}"
    redes = ejecutar(["docker", "inspect", "-f", plantilla, contenedor], carpeta, {}).stdout
    for nombre in redes.split():
        if nombre.endswith(f"_{RED_GATEWAY}"):
            return nombre
    raise ErrorIntegracion(f"El Keycloak del sistema no está en una red {RED_GATEWAY}.")


# --- Qué se le pide a Schemathesis ---------------------------------------------------------------


def _entorno_del_servicio(servicio: str, realm: str, clave: str) -> dict[str, str]:
    token = (
        f"http://{SERVICIO_KEYCLOAK}:{PUERTO_KEYCLOAK}/realms/{realm}/protocol/openid-connect/token"
    )
    return {
        "FW_TOKEN_URL": token,
        "FW_CLIENT_ID": cliente_de(servicio),
        "FW_USUARIO": USUARIO_PRUEBA,
        "FW_CLAVE": clave,
    }


def _orden(servicio: ServicioGenerado, red: str, opciones: Opciones) -> list[str]:
    reporte = (opciones.salida / servicio.servicio).resolve()
    montajes = [
        f"{opciones.contratos.resolve().as_posix()}:/contratos:ro",
        f"{RUTA_PRUEBAS.as_posix()}:/hooks:ro",
        f"{reporte.as_posix()}:/reporte",
    ]
    orden = ["docker", "run", "--rm", "--network", red]
    # En Linux la carpeta del reporte es del usuario que ejecuta el motor y la imagen corre como
    # «schemathesis»: sin su uid no puede escribir el reporte (Docker Desktop no lo exige).
    if hasattr(os, "getuid"):
        orden += ["--user", f"{os.getuid()}:{os.getgid()}"]
    for montaje in montajes:
        orden += ["-v", montaje]
    # `-e NOMBRE` sin valor: Docker lo toma del entorno del proceso, la clave no se ve en la orden.
    for variable in ("FW_TOKEN_URL", "FW_CLIENT_ID", "FW_USUARIO", "FW_CLAVE"):
        orden += ["-e", variable]
    orden += ["-e", "PYTHONPATH=/hooks", "-e", "SCHEMATHESIS_HOOKS=auth_keycloak"]
    orden += [IMAGEN_SCHEMATHESIS, "run", f"/contratos/{servicio.servicio}.json"]
    orden += ["--url", f"http://{servicio.servicio}:{servicio.puerto}", "--checks", "all"]
    orden += ["--max-examples", str(opciones.ejemplos), "--seed", str(opciones.semilla)]
    orden += ["--workers", "1", "--report", "junit", "--report-dir", "/reporte"]
    return orden


# --- Qué se concluye del reporte -----------------------------------------------------------------


def _leer_casos(servicio: str, archivo: Path) -> list[ET.Element]:
    """El reporte es un archivo externo: sin DOCTYPE ni entidades, que un JUnit no necesita."""
    try:
        texto = archivo.read_text(encoding="utf-8")
        if "<!DOCTYPE" in texto or "<!ENTITY" in texto:
            raise ErrorIntegracion(f"{servicio}: el reporte declara entidades XML y se rechaza.")
        return list(ET.fromstring(texto).iter("testcase"))
    except (OSError, ET.ParseError) as error:
        raise ErrorIntegracion(f"{servicio}: el reporte no se puede leer: {error}") from error


def resumir_junit(servicio: str, archivo: Path) -> ResultadoServicio:
    """Cuenta las operaciones, las que tuvieron hallazgos y los hallazgos por código (ST108...)."""
    casos = _leer_casos(servicio, archivo)
    codigos: Counter[str] = Counter()
    con_hallazgos = 0
    sin_probar = 0
    for caso in casos:
        # <error>: la prueba no pudo correr (un token que no llegó); <failure>: un hallazgo.
        sin_probar += sum(1 for e in caso if e.tag == "error")
        fallos = [f for f in caso if f.tag == "failure"]
        if fallos and caso.get("name") != PRUEBA_ENCADENADA:
            con_hallazgos += 1
        for fallo in fallos:
            codigos.update(c.strip() for c in (fallo.get("message") or "SIN-CODIGO").split(","))
    operaciones = sum(1 for c in casos if c.get("name") != PRUEBA_ENCADENADA)
    return ResultadoServicio(
        servicio=servicio,
        operaciones=operaciones,
        con_hallazgos=con_hallazgos,
        errores500=sum(codigos[c] for c in CODIGOS_ERROR_500),
        sin_probar=sin_probar,
        hallazgos=dict(codigos.most_common()),
    )


def _reporte_de(servicio: str, salida: Path) -> Path:
    informes = sorted((salida / servicio).glob("junit-*.xml"), key=lambda a: a.stat().st_mtime)
    if not informes:
        raise ErrorIntegracion(f"{servicio}: Schemathesis no dejó ningún reporte JUnit.")
    return informes[-1]


def _correr(servicio: ServicioGenerado, contexto: Contexto) -> ResultadoServicio:
    opciones = contexto.opciones
    (opciones.salida / servicio.servicio).mkdir(parents=True, exist_ok=True)
    orden = _orden(servicio, contexto.red, opciones)
    entorno = _entorno_del_servicio(servicio.servicio, contexto.realm, contexto.clave)
    resultado = contexto.ejecutar(orden, opciones.salida, entorno)
    if resultado.returncode not in CODIGOS_CON_REPORTE:
        motivo = (resultado.stderr or resultado.stdout or "").strip()[-400:]
        raise ErrorIntegracion(
            f"{servicio.servicio}: Schemathesis no pudo correr (código {resultado.returncode}): "
            f"{motivo}"
        )
    return resumir_junit(servicio.servicio, _reporte_de(servicio.servicio, opciones.salida))


# --- El informe ----------------------------------------------------------------------------------


def _informe(resumen: ResumenContrato) -> str:
    lineas = [
        "# Pruebas de contrato y fuzzing (Schemathesis)",
        "",
        f"Imagen: `{IMAGEN_SCHEMATHESIS.split('@')[0]}`. Cada servicio se ataca directamente, con "
        "un token de su cliente de pruebas en Keycloak.",
        "",
        "| Servicio | Operaciones | Con hallazgos | Errores 500 | Sin probar |",
        "|---|---|---|---|---|",
    ]
    for s in resumen.servicios:
        fila = f"| {s.servicio} | {s.operaciones} | {s.con_hallazgos} | {s.errores500} |"
        lineas.append(f"{fila} {s.sin_probar} |")
    veredicto = "aprobado" if resumen.aprobado else "NO aprobado"
    criterio = "cero errores 500 y ninguna operación sin probar"
    lineas += ["", f"**Criterio de paso ({criterio}): {veredicto}.**", "", "## Hallazgos", ""]
    if not resumen.hallazgos:
        return "\n".join([*lineas, "Ninguno.", ""])
    lineas += ["| Código | Qué es | Cantidad |", "|---|---|---|"]
    for codigo, cantidad in resumen.hallazgos.items():
        que_es = LEYENDA.get(codigo, f"`st explain {codigo}`")
        lineas.append(f"| {codigo} | {que_es} | {cantidad} |")
    return "\n".join([*lineas, ""])


def _escribir(resumen: ResumenContrato, salida: Path) -> None:
    salida.mkdir(parents=True, exist_ok=True)
    (salida / "resumen.json").write_text(resumen.model_dump_json(indent=2), encoding="utf-8")
    (salida / "informe.md").write_text(_informe(resumen), encoding="utf-8")


def probar_contratos(
    carpeta: Path, opciones: Opciones, ejecutar: Ejecutar = _ejecutar
) -> ResumenContrato:
    """Pasa Schemathesis por cada servicio del sistema levantado y escribe el resumen."""
    servicios = leer_servicios(carpeta)
    for servicio in servicios:  # antes de gastar minutos: que no falte ningún contrato
        _contrato_de(servicio, opciones.contratos)
    contexto = Contexto(
        red=_red_del_sistema(carpeta, ejecutar),
        realm=_realm(carpeta),
        clave=_clave_de_pruebas(carpeta),
        opciones=opciones,
        ejecutar=ejecutar,
    )
    with ThreadPoolExecutor(max_workers=max(1, opciones.paralelo)) as grupo:
        resultados = list(grupo.map(lambda servicio: _correr(servicio, contexto), servicios))
    resumen = ResumenContrato(servicios=resultados)
    _escribir(resumen, opciones.salida)
    return resumen
