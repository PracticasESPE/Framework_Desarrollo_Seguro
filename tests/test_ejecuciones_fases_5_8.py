"""Fases 5, 7 y 8 desde la API: priorizar, integrar y pasar el Gate 2 sobre lo generado.

Las fases 5 y 7 corren de verdad (no usan el LLM ni Docker). En la 8, el script del Gate 2 y OPA
se simulan: aquí se prueba lo que hace el motor con su salida. El script real lo cubren
tests/test_gate2_sistema.py y el pipeline.
"""

from __future__ import annotations

import functools
import json
import os
import sys
import time
from pathlib import Path

import pytest

import orchestrator.api as api
from orchestrator.gates.decision import DecisionGate
from orchestrator.gates.ejecucion import correr_gate2, gate2_disponible
from orchestrator.trabajos_fases_5_8 import trabajo_fase8
from tests.test_ejecuciones import eventos
from tests.test_ejecuciones_fase3 import _fase_1_y_2, _lanzar
from tests.test_ejecuciones_fase3 import entorno as entorno  # fixture compartida
from tests.test_ejecuciones_fase4 import _lanzar_fase_4, _simular_gate1
from tests.test_fases_1_4 import _resultado, _sarif

SERVICIOS = ("usuarios", "pedidos", "notificaciones")


def _pedir(entorno, fase: int):
    cuerpo = {"documento": entorno["documento"].id, "fase": fase}
    return entorno["cliente"].post("/ejecuciones", json=cuerpo)


def _correr_fase(entorno, fase: int) -> list[dict]:
    respuesta = _pedir(entorno, fase)
    assert respuesta.status_code == 201, respuesta.text
    return eventos(entorno["cliente"], respuesta.json()["id"])


def _estado(entorno) -> dict:
    return entorno["cliente"].get(f"/documentos/{entorno['documento'].id}/estado").json()


def _fases(entorno) -> dict[int, tuple[str, str | None]]:
    return {f["fase"]: (f["estado"], f["detalle"]) for f in _estado(entorno)["fases"]}


def _resultado_de(lista: list[dict], campo: str) -> dict:
    return next(e for e in lista if e["tipo"] == "resultado")[campo]


def _generar(entorno) -> None:
    _fase_1_y_2(entorno)
    _lanzar(entorno)


def _sin_rutas(entorno, contenido: object) -> None:
    """Nada de lo que sale de la API lleva la ruta de la máquina."""
    texto = json.dumps(contenido)
    assert entorno["servicios"].parent.name not in texto


def _carpeta(entorno) -> Path:
    return entorno["servicios"] / _estado(entorno)["servicios"]["carpeta"]


def _dejar_incompletos(entorno, *nombres: str) -> None:
    """Como si la fase 3 no hubiera podido terminar esos servicios."""
    archivo = _carpeta(entorno) / "sistema.json"
    sistema = json.loads(archivo.read_text(encoding="utf-8"))
    for servicio in sistema["servicios"]:
        if servicio["servicio"] in nombres:
            servicio["error"] = "No se pudo generar"  # «completo» se calcula a partir de esto
    archivo.write_text(json.dumps(sistema), encoding="utf-8")


# --- Fase 5 ---


def test_priorizar_necesita_el_gate_1(entorno):
    _generar(entorno)
    respuesta = _pedir(entorno, 5)
    assert respuesta.status_code == 409
    assert "Falta la fase 4" in respuesta.json()["detail"]


