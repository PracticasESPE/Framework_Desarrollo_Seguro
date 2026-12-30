"""Fase 11: DAST autenticado del sistema generado, con OWASP ZAP y Nuclei (#111).

Con el sistema levantado, ataca cada servicio directamente desde la red de su Compose y con un
token de su cliente de pruebas en Keycloak: por el gateway, el límite de 100 peticiones por minuto
contestaría 429 a casi todo y el reporte mediría al gateway, no al servicio.

- **ZAP** importa el contrato OpenAPI del servicio (el que deja el Gate 2) y ataca cada operación.
  Su reporte se convierte a SARIF con `dast/zap-a-sarif.mjs`.
- **Nuclei** aplica plantillas de CVE conocidas, configuraciones erróneas y paneles expuestos.

Antes de escanear se comprueba que el servicio acepta el token: si solo viera 401, el reporte
saldría «limpio» sin haber probado nada. Por la misma razón un reporte que falta, o un Nuclei que
abandona el objetivo, es un error y nunca un resultado limpio. Las alertas no detienen esta fase:
las decide OPA en el Gate 3. El token viaja por el entorno de los procesos o por un archivo
temporal que solo se monta en el contenedor; nunca por una línea de comandos.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import Event

from pydantic import BaseModel

from orchestrator.generation.sistema import ServicioGenerado
from orchestrator.integration.compose import ErrorIntegracion, leer_servicios
from orchestrator.integration.entorno import (
    Ejecutar,
    clave_de_pruebas,
    contrato_de,
    pedir_sesion,
    pedir_token,
    realm_de,
    red_del_sistema,
    url_del_token,
)
from orchestrator.integration.realm import cliente_de

# Las mismas versiones que scripts/gate3.sh (lo comprueba tests/test_dast_sistema.py). El digest
# fija el contenido: la etiqueta, sola, se puede mover.
IMAGEN_ZAP = (
    "zaproxy/zap-stable:2.17.0"
    "@sha256:9624669db72f54d86c4b46a7064518bd9bf79d8c61a4c31befa9923489f328af"
)
IMAGEN_NUCLEI = (
    "projectdiscovery/nuclei:v3.11.1"
    "@sha256:582d5546902e67052097cb2d07296c642d50a1afc5e44623cb038845df9a32eb"
)
# Nuclei no trae plantillas: sin esta versión fijada las instala al arrancar consultando la API de
# GitHub sin autenticar, que limita las peticiones por IP y hacía fallar el Gate 3 a veces.
PLANTILLAS_NUCLEI = "v10.5.2"
REPOSITORIO_PLANTILLAS = "https://github.com/projectdiscovery/nuclei-templates.git"
RAIZ = Path(__file__).resolve().parents[2]
PLANTILLAS_POR_DEFECTO = RAIZ / ".nuclei-templates"
# Acota el escaneo activo de ZAP: el DAST de seis servicios tiene que caber en el job de CI. El
# token de Keycloak dura 5 minutos y el escaneo más: lo renueva dast/zap-hook.py.
LIMITE_ZAP_MIN = 4
# Qué partes de cada petición inyecta el escaneo activo de ZAP (`scanner.injectable`,
# una suma de bits). El valor por defecto de ZAP 2.17 es 35 (consulta, cuerpo y el vector 32) y NO
# incluye la ruta de la URL (16): `GET /users/v1/{username}` nunca se probaba. La calibración con
# VAmPI lo mostró: su inyección SQL está en ese parámetro y con 35 ZAP no la encontró (#115).
# Ojo con el nombre: la opción de arranque es `scanner.injectable`. `scanner.targetParamsInjectable`
# es el nombre de su API y, como `-config`, ZAP lo ignora sin avisar (se comprobó leyendo el valor
# por la API).
VECTORES_POR_DEFECTO_DE_ZAP = 35
VECTOR_RUTA_DE_LA_URL = 16
VECTORES_INYECTABLES = VECTORES_POR_DEFECTO_DE_ZAP + VECTOR_RUTA_DE_LA_URL
ESPERA_S = 30 * 60
KEYCLOAK_EN_LA_RED = "http://keycloak:8080"  # desde dentro de la red de Docker, no desde el host
AVISO_DEL_HOOK = "token-sin-renovar"
# zap-api-scan.py elige un puerto al azar (32768-61000) mirando solo 127.0.0.1 y ZAP lo abre en
# 0.0.0.0: si coincide con uno efímero en uso, ZAP sale con 3 sin haber escaneado nada.
SALIDA_DE_ARRANQUE = 3
MENSAJE_DE_ARRANQUE = "unable to start the main proxy"
VARIABLES_DE_ZAP = (
    "ZAP_ACCESS_TOKEN",
    "ZAP_REFRESH_TOKEN",
    "ZAP_TOKEN_URL",
    "ZAP_CLIENT_ID",
    "ZAP_SITIO",
)
ESTADOS_SIN_AUTENTICAR = ("401", "403")
SEVERIDADES_DE_NUCLEI = ("critical", "high", "medium", "low")
ESTADOS_DE_ZAP = (0, 1, 2)  # 0 limpio, 1 alguna regla FAIL, 2 alguna advertencia
# Sin shell ni curl: la imagen del servicio es distroless y solo trae node.
COMPROBAR_TOKEN = (
    "fetch(process.argv[1],{headers:{Authorization:'Bearer '+process.env.TOKEN}})"
    ".then(r=>console.log(r.status)).catch(()=>{console.log('error');process.exit(1)})"
)


@dataclass(frozen=True)
class Opciones:
    contratos: Path  # los {servicio}.json que deja el Gate 2
    salida: Path  # un reporte por servicio: <salida>/<servicio>/
    sarif: Path  # <servicio>-zap.sarif y <servicio>-nuclei.sarif
    plantillas: Path = PLANTILLAS_POR_DEFECTO
    paralelo: int = 1
    servicios: tuple[str, ...] = ()  # vacío: todos los del sistema


@dataclass(frozen=True)
class Contexto:
    carpeta: Path
    red: str
    url_del_token: str
    clave: str
    opciones: Opciones
    ejecutar: Ejecutar


class ResultadoDast(BaseModel):
    servicio: str
    zap_altas: int
    zap_medias: int
    zap_bajas: int
    zap_informativas: int
    nuclei: dict[str, int]
    zap_sarif: str
    nuclei_sarif: str


class ResumenDast(BaseModel):
    servicios: list[ResultadoDast]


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
            timeout=ESPERA_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ErrorIntegracion(f"no se pudo ejecutar {orden[0]}: {error}") from error


def _cola(proceso: subprocess.CompletedProcess) -> str:
    return (proceso.stderr or proceso.stdout or "").strip()[-400:]


# --- Plantillas de Nuclei ----------------------------------------------------------------------


def preparar_plantillas(carpeta: Path, destino: Path, ejecutar: Ejecutar) -> None:
    """Clona la versión fijada; si la carpeta ya la tiene (la caché local), no la baja otra vez."""
    actual = ejecutar(
        ["git", "-C", str(destino), "describe", "--tags", "--exact-match"], carpeta, {}
    )
    if actual.returncode == 0 and actual.stdout.strip() == PLANTILLAS_NUCLEI:
        return
    if destino.exists():
        shutil.rmtree(destino)
    clonar = ["git", "-c", "advice.detachedHead=false", "clone", "--quiet", "--depth", "1"]
    clonar += ["--branch", PLANTILLAS_NUCLEI, REPOSITORIO_PLANTILLAS, str(destino)]
    proceso = ejecutar(clonar, carpeta, {})
    if proceso.returncode != 0:
        raise ErrorIntegracion(
            f"no se pudieron descargar las plantillas de Nuclei: {_cola(proceso)}"
        )


# --- Autenticación -----------------------------------------------------------------------------


def _primera_ruta(contrato: Path, servicio: ServicioGenerado) -> str:
    """Una operación GET para comprobar el token; mejor la que no pide parámetros de ruta."""
    rutas = json.loads(contrato.read_text(encoding="utf-8")).get("paths", {})
    con_get = [ruta for ruta, operaciones in rutas.items() if "get" in operaciones]
    if not con_get:
        raise ErrorIntegracion(f"{servicio.servicio}: el contrato no tiene ninguna operación GET.")
    elegida = next((r for r in con_get if "{" not in r), con_get[0])
    return re.sub(r"\{[^}]+\}", "0", elegida)


def _comprobar_autenticacion(servicio: ServicioGenerado, token: str, contexto: Contexto) -> None:
    """El servicio tiene que aceptar el token: con 401 o 403 el escaneo no probaría nada."""
    contrato = contrato_de(servicio, contexto.opciones.contratos)
    ruta = _primera_ruta(contrato, servicio)
    direccion = f"http://localhost:{servicio.puerto}{ruta}"
    orden = ["docker", "compose", "exec", "-T", "-e", "TOKEN", servicio.servicio]
    orden += ["/nodejs/bin/node", "-e", COMPROBAR_TOKEN, direccion]
    proceso = contexto.ejecutar(orden, contexto.carpeta, {"TOKEN": token})
    estado = proceso.stdout.strip()
    if proceso.returncode != 0 or estado in ESTADOS_SIN_AUTENTICAR:
        recibido = estado or "sin respuesta"
        raise ErrorIntegracion(
            f"{servicio.servicio}: el servicio rechazó el token (estado {recibido}): un escaneo "
            "sin autenticar solo vería 401 y saldría limpio sin haber probado nada."
        )


# --- ZAP ---------------------------------------------------------------------------------------


def _preparar_zap(servicio: ServicioGenerado, contexto: Contexto) -> Path:
    destino = contexto.opciones.salida / servicio.servicio
    destino.mkdir(parents=True, exist_ok=True)
    contrato = json.loads(contrato_de(servicio, contexto.opciones.contratos).read_text("utf-8"))
    contrato["servers"] = [{"url": f"http://{servicio.servicio}:{servicio.puerto}"}]
    (destino / "openapi-dast.json").write_text(json.dumps(contrato, indent=2), encoding="utf-8")
    for archivo in ("zap-reglas.conf", "zap-hook.py"):
        shutil.copyfile(RAIZ / "dast" / archivo, destino / archivo)
    destino.chmod(0o777)  # ZAP corre con su propio usuario, no con el del motor
    return destino


def _entorno_de_zap(servicio: ServicioGenerado, sesion: dict[str, str], contexto: Contexto):
    ruta = f"realms/{realm_de(contexto.carpeta)}/protocol/openid-connect/token"
    return {
        "ZAP_ACCESS_TOKEN": sesion["access_token"],
        "ZAP_REFRESH_TOKEN": sesion["refresh_token"],
        "ZAP_TOKEN_URL": f"{KEYCLOAK_EN_LA_RED}/{ruta}",
        "ZAP_CLIENT_ID": cliente_de(servicio.servicio),
        "ZAP_SITIO": f"{servicio.servicio}:{servicio.puerto}",
    }


def orden_zap(carpeta: Path, red: str, vectores: int = VECTORES_INYECTABLES) -> list[str]:
    orden = [
        "docker",
        "run",
        "--rm",
        "--network",
        red,
        "-v",
        f"{carpeta.resolve().as_posix()}:/zap/wrk:rw",
    ]
    for variable in VARIABLES_DE_ZAP:
        orden += ["-e", variable]  # sin valor: Docker lo toma del entorno y no sale en `ps`
    orden += [IMAGEN_ZAP, "zap-api-scan.py", "-t", "openapi-dast.json", "-f", "openapi"]
    orden += ["-c", "zap-reglas.conf", "-J", "zap.json", "-r", "zap.html", "-I", "-T", "3"]
    orden += ["--hook=/zap/wrk/zap-hook.py"]
    limites = f"-silent -config scanner.maxScanDurationInMins={LIMITE_ZAP_MIN} "
    limites += "-config scanner.maxRuleDurationInMins=1 "
    limites += f"-config scanner.injectable={vectores}"
    return [*orden, "-z", limites]


def _alertas_de_zap(reporte: Path) -> Counter[int]:
    documento = json.loads(reporte.read_text(encoding="utf-8"))
    riesgos = (int(a["riskcode"]) for s in documento["site"] for a in s["alerts"])
    return Counter(riesgos)


def _etiquetar(archivo: Path, categoria: str) -> None:
    """GitHub rechaza varios SARIF con la misma herramienta y categoría: cada uno lleva la suya."""
    documento = json.loads(archivo.read_text(encoding="utf-8"))
    for ejecucion in documento["runs"]:
        ejecucion["automationDetails"] = {"id": categoria}
    archivo.write_text(json.dumps(documento, indent=2, ensure_ascii=False), encoding="utf-8")


def _no_arranco(proceso: subprocess.CompletedProcess) -> bool:
    salida = f"{proceso.stdout}{proceso.stderr}"
    return proceso.returncode == SALIDA_DE_ARRANQUE and MENSAJE_DE_ARRANQUE in salida


def _escanear_con_zap(
    servicio: ServicioGenerado, sesion: dict[str, str], contexto: Contexto
) -> Counter[int]:
    carpeta = _preparar_zap(servicio, contexto)
    orden = orden_zap(carpeta, contexto.red)
    entorno = _entorno_de_zap(servicio, sesion, contexto)
    proceso = contexto.ejecutar(orden, contexto.carpeta, entorno)
    if _no_arranco(proceso):
        proceso = contexto.ejecutar(orden, contexto.carpeta, entorno)
    (carpeta / "zap.log").write_text(
        f"{proceso.stdout}\n{proceso.stderr}".strip(), encoding="utf-8"
    )
    if (carpeta / AVISO_DEL_HOOK).exists():
        raise ErrorIntegracion(
            f"{servicio.servicio}: no se pudo renovar el token durante el escaneo de ZAP: parte de "
            "las peticiones salió con el token vencido y el reporte no vale."
        )
    reporte = carpeta / "zap.json"
    if proceso.returncode not in ESTADOS_DE_ZAP:
        motivo = _cola(proceso)
        raise ErrorIntegracion(
            f"{servicio.servicio}: ZAP no terminó bien ({proceso.returncode}): {motivo}"
        )
    if not reporte.is_file() or reporte.stat().st_size == 0:
        raise ErrorIntegracion(f"{servicio.servicio}: ZAP no dejó su reporte zap.json.")
    sarif = contexto.opciones.sarif / f"{servicio.servicio}-zap.sarif"
    conversion = ["node", str(RAIZ / "dast" / "zap-a-sarif.mjs"), str(reporte), str(sarif)]
    proceso = contexto.ejecutar([*conversion, str(RAIZ / "dast" / "zap-reglas.conf")], RAIZ, {})
    if proceso.returncode != 0:
        raise ErrorIntegracion(
            f"{servicio.servicio}: no se pudo convertir ZAP a SARIF: {_cola(proceso)}"
        )
    _etiquetar(sarif, f"fase11/{servicio.servicio}/zap/")
    return _alertas_de_zap(reporte)


# --- Nuclei ------------------------------------------------------------------------------------


def orden_nuclei(url: str, red: str, plantillas: Path, salida: Path, cabecera: Path) -> list[str]:
    plantillas_ruta = plantillas.resolve().as_posix()
    orden = ["docker", "run", "--rm", "--network", red]
    orden += ["-v", f"{salida.resolve().as_posix()}:/out"]
    orden += ["-v", f"{plantillas_ruta}:/root/nuclei-templates:ro"]
    orden += ["-v", f"{plantillas_ruta}/.nuclei-ignore:/root/.config/nuclei/.nuclei-ignore:ro"]
    orden += ["-v", f"{cabecera.resolve().as_posix()}:/cabecera.txt:ro"]
    orden += [IMAGEN_NUCLEI, "-duc", "-u", url]
    orden += ["-H", "/cabecera.txt", "-tags", "cve,misconfig,exposure,panel"]
    orden += ["-severity", ",".join(reversed(SEVERIDADES_DE_NUCLEI)), "-ni", "-nmhe"]
    orden += ["-rl", "100", "-timeout", "10", "-retries", "1", "-stats", "-si", "30"]
    return [*orden, "-jsonl-export", "/out/nuclei.jsonl", "-sarif-export", "/out/nuclei.sarif"]


def _coincidencias(archivo: Path) -> dict[str, int]:
    if not archivo.is_file():
        return {}
    filas = [json.loads(f) for f in archivo.read_text(encoding="utf-8").splitlines() if f.strip()]
    cuenta = Counter(fila["info"]["severity"] for fila in filas)
    return {s: cuenta[s] for s in SEVERIDADES_DE_NUCLEI if cuenta[s]}


def _sarif_de_nuclei(servicio: str, carpeta: Path, destino: Path) -> None:
    """Nuclei solo crea el SARIF si hay coincidencias: sin ellas se deja uno sin resultados."""
    origen = carpeta / "nuclei.sarif"
    if origen.is_file() and origen.stat().st_size > 0:
        shutil.copyfile(origen, destino)
    else:
        vacio = {
            "version": "2.1.0",
            "runs": [{"tool": {"driver": {"name": "Nuclei"}}, "results": []}],
        }
        destino.write_text(json.dumps(vacio, indent=2), encoding="utf-8")
    _etiquetar(destino, f"fase11/{servicio}/nuclei/")


def _escanear_con_nuclei(servicio: ServicioGenerado, token: str, contexto: Contexto):
    carpeta = contexto.opciones.salida / servicio.servicio
    with tempfile.TemporaryDirectory(prefix="fw-dast-") as temporal:
        cabecera = Path(temporal) / "cabecera.txt"
        cabecera.write_text(f"Authorization: Bearer {token}\n", encoding="utf-8")
        url = f"http://{servicio.servicio}:{servicio.puerto}"
        plantillas = contexto.opciones.plantillas
        orden = orden_nuclei(url, contexto.red, plantillas, carpeta, cabecera)
        proceso = contexto.ejecutar(orden, contexto.carpeta, {})
    consola = f"{proceso.stdout}\n{proceso.stderr}"
    (carpeta / "nuclei.log").write_text(consola, encoding="utf-8")
    if proceso.returncode != 0:
        raise ErrorIntegracion(f"{servicio.servicio}: Nuclei no pudo correr: {_cola(proceso)}")
    if f"Skipped {servicio.servicio}:" in consola:
        raise ErrorIntegracion(
            f"{servicio.servicio}: Nuclei abandonó el objetivo; el escaneo está incompleto y no "
            "cuenta como limpio."
        )
    _sarif_de_nuclei(
        servicio.servicio, carpeta, contexto.opciones.sarif / f"{servicio.servicio}-nuclei.sarif"
    )
    return _coincidencias(carpeta / "nuclei.jsonl")


# --- El resultado de cada servicio -------------------------------------------------------------


def _atacar(servicio: ServicioGenerado, contexto: Contexto) -> ResultadoDast:
    pedir = (contexto.url_del_token, servicio.servicio, contexto.clave)
    sesion = pedir_sesion(*pedir)
    _comprobar_autenticacion(servicio, sesion["access_token"], contexto)
    alertas = _escanear_con_zap(servicio, sesion, contexto)
    # Nuclei empieza cuando ZAP terminó: su token tiene que ser nuevo, no el de hace minutos.
    coincidencias = _escanear_con_nuclei(servicio, pedir_token(*pedir), contexto)
    sarif = contexto.opciones.sarif
    return ResultadoDast(
        servicio=servicio.servicio,
        zap_altas=alertas[3],
        zap_medias=alertas[2],
        zap_bajas=alertas[1],
        zap_informativas=alertas[0],
        nuclei=coincidencias,
        zap_sarif=(sarif / f"{servicio.servicio}-zap.sarif").as_posix(),
        nuclei_sarif=(sarif / f"{servicio.servicio}-nuclei.sarif").as_posix(),
    )


# --- El informe --------------------------------------------------------------------------------


def _informe(resumen: ResumenDast) -> str:
    lineas = [
        "# Fase 11: DAST autenticado del sistema generado",
        "",
        f"`{IMAGEN_ZAP.split('@')[0]}` y `{IMAGEN_NUCLEI.split('@')[0]}` atacan cada servicio "
        "directamente, con un token de su cliente de pruebas en Keycloak. Antes de escanear se "
        "comprueba que el servicio acepta el token. Las alertas las decide el Gate 3.",
        "",
        "| Servicio | ZAP altas | ZAP medias | ZAP bajas | Nuclei (crítica/alta/media/baja) |",
        "|---|---|---|---|---|",
    ]
    for s in resumen.servicios:
        n = "/".join(str(s.nuclei.get(v, 0)) for v in SEVERIDADES_DE_NUCLEI)
        lineas.append(f"| {s.servicio} | {s.zap_altas} | {s.zap_medias} | {s.zap_bajas} | {n} |")
    return "\n".join([*lineas, ""])


def _escribir(resumen: ResumenDast, salida: Path) -> None:
    (salida / "resumen.json").write_text(resumen.model_dump_json(indent=2), encoding="utf-8")
    (salida / "informe.md").write_text(_informe(resumen), encoding="utf-8")


def _atacar_todos(servicios: list[ServicioGenerado], contexto: Contexto) -> list[ResultadoDast]:
    """Ataca a los servicios a la vez; tras el primer fallo no empieza con los que faltan."""
    detenido = Event()

    def tarea(servicio: ServicioGenerado) -> ResultadoDast | None:
        if detenido.is_set():
            return None
        try:
            return _atacar(servicio, contexto)
        except BaseException:
            detenido.set()
            raise

    with ThreadPoolExecutor(max_workers=max(1, contexto.opciones.paralelo)) as grupo:
        pendientes = [grupo.submit(tarea, s) for s in servicios]
    for pendiente in pendientes:
        pendiente.result()  # el primer error, en el orden de los servicios
    resultados = [p.result() for p in pendientes]
    return [r for r in resultados if r is not None]


def _elegir(servicios: list[ServicioGenerado], pedidos: tuple[str, ...]) -> list[ServicioGenerado]:
    if not pedidos:
        return servicios
    existentes = [s.servicio for s in servicios]
    faltan = [p for p in pedidos if p not in existentes]
    if faltan:
        raise ErrorIntegracion(
            f"No existe el servicio {', '.join(faltan)}: el sistema tiene {', '.join(existentes)}."
        )
    return [s for s in servicios if s.servicio in pedidos]


def probar_dast(carpeta: Path, opciones: Opciones, ejecutar: Ejecutar | None = None) -> ResumenDast:
    """Ataca cada servicio del sistema levantado con ZAP y Nuclei y escribe los reportes."""
    ejecutar = ejecutar or _ejecutar
    servicios = _elegir(leer_servicios(carpeta), opciones.servicios)
    for servicio in servicios:  # antes de gastar minutos: que no falte ningún contrato
        contrato_de(servicio, opciones.contratos)
    contexto = Contexto(
        carpeta=carpeta,
        red=red_del_sistema(carpeta, ejecutar),
        url_del_token=url_del_token(carpeta),
        clave=clave_de_pruebas(carpeta),
        opciones=opciones,
        ejecutar=ejecutar,
    )
    for destino in (opciones.salida, opciones.sarif):
        destino.mkdir(parents=True, exist_ok=True)
    preparar_plantillas(carpeta, opciones.plantillas, ejecutar)
    resumen = ResumenDast(servicios=_atacar_todos(servicios, contexto))
    _escribir(resumen, opciones.salida)
    return resumen
