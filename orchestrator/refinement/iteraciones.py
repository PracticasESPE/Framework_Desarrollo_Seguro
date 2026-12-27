"""Registro de cada iteración del refinamiento en Neo4j y aviso por Telegram.

Una iteración es una pasada completa de la máquina de estados (identificar, priorizar, seleccionar
control y refinar) sobre los hallazgos de un gate. Cada iteración queda como un nodo `Iteracion`
con clave (`ejecucion_id`, `numero`), igual que el esquema de graph/01_restricciones.cypher, y se
avisa por Telegram con su resultado. Si Neo4j o Telegram fallan, la iteración sigue y el fallo se
devuelve en el resultado; el refinamiento no se detiene por un aviso.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from orchestrator.config import Configuracion, obtener_configuracion
from orchestrator.gates.hallazgos import Hallazgo
from orchestrator.knowledge.base_conocimiento import BaseConocimiento
from orchestrator.llm.base import ProveedorLLM
from orchestrator.refinement.maquina import EstadoRefinamiento, MaquinaRefinamiento

CONSULTA_REGISTRO = """
MERGE (i:Iteracion {ejecucion_id: $ejecucion_id, numero: $numero})
SET i.estado = $estado,
    i.identificados = $identificados,
    i.priorizados = $priorizados,
    i.seleccionados = $seleccionados,
    i.parches = $parches,
    i.motivo = $motivo,
    i.momento = $momento
"""


@dataclass
class ResultadoIteracion:
    ejecucion_id: str
    numero: int
    estado: EstadoRefinamiento
    identificados: int
    priorizados: int
    seleccionados: int
    parches: int
    motivo: str | None
    registrada: bool
    avisada: bool
    error_grafo: str | None = None


def resumen_de(maquina: MaquinaRefinamiento) -> dict[str, Any]:
    """Los contadores de una iteración, tal como se guardan en el nodo."""
    return {
        "estado": str(maquina.estado),
        "identificados": len(maquina.identificados),
        "priorizados": len(maquina.priorizados),
        "seleccionados": len(maquina.seleccionados),
        "parches": len(maquina.parches),
        "motivo": maquina.motivo,
    }


def registrar_iteracion(
    sesion: Any, ejecucion_id: str, numero: int, maquina: MaquinaRefinamiento
) -> None:
    """Escribe o actualiza el nodo `Iteracion` de esta ejecución. `sesion` es una sesión de Neo4j."""
    datos = resumen_de(maquina)
    sesion.run(
        CONSULTA_REGISTRO,
        ejecucion_id=ejecucion_id,
        numero=numero,
        momento=datetime.now(UTC).isoformat(),
        **datos,
    )


def enviar_telegram(texto: str, configuracion: Configuracion | None = None) -> int:
    """Envía el aviso al chat de Telegram del .env (lo lee la configuración, no el entorno).
    Devuelve el message_id. Lanza un error si no está configurado o Telegram no lo acepta."""
    config = configuracion or obtener_configuracion()
    if config.telegram_bot_token is None or not config.telegram_chat_id:
        raise RuntimeError("Telegram no está configurado (TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID)")
    url = f"https://api.telegram.org/bot{config.telegram_bot_token.get_secret_value()}/sendMessage"
    respuesta = httpx.post(
        url, json={"chat_id": config.telegram_chat_id, "text": texto}, timeout=15
    )
    cuerpo = respuesta.json()
    if not cuerpo.get("ok"):
        raise RuntimeError(f"Telegram respondió HTTP {respuesta.status_code}")
    return int(cuerpo["result"]["message_id"])


def texto_aviso(ejecucion_id: str, numero: int, maquina: MaquinaRefinamiento) -> str:
    d = resumen_de(maquina)
    lineas = [
        f"Refinamiento: iteración {numero} de la ejecución {ejecucion_id[:8]}",
        f"Estado: {d['estado']}",
        f"Hallazgos identificados: {d['identificados']}, priorizados: {d['priorizados']}",
        f"Con control seleccionado: {d['seleccionados']}, parches generados: {d['parches']}",
    ]
    if d["motivo"]:
        lineas.append(f"Motivo: {d['motivo']}")
    return "\n".join(lineas)


def correr_iteracion(
    *,
    ejecucion_id: str,
    numero: int,
    hallazgos: list[Hallazgo],
    base: BaseConocimiento,
    proveedor: ProveedorLLM,
    abrir_sesion: Callable[[], Any] | None,
    avisar: Callable[[str], Any] | None = None,
) -> ResultadoIteracion:
    """Corre una pasada del refinamiento y la registra. `abrir_sesion` devuelve una sesión de
    Neo4j (o None para no registrar); `avisar` recibe el texto del aviso (por defecto, Telegram)."""
    maquina = MaquinaRefinamiento()
    correr_pasos(maquina, hallazgos, base, proveedor)
    return cerrar_iteracion(maquina, ejecucion_id, numero, abrir_sesion, avisar)


def correr_pasos(
    maquina: MaquinaRefinamiento,
    hallazgos: list[Hallazgo],
    base: BaseConocimiento,
    proveedor: ProveedorLLM,
) -> None:
    """Identificar, priorizar, seleccionar control y refinar. Si algo falla, la máquina queda en
    FALLIDO con el motivo; no lanza excepciones."""
    try:
        maquina.identificar(hallazgos)
        maquina.priorizar()
        maquina.seleccionar_control(base)
        maquina.refinar(proveedor)
    except Exception as error:  # la máquina ya queda en FALLIDO con el motivo
        if maquina.estado is not EstadoRefinamiento.FALLIDO:
            maquina.fallar(str(error))


def cerrar_iteracion(
    maquina: MaquinaRefinamiento,
    ejecucion_id: str,
    numero: int,
    abrir_sesion: Callable[[], Any] | None,
    avisar: Callable[[str], Any] | None = None,
) -> ResultadoIteracion:
    """Registra la iteración en Neo4j (si hay sesión) y envía el aviso."""
    registrada, error_grafo = False, None
    if abrir_sesion is not None:
        try:
            sesion = abrir_sesion()
            with sesion:
                registrar_iteracion(sesion, ejecucion_id, numero, maquina)
            registrada = True
        except Exception as error:
            error_grafo = str(error)

    avisada = False
    texto = texto_aviso(ejecucion_id, numero, maquina)
    try:
        if avisar is None:
            enviar_telegram(texto)
            avisada = True
        else:
            avisar(texto)
            avisada = True
    except Exception:
        avisada = False

    d = resumen_de(maquina)
    return ResultadoIteracion(
        ejecucion_id=ejecucion_id,
        numero=numero,
        estado=maquina.estado,
        identificados=d["identificados"],
        priorizados=d["priorizados"],
        seleccionados=d["seleccionados"],
        parches=d["parches"],
        motivo=d["motivo"],
        registrada=registrada,
        avisada=avisada,
        error_grafo=error_grafo,
    )


def como_json(resultado: ResultadoIteracion) -> str:
    datos = resultado.__dict__ | {"estado": str(resultado.estado)}
    return json.dumps(datos, ensure_ascii=False, indent=2)