def test_priorizar_ordena_los_hallazgos_del_gate_1(entorno, monkeypatch):
    _generar(entorno)
    _simular_gate1(entorno, monkeypatch)
    _lanzar_fase_4(entorno)

    lista = _correr_fase(entorno, 5)

    assert lista[0] == lista[0] | {"tipo": "fase", "fase": 5, "estado": "en_curso"}
    assert lista[-1]["estado"] == "completada"
    resultado = _resultado_de(lista, "priorizacion")
    assert resultado["del_gate1"] == 1
    assert resultado["total"] == resultado["del_gate1"] + resultado["pendientes"]
    assert sum(resultado["por_severidad"].values()) == resultado["total"]
    assert [h["puesto"] for h in resultado["primeros"]] == list(range(1, resultado["total"] + 1))
    primero = resultado["primeros"][0]
    assert primero["regla"] == "no-unused-vars" and primero["severidad"] == "alta"
    # «sin-cwe» es la marca interna de la fase 5: al dashboard no le llega como si fuera un CWE.
    assert primero["cwe"] == []
    assert primero["archivo"].endswith("src/n.ts") and primero["linea"] == 9
    _sin_rutas(entorno, resultado)

    assert _fases(entorno)[5] == ("completada", f"{resultado['total']} hallazgos")
    assert _estado(entorno)["priorizacion"] == resultado
    assert (entorno["servicios"] / resultado["carpeta"] / "refinamiento.json").is_file()


def test_repetir_el_gate_1_deja_la_priorizacion_pendiente(entorno, monkeypatch):
    _generar(entorno)
    _simular_gate1(entorno, monkeypatch)
    _lanzar_fase_4(entorno)
    _correr_fase(entorno, 5)
    time.sleep(0.05)
    _lanzar_fase_4(entorno)

    assert _fases(entorno)[5] == ("pendiente", None)
    assert _estado(entorno)["priorizacion"] is None


def test_reanudar_la_fase_3_deja_el_gate_1_pendiente(entorno, monkeypatch):
    _generar(entorno)
    _simular_gate1(entorno, monkeypatch)
    _lanzar_fase_4(entorno)
    time.sleep(0.05)
    carpeta = entorno["servicios"] / _estado(entorno)["servicios"]["carpeta"]
    resumen = carpeta / "sistema.json"
    resumen.write_bytes(resumen.read_bytes())  # lo que hace reanudar: reescribe el resumen

    assert _fases(entorno)[4] == ("pendiente", None)
    assert _pedir(entorno, 5).status_code == 409


def test_un_servicio_rechazado_sin_hallazgos_no_se_cuenta_como_limpio(entorno, monkeypatch):
    """P. ej. no compila o una herramienta no terminó: el Gate 1 lo rechaza sin hallazgos."""
    _generar(entorno)
    _simular_gate1(entorno, monkeypatch)
    _lanzar_fase_4(entorno)
    archivo = _carpeta(entorno) / "gate1.json"
    gate1 = json.loads(archivo.read_text(encoding="utf-8"))
    for servicio in gate1["servicios"]:
        servicio["herramientas"] = {}
    archivo.write_text(json.dumps(gate1), encoding="utf-8")

    resultado = _resultado_de(_correr_fase(entorno, 5), "priorizacion")

    assert (resultado["del_gate1"], resultado["sin_aprobar"]) == (0, 1)


# --- Fase 7 ---


def test_integrar_necesita_los_servicios(entorno):
    _fase_1_y_2(entorno)
    respuesta = _pedir(entorno, 7)
    assert respuesta.status_code == 409
    assert "Falta la fase 3" in respuesta.json()["detail"]


def test_integrar_escribe_el_compose_sin_mostrar_ningun_secreto(entorno):
    _generar(entorno)

    lista = _correr_fase(entorno, 7)

    assert lista[-1]["estado"] == "completada"
    resultado = _resultado_de(lista, "integracion")
    carpeta = entorno["servicios"] / resultado["carpeta"]
    assert [r["servicio"] for r in resultado["rutas"]] == list(SERVICIOS)
    assert all(r["prefijo"].startswith("/") for r in resultado["rutas"])
    assert "docker-compose.yml" in resultado["archivos"] and ".env" in resultado["archivos"]
    assert resultado["env_creado"] is True
    assert (carpeta / "docker-compose.yml").is_file()

    secretos = [
        linea.split("=", 1)[1]
        for linea in (carpeta / ".env").read_text(encoding="utf-8").splitlines()
        if "PASSWORD=" in linea
    ]
    assert secretos
    publicado = json.dumps([lista, _estado(entorno)])
    assert not any(secreto in publicado for secreto in secretos)
    _sin_rutas(entorno, resultado)
    assert _fases(entorno)[7] == ("completada", "3 servicios")
    assert _estado(entorno)["integracion"] == resultado


