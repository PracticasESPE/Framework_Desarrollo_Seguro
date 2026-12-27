"""Dónde prueba la fase 6 una corrección antes de ofrecerla: una copia temporal del servicio.

La copia enlaza las dependencias del servicio en lugar de copiarlas. Sobre ella corren tsc, Jest
(las pruebas de `src/`) y el ESLint del framework, con el entorno sin secretos de la fase 3.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import tempfile
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from orchestrator.gates.ejecucion import RAIZ
from orchestrator.generation.logica import ErrorLogica, _ejecutar, preparar
from orchestrator.generation.sistema import enlazar_directorio
from orchestrator.refinement.correcciones import Aviso

log = logging.getLogger(__name__)

Ejecutar = Callable[[list[str], Path, int], subprocess.CompletedProcess]

PLAZO_TSC_S = 300
PLAZO_JEST_S = 600
PLAZO_ESLINT_S = 300
ERROR_DE_ESLINT = 2
SIN_COPIAR = shutil.ignore_patterns("node_modules", "dist", "coverage")


class BancoLocal:
    def __init__(self, copia: Path, raiz: Path, ejecutar: Ejecutar) -> None:
        self.copia = copia
        self.ejecutar = ejecutar
        self._eslint = raiz / "eslint" / "node_modules" / "eslint" / "bin" / "eslint.js"
        self._config = raiz / "eslint" / "eslint.config.mjs"

    def problemas_previos(self) -> list[str]:
        if not self._eslint.is_file():
            return ["Falta el ESLint del framework: pasa una vez el Gate 1, que lo instala"]
        try:
            if self._errores_tsc():
                return ["El servicio ya no compilaba antes de tocarlo: revísalo a mano"]
            if self._jest().returncode != 0:
                return ["Las pruebas del servicio ya fallaban antes de tocarlo: revísalo a mano"]
        except ErrorLogica as error:
            log.warning("Fase 6: no se pudo comprobar %s: %s", self.copia.name, error)
            return ["No se pudieron ejecutar tsc ni Jest en este servicio: comprueba Node.js"]
        return []

    def probar(self, archivo: str, contenido: str, por_corregir: list[Aviso]) -> list[str]:
        destino = self.copia / archivo
        original = destino.read_bytes()
        try:
            antes = self._avisos(archivo)
            destino.write_text(contenido, encoding="utf-8")
            if errores := self._errores_tsc():
                return ["no compila: " + " | ".join(errores[:5])]
            jest = self._jest()
            if jest.returncode != 0:
                return ["fallan las pruebas del servicio: " + _casos_fallidos(jest)]
            return _problemas_de_eslint(antes, self._avisos(archivo), por_corregir)
        except ErrorLogica as error:
            log.warning("Fase 6: no se pudo probar %s: %s", archivo, error)
            return ["no se pudo comprobar la propuesta con tsc, Jest y ESLint"]
        finally:
            destino.write_bytes(original)

    def _errores_tsc(self) -> list[str]:
        orden = ["node", "node_modules/typescript/bin/tsc", "--noEmit", "--pretty", "false"]
        proceso = self.ejecutar(orden, self.copia, PLAZO_TSC_S)
        if proceso.returncode == 0:
            return []
        lineas = (proceso.stdout + proceso.stderr).splitlines()
        errores = [linea.strip() for linea in lineas if ": error " in linea]
        if not errores:
            raise ErrorLogica(f"tsc terminó con el código {proceso.returncode} sin decir por qué")
        return errores

    def _jest(self) -> subprocess.CompletedProcess:
        # Se llama con node y no con npx: en Windows, npx pasa por cmd.exe.
        orden = ["node", "node_modules/jest/bin/jest.js", "--ci", "--runInBand", "src/"]
        return self.ejecutar(orden, self.copia, PLAZO_JEST_S)

    def _avisos(self, archivo: str) -> tuple[Counter[Aviso], Counter[Aviso]]:
        """Lo que dice ESLint del archivo: (todos los avisos, solo los errores)."""
        orden = ["node", str(self._eslint), "--config", str(self._config), "--format", "json"]
        proceso = self.ejecutar([*orden, archivo], self.copia, PLAZO_ESLINT_S)
        if proceso.returncode >= ERROR_DE_ESLINT:
            raise ErrorLogica(f"ESLint no pudo revisar {archivo}: {proceso.stderr[-300:]}")
        try:
            mensajes = [m for f in json.loads(proceso.stdout) for m in f["messages"]]
        except (ValueError, KeyError, TypeError) as error:
            raise ErrorLogica(f"ESLint no devolvió su informe: {error}") from error
        todos = Counter((m.get("ruleId") or "", m["message"]) for m in mensajes)
        errores = Counter(
            (m.get("ruleId") or "", m["message"]) for m in mensajes if m["severity"] == 2
        )
        return todos, errores


def _problemas_de_eslint(
    antes: tuple[Counter[Aviso], Counter[Aviso]],
    despues: tuple[Counter[Aviso], Counter[Aviso]],
    por_corregir: list[Aviso],
) -> list[str]:
    for aviso in por_corregir:
        if despues[0][aviso]:
            return [f"ESLint sigue avisando: {aviso[1]}"]
    for regla, mensaje in despues[1] - antes[1]:
        return [f"ESLint encuentra un error nuevo ({regla}): {mensaje}"]
    return []


def _casos_fallidos(proceso: subprocess.CompletedProcess) -> str:
    lineas = (proceso.stderr + proceso.stdout).splitlines()
    casos = [linea.strip() for linea in lineas if "●" in linea]
    return " | ".join(casos[:3]) or "Jest terminó con error"


class BancoSinDependencias:
    """Un servicio en el que no se puede probar nada: lo suyo queda para revisar a mano."""

    def problemas_previos(self) -> list[str]:
        return [
            "No se pudieron instalar las dependencias de este servicio: comprueba Node.js y la red"
        ]

    def probar(self, archivo: str, contenido: str, por_corregir: list[Aviso]) -> list[str]:
        return self.problemas_previos()


@contextmanager
def abrir_banco(
    servicio: Path, raiz: Path = RAIZ, ejecutar: Ejecutar = _ejecutar
) -> Iterator[BancoLocal | BancoSinDependencias]:
    """Copia `servicio` a una carpeta temporal, con sus node_modules enlazados."""
    try:
        preparar(servicio)
    except ErrorLogica as error:
        log.warning("Fase 6: no se pudo preparar %s: %s", servicio.name, error)
        yield BancoSinDependencias()
        return
    with tempfile.TemporaryDirectory(prefix="fase6-") as temporal:
        copia = Path(temporal) / servicio.name
        shutil.copytree(servicio, copia, ignore=SIN_COPIAR)
        enlace = copia / "node_modules"
        enlazar_directorio(enlace, (servicio / "node_modules").resolve())
        try:
            yield BancoLocal(copia, raiz, ejecutar)
        finally:
            _quitar_enlace(enlace)


def _quitar_enlace(enlace: Path) -> None:
    """Quita el enlace antes de borrar la copia, para no tocar nunca lo enlazado."""
    if enlace.is_symlink():
        enlace.unlink()
    else:
        enlace.rmdir()
