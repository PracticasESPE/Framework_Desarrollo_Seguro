"""Hook de zap-api-scan.py para la calibración (#115): pone una cabecera Authorization fija.

Los objetivos de la calibración (VAmPI y crAPI) entregan tokens que duran lo que dura el escaneo,
así que, a diferencia de dast/zap-hook.py (Keycloak, 5 minutos), no hace falta renovar nada. El
token llega por el entorno, nunca por la línea de comandos: ZAP_ACCESS_TOKEN y ZAP_SITIO
(servidor:puerto del objetivo en la red de Docker).

La regla vale para el servidor con o sin puerto en la URL: ZAP quita el 80 de las direcciones
http, y sin esto la cabecera no se pondría en crAPI.
"""

import os
import re


def zap_started(zap, target) -> None:
    servidor = os.environ["ZAP_SITIO"].split(":")[0]
    zap.replacer.add_rule(
        description="token",
        enabled="true",
        matchtype="REQ_HEADER",
        matchregex="false",
        matchstring="Authorization",
        replacement=f"Bearer {os.environ['ZAP_ACCESS_TOKEN']}",
        initiators="",
        url=f"^https?://{re.escape(servidor)}(:[0-9]+)?/.*",
    )
