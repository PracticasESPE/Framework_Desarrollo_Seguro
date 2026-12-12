import { useId } from 'react'
import type {
  DocumentoCargado,
  EstadoDocumento,
  EstadoFaseDocumento,
  EventoEjecucion,
  Fase,
} from '../api'
import { faseHecha, tieneDetalle, type SituacionFase } from '../estadoDocumento'
import {
  arquitecturaDe,
  finDe,
  gate1De,
  resultadoDe,
  serviciosDe,
  type ConexionEventos,
} from '../progreso'
import { enlace } from '../ruta'
import { ArquitecturaPropuesta } from './ArquitecturaPropuesta'
import { DetalleFase } from './DetalleFase'
import { Gate1Servicios } from './Gate1Servicios'
import { ProgresoEjecucion } from './ProgresoEjecucion'
import { RequisitosIdentificados } from './RequisitosIdentificados'
import { ServiciosGenerados } from './ServiciosGenerados'

/** La ejecución de esta fase que sigue el dashboard. */
export interface EjecucionDeLaFase {
  eventos: EventoEjecucion[]
  conexion: ConexionEventos
  onCancelar: () => Promise<void>
}

interface Props {
  documento: DocumentoCargado
  fase: Fase
  /** Cuántas fases tiene el pipeline. */
  total: number
  estado: EstadoDocumento | undefined
  situacion: SituacionFase
  ejecucion: EjecucionDeLaFase | null
  /** Hay una ejecución en curso en el motor, de este documento o de otro: procesa una a la vez. */
  ocupado: boolean
  /** Motivo por el que el motor no pudo lanzar esta fase. */
  error: string | null
  /** Con `reanudar`, la fase 3 genera solo los servicios que faltan. */
  onLanzar: (reanudar: boolean) => void
}

/** Todo lo de una fase del documento: qué hace, cómo lanzarla, su progreso y lo que dejó. */
export function PanelFase(props: Props) {
  const { fase, total, situacion, estado, ejecucion, error } = props
  const idTitulo = useId()
  const detalle = estado?.fases.find((f) => f.fase === fase.numero)?.detalle

  return (
    <section className="panel" aria-labelledby={idTitulo}>
      <header className="panel__cabecera">
        <h2 id={idTitulo}>{fase.nombre}</h2>
        <span className={`estado estado--${situacion.clave}`}>{situacion.texto}</span>
      </header>
      <p className="panel__posicion">
        Fase {fase.numero} de {total}
        {fase.es_gate && <span className="panel__gate">Gate de seguridad</span>}
        {detalle && <span>{detalle}</span>}
      </p>

      {situacion.clave === 'fuera' ? (
        <p className="vacio">
          Esta fase todavía no se lanza desde el dashboard. Cuando lo haga, aquí verás su estado y lo
          que deje para este documento.
        </p>
      ) : (
        <>
          <Acciones {...props} />
          {error && (
            <p className="aviso aviso--error" role="alert">
              {error}
            </p>
          )}
          {ejecucion && (
            <ProgresoEjecucion
              fase={fase.numero}
              nombreDocumento={props.documento.nombre}
              eventos={ejecucion.eventos}
              conexion={ejecucion.conexion}
              onCancelar={ejecucion.onCancelar}
            />
          )}
          <Resultado {...props} />
        </>
      )}
    </section>
  )
}

/** Lo que la persona puede lanzar en esta fase, con lo que cuesta, o qué le falta para poder. */
function Acciones({ documento, fase, estado, ocupado, onLanzar }: Props) {
  if (!estado) return null
  const numero = fase.numero
  const deDisco = estado.fases.find((f) => f.fase === numero)
  if (!deDisco) return null
  if (numero > 1 && !faseHecha(estado, numero - 1)) {
    return (
      <p className="panel__bloqueo">
        Primero termina la fase {numero - 1}.{' '}
        <a href={enlace({ pagina: 'documento', id: documento.id, fase: numero - 1 })}>
          Ir a la fase {numero - 1}
        </a>
      </p>
    )
  }
  if (fase.disponible_aqui === false) {
    return (
      <p className="panel__bloqueo">
        Esta fase no corre dentro del contenedor del motor: necesita Docker y los scripts del
        repositorio. Pásala desde tu equipo con el motor local (
        <code>uv run python -m orchestrator.cli api</code>).
      </p>
    )
  }
  const libre = !ocupado && deDisco.estado !== 'en_curso'
  const botones = botonesDe(numero, deDisco.estado, estado)
  if (botones.length === 0) return null
  const explicacion = deDisco.estado === 'pendiente' ? EXPLICACION.get(numero) : undefined
  const pasos = explicacion ? [...explicacion.pasos, ...avisoDeDuracion(numero, estado)] : []
  // Antes de lanzar una fase por primera vez, un punto de control explica qué hace y qué cuesta;
  // para repetirla basta con los botones.
  return (
    <div className={explicacion ? 'paso' : 'paso paso--repetir'}>
      {explicacion && <p className="paso__intro">{explicacion.intro}</p>}
      {pasos.length > 0 && (
        <ul className="pasos">
          {pasos.map((paso) => (
            <li key={paso}>{paso}</li>
          ))}
        </ul>
      )}
      <div className="acciones">
        {botones.map((boton, posicion) => (
          <button
            key={boton.texto}
            type="button"
            className={posicion === 0 && boton.principal ? 'boton' : 'boton boton--secundario'}
            disabled={!libre}
            onClick={() => onLanzar(boton.reanudar)}
          >
            {boton.texto}
          </button>
        ))}
      </div>
    </div>
  )
}

const MINUTOS_POR_SERVICIO = 2

