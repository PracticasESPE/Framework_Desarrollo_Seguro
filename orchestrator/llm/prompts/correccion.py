"""Prompt de una corrección (fase 6): reescribir las reglas de una entidad para resolver hallazgos.

El LLM recibe el archivo del servicio, el esquema de Prisma y lo que hay que corregir, y devuelve
solo el cuerpo de los tres métodos del punto de extensión, con las mismas restricciones que en la
fase 3. Lo que devuelve se comprueba en una copia antes de ofrecérselo a una persona.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from orchestrator.llm.prompts.comun import AVISO_DATOS, Prompt, bloque, nuevo_codigo
from orchestrator.llm.prompts.logica import CuerpoMetodo, Frase

VERSION = "1.0"


class Correccion(BaseModel):
    """Respuesta del LLM: cómo quedan los tres métodos."""

    model_config = ConfigDict(extra="forbid")

    reglas_al_crear: CuerpoMetodo = Field(description="Cuerpo completo de reglasAlCrear")
    reglas_al_actualizar: CuerpoMetodo = Field(description="Cuerpo completo de reglasAlActualizar")
    reglas_al_eliminar: CuerpoMetodo = Field(description="Cuerpo completo de reglasAlEliminar")
    pendientes: list[Frase] = Field(
        default_factory=list,
        max_length=20,
        description="Lo que sigue sin poder implementarse en estos métodos",
    )
    explicacion: Frase = Field(description="Qué cambia y por qué, en una o dos frases en español")


SISTEMA = f"""Eres un desarrollador sénior de TypeScript y NestJS. Corriges las reglas de negocio de
UNA entidad de un microservicio generado con una plantilla. {AVISO_DATOS}

Recibes el archivo del servicio y una lista de problemas. Solo puedes cambiar el cuerpo de tres
métodos, los que están entre las marcas @framework:logica-negocio: reglasAlCrear,
reglasAlActualizar y reglasAlEliminar. Devuelve el cuerpo completo de los tres, también el de los
que no cambien.

Reglas obligatorias:
- corrige solo los problemas de la lista, con el cambio más pequeño que los resuelva;
- no quites validaciones ni comprobaciones que ya estén; si una variable se calcula y no se usa,
  lo habitual es que falte la comprobación que debía usarla;
- solo el cuerpo de cada método, sin llaves exteriores ni firma: sin import ni require, sin
  declarar clases ni funciones;
- solo puedes usar los parámetros, this.prisma y BadRequestException, ConflictException o
  NotFoundException, con mensajes en español y sin detalles internos;
- nada de eval, new Function, process, require, fs, child_process, red, temporizadores ni consola,
  y ninguna consulta SQL en crudo;
- no añadas comentarios que desactiven ESLint o TypeScript;
- el código se compila con tsc en modo estricto y deben seguir pasando las pruebas del servicio;
- si un problema necesita algo que estos métodos no reciben (el usuario autenticado, datos de otro
  servicio, configuración), no lo inventes: déjalo en pendientes."""


def prompt_correccion(
    archivo: str,
    esquema_prisma: str,
    problemas: list[str],
    retroalimentacion: list[str] | None = None,
) -> Prompt[Correccion]:
    """Prompt para corregir `problemas` en el service.ts `archivo` (su contenido completo).

    `retroalimentacion` son los motivos por los que no se aceptó la respuesta anterior.
    """
    codigo = nuevo_codigo()
    partes = [
        bloque("archivo", codigo, archivo),
        bloque("esquema-prisma", codigo, esquema_prisma),
        "Problemas que hay que corregir:",
        bloque("problemas", codigo, "\n".join(f"- {p}" for p in problemas)),
    ]
    if retroalimentacion:
        partes.append(
            "Tu respuesta anterior no se aceptó por estos motivos. Corrígelos:\n"
            + bloque("rechazo", codigo, "\n".join(f"- {m}" for m in retroalimentacion))
        )
    return Prompt(
        nombre="correccion",
        version=VERSION,
        sistema=SISTEMA,
        usuario="\n\n".join(partes),
        esquema=Correccion,
        nivel="razonamiento",
        codigo=codigo,
    )