def test_integrar_otra_vez_conserva_las_contrasenas(entorno):
    _generar(entorno)
    primera = _resultado_de(_correr_fase(entorno, 7), "integracion")
    env = entorno["servicios"] / primera["carpeta"] / ".env"
    antes = env.read_bytes()

    segunda = _resultado_de(_correr_fase(entorno, 7), "integracion")

    assert segunda["env_creado"] is False and env.read_bytes() == antes


def test_integrar_sin_ningun_servicio_completo_se_rechaza_antes_de_empezar(entorno):
    _generar(entorno)
    _dejar_incompletos(entorno, *SERVICIOS)

    respuesta = _pedir(entorno, 7)

    assert respuesta.status_code == 409 and "completo" in respuesta.json()["detail"]


def test_los_servicios_que_quedan_fuera_se_dicen(entorno, monkeypatch):
    _generar(entorno)
    _dejar_incompletos(entorno, "notificaciones")

    integracion = _resultado_de(_correr_fase(entorno, 7), "integracion")

    assert integracion["omitidos"] == ["notificaciones"]
    assert _fases(entorno)[7] == ("completada", "2 de 3 servicios")
    _simular_gate2(entorno, monkeypatch)
    assert _resultado_de(_correr_fase(entorno, 8), "gate2")["omitidos"] == ["notificaciones"]


# --- Fase 8 ---


def _decision(aprobado: bool) -> DecisionGate:
    bloqueantes = [] if aprobado else [{"regla": "spectral", "motivo": "owasp:api2: 1 error"}]
    return DecisionGate(
        gate=2,
        aprobado=aprobado,
        bloqueantes=bloqueantes,
        advertencias=[{"regla": "conftest", "motivo": "Keycloak en start-dev"}],
        criterios=[{"regla": "contrato", "cumple": True, "detalle": "Hay contratos"}],
        conteo={},
        justificacion="Gate 2 aprobado" if aprobado else "Gate 2 rechazado",
    )


def _simular_gate2(entorno, monkeypatch, aprobado=True, codigo=0, extra: tuple[str, ...] = ()):
    """El script deja un contrato por servicio y los SARIF; OPA decide lo que se le diga."""
    salida = entorno["servicios"].parent / "salida"
    llamadas: dict = {"carpetas": [], "entradas": []}

    def correr(carpeta, al_linea, comprobar):
        llamadas["carpetas"].append(carpeta)
        al_linea("=== 1/4 Generar los contratos OpenAPI ===")
        for servicio in SERVICIOS:
            al_linea(f"--- {servicio} ---")
            destino = salida / "openapi" / "sistema" / f"{servicio}.json"
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text("{}", encoding="utf-8")
        al_linea("=== 2/4 Autoprueba de las reglas propias (spectral/pruebas) ===")
        al_linea("=== 3/4 Spectral: reglas OWASP API Top 10 sobre los contratos ===")
        al_linea("=== 4/4 Conftest: políticas de Docker Compose (policies/integracion) ===")
        al_linea("--- Pruebas de las políticas (conftest verify) ---")
        sarif = salida / "security" / "sarif" / "sistema"
        sarif.mkdir(parents=True, exist_ok=True)
        (sarif / "spectral.sarif").write_text(json.dumps(_sarif()), "utf-8")
        conftest = _sarif(_resultado("start-dev", "warning", "docker-compose.yml", 1))
        (sarif / "conftest.sarif").write_text(json.dumps(conftest), "utf-8")
        for linea in extra:
            al_linea(linea)
        return codigo

    def evaluar(entrada):
        llamadas["entradas"].append(entrada)
        return _decision(aprobado)

    monkeypatch.setitem(api.app.dependency_overrides, api.gate2_disponible_aqui, lambda: True)
    monkeypatch.setattr(
        api,
        "trabajo_fase8",
        functools.partial(trabajo_fase8, correr=correr, evaluar=evaluar, salida=salida),
    )
    return llamadas


