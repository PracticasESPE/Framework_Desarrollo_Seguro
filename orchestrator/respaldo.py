"""Respaldo del proyecto (#106): repositorio, base Neo4j, volúmenes de Docker e imágenes.

Cada respaldo es una carpeta con sus archivos, un MANIFIESTO.json con el SHA-256 de cada uno y un
LEEME.md con cómo restaurarlos. Lo que se guarda:

- repositorio.bundle: todo el historial de git (`git clone repositorio.bundle` lo restaura).
- neo4j.dump: la base de conocimiento y la trazabilidad. Neo4j Community solo vuelca con la base
  apagada: se detiene el contenedor, se vuelca con neo4j-admin y se vuelve a encender, también si
  el volcado falla.
- salida.tar.gz y datos.tar.gz: los documentos y resultados, y las cuentas del panel (sin
  node_modules ni .dependencias, que `npm ci` reconstruye).
- imagenes.tar (solo con --con-imagenes): las imágenes del Compose que hay en este equipo.

El `.env` no se copia: lleva las claves de los proveedores y las contraseñas, y se guarda aparte.
Un respaldo es de confianza solo si se probó restaurarlo: docs/respaldo.md cuenta cómo se hizo.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

ESPERA_S = 60 * 60  # `docker save` de unas imágenes de varios GB tarda minutos
ARCHIVO_MANIFIESTO = "MANIFIESTO.json"
VOLUMENES = ("salida", "datos")  # montados en el servicio `api` como /app/salida y /app/datos
SERVICIO_NEO4J = "neo4j"
SERVICIO_API = "api"
NO_SE_GUARDA = ("--exclude=node_modules", "--exclude=.dependencias")

Ejecutar = Callable[[list[str], Path], subprocess.CompletedProcess]


class ErrorRespaldo(Exception):
    pass


@dataclass(frozen=True)
class Opciones:
    destino: Path = Path("respaldo")
    con_imagenes: bool = False


class ResultadoRespaldo(BaseModel):
    carpeta: Path
    archivos: list[str]


def _ejecutar(orden: list[str], carpeta: Path) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            orden,
            cwd=carpeta,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=ESPERA_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ErrorRespaldo(f"no se pudo ejecutar {orden[0]}: {error}") from error


def _salida(paso: str, resultado: subprocess.CompletedProcess) -> str:
    if resultado.returncode != 0:
        motivo = (resultado.stderr or resultado.stdout or "").strip()[-400:]
        raise ErrorRespaldo(f"{paso}: {motivo}")
    return resultado.stdout.strip()


def _sha256(archivo: Path) -> str:
    resumen = hashlib.sha256()
    with archivo.open("rb") as lectura:
        for bloque in iter(lambda: lectura.read(1024 * 1024), b""):
            resumen.update(bloque)
    return resumen.hexdigest()


# --- Cada parte del respaldo ---------------------------------------------------------------------


def _repositorio(raiz: Path, carpeta: Path, ejecutar: Ejecutar) -> None:
    orden = ["git", "bundle", "create", str(carpeta / "repositorio.bundle"), "--all"]
    _salida("repositorio", ejecutar(orden, raiz))


def _neo4j(raiz: Path, carpeta: Path, ejecutar: Ejecutar) -> None:
    """Apaga Neo4j, vuelca su base y lo vuelve a encender pase lo que pase."""
    compose = ["docker", "compose"]
    _salida("neo4j (detener)", ejecutar([*compose, "stop", SERVICIO_NEO4J], raiz))
    try:
        volcar = [*compose, "run", "--rm", "--no-deps", "-v", f"{carpeta.as_posix()}:/respaldo"]
        volcar += ["--entrypoint", "neo4j-admin", SERVICIO_NEO4J, "database", "dump", "neo4j"]
        volcar += ["--to-path=/respaldo", "--overwrite-destination"]
        _salida("neo4j (volcado)", ejecutar(volcar, raiz))
    finally:
        encendido = ejecutar([*compose, "start", SERVICIO_NEO4J], raiz)
    _salida("neo4j (volver a encender; el volcado sí quedó)", encendido)


def _volumen(raiz: Path, carpeta: Path, nombre: str, ejecutar: Ejecutar) -> None:
    orden = [
        "docker",
        "compose",
        "run",
        "--rm",
        "--no-deps",
        "-v",
        f"{carpeta.as_posix()}:/respaldo",
    ]
    orden += [
        "--entrypoint",
        "tar",
        SERVICIO_API,
        "czf",
        f"/respaldo/{nombre}.tar.gz",
        *NO_SE_GUARDA,
    ]
    orden += ["-C", f"/app/{nombre}", "."]
    _salida(f"volumen {nombre}", ejecutar(orden, raiz))


def _imagenes(raiz: Path, carpeta: Path, ejecutar: Ejecutar) -> tuple[list[str], list[str]]:
    """Guarda las imágenes del Compose que existen aquí; devuelve (guardadas, ausentes)."""
    nombres = _salida("imágenes", ejecutar(["docker", "compose", "config", "--images"], raiz))
    todas = sorted(set(nombres.split()))
    presentes = [i for i in todas if _existe(i, raiz, ejecutar)]
    if presentes:
        guardar = ["docker", "save", "-o", str(carpeta / "imagenes.tar"), *presentes]
        _salida("imágenes (guardar)", ejecutar(guardar, raiz))
    return presentes, [i for i in todas if i not in presentes]


def _existe(imagen: str, raiz: Path, ejecutar: Ejecutar) -> bool:
    resultado = ejecutar(["docker", "image", "inspect", imagen], raiz)
    return resultado.returncode == 0 and bool(resultado.stdout.strip())


# --- Manifiesto y guía de restauración -----------------------------------------------------------


def _leeme(manifiesto: dict) -> str:
    aviso = ""
    if manifiesto["cambios_sin_commit"]:
        aviso = (
            "\n> **Había cambios sin commit** al hacer este respaldo: `repositorio.bundle` solo "
            "lleva lo que estaba en commits.\n"
        )
    return f"""# Respaldo del {manifiesto["fecha"]}

