"""Salvaguardas del refinamiento: un parche se acepta solo si pasa las cuatro comprobaciones.

    1. Aplica: el diff encaja con el archivo (su contexto y sus líneas quitadas existen).
    2. Compila: `tsc --noEmit` sin errores en la copia parcheada.
    3. Pasa las pruebas: Jest del archivo indicado, sin casos fallidos.
    4. Sin regresiones: tras el parche no aparece ninguna huella SARIF nueva frente a la de antes.

El parche se aplica sobre una copia del servicio; el original no se toca. El primer fallo
rechaza el parche y dice cuál salvaguarda lo paró.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from orchestrator.gates.hallazgos import Hallazgo
from orchestrator.generation.logica import compilar
from orchestrator.generation.pruebas import ResultadoJest, ejecutar_jest
from orchestrator.refinement.refinar import Parche

_CABECERA_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@")


class ErrorDiff(Exception):
    """El diff no encaja con el archivo."""


class Veredicto(BaseModel):
    model_config = ConfigDict(frozen=True)

    aceptado: bool
    salvaguarda: int | None = None
    motivo: str
    # Un rechazo por integridad va a revisión humana: el parche cambia lo que el servicio expone.
    escalar: bool = False

    @staticmethod
    def rechazo(salvaguarda: int, motivo: str, escalar: bool = False) -> Veredicto:
        return Veredicto(aceptado=False, salvaguarda=salvaguarda, motivo=motivo, escalar=escalar)


def _bloques(diff: str) -> list[tuple[list[str], list[str]]]:
    """Por cada hunk, las líneas antes (contexto y quitadas) y después (contexto y añadidas)."""
    bloques: list[tuple[list[str], list[str]]] = []
    antes: list[str] | None = None
    despues: list[str] | None = None
    for linea in diff.rstrip("\r\n").split("\n"):
        if _CABECERA_HUNK.match(linea):
            if antes is not None:
                bloques.append((antes, despues or []))
            antes, despues = [], []
            continue
        if antes is None or linea.startswith(("--- ", "+++ ", "\\")):
            continue
        if linea.startswith("-"):
            antes.append(linea[1:])
        elif linea.startswith("+"):
            despues.append(linea[1:])
        else:
            contenido = linea[1:] if linea.startswith(" ") else linea
            antes.append(contenido)
            despues.append(contenido)
    if antes is not None:
        bloques.append((antes, despues or []))
    return bloques


def aplicar_diff(texto: str, diff: str) -> str:
    """Aplica un diff unificado a un texto. Cada hunk debe encontrarse tal cual, en orden.

    Los archivos de Windows terminan en CRLF: se compara sin el «\\r» final y las líneas nuevas
    conservan el mismo final que el resto del archivo.
    """
    fin = "\r" if "\r\n" in texto else ""
    lineas = texto.split("\n")
    sin_fin = [linea.rstrip("\r") for linea in lineas]
    posicion = 0
    bloques = _bloques(diff)
    if not bloques:
        raise ErrorDiff("el diff no tiene ningún bloque @@")
    for antes, despues in bloques:
        for indice in range(posicion, len(lineas) - len(antes) + 1):
            if sin_fin[indice : indice + len(antes)] == [linea.rstrip("\r") for linea in antes]:
                nuevas = [linea.rstrip("\r") + fin for linea in despues]
                lineas[indice : indice + len(antes)] = nuevas
                sin_fin[indice : indice + len(antes)] = [linea.rstrip("\r") for linea in despues]
                posicion = indice + len(despues)
                break
        else:
            raise ErrorDiff("el contexto del diff no encaja con el archivo")
    return "\n".join(lineas)


def regresiones(antes: list[Hallazgo], despues: list[Hallazgo]) -> list[Hallazgo]:
    """Los hallazgos de después cuya huella no existía antes del parche."""
    conocidas = {hallazgo.huella for hallazgo in antes}
    return [hallazgo for hallazgo in despues if hallazgo.huella not in conocidas]


def validar_parche(
    copia: Path,
    parche: Parche,
    archivo_pruebas: str,
    antes: list[Hallazgo],
    despues: list[Hallazgo],
    compilador: Callable[[Path], list[str]] = compilar,
    ejecutor: Callable[[Path, str], ResultadoJest] = ejecutar_jest,
    endpoints: Callable[[Path], set[str]] | None = None,
) -> Veredicto:
    """Aplica el parche en la copia y lo pasa por las salvaguardas, en orden.

    `endpoints` (opcional) lista los endpoints HTTP de un servicio. Si se pasa, la quinta
    salvaguarda rechaza el parche que quite alguno y lo escala a revisión humana.
    """
    ruta = copia / parche.archivo
    endpoints_antes = endpoints(copia) if endpoints else set()
    try:
        nuevo = aplicar_diff(ruta.read_text(encoding="utf-8"), parche.diff)
    except (OSError, ErrorDiff) as error:
        return Veredicto.rechazo(1, f"no aplica: {error}")
    ruta.write_text(nuevo, encoding="utf-8")

    errores = compilador(copia)
    if errores:
        return Veredicto.rechazo(2, f"tsc: {errores[0]}")

    resultado = ejecutor(copia, archivo_pruebas)
    if resultado.error_de_compilacion:
        return Veredicto.rechazo(3, f"Jest no compila: {resultado.error_de_compilacion}")
    fallidos = sorted(n for n, (estado, _) in resultado.estados.items() if estado != "passed")
    if fallidos:
        return Veredicto.rechazo(3, f"casos de Jest fallidos: {fallidos}")

    nuevos = regresiones(antes, despues)
    if nuevos:
        return Veredicto.rechazo(
            4, f"{len(nuevos)} hallazgo(s) nuevo(s) tras el parche: {nuevos[0].regla_id}"
        )

    if endpoints:
        quitados = sorted(endpoints_antes - endpoints(copia))
        if quitados:
            return Veredicto.rechazo(
                5,
                f"el parche quita {len(quitados)} endpoint(s): {', '.join(quitados)}",
                escalar=True,
            )
    return Veredicto(aceptado=True, motivo="pasa las salvaguardas 1 a 5")