/** El Gate 1 tarda unos minutos por servicio: se avisa antes de lanzarlo. */
function avisoDeDuracion(numero: number, estado: EstadoDocumento): string[] {
  const servicios = estado.servicios?.completos ?? 0
  if (numero !== 4 || servicios === 0) return []
  return [
    `Necesita Docker en marcha y tarda unos ${MINUTOS_POR_SERVICIO} minutos por servicio: calcula ${servicios * MINUTOS_POR_SERVICIO} minutos para este documento.`,
  ]
}

interface Boton {
  texto: string
  principal: boolean
  reanudar: boolean
}

/** Qué se ofrece según cómo quedó la fase: empezar, reanudar o repetir. */
function botonesDe(
  numero: number,
  situacion: EstadoFaseDocumento,
  estado: EstadoDocumento,
): Boton[] {
  const pendiente = situacion === 'pendiente'
  const boton = (texto: string, principal = true, reanudar = false) => ({
    texto,
    principal,
    reanudar,
  })
  switch (numero) {
    case 1:
      return [pendiente ? boton('Procesar el documento') : boton('Volver a procesar', false)]
    case 2:
      return situacion === 'completada' ? [] : [boton('Proponer la arquitectura')]
    case 3:
      if (pendiente) return [boton('Generar los microservicios')]
      if (situacion !== 'incompleta') return []
      return [
        boton(textoFaltan(estado), true, true),
        boton('Volver a generar todos', false),
      ]
    case 4:
      return [pendiente ? boton('Pasar el Gate 1') : boton('Volver a pasar el Gate 1', false)]
    default:
      return []
  }
}

function textoFaltan(estado: EstadoDocumento): string {
  const servicios = estado.servicios
  const faltan = servicios ? servicios.servicios.length - servicios.completos : 0
  if (faltan === 1) return 'Generar el servicio que falta'
  return faltan > 1 ? `Generar los ${faltan} servicios que faltan` : 'Generar los que faltan'
}

/** Lo que dejó la fase: lo que acaba de llegar en vivo o, si no, lo guardado en disco. */
function Resultado({ documento, fase, estado, ejecucion }: Props) {
  const eventos = ejecucion?.eventos ?? []
  const enVivo = resultadoEnVivo(fase.numero, eventos)
  if (enVivo) return enVivo
  const corriendo = ejecucion !== null && finDe(eventos) === null && ejecucion.conexion !== 'perdida'
  if (corriendo || !estado || !tieneDetalle(fase.numero, estado)) return null
  const deDisco = estado.fases.find((f) => f.fase === fase.numero)
  return (
    <DetalleFase
      key={`${deDisco?.estado}|${deDisco?.detalle}`}
      documento={documento}
      fase={fase.numero}
      estado={estado}
    />
  )
}

function resultadoEnVivo(numero: number, eventos: EventoEjecucion[]) {
  const resumen1 = numero === 1 ? resultadoDe(eventos) : null
  if (resumen1) return <RequisitosIdentificados resumen={resumen1} incrustado />
  const resumen2 = numero === 2 ? arquitecturaDe(eventos) : null
  if (resumen2) return <ArquitecturaPropuesta resumen={resumen2} incrustado />
  const resumen3 = numero === 3 ? serviciosDe(eventos) : null
  if (resumen3) return <ServiciosGenerados resumen={resumen3} incrustado />
  const resultado4 = numero === 4 ? gate1De(eventos) : null
  if (resultado4) return <Gate1Servicios resultado={resultado4} incrustado />
  return null
}

/** Lo que hace cada fase y lo que cuesta, para decidir antes de lanzarla. */
const EXPLICACION = new Map<number, { intro: string; pasos: string[] }>([
  [1, {
    intro:
      'Extrae, normaliza y clasifica los requisitos del documento con el LLM. Es el punto de partida de las demás fases.',
    pasos: [],
  }],
  [2, {
    intro:
      'Revisa antes los requisitos de la fase 1: tipo, servicio sugerido y etiquetas de seguridad. La fase 2 parte de ellos y gasta llamadas al LLM, por eso no empieza sola.',
    pasos: [
      'El LLM propone la arquitectura (servicios, bases de datos y dependencias) y OPA la valida con reglas fijas. Si la rechaza, el LLM la corrige: hasta 3 intentos.',
      'Si OPA la aprueba, se redacta un ADR por decisión y por patrón de seguridad, y se genera el diagrama C4.',
      'Las decisiones quedan en Neo4j, enlazadas a los requisitos.',
    ],
  }],
  [3, {
    intro:
      'Revisa antes la arquitectura que aprobó OPA. La fase 3 genera un microservicio por cada servicio y gasta llamadas al LLM, por eso no empieza sola.',
    pasos: [
      'Cada servicio sale de la plantilla con las entidades de la arquitectura, sus rutas y los controles de seguridad, y se valida su estructura. El LLM solo propone los campos.',
      'Se comprueban las dependencias contra la lista permitida antes de instalar nada, y el servicio se compila con tsc.',
      'El LLM escribe la lógica de negocio de cada entidad y sus pruebas Jest: solo se queda lo que compila y lo que pasa.',
    ],
  }],
  [4, {
    intro:
      'Revisa con el Gate 1 el código que generó la fase 3, servicio por servicio. OPA decide si cada uno pasa o se rechaza.',
    pasos: [
      'Analiza cada servicio con tsc, ESLint con reglas de seguridad, Semgrep, Gitleaks (secretos), Trivy (dependencias y Dockerfile) y Hadolint.',
      'No usa el LLM, así que no gasta cuota.',
    ],
  }],
])
