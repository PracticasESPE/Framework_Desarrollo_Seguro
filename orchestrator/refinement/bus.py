"""Bus de eventos del refinamiento: publica cada cambio de estado en RabbitMQ.

Se usa la API de gestión de RabbitMQ (HTTP, con httpx, que ya es dependencia del proyecto), así
no hace falta añadir un cliente AMQP. Los mensajes van a la cola `refinamiento.eventos` por el
intercambio por defecto (amq.default), que enruta por nombre de cola.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

COLA_POR_DEFECTO = "refinamiento.eventos"


class ErrorBus(Exception):
    """RabbitMQ no aceptó el evento."""


class BusEventos:
    def __init__(
        self,
        url: str = "http://127.0.0.1:15672",
        usuario: str = "guest",
        clave: str = "guest",
        cola: str = COLA_POR_DEFECTO,
        transporte: httpx.BaseTransport | None = None,
    ) -> None:
        self.cola = cola
        self._cliente = httpx.Client(
            base_url=url,
            auth=(usuario, clave),
            timeout=10.0,
            transport=transporte,
        )
        self._vhost = quote("/", safe="")

    def declarar_cola(self) -> None:
        respuesta = self._cliente.put(
            f"/api/queues/{self._vhost}/{quote(self.cola, safe='')}",
            json={"durable": True, "auto_delete": False},
        )
        if respuesta.status_code not in (201, 204):
            raise ErrorBus(f"no se pudo declarar la cola: HTTP {respuesta.status_code}")

    def publicar(self, tipo: str, datos: dict) -> None:
        evento = {
            "tipo": tipo,
            "fecha": datetime.now(UTC).isoformat(),
            "datos": datos,
        }
        respuesta = self._cliente.post(
            f"/api/exchanges/{self._vhost}/amq.default/publish",
            json={
                "properties": {"content_type": "application/json"},
                "routing_key": self.cola,
                "payload": json.dumps(evento, ensure_ascii=False),
                "payload_encoding": "string",
            },
        )
        if respuesta.status_code != 200 or not respuesta.json().get("routed"):
            raise ErrorBus(f"RabbitMQ no encaminó el evento: HTTP {respuesta.status_code}")

    def cerrar(self) -> None:
        self._cliente.close()
