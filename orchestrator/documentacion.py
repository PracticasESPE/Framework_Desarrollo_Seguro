"""Documentación interactiva (Swagger UI) de la API, solo para operadores con sesión.

FastAPI la sirve por defecto sin sesión y cargando Swagger desde una CDN sin versión fija ni
huella. Aquí se exige la sesión, se fija la versión y cada recurso externo lleva su huella
(SRI), de modo que una CDN alterada no ejecuta código en el navegador del operador.
"""

import base64
import hashlib
import re

from fastapi import APIRouter, Depends, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse

from orchestrator.acceso import exigir_operador

SWAGGER_VERSION = "5.36.0"
CDN = f"https://cdn.jsdelivr.net/npm/swagger-ui-dist@{SWAGGER_VERSION}"
# Se calcularon al fijar la versión; si se actualiza SWAGGER_VERSION hay que recalcularlas.
HUELLAS = {
    "swagger-ui-bundle.js": (
        "sha384-fUpRgC19yPykTqzdrUbdAg8NTiu16NEKf9U12J+IJWCg8/1mEI8f2+PEIz60Wyd+"
    ),
    "swagger-ui.css": "sha384-z/AtSaOHGn5MJ5auAHXUypohywlIWLBZo1jeGmhdpVIbCnFhxAH92cwdV41oyINc",
}
RUTA_DOCUMENTACION = "/docs"
RUTA_ESQUEMA = "/openapi.json"

router = APIRouter(dependencies=[Depends(exigir_operador)])


def _con_huellas(html: str) -> str:
    for recurso, huella in HUELLAS.items():
        url = f"{CDN}/{recurso}"
        html = html.replace(f'"{url}"', f'"{url}" integrity="{huella}" crossorigin="anonymous"')
    return html


def _pagina() -> str:
    pagina = get_swagger_ui_html(
        openapi_url=RUTA_ESQUEMA,
        title="Framework de desarrollo seguro: API",
        swagger_js_url=f"{CDN}/swagger-ui-bundle.js",
        swagger_css_url=f"{CDN}/swagger-ui.css",
        swagger_favicon_url="data:,",
        oauth2_redirect_url=None,
    )
    return _con_huellas(pagina.body.decode())


PAGINA = _pagina()


def _huella_del_script_en_linea(html: str) -> str:
    (codigo,) = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
    return "sha256-" + base64.b64encode(hashlib.sha256(codigo.encode()).digest()).decode()


POLITICA_DE_DOCUMENTACION = (
    "default-src 'none'; "
    f"script-src https://cdn.jsdelivr.net '{_huella_del_script_en_linea(PAGINA)}'; "
    "style-src https://cdn.jsdelivr.net 'unsafe-inline'; "
    "img-src data: https://cdn.jsdelivr.net; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


@router.get(RUTA_DOCUMENTACION, include_in_schema=False)
def documentacion() -> HTMLResponse:
    return HTMLResponse(PAGINA)


@router.get(RUTA_ESQUEMA, include_in_schema=False)
def esquema_openapi(request: Request) -> JSONResponse:
    return JSONResponse(request.app.openapi())
