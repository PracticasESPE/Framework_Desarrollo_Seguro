"""Fase 9: la suite end-to-end del sistema generado (#100).

Aquí solo se calculan sus datos (`casos.json`); el código de las pruebas es fijo y vive en
templates/pruebas_e2e/. Los valores de prueba son los de las macros
templates/microservicio_nestjs/_macros/pruebas.jinja y los valores por defecto, los de su
copier.yml: una prueba comprueba que coinciden.
"""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from orchestrator.generation.estructura import archivo_de
from orchestrator.generation.sistema import ServicioGenerado
from orchestrator.integration.compose import ErrorIntegracion, leer_servicios
from orchestrator.integration.realm import cliente_de
from orchestrator.llm.prompts.especificacion import EspecificacionServicio

RUTA_SUITE = Path(__file__).resolve().parents[2] / "templates" / "pruebas_e2e"
_CARPETA_E2E = "e2e"
# Lo que no sale del repositorio: las pruebas de la propia suite y lo que deja ejecutarla.
_NO_SE_COPIAN = shutil.ignore_patterns("node_modules", "pruebas", "reporte", "casos.json")
_RESPUESTAS = ".copier-answers.yml"
_UUID = "00000000-0000-4000-8000-000000000001"
_POR_DEFECTO = {
    "texto": {"min": 1, "max": 255},
    "entero": {"min": 0, "max": 2147483647},
    "decimal": {"min": 0, "max": 9999999999.99, "escala": 2},
}
# Las mismas de copier.yml: un campo con una de ellas en el nombre no sale en las respuestas.
_MARCAS_SENSIBLES = ("password", "passwd", "contrasena", "clave", "hash", "secret", "token")
# El orden en que se elige el campo que cambia la actualización. Quedan fuera uuid y referencia.
_TIPOS_CAMBIABLES = (
    "texto",
    "correo",
    "booleano",
    "entero",
    "decimal",
    "fecha",
    "fecha_hora",
    "enumeracion",
)


def _propiedad(nombre: str) -> str:
    primera, *resto = nombre.split("_")
    return primera + "".join(palabra.capitalize() for palabra in resto)


def _campo(declarado: dict[str, Any]) -> dict[str, Any]:
    """El campo con sus valores por defecto, su nombre en la API y si es sensible."""
    campo = {"requerido": True, "unico": False, **_POR_DEFECTO.get(declarado["tipo"], {})}
    campo.update(declarado)
    campo["propiedad"] = _propiedad(campo["nombre"])
    minusculas = campo["propiedad"].lower()
    campo["sensible"] = any(marca in minusculas for marca in _MARCAS_SENSIBLES)
    return campo


def _texto(campo: dict[str, Any], frase: str, relleno: str) -> str:
    largo = max(int(campo["min"]), min(len(frase), int(campo["max"])))
    return frase if largo == len(frase) else (relleno * 2000)[:largo]


_VALORES: dict[str, Callable[[dict[str, Any]], Any]] = {
    "texto": lambda c: _texto(c, "Texto de prueba", "Prueba"),
    "correo": lambda c: "ana@ejemplo.com",
    "entero": lambda c: c["min"],
    "decimal": lambda c: c["min"],
    "booleano": lambda c: True,
    "fecha": lambda c: "2026-01-15",
    "fecha_hora": lambda c: "2026-01-15T10:30:00.000Z",
    "uuid": lambda c: _UUID,
    "enumeracion": lambda c: c["valores"][0],
}


def _siguiente_numero(campo: dict[str, Any]) -> float | None:
    numero = min(round(campo["min"] + 1, campo.get("escala", 0)), campo["max"])
    return numero if numero != campo["min"] else None


_OTROS_VALORES: dict[str, Callable[[dict[str, Any]], Any]] = {
    "texto": lambda c: _texto(c, "CambioCambioCam", "Cambio"),
    "correo": lambda c: "eva@ejemplo.com",
    "entero": _siguiente_numero,
    "decimal": _siguiente_numero,
    "booleano": lambda c: False,
    "fecha": lambda c: "2026-02-20",
    "fecha_hora": lambda c: "2026-02-20T11:45:00.000Z",
    "enumeracion": lambda c: c["valores"][1] if len(c["valores"]) > 1 else None,
}


