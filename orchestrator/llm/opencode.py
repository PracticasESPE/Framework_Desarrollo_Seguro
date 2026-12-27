"""Usa los modelos de OpenCode a través de su CLI oficial."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from orchestrator.llm.base import (
    ErrorProveedorLLM,
    ErrorSalidaEstructurada,
    Nivel,
    ProveedorBase,
    T,
    error_de_limite,
)


def _como_texto(salida: str | bytes | None) -> str:
    """El stderr parcial de un tiempo agotado llega como texto o como bytes según el sistema."""
    if isinstance(salida, bytes):
        return salida.decode("utf-8", errors="replace")
    return salida or ""


MODELO_PREDETERMINADO = "opencode/deepseek-v4.1-flash-free"
TIEMPO_MAXIMO = 90
VARIABLES_SISTEMA = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "USERPROFILE", "HOME"}


class ProveedorOpenCode(ProveedorBase):
    nombre = "opencode"

    def __init__(
        self,
        ejecutable: str,
        modelos: dict[Nivel, str] | None = None,
        max_intentos: int = 3,
    ) -> None:
        super().__init__(
            modelos or {"rapido": MODELO_PREDETERMINADO, "razonamiento": MODELO_PREDETERMINADO},
            max_intentos,
        )
        self.ejecutable = ejecutable

    def generar_estructurado(
        self, prompt: str, esquema: type[T], nivel: Nivel = "rapido", sistema: str | None = None
    ) -> T:
        try:
            return super().generar_estructurado(prompt, esquema, nivel, sistema)
        except ErrorSalidaEstructurada as error:
            # Este CLI entrega texto libre. Si se agotan los reintentos, se ofrece el siguiente
            # respaldo sin cambiar el manejo de esquemas para los adaptadores nativos.
            raise ErrorProveedorLLM(str(error)) from error

    def _invocar(self, prompt: str, esquema: type[T], modelo: str, sistema: str | None) -> str:
        instruccion = (
            f"{sistema or ''}\nDevuelve solo un objeto JSON que cumpla este esquema. "
            f"No uses herramientas ni marques el JSON como código.\n"
            f"{json.dumps(esquema.model_json_schema(), ensure_ascii=False)}\n\n{prompt}"
        )
        with TemporaryDirectory(prefix="framework-opencode-") as carpeta:
            entorno = {k: v for k, v in os.environ.items() if k.upper() in VARIABLES_SISTEMA}
            entorno.update(
                XDG_CONFIG_HOME=carpeta,
                XDG_DATA_HOME=carpeta,
                XDG_STATE_HOME=carpeta,
                XDG_CACHE_HOME=carpeta,
                OPENCODE_DISABLE_PROJECT_CONFIG="true",
                OPENCODE_CONFIG_CONTENT=json.dumps(
                    {"permission": {"*": "deny"}, "autoupdate": False, "share": "disabled"}
                ),
            )
            try:
                proceso = subprocess.run(
                    [
                        self.ejecutable,
                        "run",
                        "--pure",
                        "--format",
                        "json",
                        "--print-logs",
                        "--log-level",
                        "ERROR",
                        "--model",
                        modelo,
                        "--title",
                        "Framework",
                    ],
                    input=instruccion,
                    capture_output=True,
                    cwd=carpeta,
                    env=entorno,
                    encoding="utf-8",
                    errors="replace",
                    timeout=TIEMPO_MAXIMO,
                    check=False,
                )
            except subprocess.TimeoutExpired as error:
                salida_error = _como_texto(error.stderr)
                if "free usage limit reached" in salida_error.lower():
                    raise error_de_limite(self.nombre, salida_error, None) from error
                raise ErrorProveedorLLM("opencode: se agotó el tiempo de respuesta") from error
            except OSError as error:
                raise ErrorProveedorLLM("opencode: no se pudo iniciar el CLI") from error

        partes: list[str] = []
        entrada = salida = 0
        for linea in proceso.stdout.splitlines():
            try:
                evento = json.loads(linea)
            except ValueError:
                continue
            if not isinstance(evento, dict):
                continue
            tipo = evento.get("type")
            if tipo == "error":
                detalle = json.dumps(evento.get("error"))
                if re.search(r"\b429\b|rate.?limit|free usage limit reached", detalle, re.I):
                    raise error_de_limite(self.nombre, detalle, None)
                raise ErrorProveedorLLM("opencode: el CLI devolvió un error del proveedor")
            parte = evento.get("part") or {}
            if tipo == "text" and isinstance(parte.get("text"), str):
                partes.append(parte["text"])
            if tipo == "step_finish":
                tokens = parte.get("tokens") or {}
                entrada += tokens.get("input") or 0
                salida += tokens.get("output") or 0
        if proceso.returncode or not partes:
            if "free usage limit reached" in proceso.stderr.lower():
                raise error_de_limite(self.nombre, proceso.stderr, None)
            raise ErrorProveedorLLM("opencode: el CLI terminó sin una respuesta")
        self._anotar_uso(entrada, salida)
        respuesta = "".join(partes).strip()
        bloque = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", respuesta, re.DOTALL | re.IGNORECASE)
        return bloque[1] if bloque else respuesta


def localizar_opencode(configurado: str | None = None) -> str | None:
    encontrado = shutil.which(configurado or "opencode")
    if encontrado is None:
        return None
    ruta = Path(encontrado).absolute()
    # npm instala un shim .cmd en Windows. Se invoca el binario directamente, sin shell.
    if os.name == "nt" and ruta.suffix.lower() != ".exe":
        binario = ruta.parent / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
        return str(binario) if binario.is_file() else None
    return str(ruta)
