"""Genera el HTML del informe de evidencia a partir de la plantilla Jinja2."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from orchestrator.report.datos import Informe

PLANTILLAS = Path(__file__).parent / "plantillas"
PLANTILLA = "informe_evidencia.html.j2"


def renderizar_informe(informe: Informe, fecha: datetime | None = None) -> str:
    """Devuelve el HTML del informe. Escapa todos los valores (autoescape activo)."""
    entorno = Environment(
        loader=FileSystemLoader(PLANTILLAS),
        autoescape=select_autoescape(enabled_extensions=("html", "j2")),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    momento = fecha or datetime.now()
    plantilla = entorno.get_template(PLANTILLA)
    return plantilla.render(informe=informe, fecha=momento.strftime("%d/%m/%Y %H:%M"))


def generar_informe(informe: Informe, destino: Path) -> Path:
    """Escribe el informe en `destino` (crea la carpeta si no existe)."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(renderizar_informe(informe), encoding="utf-8")
    return destino