def _cambio(campos: list[dict[str, Any]]) -> dict[str, Any] | None:
    """El campo que cambia la actualización: ni único ni sensible, para poder comprobarlo."""
    candidatos = [
        c for c in campos if c["tipo"] in _TIPOS_CAMBIABLES and not c["unico"] | c["sensible"]
    ]
    for campo in sorted(candidatos, key=lambda c: _TIPOS_CAMBIABLES.index(c["tipo"])):
        valor = _OTROS_VALORES[campo["tipo"]](campo)
        if valor is not None:
            return {"campo": campo["propiedad"], "valor": valor}
    return None


def _entidad(declarada: dict[str, Any], ruta: str) -> dict[str, Any]:
    campos = [_campo(c) for c in declarada["campos"]]
    propios = [c for c in campos if c["tipo"] != "referencia"]
    return {
        "nombre": declarada["nombre"],
        "ruta": ruta,
        "cuerpo": {c["propiedad"]: _VALORES[c["tipo"]](c) for c in propios},
        "unicos": [
            {"campo": c["propiedad"], "tipo": c["tipo"], "min": c.get("min"), "max": c.get("max")}
            for c in propios
            if c["unico"]
        ],
        "referencias": [
            {"campo": c["propiedad"], "entidad": c["entidad"], "unica": c["unico"]}
            for c in campos
            if c["tipo"] == "referencia" and c["requerido"]
        ],
        "sensibles": [c["propiedad"] for c in campos if c["sensible"]],
        "cambio": _cambio(propios),
    }


def _especificacion(carpeta: Path, servicio: str) -> list[dict[str, Any]]:
    """Las entidades con las que Copier generó el servicio, ya validadas."""
    try:
        texto = (carpeta / servicio / _RESPUESTAS).read_text(encoding="utf-8")
        datos = {k: v for k, v in yaml.safe_load(texto).items() if not k.startswith("_")}
        # Estricto: un número escrito como texto no puede llegar a los cálculos.
        EspecificacionServicio.model_validate(datos, strict=True)
    except (OSError, UnicodeDecodeError, yaml.YAMLError, AttributeError, ValidationError) as error:
        raise ErrorIntegracion(
            f"El servicio {servicio}: no se puede leer su {_RESPUESTAS}."
        ) from error
    return datos["entidades"]


def _servicio(carpeta: Path, generado: ServicioGenerado) -> dict[str, Any]:
    # La ruta se calcula como en la fase 3 (parametros.py), no se toma de sistema.json: una ruta
    # alterada podría mandar las peticiones, con su token, a otro servidor.
    entidades = [
        _entidad(e, f"{generado.prefijo}/{archivo_de(e['nombre'])}")
        for e in _especificacion(carpeta, generado.servicio)
    ]
    return {
        "servicio": generado.servicio,
        "cliente": cliente_de(generado.servicio),
        "entidades": entidades,
    }


def construir_casos(carpeta: Path) -> dict[str, Any]:
    """Los datos de la suite para los servicios completos del sistema."""
    return {"servicios": [_servicio(carpeta, s) for s in leer_servicios(carpeta)]}


def escribir_e2e(carpeta: Path) -> Path:
    """Copia la suite a `<sistema>/e2e` y escribe sus casos. Conserva lo ya instalado allí."""
    casos = construir_casos(carpeta)
    if any(s["servicio"] == _CARPETA_E2E for s in casos["servicios"]):
        raise ErrorIntegracion(
            f"Hay un servicio llamado «{_CARPETA_E2E}»: la suite sobrescribiría su carpeta."
        )
    destino = carpeta / _CARPETA_E2E
    try:
        shutil.copytree(RUTA_SUITE, destino, ignore=_NO_SE_COPIAN, dirs_exist_ok=True)
        texto = json.dumps(casos, ensure_ascii=False, indent=2) + "\n"
        (destino / "casos.json").write_text(texto, encoding="utf-8")
    except OSError as error:
        raise ErrorIntegracion(f"no se puede escribir en {destino}: {error}") from error
    return destino