def test_el_gate_2_necesita_la_integracion(entorno, monkeypatch):
    _generar(entorno)
    _simular_gate2(entorno, monkeypatch)
    respuesta = _pedir(entorno, 8)
    assert respuesta.status_code == 409
    assert "Falta la fase 7" in respuesta.json()["detail"]


def test_sin_las_herramientas_el_gate_2_no_se_ofrece(entorno, monkeypatch):
    monkeypatch.setitem(api.app.dependency_overrides, api.gate2_disponible_aqui, lambda: False)
    _generar(entorno)
    _correr_fase(entorno, 7)

    respuesta = _pedir(entorno, 8)

    assert respuesta.status_code == 409 and "Spectral" in respuesta.json()["detail"]
    fases = entorno["cliente"].get("/fases").json()
    assert next(f for f in fases if f["numero"] == 8)["disponible_aqui"] is False


@pytest.mark.parametrize(
    ("aprobado", "codigo", "esperado"),
    [(True, 0, ("completada", "Aprobado")), (False, 1, ("con_hallazgos", "Rechazado"))],
)
def test_el_gate_2_publica_la_decision_de_opa(entorno, monkeypatch, aprobado, codigo, esperado):
    _generar(entorno)
    _correr_fase(entorno, 7)
    llamadas = _simular_gate2(entorno, monkeypatch, aprobado=aprobado, codigo=codigo)

    lista = _correr_fase(entorno, 8)

    assert lista[-1]["estado"] == "completada"
    avances = [e["mensaje"] for e in lista if e["tipo"] == "avance"]
    assert any(a.startswith("pedidos (2/3): contrato OpenAPI") for a in avances)
    progresos = [e["progreso"] for e in lista if e.get("progreso") is not None]
    assert progresos == sorted(progresos) and progresos[-1] == 1.0
    (entrada,) = llamadas["entradas"]
    assert entrada.datos["contrato_ok"] is True
    assert {h["estado"] for h in entrada.datos["herramientas"]} == {"ok", "hallazgos"}

    resultado = _resultado_de(lista, "gate2")
    assert resultado["aprobado"] is aprobado
    assert resultado["carpeta"] == llamadas["carpetas"][0].name
    assert resultado["contratos"] == list(SERVICIOS)
    assert resultado["advertencias"] == ["Keycloak en start-dev"]
    _sin_rutas(entorno, resultado)
    assert _fases(entorno)[8] == esperado
    assert _estado(entorno)["gate2"] == resultado


def test_integrar_otra_vez_deja_el_gate_2_pendiente(entorno, monkeypatch):
    _generar(entorno)
    _correr_fase(entorno, 7)
    _simular_gate2(entorno, monkeypatch)
    _correr_fase(entorno, 8)
    time.sleep(0.05)
    _correr_fase(entorno, 7)

    assert _fases(entorno)[8] == ("pendiente", None)
    assert _estado(entorno)["gate2"] is None


def test_cambiar_el_compose_deja_el_gate_2_pendiente(entorno, monkeypatch):
    _generar(entorno)
    _correr_fase(entorno, 7)
    _simular_gate2(entorno, monkeypatch)
    _correr_fase(entorno, 8)
    time.sleep(0.05)
    compose = _carpeta(entorno) / "docker-compose.yml"
    compose.write_bytes(compose.read_bytes() + b"# editado a mano\n")

    assert _fases(entorno)[8] == ("pendiente", None)


