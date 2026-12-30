"""Verificación de las evidencias del pipeline: SARIF, SBOM y entregable (#117).

Que el pipeline termine en verde no dice que sus evidencias sirvan. Un SARIF vacío o con otra
versión, un SBOM sin componentes o una contraseña dentro del artefacto pasarían sin que nadie los
viera. Este módulo revisa, sobre lo que dejaron las fases 4 a 11:

- **SARIF:** cada archivo es JSON, versión 2.1.0, con corridas y una herramienta, y cabe en lo que
  GitHub code scanning acepta (25 000 resultados por corrida y 10 MB comprimido). Los de la fase 8
  a la 11 son obligatorios; los del Gate 1 solo avisan si faltan, porque eso lo decide OPA.
- **SBOM:** un CycloneDX con componentes por servicio.
- **Decisiones:** los gates 2 y 3 aprobaron.
- **Secretos:** ningún valor del `.env` del sistema, ningún token JWT y ningún `.env` dentro de lo
  que se sube como artefacto. El informe nombra el archivo y la variable, nunca el valor.
- **Manifiesto:** cada archivo del artefacto con su tamaño y su SHA-256, para comprobar después
  que lo descargado es lo que el pipeline produjo.

La lista de servicios sale de `sistema.json`, no de los archivos que hay: lo que falta es una
falla, no un hueco.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from orchestrator.gates.revision import HERRAMIENTAS
from orchestrator.integration.compose import ARCHIVO_ENV, leer_servicios

Estado = Literal["ok", "advertencia", "falla"]
VERSION_SARIF = "2.1.0"
MAXIMO_DE_RESULTADOS = 25_000
MAXIMO_COMPRIMIDO = 10 * 1024 * 1024
# Lo que sube el job «Pipeline de las fases 1–11» como artefacto, relativo a `salida/`. Una prueba
# comprueba que coincida con el workflow: lo que se verifica es lo que se entrega.
CARPETAS_DEL_ARTEFACTO = (
    "requisitos/",
    "arquitectura/",
    "security/sarif/sistema/",
    "security/sarif/servicios/",
    "security/conftest-sistema.txt",
    "openapi/sistema/",
    "gates/",
    "integracion/",
    "imagenes/",
    "dast/",
    "informe/",
    "sbom/sistema/",
    "sistema/docker-compose.yml",
    "sistema/gate1.json",
    "sistema/refinamiento.json",
    "sistema/e2e/reporte/",
    "sistema/contrato/",
)
CARPETA_DEL_ENTREGABLE = "entregable"
VARIABLE_SECRETA = re.compile(r"PASSWORD|SECRET|KEY|TOKEN")
LARGO_MINIMO_DE_SECRETO = 8
TOKEN_JWT = re.compile(rb"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{10,}")


class Comprobacion(BaseModel):
    area: str
    elemento: str
    estado: Estado
    detalle: str = ""


class ArchivoDelEntregable(BaseModel):
    ruta: str
    bytes: int
    sha256: str


class Verificacion(BaseModel):
    servicios: list[str]
    comprobaciones: list[Comprobacion]
    archivos: list[ArchivoDelEntregable]

    @property
    def aprobado(self) -> bool:
        return not self.con_estado("falla")

    def con_estado(self, estado: Estado) -> list[Comprobacion]:
        return [c for c in self.comprobaciones if c.estado == estado]


def _documento(ruta: Path) -> tuple[dict | None, str | None]:
    """El JSON de un archivo y, si no se puede leer, el motivo."""
    if not ruta.is_file():
        return None, "no existe"
    if ruta.stat().st_size == 0:
        return None, "está vacío"
    try:
        documento = json.loads(ruta.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        return None, f"no es JSON válido ({error})"
    if not isinstance(documento, dict):
        return None, "no es un objeto JSON"
    return documento, None


def _problema_de_sarif(ruta: Path) -> str | None:
    documento, problema = _documento(ruta)
    if documento is None:
        return problema
    if documento.get("version") != VERSION_SARIF:
        return f"versión {documento.get('version')!r}, se espera {VERSION_SARIF}"
    corridas = documento.get("runs")
    if not isinstance(corridas, list) or not corridas:
        return "sin corridas"
    for corrida in corridas:
        driver = (corrida.get("tool") or {}).get("driver") if isinstance(corrida, dict) else None
        if not isinstance(driver, dict) or not driver.get("name"):
            return "una corrida sin nombre de herramienta"
        if len(corrida.get("results") or []) > MAXIMO_DE_RESULTADOS:
            return f"más de {MAXIMO_DE_RESULTADOS} resultados en una corrida: GitHub lo rechaza"
    if len(gzip.compress(ruta.read_bytes())) > MAXIMO_COMPRIMIDO:
        return "pesa más de 10 MB comprimido: GitHub lo rechaza"
    return None


def _problema_de_sbom(ruta: Path) -> str | None:
    documento, problema = _documento(ruta)
    if documento is None:
        return problema
    if documento.get("bomFormat") != "CycloneDX":
        return f"formato {documento.get('bomFormat')!r}, se espera CycloneDX"
    if not documento.get("specVersion"):
        return "sin specVersion"
    if not documento.get("components"):
        return "no describe ningún componente"
    return None


def _problema_de_decision(ruta: Path) -> str | None:
    documento, problema = _documento(ruta)
    if documento is None:
        return problema
    decision = documento.get("decision")
    if not isinstance(decision, dict) or decision.get("aprobado") is not True:
        return "la decisión no es «aprobado»"
    return None


def _problema_de_json(ruta: Path) -> str | None:
    return _documento(ruta)[1]


def _problema_de_pdf(ruta: Path) -> str | None:
    if not ruta.is_file():
        return "no existe"
    with ruta.open("rb") as archivo:
        return None if archivo.read(5) == b"%PDF-" else "no es un PDF"


def _problema_de_texto(ruta: Path) -> str | None:
    if not ruta.is_file():
        return "no existe"
    return None if ruta.stat().st_size else "está vacío"


def _comprobar(
    area: str, base: Path, ruta: str, problema: Callable[[Path], str | None], *, aviso: bool = False
) -> Comprobacion:
    motivo = problema(base / ruta)
    if motivo is None:
        return Comprobacion(area=area, elemento=ruta, estado="ok")
    return Comprobacion(
        area=area, elemento=ruta, estado="advertencia" if aviso else "falla", detalle=motivo
    )


def _del_gate_1(salida: Path, servicios: list[str]) -> Iterator[Comprobacion]:
    """Un SARIF que falta solo avisa: OPA ya cuenta la herramienta caída. Uno roto sí falla."""
    for servicio in servicios:
        for herramienta in HERRAMIENTAS:
            ruta = f"{servicio}/{herramienta}.sarif"
            base = salida / "security" / "sarif" / "servicios"
            existe = (base / ruta).is_file()
            yield _comprobar("SARIF del Gate 1", base, ruta, _problema_de_sarif, aviso=not existe)


def _del_sistema(salida: Path, servicios: list[str]) -> Iterator[Comprobacion]:
    sarif = salida / "security" / "sarif" / "sistema"
    for nombre in ("spectral.sarif", "conftest.sarif"):
        yield _comprobar("SARIF de la fase 8", sarif, nombre, _problema_de_sarif)
    for servicio in servicios:
        yield _comprobar(
            "SARIF de la fase 10", sarif / "imagenes", f"{servicio}.sarif", _problema_de_sarif
        )
        for herramienta in ("zap", "nuclei"):
            archivo = f"{servicio}-{herramienta}.sarif"
            yield _comprobar("SARIF de la fase 11", sarif / "dast", archivo, _problema_de_sarif)
        yield _comprobar(
            "SBOM (CycloneDX)",
            salida / "sbom" / "sistema",
            f"{servicio}.cdx.json",
            _problema_de_sbom,
        )


def _de_las_fases(salida: Path) -> Iterator[Comprobacion]:
    sistema = salida / "sistema"
    for carpeta in ("imagenes", "dast"):
        yield _comprobar("Informes", salida, f"{carpeta}/resumen.json", _problema_de_json)
        yield _comprobar("Informes", salida, f"{carpeta}/informe.md", _problema_de_texto)
    yield _comprobar(
        "Informe de evidencia", salida, "informe/informe_evidencia.html", _problema_de_texto
    )
    yield _comprobar(
        "Informe de evidencia", salida, "informe/informe_evidencia.pdf", _problema_de_pdf
    )
    for archivo in ("gate1.json", "e2e/reporte/resumen.json", "contrato/resumen.json"):
        yield _comprobar("Pruebas y gate 1", sistema, archivo, _problema_de_json)
    yield _comprobar("Pruebas y gate 1", sistema, "docker-compose.yml", _problema_de_texto)
    for gate in ("gate2.json", "gate3.json"):
        yield _comprobar(
            "Decisiones de OPA", salida / "gates" / "sistema", gate, _problema_de_decision
        )


def _archivos_del_artefacto(salida: Path) -> list[Path]:
    archivos: set[Path] = set()
    for entrada in CARPETAS_DEL_ARTEFACTO:
        ruta = salida / entrada
        if ruta.is_dir():
            archivos.update(p for p in ruta.rglob("*") if p.is_file())
        elif ruta.is_file():
            archivos.add(ruta)
    return sorted(archivos)


def _secretos_del_env(salida: Path) -> dict[str, bytes]:
    """Variable → valor de los secretos del `.env` del sistema (si hay). Nunca se escriben."""
    env = salida / "sistema" / ARCHIVO_ENV
    if not env.is_file():
        return {}
    secretos = {}
    for linea in env.read_text(encoding="utf-8").splitlines():
        nombre, _, valor = linea.partition("=")
        valor = valor.strip()
        if VARIABLE_SECRETA.search(nombre) and len(valor) >= LARGO_MINIMO_DE_SECRETO:
            secretos[nombre.strip()] = valor.encode()
    return secretos


def _fuga(ruta: Path, secretos: dict[str, bytes]) -> str | None:
    if ruta.name.startswith(ARCHIVO_ENV):
        return "es un .env: lleva las contraseñas del sistema"
    datos = ruta.read_bytes()
    for variable, valor in secretos.items():
        if valor in datos:
            return f"contiene el valor de {variable}"
    return "contiene un token JWT" if TOKEN_JWT.search(datos) else None


def _de_los_secretos(salida: Path, archivos: list[Path]) -> list[Comprobacion]:
    secretos = _secretos_del_env(salida)
    fallas = []
    for archivo in archivos:
        motivo = _fuga(archivo, secretos)
        if motivo:
            ruta = archivo.relative_to(salida).as_posix()
            fallas.append(
                Comprobacion(area="Secretos", elemento=ruta, estado="falla", detalle=motivo)
            )
    if fallas:
        return fallas
    detalle = (
        f"{len(archivos)} archivos revisados contra {len(secretos)} secretos del .env y tokens JWT"
    )
    return [Comprobacion(area="Secretos", elemento="artefacto", estado="ok", detalle=detalle)]


def _manifiesto(salida: Path, archivos: list[Path]) -> list[ArchivoDelEntregable]:
    return [
        ArchivoDelEntregable(
            ruta=a.relative_to(salida).as_posix(),
            bytes=a.stat().st_size,
            sha256=hashlib.sha256(a.read_bytes()).hexdigest(),
        )
        for a in archivos
    ]


def verificar_entregable(salida: Path) -> Verificacion:
    """Revisa las evidencias de `salida/` y arma el manifiesto del artefacto."""
    servicios = [s.servicio for s in leer_servicios(salida / "sistema")]
    archivos = _archivos_del_artefacto(salida)
    comprobaciones = [
        *_del_gate_1(salida, servicios),
        *_del_sistema(salida, servicios),
        *_de_las_fases(salida),
        *_de_los_secretos(salida, archivos),
    ]
    return Verificacion(
        servicios=servicios, comprobaciones=comprobaciones, archivos=_manifiesto(salida, archivos)
    )


def _informe(verificacion: Verificacion) -> str:
    veredicto = "APROBADO" if verificacion.aprobado else "RECHAZADO"
    lineas = [
        f"# Entregable: {veredicto}",
        "",
        f"Servicios: {', '.join(verificacion.servicios)}. "
        f"Archivos en el manifiesto: {len(verificacion.archivos)}.",
        "",
        "| Área | Correctas | Advertencias | Fallas |",
        "|---|---|---|---|",
    ]
    for area in dict.fromkeys(c.area for c in verificacion.comprobaciones):
        propias = [c for c in verificacion.comprobaciones if c.area == area]
        cuenta = {e: sum(c.estado == e for c in propias) for e in ("ok", "advertencia", "falla")}
        lineas.append(f"| {area} | {cuenta['ok']} | {cuenta['advertencia']} | {cuenta['falla']} |")
    pendientes = [c for c in verificacion.comprobaciones if c.estado != "ok"]
    if pendientes:
        lineas += ["", "## Lo que hay que revisar", ""]
        lineas += [f"- **{c.estado}** · {c.area}: `{c.elemento}`, {c.detalle}" for c in pendientes]
    return "\n".join(lineas) + "\n"


def escribir_verificacion(verificacion: Verificacion, destino: Path) -> None:
    """Deja `manifiesto.json` e `informe.md` en `destino`."""
    destino.mkdir(parents=True, exist_ok=True)
    manifiesto = {
        "aprobado": verificacion.aprobado,
        "servicios": verificacion.servicios,
        "archivos": [a.model_dump() for a in verificacion.archivos],
    }
    (destino / "manifiesto.json").write_text(
        json.dumps(manifiesto, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (destino / "informe.md").write_text(_informe(verificacion), encoding="utf-8")
