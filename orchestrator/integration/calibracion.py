"""Calibración del DAST con objetivos vulnerables a propósito: VAmPI y crAPI (#115).

Un escáner que no encuentra nada en un servicio no demuestra que esté limpio: puede que no sepa
encontrar nada. Para saber qué tanto se puede confiar en el «0 alertas» de la fase 11, se ataca con
las mismas herramientas y la misma configuración un objetivo que **documenta** sus vulnerabilidades
y se compara lo que encuentra con lo que sabemos que hay.

- **La verdad** (`dast/calibracion/<objetivo>.yaml`) lista cada vulnerabilidad documentada por sus
  autores, la operación donde está y los CWE de su clase. Se escribe antes de mirar el reporte y no
  se ajusta a lo que el escáner devuelva.
- **Detectada:** hay una alerta sobre una operación de la vulnerabilidad con un CWE de su clase.
- **Señal indirecta:** hay una alerta de otro tipo sobre la operación (por ejemplo un 500). Se
  anota, pero no sube la tasa: el escáner vio que algo pasaba, no qué era.
- **No detectada:** ninguna de las dos.
- **Sin explicación:** una alerta media o alta que ninguna vulnerabilidad documentada explica (ni
  por su operación y su CWE). Puede ser un falso positivo o una vulnerabilidad que el proyecto no
  documenta: hay que revisarla a mano.
- **Falso positivo:** en el modo seguro del objetivo (si lo tiene), una alerta media o alta con el
  CWE de una clase que ese modo corrige, en cualquier operación.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from orchestrator.integration.compose import ErrorIntegracion

RAIZ = Path(__file__).resolve().parents[2]
CARPETA_DE_VERDADES = RAIZ / "dast" / "calibracion"
OPERACION = re.compile(r"^(GET|POST|PUT|PATCH|DELETE) /\S*$")
RIESGO_DE_ZAP = {0: "informativa", 1: "baja", 2: "media", 3: "alta"}
RIESGO_DE_NUCLEI = {
    "info": "informativa",
    "low": "baja",
    "medium": "media",
    "high": "alta",
    "critical": "alta",
}
RIESGOS_QUE_CUENTAN = ("baja", "media", "alta")
RIESGOS_DE_PESO = ("media", "alta")
Resultado = Literal["detectada", "señal indirecta", "no detectada"]


class Vulnerabilidad(BaseModel):
    id: str
    nombre: str
    categoria: str = Field(description="OWASP API Security Top 10 al que pertenece")
    operaciones: list[str] = Field(min_length=1, description="«MÉTODO /ruta/{parámetro}»")
    cwe: list[int] = Field(min_length=1, description="CWE que cuentan como detección")
    persiste_en_modo_seguro: bool = False

    @field_validator("operaciones")
    @classmethod
    def _operaciones_con_metodo(cls, valor: list[str]) -> list[str]:
        for operacion in valor:
            if not OPERACION.match(operacion):
                raise ValueError(f"«{operacion}» no es «MÉTODO /ruta»")
        return valor


class Verdad(BaseModel):
    objetivo: str
    version: str
    fuente: str
    vulnerabilidades: list[Vulnerabilidad] = Field(min_length=1)

    @model_validator(mode="after")
    def _ids_unicos(self) -> Verdad:
        ids = [v.id for v in self.vulnerabilidades]
        repetidos = {i for i in ids if ids.count(i) > 1}
        if repetidos:
            raise ValueError(f"ids repetidos: {', '.join(sorted(repetidos))}")
        return self


@dataclass(frozen=True)
class Alerta:
    herramienta: str
    regla: str
    nombre: str
    riesgo: str
    cwe: int | None
    metodo: str
    ruta: str

    def describir(self) -> str:
        return f"{self.herramienta} {self.regla} ({self.riesgo}) {self.metodo} {self.ruta}"


class FilaDeDeteccion(BaseModel):
    id: str
    nombre: str
    categoria: str
    operaciones: list[str]
    cwe: list[int]
    persiste_en_modo_seguro: bool
    resultado: Resultado
    alertas: list[str]


class Evaluacion(BaseModel):
    objetivo: str
    modo: Literal["vulnerable", "seguro"]
    filas: list[FilaDeDeteccion]
    sin_explicacion: list[str]
    falsos_positivos: list[str]

    @property
    def total(self) -> int:
        return len(self.filas)

    @property
    def detectadas(self) -> int:
        return sum(f.resultado == "detectada" for f in self.filas)

    @property
    def indirectas(self) -> int:
        return sum(f.resultado == "señal indirecta" for f in self.filas)

    @property
    def porcentaje(self) -> int:
        return round(100 * self.detectadas / self.total)


def cargar_verdad(archivo: Path) -> Verdad:
    try:
        return Verdad.model_validate(yaml.safe_load(archivo.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError, ValidationError) as error:
        raise ErrorIntegracion(
            f"La verdad de la calibración ({archivo.name}) no se puede leer: {error}"
        ) from error


# --- Alertas de cada herramienta ----------------------------------------------------------------


def _ruta(uri: str) -> str:
    return urlsplit(uri).path or "/"


def _cwe_de_zap(valor: Any) -> int | None:
    numero = int(valor) if str(valor).lstrip("-").isdigit() else 0
    return numero if numero > 0 else None


def alertas_de_zap(reporte: dict[str, Any]) -> list[Alerta]:
    """Una alerta por cada operación afectada (método y ruta, sin servidor ni consulta)."""
    alertas: list[Alerta] = []
    for sitio in reporte.get("site", []):
        for alerta in sitio.get("alerts", []):
            riesgo = RIESGO_DE_ZAP[int(alerta["riskcode"])]
            cwe = _cwe_de_zap(alerta.get("cweid"))
            for instancia in alerta.get("instances", []):
                metodo = instancia.get("method") or "GET"
                alertas.append(
                    Alerta(
                        "zap",
                        str(alerta["pluginid"]),
                        alerta["alert"],
                        riesgo,
                        cwe,
                        metodo,
                        _ruta(instancia["uri"]),
                    )
                )
    return alertas


def _cwe_de_nuclei(info: dict[str, Any]) -> int | None:
    bruto = info.get("classification", {}).get("cwe-id") or []
    primero = bruto[0] if isinstance(bruto, list) and bruto else bruto
    coincidencia = re.search(r"\d+", str(primero))
    return int(coincidencia.group()) if coincidencia else None


def alertas_de_nuclei(filas: list[dict[str, Any]]) -> list[Alerta]:
    alertas: list[Alerta] = []
    for fila in filas:
        info = fila["info"]
        peticion = str(fila.get("request") or "")
        metodo = peticion.split(" ", 1)[0] if peticion else "GET"
        alertas.append(
            Alerta(
                "nuclei", fila["template-id"], info.get("name", ""),
                RIESGO_DE_NUCLEI.get(info.get("severity", "info"), "informativa"),
                _cwe_de_nuclei(info), metodo, _ruta(fila["matched-at"]),
            )
        )  # fmt: skip
    return alertas


# --- Evaluación -----------------------------------------------------------------------------------


def _patron(operacion: str) -> tuple[str, re.Pattern[str]]:
    metodo, ruta = operacion.split(" ", 1)
    partes = re.split(r"\{[^}]+\}", ruta)
    return metodo, re.compile("^" + "[^/]+".join(re.escape(p) for p in partes) + "$")


def _en_operacion(alerta: Alerta, operaciones: list[str]) -> bool:
    for operacion in operaciones:
        metodo, patron = _patron(operacion)
        if alerta.metodo == metodo and patron.match(alerta.ruta):
            return True
    return False


def _sin_repetir(alertas: list[Alerta]) -> list[str]:
    return list(dict.fromkeys(a.describir() for a in alertas))


def _fila(vulnerabilidad: Vulnerabilidad, alertas: list[Alerta]) -> FilaDeDeteccion:
    aqui = [a for a in alertas if _en_operacion(a, vulnerabilidad.operaciones)]
    detectan = [a for a in aqui if a.cwe in vulnerabilidad.cwe]
    indirectas = [a for a in aqui if a.riesgo in RIESGOS_QUE_CUENTAN]
    if detectan:
        resultado: Resultado = "detectada"
    elif indirectas:
        resultado = "señal indirecta"
    else:
        resultado = "no detectada"
    mostrar = detectan or (indirectas if resultado == "señal indirecta" else [])
    return FilaDeDeteccion(
        **vulnerabilidad.model_dump(), resultado=resultado, alertas=_sin_repetir(mostrar)
    )


def _explica(vulnerabilidad: Vulnerabilidad, alerta: Alerta) -> bool:
    return _en_operacion(alerta, vulnerabilidad.operaciones) and alerta.cwe in vulnerabilidad.cwe


def _cwe_corregidos(verdad: Verdad) -> set[int]:
    """Las clases que el modo seguro corrige. Si otra vulnerabilidad que persiste comparte un CWE,
    ese CWE no sirve para distinguir un falso positivo."""
    corregidos = {
        c for v in verdad.vulnerabilidades if not v.persiste_en_modo_seguro for c in v.cwe
    }
    persisten = {c for v in verdad.vulnerabilidades if v.persiste_en_modo_seguro for c in v.cwe}
    return corregidos - persisten


def evaluar(
    verdad: Verdad, alertas: list[Alerta], modo: Literal["vulnerable", "seguro"]
) -> Evaluacion:
    filas = [_fila(v, alertas) for v in verdad.vulnerabilidades]
    de_peso = [a for a in alertas if a.riesgo in RIESGOS_DE_PESO]
    sin_explicar = [a for a in de_peso if not any(_explica(v, a) for v in verdad.vulnerabilidades)]
    corregidos = _cwe_corregidos(verdad)
    falsas = [a for a in de_peso if modo == "seguro" and a.cwe in corregidos]
    return Evaluacion(
        objetivo=verdad.objetivo,
        modo=modo,
        filas=filas,
        sin_explicacion=_sin_repetir(sin_explicar),
        falsos_positivos=_sin_repetir(falsas),
    )


# --- La tabla -------------------------------------------------------------------------------------


def _celda_segura(fila: FilaDeDeteccion, seguro: Evaluacion | None) -> str:
    if seguro is None:
        return "—"
    del_seguro = next(f for f in seguro.filas if f.id == fila.id)
    if del_seguro.resultado == "detectada" and not fila.persiste_en_modo_seguro:
        return "falso positivo"
    return del_seguro.resultado


def _linea(fila: FilaDeDeteccion, seguro: Evaluacion | None) -> str:
    alertas = "<br>".join(fila.alertas) or "—"
    operaciones = "<br>".join(f"`{o}`" for o in fila.operaciones)
    return (
        f"| {fila.nombre} | {fila.categoria} | {operaciones} | {fila.resultado} | "
        f"{_celda_segura(fila, seguro)} | {alertas} |"
    )


def tabla_de_deteccion(vulnerable: Evaluacion, seguro: Evaluacion | None) -> str:
    cabecera = [
        "| Vulnerabilidad | OWASP API | Operación | Resultado | En modo seguro | Alertas |",
        "|---|---|---|---|---|---|",
    ]
    cuerpo = [_linea(f, seguro) for f in vulnerable.filas]
    resumen = (
        f"Detectadas: {vulnerable.detectadas} de {vulnerable.total} ({vulnerable.porcentaje} %). "
        f"Señales indirectas: {vulnerable.indirectas}. Alertas medias o altas sin vulnerabilidad "
        f"documentada que las explique: {len(vulnerable.sin_explicacion)}."
    )
    if seguro is None:
        control = "Falsos positivos: sin modo seguro en este objetivo, no se midieron."
    else:
        control = f"Falsos positivos en modo seguro: {len(seguro.falsos_positivos)}."
    detalle = _lista("Sin explicación (modo vulnerable)", vulnerable.sin_explicacion)
    if seguro is not None:
        detalle += _lista("Falsos positivos (modo seguro)", seguro.falsos_positivos)
    return "\n".join([*cabecera, *cuerpo, "", resumen, control, *detalle])


def _lista(titulo: str, alertas: list[str]) -> list[str]:
    if not alertas:
        return []
    return ["", f"{titulo}:", *[f"- {a}" for a in alertas], ""]