def test_un_gate_2_que_no_termina_no_deja_la_decision_anterior(entorno, monkeypatch):
    _generar(entorno)
    _correr_fase(entorno, 7)
    _simular_gate2(entorno, monkeypatch)
    _correr_fase(entorno, 8)
    fila = "| Conftest (Docker Compose) | ERROR DE LA HERRAMIENTA (codigo 125) |"
    _simular_gate2(entorno, monkeypatch, codigo=1, extra=(fila,))

    _correr_fase(entorno, 8)

    assert _fases(entorno)[8] == ("pendiente", None)
    assert _estado(entorno)["gate2"] is None


@pytest.mark.parametrize(
    "fila",
    [
        "| Generar el contrato OpenAPI de pedidos | ERROR DE LA HERRAMIENTA (codigo 1) |",
        "| Autoprueba de las reglas propias | HALLAZGOS |",
        "| Conftest: pruebas de las políticas | HALLAZGOS |",
    ],
)
def test_si_una_comprobacion_no_termina_no_hay_decision(entorno, monkeypatch, fila):
    _generar(entorno)
    _correr_fase(entorno, 7)
    llamadas = _simular_gate2(entorno, monkeypatch, codigo=1, extra=(fila,))

    lista = _correr_fase(entorno, 8)

    assert lista[-1]["estado"] == "fallida" and fila.split("|")[1].strip() in lista[-1]["mensaje"]
    assert llamadas["entradas"] == []
    assert _fases(entorno)[8] == ("pendiente", None)


def test_si_el_script_no_puede_empezar_se_muestra_el_motivo_sin_rutas(entorno, monkeypatch):
    _generar(entorno)
    _correr_fase(entorno, 7)
    carpeta = entorno["servicios"] / _estado(entorno)["servicios"]["carpeta"]
    error = f"::error::No existe {carpeta.as_posix()}/docker-compose.yml"
    _simular_gate2(entorno, monkeypatch, codigo=2, extra=(error,))

    lista = _correr_fase(entorno, 8)

    assert lista[-1]["estado"] == "fallida"
    assert f"No existe {carpeta.name}/docker-compose.yml" in lista[-1]["mensaje"]
    _sin_rutas(entorno, lista)


def test_el_gate_2_no_instala_dependencias_fuera_de_la_lista(entorno, monkeypatch):
    _generar(entorno)
    _correr_fase(entorno, 7)
    llamadas = _simular_gate2(entorno, monkeypatch)
    package = _carpeta(entorno) / "pedidos" / "package.json"
    contenido = json.loads(package.read_text(encoding="utf-8"))
    contenido["dependencies"]["paquete-inventado"] = "1.0.0"
    package.write_text(json.dumps(contenido), encoding="utf-8")

    lista = _correr_fase(entorno, 8)

    assert lista[-1]["estado"] == "fallida" and "paquete-inventado" in lista[-1]["mensaje"]
    assert llamadas["carpetas"] == []


def _raiz_con_script(tmp_path: Path, contenido: str) -> Path:
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "gate2.sh").write_text(contenido, encoding="utf-8", newline="\n")
    (tmp_path / "salida").mkdir()
    return tmp_path


def test_el_gate_2_recibe_la_carpeta_relativa_y_convierte_las_rutas(tmp_path, monkeypatch):
    """Sin MSYS_NO_PATHCONV: el script pasa rutas de Git Bash a Node, que necesita las nativas."""
    monkeypatch.delenv("MSYS_NO_PATHCONV", raising=False)
    raiz = _raiz_con_script(tmp_path, 'echo "$1 ${MSYS_NO_PATHCONV:-sin}"\nexit 1\n')
    lineas: list[str] = []

    codigo = correr_gate2(raiz / "salida", lineas.append, lambda: None, raiz=raiz)

    assert codigo == 1 and lineas == ["salida sin"]


class _Cancelada(Exception):
    pass


