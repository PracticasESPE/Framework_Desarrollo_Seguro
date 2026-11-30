"""Adaptador de DeepSeek sobre su API compatible con OpenAI.

Es de pago: no hay cuota gratuita, y sin saldo la API responde 402. Por eso entra al final de la
cadena de respaldo, después de los proveedores gratuitos.

A diferencia de Groq y OpenRouter, DeepSeek no admite salida con esquema JSON (`json_schema`),
solo `json_object`: garantiza que la respuesta sea JSON, pero no que cumpla el esquema. Por eso el
esquema va en el prompt de sistema (la API exige que el prompt mencione «JSON») y la respuesta se
valida con pydantic, con los mismos reintentos de siempre.

Los modelos de DeepSeek razonan por defecto y ese razonamiento cuenta como salida, así que el
límite de tokens es alto, como en los demás adaptadores. No se envía `temperature`: con el
razonamiento activado no tiene efecto.
"""

import json
from typing import Any

import openai

from orchestrator.llm.base import (
    ErrorLimiteLLM,
    ErrorProveedorLLM,
    Nivel,
    ProveedorBase,
    T,
    error_de_limite,
)

URL_BASE = "https://api.deepseek.com"

MODELOS_POR_DEFECTO: dict[Nivel, str] = {
    "rapido": "deepseek-flash",
    "razonamiento": "deepseek-v4-pro",
}
MAX_TOKENS_SALIDA = 16384
# HTTP 402 de DeepSeek: la cuenta no tiene saldo.
ESTADO_SIN_SALDO = 402


class ProveedorDeepSeek(ProveedorBase):
    nombre = "deepseek"

    def __init__(
        self,
        api_key: str | None = None,
        modelos: dict[Nivel, str] | None = None,
        max_intentos: int = 3,
        url_base: str = URL_BASE,
        cliente: Any | None = None,
    ) -> None:
        super().__init__(modelos or dict(MODELOS_POR_DEFECTO), max_intentos)
        self._cliente = cliente or openai.OpenAI(api_key=api_key, base_url=url_base)

    def _invocar(self, prompt: str, esquema: type[T], modelo: str, sistema: str | None) -> T | str:
        instruccion = (
            "Responde únicamente con un objeto JSON válido que cumpla este esquema JSON, sin "
            "texto adicional ni bloques de código:\n"
            + json.dumps(esquema.model_json_schema(), ensure_ascii=False)
        )
        mensajes = [
            {
                "role": "system",
                "content": f"{sistema}\n\n{instruccion}" if sistema else instruccion,
            },
            {"role": "user", "content": prompt},
        ]

        try:
            respuesta = self._cliente.chat.completions.create(
                model=modelo,
                messages=mensajes,
                max_tokens=MAX_TOKENS_SALIDA,
                response_format={"type": "json_object"},
            )
        except openai.RateLimitError as error:
            raise error_de_limite(
                "deepseek", error.message, error.response.headers.get("retry-after")
            ) from error
        except openai.AuthenticationError as error:
            raise ErrorProveedorLLM(
                "deepseek: la clave DEEPSEEK_API_KEY no es válida (401)"
            ) from error
        except openai.APIStatusError as error:
            if error.status_code == ESTADO_SIN_SALDO:
                # Como una cuota diaria: se aparta un buen rato en lugar de fallar en cada sección.
                raise ErrorLimiteLLM(
                    "deepseek: sin saldo (402): cuota agotada hasta recargar la cuenta",
                    diario=True,
                ) from error
            raise ErrorProveedorLLM(
                f"deepseek: error {error.status_code} de la API: {error.message}"
            ) from error
        except openai.APIConnectionError as error:
            raise ErrorProveedorLLM("deepseek: no se pudo conectar con la API") from error

        uso = getattr(respuesta, "usage", None)
        self._anotar_uso(
            getattr(uso, "prompt_tokens", None), getattr(uso, "completion_tokens", None)
        )
        contenido = respuesta.choices[0].message.content if respuesta.choices else None
        if not contenido:
            raise ErrorProveedorLLM("deepseek: la respuesta llegó vacía")
        return contenido
