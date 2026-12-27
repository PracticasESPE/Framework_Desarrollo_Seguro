"""Fase 6: qué se intenta corregir, qué propuesta se acepta y qué pasa al aplicarla.

El LLM y el banco de pruebas (tsc, Jest y ESLint sobre una copia) se simulan.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

import pytest

from orchestrator.gates.hallazgos import Hallazgo, Severidad
from orchestrator.generation.sistema import (
    EntidadGenerada,
    ResultadoSistema,
    ServicioGenerado,
)
from orchestrator.llm.base import ErrorProveedorLLM
from orchestrator.llm.prompts.correccion import Correccion
from orchestrator.refinement import correcciones as modulo
from orchestrator.refinement.correcciones import (
    MAXIMO_ENTIDADES,
    ErrorPropuesta,
    IASinRespuesta,
    PropuestaNoExiste,
    agrupar,
    aplicar,
    buscar_correcciones,
    descartar,
    guardadas,
    guardar,
)
from orchestrator.refinement.identificar import identificar
from orchestrator.refinement.priorizar import priorizar

ARCHIVO = "recetas/src/receta.service.ts"
ORIGINAL = """export class RecetaService {
  constructor(private readonly prisma: PrismaService) {}

  // @framework:logica-negocio:inicio receta
  // Reglas de negocio de Receta generadas por el LLM (fase 3) y verificadas con tsc.

  protected async reglasAlCrear(datos: CrearRecetaDto): Promise<void> {
    const sobra = 1;
  }

  protected reglasAlActualizar(actual: Receta, cambios: ActualizarRecetaDto): Promise<void> {
    void actual;
    void cambios;
    return Promise.resolve();
  }

  protected reglasAlEliminar(actual: Receta): Promise<void> {
    void actual;
    return Promise.resolve();
  }
  // @framework:logica-negocio:fin receta
}
"""


def _entidad(nombre: str, pendientes: list[str] | None = None) -> EntidadGenerada:
    return EntidadGenerada(
        nombre=nombre, ruta=nombre, logica="aceptada", pendientes=pendientes or []
    )


def _sistema(*entidades: EntidadGenerada) -> ResultadoSistema:
    servicio = ServicioGenerado(
        servicio="recetas",
        carpeta="recetas",
        puerto=3000,
        base_datos="recetas",
        prefijo="/recetas",
        entidades=list(entidades),
    )
    return ResultadoSistema(documento="d.md", carpeta="x", compilado=True, servicios=[servicio])


def _hallazgo(
    mensaje: str = "'sobra' is assigned a value but never used.",
    archivo: str | None = ARCHIVO,
    herramienta: str = "eslint",
    severidad: Severidad = Severidad.ALTA,
) -> Hallazgo:
    return Hallazgo(
        herramienta=herramienta,
        regla_id="@typescript-eslint/no-unused-vars" if herramienta == "eslint" else "otra",
        mensaje=mensaje,
        severidad=severidad,
        archivo=archivo,
        huella=f"{herramienta}|{archivo}|{mensaje}",
    )


def _priorizados(*hallazgos: Hallazgo):
    return priorizar(identificar(list(hallazgos)))


class LLM:
    """Devuelve las respuestas en orden y apunta lo que se le pidió."""

    def __init__(self, *respuestas: Correccion | Exception) -> None:
        self.respuestas = list(respuestas)
        self.prompts: list[str] = []

    def generar_estructurado(self, prompt, esquema, nivel="rapido", sistema=None):
        self.prompts.append(prompt)
        respuesta = self.respuestas.pop(0)
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta


class Banco:
    def __init__(self, *resultados: list[str], previos: list[str] | None = None) -> None:
        self.resultados = list(resultados)
        self.previos = previos or []
        self.probados: list[tuple[str, str, list]] = []

    def problemas_previos(self) -> list[str]:
        return self.previos

    def probar(self, archivo: str, contenido: str, por_corregir) -> list[str]:
        self.probados.append((archivo, contenido, list(por_corregir)))
        return self.resultados.pop(0) if self.resultados else []


def _correccion(crear: str = "if (!datos) throw new BadRequestException();") -> Correccion:
    return Correccion(
        reglas_al_crear=crear,
        reglas_al_actualizar="",
        reglas_al_eliminar="",
        explicacion="Usa el dato en lugar de dejarlo sin usar.",
    )


@pytest.fixture
def carpeta(tmp_path: Path) -> Path:
    servicio = tmp_path / "recetas"
    (servicio / "src").mkdir(parents=True)
    (servicio / "prisma").mkdir()
    (servicio / "prisma" / "schema.prisma").write_text("model Receta {}", encoding="utf-8")
    (tmp_path / ARCHIVO).write_text(ORIGINAL, encoding="utf-8")
    sistema = _sistema(_entidad("receta", ["Validar la fecha"]))
    (tmp_path / "sistema.json").write_text(sistema.model_dump_json(), encoding="utf-8")
    return tmp_path


def _buscar(carpeta: Path, llm: LLM, banco: Banco, *hallazgos: Hallazgo):
    @contextmanager
    def abrir(servicio: Path):
        assert servicio == carpeta / "recetas"
        yield banco

    return buscar_correcciones(
        carpeta,
        _priorizados(*(hallazgos or (_hallazgo(),))),
        modulo.Herramientas(llm=llm, abrir_banco=abrir),
    )


# --- Qué se intenta ---


def test_los_hallazgos_de_un_archivo_se_piden_juntos():
    sistema = _sistema(_entidad("receta"), _entidad("archivo_receta"))
    otro = "recetas/src/archivo-receta.service.ts"

    objetivos, fuera = agrupar(
        _priorizados(_hallazgo("uno"), _hallazgo("dos"), _hallazgo("tres", otro)), sistema
    )

    assert fuera == []
    por_entidad = {o.entidad: sorted(h.mensaje for h in o.hallazgos) for o in objetivos}
    assert por_entidad == {"receta": ["dos", "uno"], "archivo_receta": ["tres"]}


@pytest.mark.parametrize(
    "archivo",
    [None, "recetas/Dockerfile", "recetas/src/main.ts", "../fuera/src/receta.service.ts"],
)
def test_lo_que_no_es_el_servicio_de_una_entidad_queda_fuera(archivo):
    objetivos, fuera = agrupar(
        _priorizados(_hallazgo(archivo=archivo)), _sistema(_entidad("receta"))
    )

    assert objetivos == [] and len(fuera) == 1


# --- Qué se propone ---


def test_una_propuesta_que_pasa_las_comprobaciones_queda_lista_con_su_diff(carpeta):
    banco = Banco()

    (propuesta,) = _buscar(carpeta, LLM(_correccion()), banco).propuestas

    assert propuesta.estado == "lista" and propuesta.id == 1
    assert propuesta.archivo == ARCHIVO and propuesta.severidad == "alta"
    assert "-    const sobra = 1;" in propuesta.diff
    assert "+    if (!datos) throw new BadRequestException();" in propuesta.diff
    ((archivo, contenido, por_corregir),) = banco.probados
    assert archivo == "src/receta.service.ts" and "BadRequestException" in contenido
    assert por_corregir == [
        ("@typescript-eslint/no-unused-vars", "'sobra' is assigned a value but never used.")
    ]


def test_proponer_no_toca_el_codigo(carpeta):
    _buscar(carpeta, LLM(_correccion()), Banco())

    assert (carpeta / ARCHIVO).read_text(encoding="utf-8") == ORIGINAL


def test_el_llm_recibe_el_codigo_del_archivo_y_el_esquema(carpeta):
    llm = LLM(_correccion())

    _buscar(carpeta, llm, Banco())

    assert "const sobra = 1;" in llm.prompts[0]
    assert "model Receta {}" in llm.prompts[0]
    assert "'sobra' is assigned a value but never used." in llm.prompts[0]


def test_solo_los_avisos_de_eslint_se_exigen_corregidos(carpeta):
    banco = Banco()
    pendiente = _hallazgo("Validar la fecha", herramienta="generador", severidad=Severidad.MEDIA)

    _buscar(carpeta, LLM(_correccion()), banco, pendiente)

    assert banco.probados[0][2] == []


def test_si_falla_se_vuelve_a_pedir_con_el_motivo(carpeta):
    llm = LLM(_correccion("primero();"), _correccion())

    (propuesta,) = _buscar(carpeta, llm, Banco(["no compila: TS2304"], [])).propuestas

    assert propuesta.estado == "lista"
    assert len(llm.prompts) == 2 and "no compila: TS2304" in llm.prompts[1]


def test_si_ningun_intento_pasa_queda_para_revision_manual(carpeta):
    llm = LLM(_correccion(), _correccion())
    fallo = ["fallan las pruebas del servicio"]

    (propuesta,) = _buscar(carpeta, llm, Banco(fallo, fallo)).propuestas

    assert propuesta.estado == "manual" and propuesta.diff is None
    assert "fallan las pruebas del servicio" in propuesta.motivo


# Son textos de ejemplo de lo que el análisis debe rechazar (incluido eval): nada se ejecuta.
@pytest.mark.parametrize(
    "cuerpo",
    ["const clave = process.env.CLAVE;", "await fetch('https://x');", "} otro() {", "eval(datos);"],
)
def test_el_codigo_prohibido_no_llega_a_ejecutarse(carpeta, cuerpo):
    banco = Banco()

    (propuesta,) = _buscar(carpeta, LLM(_correccion(cuerpo), _correccion(cuerpo)), banco).propuestas

    assert propuesta.estado == "manual" and banco.probados == []


def test_si_el_servicio_ya_fallaba_no_se_gasta_la_ia(carpeta):
    llm = LLM()

    (propuesta,) = _buscar(carpeta, llm, Banco(previos=["las pruebas ya fallaban"])).propuestas

    assert llm.prompts == []
    assert propuesta.estado == "manual" and "ya fallaban" in propuesta.motivo


def test_lo_de_fuera_del_punto_de_extension_queda_manual(carpeta):
    llm = LLM()

    (propuesta,) = _buscar(
        carpeta, llm, Banco(), _hallazgo(archivo="recetas/Dockerfile")
    ).propuestas

    assert llm.prompts == []
    assert propuesta.estado == "manual" and propuesta.archivo == "recetas/Dockerfile"


def test_un_archivo_sin_punto_de_extension_queda_manual(carpeta):
    (carpeta / ARCHIVO).write_text("export class RecetaService {}\n", encoding="utf-8")
    llm = LLM()

    (propuesta,) = _buscar(carpeta, llm, Banco()).propuestas

    assert llm.prompts == [] and propuesta.estado == "manual"


def test_una_respuesta_que_no_cambia_el_codigo_no_se_ofrece(carpeta):
    igual = Correccion(
        reglas_al_crear="const sobra = 1;",
        reglas_al_actualizar="",
        reglas_al_eliminar="",
        explicacion="Nada.",
    )
    banco = Banco()

    (propuesta,) = _buscar(carpeta, LLM(igual), banco).propuestas

    assert propuesta.estado == "manual" and banco.probados == []
    assert "no propuso ningún cambio" in propuesta.motivo


def test_borrar_lo_que_sobra_en_un_metodo_es_un_cambio(carpeta):
    dos_metodos = modulo.insertar_logica(
        ORIGINAL,
        "receta",
        modulo.LogicaEntidad(
            reglas_al_crear="if (!datos) throw new BadRequestException();",
            reglas_al_actualizar="const sobra = 1;",
            reglas_al_eliminar="",
        ),
    )
    (carpeta / ARCHIVO).write_text(dos_metodos, encoding="utf-8")

    (propuesta,) = _buscar(carpeta, LLM(_correccion()), Banco()).propuestas

    assert propuesta.estado == "lista"


def test_hay_un_maximo_de_entidades_por_ejecucion(carpeta):
    nombres = [f"e{n}" for n in range(MAXIMO_ENTIDADES + 2)]
    sistema = _sistema(*(_entidad(n) for n in nombres))
    (carpeta / "sistema.json").write_text(sistema.model_dump_json(), encoding="utf-8")
    hallazgos = []
    for nombre in nombres:
        archivo = f"recetas/src/{nombre}.service.ts"
        (carpeta / archivo).write_text(ORIGINAL.replace(" receta\n", f" {nombre}\n"), "utf-8")
        hallazgos.append(_hallazgo(nombre, archivo))
    llm = LLM(*(_correccion() for _ in nombres))

    propuestas = _buscar(carpeta, llm, Banco(), *hallazgos).propuestas

    assert len(llm.prompts) == MAXIMO_ENTIDADES
    fuera = [p for p in propuestas if p.estado == "manual"]
    assert len(fuera) == 2 and all("vuelve a buscar" in p.motivo for p in fuera)


def test_si_la_ia_no_responde_nunca_la_fase_falla(carpeta):
    with pytest.raises(IASinRespuesta, match="límite"):
        _buscar(carpeta, LLM(ErrorProveedorLLM("se alcanzó el límite de uso")), Banco())


def test_si_la_ia_se_corta_a_medias_se_conserva_lo_ya_propuesto(carpeta):
    sistema = _sistema(_entidad("receta"), _entidad("otra"))
    (carpeta / "sistema.json").write_text(sistema.model_dump_json(), encoding="utf-8")
    otra = "recetas/src/otra.service.ts"
    (carpeta / otra).write_text(ORIGINAL.replace(" receta\n", " otra\n"), encoding="utf-8")
    llm = LLM(_correccion(), ErrorProveedorLLM("se alcanzó el límite de uso"))

    propuestas = _buscar(
        carpeta, llm, Banco(), _hallazgo(), _hallazgo("x", otra, severidad=Severidad.MEDIA)
    ).propuestas

    assert [p.estado for p in propuestas] == ["lista", "manual"]
    assert "límite de uso" in propuestas[1].motivo


# --- Aplicar y descartar ---


@pytest.fixture
def con_propuesta(carpeta: Path) -> Path:
    guardar(carpeta, _buscar(carpeta, LLM(_correccion()), Banco()))
    for nombre in ("gate1.json", "gate2.json", "integracion.json"):
        (carpeta / nombre).write_text("{}", encoding="utf-8")
    return carpeta


def test_aplicar_escribe_el_cambio_que_se_comprobo(con_propuesta):
    resultado = aplicar(con_propuesta, 1)

    codigo = (con_propuesta / ARCHIVO).read_text(encoding="utf-8")
    assert "if (!datos) throw new BadRequestException();" in codigo and "sobra" not in codigo
    assert resultado.propuestas[0].estado == "aplicada"
    assert guardadas(con_propuesta) == resultado


def test_aplicar_invalida_los_dos_gates_y_conserva_la_integracion(con_propuesta):
    aplicar(con_propuesta, 1)

    assert not (con_propuesta / "gate1.json").exists()
    assert not (con_propuesta / "gate2.json").exists()
    assert (con_propuesta / "integracion.json").exists()


def test_aplicar_actualiza_lo_pendiente_sin_envejecer_el_resto(con_propuesta):
    resumen = con_propuesta / "sistema.json"
    fecha = resumen.stat().st_mtime_ns

    aplicar(con_propuesta, 1)

    sistema = ResultadoSistema.model_validate_json(resumen.read_bytes())
    assert sistema.servicios[0].entidades[0].pendientes == []
    # La fecha del resumen es la que decide si la integración y las propuestas siguen valiendo.
    assert resumen.stat().st_mtime_ns == fecha


def test_no_se_aplica_si_el_archivo_cambio_desde_la_propuesta(con_propuesta):
    editado = ORIGINAL + "// editado a mano\n"
    (con_propuesta / ARCHIVO).write_text(editado, encoding="utf-8")

    with pytest.raises(ErrorPropuesta, match="cambió"):
        aplicar(con_propuesta, 1)

    assert (con_propuesta / ARCHIVO).read_text(encoding="utf-8") == editado
    assert (con_propuesta / "gate1.json").exists()


def test_una_propuesta_no_se_aplica_dos_veces(con_propuesta):
    aplicar(con_propuesta, 1)

    with pytest.raises(ErrorPropuesta, match="ya"):
        aplicar(con_propuesta, 1)


def test_descartar_no_toca_nada(con_propuesta):
    resultado = descartar(con_propuesta, 1)

    assert resultado.propuestas[0].estado == "descartada"
    assert (con_propuesta / ARCHIVO).read_text(encoding="utf-8") == ORIGINAL
    assert (con_propuesta / "gate1.json").exists()


def test_una_propuesta_que_no_existe(con_propuesta):
    with pytest.raises(PropuestaNoExiste):
        aplicar(con_propuesta, 99)


def test_sin_busqueda_previa_no_hay_nada_que_aplicar(carpeta):
    with pytest.raises(PropuestaNoExiste):
        aplicar(carpeta, 1)


def test_las_propuestas_caducan_si_se_rehace_la_fase_3(con_propuesta):
    resumen = con_propuesta / "sistema.json"
    despues = (con_propuesta / "correcciones.json").stat().st_mtime_ns + 1_000_000_000
    os.utime(resumen, ns=(despues, despues))

    assert guardadas(con_propuesta) is None