def _script_con_hijo(tmp_path: Path) -> Path:
    """gate2.sh con un «npm» lento: un subshell llama a un script de shell, este a otro bash y ese
    al programa, que deja una marca si sigue vivo."""
    python = Path(sys.executable).as_posix()
    hijo = "import time,pathlib; time.sleep(4); pathlib.Path('salida/vivo').write_text('x')"
    raiz = _raiz_con_script(tmp_path, "echo listo\n( cd scripts && ./npm ) || exit 1\necho fin\n")
    npm = raiz / "scripts" / "npm"
    npm.write_text(
        f'#!/usr/bin/env bash\ncd ..\nbash -c \'"{python}" -c "$1"; true\' _ "{hijo}"\ntrue\n',
        encoding="utf-8",
        newline="\n",
    )
    npm.chmod(0o755)
    return raiz


def test_cancelar_el_gate_2_detiene_tambien_los_programas_que_lanzo(tmp_path):
    raiz = _script_con_hijo(tmp_path)
    lineas: list[str] = []

    def cancelar() -> None:
        if lineas:
            raise _Cancelada

    with pytest.raises(_Cancelada):
        correr_gate2(raiz / "salida", lineas.append, cancelar, raiz=raiz)
    time.sleep(6)

    assert not (raiz / "salida" / "vivo").exists()


def test_el_gate_2_tiene_un_plazo_y_al_vencer_no_deja_nada_en_marcha(tmp_path, monkeypatch):
    monkeypatch.setattr("orchestrator.gates.ejecucion.PLAZO_GATE2_S", 1.5)
    raiz = _script_con_hijo(tmp_path)
    lineas: list[str] = []

    codigo = correr_gate2(raiz / "salida", lineas.append, lambda: None, raiz=raiz)
    time.sleep(6)

    assert codigo == 2 and lineas[-1].startswith("::error::") and "plazo" in lineas[-1]
    assert not (raiz / "salida" / "vivo").exists()


def test_al_terminar_el_gate_2_no_queda_nada_en_segundo_plano(tmp_path):
    raiz = _script_con_hijo(tmp_path)
    (raiz / "scripts" / "gate2.sh").write_text(
        "( cd scripts && ./npm ) >/dev/null 2>&1 &\nsleep 1\nexit 0\n",
        encoding="utf-8",
        newline="\n",
    )

    codigo = correr_gate2(raiz / "salida", [].append, lambda: None, raiz=raiz)
    time.sleep(6)

    assert codigo == 0 and not (raiz / "salida" / "vivo").exists()


@pytest.mark.skipif(os.name != "nt", reason="El Job Object solo existe en Windows")
def test_si_no_se_pueden_contener_sus_procesos_el_gate_2_no_corre(tmp_path, monkeypatch):
    from orchestrator.gates import procesos

    monkeypatch.setattr(procesos._kernel32, "AssignProcessToJobObject", lambda *_: 0)
    raiz = _script_con_hijo(tmp_path)
    lineas: list[str] = []

    codigo = correr_gate2(raiz / "salida", lineas.append, lambda: None, raiz=raiz)
    time.sleep(6)

    assert codigo == 2 and lineas[-1].startswith("::error::")
    assert not (raiz / "salida" / "vivo").exists()


@pytest.mark.parametrize("falta", ["docker", "node", "npm", "spectral", None])
def test_el_gate_2_se_ofrece_solo_con_todas_sus_herramientas(tmp_path, monkeypatch, falta):
    raiz = _raiz_con_script(tmp_path, "exit 0\n")
    if falta != "spectral":
        binarios = raiz / "spectral" / "node_modules" / ".bin"
        binarios.mkdir(parents=True)
        (binarios / "spectral").write_text("", encoding="utf-8")
    monkeypatch.setattr(
        "orchestrator.gates.ejecucion.shutil.which",
        lambda nombre: None if nombre == falta else f"/usr/bin/{nombre}",
    )
    assert gate2_disponible(raiz) is (falta is None)
