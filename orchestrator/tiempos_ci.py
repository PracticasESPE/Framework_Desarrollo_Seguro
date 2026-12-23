"""Duración por fase de un job de GitHub Actions (#104).

El job ya nombra sus pasos «Fase N: ...», y la API de GitHub informa cuándo empezó y terminó cada
uno: no hace falta envolver los comandos con un cronómetro. Este módulo suma los pasos de cada
fase y escribe la tabla en Markdown, para el resumen del job:

    gh api repos/<repo>/actions/jobs/<id> | python -m orchestrator.tiempos_ci

(la tabla sale por la salida estándar: en el workflow se agrega a $GITHUB_STEP_SUMMARY).
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from typing import Any

# «Fase 7: Sistema levantado»; las decisiones de OPA de cada gate cuentan en la fase de su gate.
_FASE = re.compile(r"^Fase (\d+)\b")
_GATE = re.compile(r"^Decisión OPA: Gate (\d)\b")
_FASE_DEL_GATE = {1: 4, 2: 8, 3: 11}
_OTROS = "Preparación y comprobaciones"
_RESULTADO = {
    "success": "éxito",
    "failure": "falló",
    "cancelled": "cancelado",
    "skipped": "omitida",
}


def duracion_texto(segundos: float) -> str:
    minutos, resto = divmod(round(segundos), 60)
    if minutos == 0:
        return f"{resto} s"
    return f"{minutos} min" if resto == 0 else f"{minutos} min {resto} s"


def _hora(texto: str) -> datetime:
    return datetime.fromisoformat(texto.replace("Z", "+00:00"))


def _segundos(paso: dict[str, Any]) -> float:
    return (_hora(paso["completed_at"]) - _hora(paso["started_at"])).total_seconds()


def _fase_de(nombre: str) -> int | None:
    if coincide := _FASE.match(nombre):
        return int(coincide.group(1))
    if coincide := _GATE.match(nombre):
        return _FASE_DEL_GATE.get(int(coincide.group(1)))
    return None


def _resultado(conclusiones: list[str]) -> str:
    """Un paso fallido hace fallar la fase; si todos se omitieron, la fase se omitió."""
    for peor in ("failure", "cancelled"):
        if peor in conclusiones:
            return _RESULTADO[peor]
    if all(c == "skipped" for c in conclusiones):
        return _RESULTADO["skipped"]
    return _RESULTADO["success"]


def tabla_de_fases(pasos: list[dict[str, Any]]) -> str:
    """La tabla Markdown de duración por fase, o vacío si no hay ningún paso terminado."""
    terminados = [p for p in pasos if p.get("started_at") and p.get("completed_at")]
    if not terminados:
        return ""
    segundos: dict[int | None, float] = defaultdict(float)
    conclusiones: dict[int | None, list[str]] = defaultdict(list)
    for paso in terminados:
        fase = _fase_de(paso["name"])
        segundos[fase] += _segundos(paso)
        conclusiones[fase].append(paso.get("conclusion") or "success")
    filas = ["| Fase | Duración | Resultado |", "|---|---|---|"]
    for fase in sorted(f for f in segundos if f is not None):
        resultado = _resultado(conclusiones[fase])
        filas.append(f"| Fase {fase} | {duracion_texto(segundos[fase])} | {resultado} |")
    if None in segundos:
        filas.append(f"| {_OTROS} | {duracion_texto(segundos[None])} | |")
    filas.append(f"| **Total** | **{duracion_texto(sum(segundos.values()))}** | |")
    return "\n".join(filas)


def main() -> None:
    try:
        job = json.load(sys.stdin)
        tabla = tabla_de_fases(job["steps"])
    except (ValueError, KeyError, TypeError) as error:
        print(f"No se pudo leer el job de GitHub: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(f"### Duración por fase\n\n{tabla}" if tabla else "Sin pasos terminados que medir.")


if __name__ == "__main__":
    main()