Commit `{manifiesto["commit"]}` de la rama `{manifiesto["rama"]}`.{aviso}

## Comprobar que no se alteró

```powershell
framework respaldo verificar <esta carpeta>
```

## Restaurar

Desde la raíz del proyecto, en PowerShell. En los comandos, `<carpeta>` es la ruta de este respaldo.

**Repositorio**

```powershell
git clone repositorio.bundle framework-restaurado
```

**Neo4j** (primero `docker compose stop neo4j`)

```powershell
docker compose run --rm --no-deps -v "<carpeta>:/respaldo:ro" `
  --entrypoint neo4j-admin neo4j database load neo4j `
  --from-path=/respaldo --overwrite-destination
docker compose start neo4j
```

**Documentos y cuentas del panel** (lo mismo con `datos.tar.gz` y `/app/datos`)

```powershell
docker compose run --rm --no-deps -v "<carpeta>:/respaldo:ro" `
  --entrypoint tar api xzf /respaldo/salida.tar.gz -C /app/salida
```

**Imágenes** (si hay `imagenes.tar`)

```powershell
docker load -i imagenes.tar
```

## Lo que no está aquí, y lo que sí hay que cuidar

El `.env` **del proyecto** (claves de los proveedores de LLM y contraseñas) no se copia a propósito:
guárdalo en un gestor de contraseñas.

Cuidado con lo que sí se copió: `salida.tar.gz` lleva los documentos de los clientes y el `.env`
de cada sistema generado (las contraseñas de sus bases y de Keycloak, que hacen falta para
restaurarlo), y `datos.tar.gz` lleva las cuentas del panel. No los subas a GitHub ni los compartas.
"""


def _escribir_manifiesto(carpeta: Path, datos: dict) -> list[str]:
    nombres = sorted(a.name for a in carpeta.iterdir() if a.is_file())
    datos["archivos"] = {
        n: {"sha256": _sha256(carpeta / n), "bytes": (carpeta / n).stat().st_size} for n in nombres
    }
    (carpeta / ARCHIVO_MANIFIESTO).write_text(json.dumps(datos, indent=2), encoding="utf-8")
    return [*nombres, ARCHIVO_MANIFIESTO]


# --- Crear y verificar ---------------------------------------------------------------------------


def crear_respaldo(
    raiz: Path,
    opciones: Opciones,
    ejecutar: Ejecutar = _ejecutar,
    ahora: Callable[[], datetime] = datetime.now,
) -> ResultadoRespaldo:
    commit = _salida("repositorio", ejecutar(["git", "rev-parse", "HEAD"], raiz))
    rama = _salida("repositorio", ejecutar(["git", "rev-parse", "--abbrev-ref", "HEAD"], raiz))
    sucio = bool(_salida("repositorio", ejecutar(["git", "status", "--porcelain"], raiz)))
    momento = ahora()
    carpeta = opciones.destino / f"respaldo-{momento:%Y%m%d-%H%M}-{commit[:7]}"
    if carpeta.exists():
        raise ErrorRespaldo(f"El respaldo {carpeta} ya existe: no se pisa.")
    carpeta.mkdir(parents=True)
    carpeta = carpeta.resolve()
    _repositorio(raiz, carpeta, ejecutar)
    _neo4j(raiz, carpeta, ejecutar)
    for nombre in VOLUMENES:
        _volumen(raiz, carpeta, nombre, ejecutar)
    guardadas, ausentes = _imagenes(raiz, carpeta, ejecutar) if opciones.con_imagenes else ([], [])
    manifiesto = {
        "version": 1,
        "fecha": momento.isoformat(timespec="seconds"),
        "commit": commit,
        "rama": rama,
        "cambios_sin_commit": sucio,
        "imagenes": guardadas,
        "imagenes_ausentes": ausentes,
    }
    (carpeta / "LEEME.md").write_text(_leeme(manifiesto), encoding="utf-8")
    return ResultadoRespaldo(carpeta=carpeta, archivos=_escribir_manifiesto(carpeta, manifiesto))


def verificar_respaldo(carpeta: Path) -> list[str]:
    """Los problemas de un respaldo: archivos que faltan o que ya no coinciden con su SHA-256."""
    archivo = carpeta / ARCHIVO_MANIFIESTO
    if not archivo.is_file():
        raise ErrorRespaldo(f"Falta {ARCHIVO_MANIFIESTO} en {carpeta}: no es un respaldo.")
    archivos = json.loads(archivo.read_text(encoding="utf-8"))["archivos"]
    problemas = []
    for nombre, esperado in archivos.items():
        if not (carpeta / nombre).is_file():
            problemas.append(f"{nombre}: falta")
        elif _sha256(carpeta / nombre) != esperado["sha256"]:
            problemas.append(f"{nombre}: no coincide el SHA-256")
    return problemas
