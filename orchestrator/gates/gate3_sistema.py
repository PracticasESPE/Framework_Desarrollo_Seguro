"""Gate 3 sobre el sistema generado (fase 11, #113).

Reúne lo que dejan las fases 9, 10 y 11 de cada servicio del Compose: los SARIF de Trivy image
(`imagenes/<servicio>.sarif`), de ZAP y de Nuclei (`dast/<servicio>-zap.sarif` y
`-nuclei.sarif`), el SBOM de Syft (`sbom/sistema/<servicio>.cdx.json`) y los resúmenes de las
pruebas e2e y de contrato. La política es la misma que la del servicio de referencia
(policies/gates/gate3.rego): una sola para todo el sistema.

La lista de servicios sale de sistema.json y no de los archivos que hay: si un servicio no dejó el
reporte de una herramienta, esa herramienta cuenta como caída y el gate no se aprueba.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from orchestrator.gates.decision import EntradaGate
from orchestrator.gates.excepciones import Excepciones
from orchestrator.gates.hallazgos import Hallazgo
from orchestrator.gates.integracion import SARIF_DEL_SISTEMA
from orchestrator.gates.sarif import ErrorSarif, leer_sarif
from orchestrator.integration.compose import leer_servicios

SBOM_DEL_SISTEMA = Path("sbom", "sistema")
# (herramienta, subcarpeta del SARIF, archivo de cada servicio, a qué lista de la política va)
HERRAMIENTAS_DEL_SISTEMA = (
    ("trivy image", "imagenes", "{servicio}.sarif", "imagen"),
    ("zap", "dast", "{servicio}-zap.sarif", "dast"),
    ("nuclei", "dast", "{servicio}-nuclei.sarif", "dast"),
)


def _leer(ruta: Path, nombre: str) -> tuple[list[Hallazgo], str]:
    """Hallazgos de un SARIF y el estado de su herramienta. Sin archivo legible: error."""
    if not ruta.is_file() or ruta.stat().st_size == 0:
        return [], "error"
    try:
        hallazgos = [h.model_copy(update={"herramienta": nombre}) for h in leer_sarif(ruta)]
    except ErrorSarif:
        return [], "error"
    return hallazgos, "hallazgos" if hallazgos else "ok"


def _json(ruta: Path) -> dict[str, Any] | None:
    try:
        documento = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return documento if isinstance(documento, dict) else None


def _sbom_con_componentes(ruta: Path) -> bool:
    documento = _json(ruta)
    return (
        bool(documento)
        and documento.get("bomFormat") == "CycloneDX"
        and bool(documento.get("components"))
    )


def _pruebas(sistema: Path) -> dict[str, int] | None:
    """Las pruebas e2e y de contrato juntas. Un 500 o una operación sin probar es una falla."""
    e2e = _json(sistema / "e2e" / "reporte" / "resumen.json")
    contrato = _json(sistema / "contrato" / "resumen.json")
    if e2e is None or contrato is None:
        return None
    try:
        total = int(e2e["total"]) + int(contrato["operaciones"])
        fallos_e2e = sum(int(e2e[c]) for c in ("fallidas", "archivosConError", "errores500"))
        fallos_contrato = sum(int(contrato[c]) for c in ("errores500", "sin_probar"))
    except (KeyError, TypeError, ValueError):
        return None
    return {"total": total, "fallidas": fallos_e2e + fallos_contrato}


def _exceptuar(
    servicio: str, encontrados: list[Hallazgo], excepciones: Excepciones
) -> tuple[list[Hallazgo], list[dict[str, Any]]]:
    """Separa las alertas del DAST con una excepción vigente; llevan su motivo y su caducidad."""
    restantes: list[Hallazgo] = []
    exceptuados: list[dict[str, Any]] = []
    for hallazgo in encontrados:
        excepcion = excepciones.aplicable(servicio, hallazgo.huella)
        if excepcion is None:
            restantes.append(hallazgo)
            continue
        extra = {"motivo": excepcion.motivo, "caduca": excepcion.caduca.isoformat()}
        exceptuados.append(hallazgo.model_dump(mode="json") | extra)
    return restantes, exceptuados


def entrada_del_sistema(
    sistema: Path,
    salida: Path,
    carpeta_sarif: Path | None = None,
    excepciones: Excepciones | None = None,
) -> EntradaGate:
    """Arma la entrada de la política del Gate 3 con los resultados de todo el sistema.

    `excepciones` solo alcanza al DAST. Sin ellas, toda alerta alta o crítica bloquea.
    """
    servicios = [s.servicio for s in leer_servicios(sistema)]
    raiz = carpeta_sarif or salida / SARIF_DEL_SISTEMA
    excepciones = excepciones or Excepciones()
    hallazgos: list[Hallazgo] = []
    herramientas: list[dict[str, str]] = []
    datos: dict[str, Any] = {"dast": [], "imagen": [], "exceptuados": []}
    for servicio in servicios:
        for herramienta, subcarpeta, archivo, lista in HERRAMIENTAS_DEL_SISTEMA:
            nombre = f"{herramienta} ({servicio})"
            ruta = raiz / subcarpeta / archivo.format(servicio=servicio)
            encontrados, estado = _leer(ruta, nombre)
            herramientas.append({"nombre": nombre, "estado": estado})
            if lista == "dast":
                encontrados, exceptuados = _exceptuar(servicio, encontrados, excepciones)
                datos["exceptuados"] += exceptuados
            hallazgos += encontrados
            datos[lista] += [h.model_dump(mode="json") for h in encontrados]
    sboms = [salida / SBOM_DEL_SISTEMA / f"{s}.cdx.json" for s in servicios]
    datos["sbom_generado"] = all(_sbom_con_componentes(s) for s in sboms)
    datos["herramientas"] = herramientas
    pruebas = _pruebas(sistema)
    if pruebas is not None:
        datos["pruebas"] = pruebas
    return EntradaGate(gate=3, datos=datos, hallazgos=hallazgos)
