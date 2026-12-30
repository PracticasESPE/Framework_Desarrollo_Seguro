"""Convierte el HTML del informe a PDF con WeasyPrint."""

from __future__ import annotations

from pathlib import Path


class ErrorPdf(Exception):
    """WeasyPrint no se puede usar en este equipo."""


def generar_pdf(html: str, destino: Path) -> Path:
    try:
        from weasyprint import HTML
        from weasyprint.urls import URLFetcher
    except (ImportError, OSError) as error:
        # En Windows y macOS faltan las librerías de Pango; en la imagen del motor ya vienen.
        raise ErrorPdf(
            "WeasyPrint necesita las librerías de Pango. Genera el PDF con la imagen del motor "
            "(docker compose) o instala Pango en el equipo"
        ) from error
    destino.parent.mkdir(parents=True, exist_ok=True)
    # Sin protocolos permitidos: un texto del documento no puede provocar una petición ni leer un
    # archivo del equipo. El informe no usa recursos externos.
    HTML(string=html, url_fetcher=URLFetcher(allowed_protocols=())).write_pdf(destino)
    return destino
