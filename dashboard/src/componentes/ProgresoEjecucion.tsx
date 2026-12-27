import { useEffect, useId, useRef, useState } from 'react'
import type { EstadoEjecucion, EventoEjecucion } from '../api'
import { finDe, type ConexionEventos } from '../progreso'

const HORA = new Intl.DateTimeFormat('es-EC', { timeStyle: 'medium' })

interface Props {
  /** Fase que sigue la ejecución; cambia los textos (la 1 si no tiene propios). */
  fase?: number
  nombreDocumento: string
  eventos: EventoEjecucion[]
  conexion: ConexionEventos
  /** Pide al motor que cancele la ejecución; si falla, se muestra el motivo. */
  onCancelar?: () => Promise<void>
}

type Cancelacion = { tipo: 'nada' } | { tipo: 'pedida' } | { tipo: 'error'; mensaje: string }

const TEXTOS_FASE1 = {
  titulo: 'Progreso de la ejecución',
  intro: 'Fase 1 con %: extracción, normalización y clasificación de los requisitos con el LLM.',
  reintento: 'volver a procesar el documento',
}

const TEXTOS_FASE2 = {
  titulo: 'Progreso de la fase 2',
  intro:
    'Fase 2 con %: el LLM propone la arquitectura, OPA la valida y, si la aprueba, se redactan los ADR y el diagrama C4.',
  reintento: 'volver a lanzar la fase 2',
}

const TEXTOS_FASE3 = {
  titulo: 'Progreso de la fase 3',
  intro:
    'Fase 3 con %: un microservicio por servicio de la arquitectura, con la plantilla, la lógica de negocio del LLM verificada con tsc y sus pruebas con Jest.',
  reintento: 'volver a lanzar la fase 3',
}

const TEXTOS_FASE4 = {
  titulo: 'Progreso del Gate 1',
  intro:
    'Fase 4 con %: tsc, ESLint, Semgrep, Gitleaks, Trivy y Hadolint sobre cada servicio generado, y OPA decide si lo aprueba. No usa el LLM; tarda unos 2 minutos por servicio.',
  reintento: 'volver a pasar el Gate 1',
}

const TEXTOS_FASE5 = {
  titulo: 'Progreso de la priorización',
  intro: 'Fase 5 con %: se identifican y ordenan los hallazgos de los servicios generados.',
  reintento: 'volver a priorizar',
}

const TEXTOS_FASE6 = {
  titulo: 'Progreso de las correcciones',
  intro:
    'Fase 6 con %: la IA propone un cambio por archivo y cada uno se prueba en una copia con tsc, Jest y ESLint. Tarda alrededor de un minuto por archivo.',
  reintento: 'volver a buscar correcciones',
}

const TEXTOS_FASE7 = {
  titulo: 'Progreso de la integración',
  intro: 'Fase 7 con %: se escriben el Docker Compose, las rutas del gateway y el realm.',
  reintento: 'volver a integrar',
}

const TEXTOS_FASE8 = {
  titulo: 'Progreso del Gate 2',
  intro:
    'Fase 8 con %: contrato OpenAPI de cada servicio, Spectral, Conftest sobre el Compose y la decisión de OPA. No usa el LLM; tarda varios minutos.',
  reintento: 'volver a pasar el Gate 2',
}

const TEXTOS = new Map([
  [1, TEXTOS_FASE1],
  [2, TEXTOS_FASE2],
  [3, TEXTOS_FASE3],
  [4, TEXTOS_FASE4],
  [5, TEXTOS_FASE5],
  [6, TEXTOS_FASE6],
  [7, TEXTOS_FASE7],
  [8, TEXTOS_FASE8],
])

export function ProgresoEjecucion({
  fase = 1,
  nombreDocumento,
  eventos,
  conexion,
  onCancelar,
}: Props) {
  const textos = TEXTOS.get(fase) ?? TEXTOS_FASE1
  const [antes, despues] = textos.intro.split('%')
  const idTitulo = useId()
  const idRegistro = useId()
  // El registro de eventos puede recogerse para no tener que bajar por la página.
  const [recogido, setRecogido] = useState(false)
  const fin = finDe(eventos)
  const progreso = eventos.findLast((evento) => evento.progreso !== null)?.progreso ?? 0
  const estado = fin?.estado ?? 'en_curso'
  const porcentaje = estado === 'completada' ? 100 : Math.round(progreso * 100)
  const registro = useRef<HTMLOListElement>(null)
  const [cancelacion, setCancelacion] = useState<Cancelacion>({ tipo: 'nada' })
  const puedeCancelar = onCancelar && !fin && conexion !== 'perdida'

  async function cancelar() {
    if (!onCancelar) return
    setCancelacion({ tipo: 'pedida' })
    try {
      await onCancelar()
    } catch (error) {
      const mensaje = error instanceof Error ? error.message : 'No se pudo cancelar la ejecución'
      setCancelacion({ tipo: 'error', mensaje })
    }
  }

  // El registro tiene altura fija: cada evento nuevo lo desplaza hasta el final.
  useEffect(() => {
    const lista = registro.current
    if (lista) lista.scrollTop = lista.scrollHeight
  }, [eventos.length])

  return (
    <section className="tarjeta" aria-labelledby={idTitulo}>
      <div className="tarjeta__cabecera">
        <h2 id={idTitulo}>{textos.titulo}</h2>
        <Insignia estado={estado} conexion={conexion} />
        <button
          type="button"
          className="tarjeta__alternar"
          aria-expanded={!recogido}
          aria-controls={idRegistro}
          aria-label={recogido ? 'Desplegar el registro de eventos' : 'Recoger el registro de eventos'}
          onClick={() => setRecogido((previo) => !previo)}
        />
      </div>
      <p className="tarjeta__intro">
        {antes}
        <strong>{nombreDocumento}</strong>
        {despues} Los eventos llegan en tiempo real desde el motor.
      </p>

      <div className="progreso">
        <progress
          className={`progreso__barra progreso__barra--${estado}`}
          max={100}
          value={porcentaje}
          aria-label={textos.titulo}
        />
        <span className="progreso__valor">{porcentaje} %</span>
        {puedeCancelar && (
          <button
            type="button"
            className="boton boton--peligro"
            disabled={cancelacion.tipo === 'pedida'}
            onClick={() => void cancelar()}
          >
            {cancelacion.tipo === 'pedida' ? 'Cancelando…' : 'Cancelar'}
          </button>
        )}
      </div>
      {cancelacion.tipo === 'pedida' && !fin && (
        <p className="vacio" role="status">
          El motor se detendrá en cuanto termine el paso en curso.
        </p>
      )}
      {cancelacion.tipo === 'error' && !fin && (
        <p className="aviso aviso--error" role="alert">
          {cancelacion.mensaje}
        </p>
      )}

      {conexion === 'perdida' && !fin && (
        <p className="aviso aviso--error" role="alert">
          Se perdió la conexión con el motor. Si se reinició la API, puedes {textos.reintento}.
        </p>
      )}
      {fin?.estado === 'fallida' && (
        <p className="aviso aviso--error" role="alert">
          {fin.mensaje}
        </p>
      )}
      {fin?.estado === 'cancelada' && (
        <p className="aviso" role="status">
          {fin.mensaje}. Puedes {textos.reintento} cuando quieras.
        </p>
      )}

      <div id={idRegistro} hidden={recogido}>
      <ol className="eventos" role="log" aria-label="Eventos de la ejecución" ref={registro}>
        {eventos.map((evento) => (
          <li
            key={evento.id}
            className={`evento evento--${evento.tipo}${evento.estado ? ` evento--${evento.estado}` : ''}`}
          >
            <time className="evento__hora" dateTime={evento.fecha}>
              {HORA.format(new Date(evento.fecha))}
            </time>
            <span>{textoDelEvento(evento)}</span>
          </li>
        ))}
        {eventos.length === 0 && <li className="evento vacio">Esperando al motor…</li>}
      </ol>
      </div>
    </section>
  )
}

function textoDelEvento(evento: EventoEjecucion): string {
  if (evento.tipo !== 'fase' || evento.fase === null || evento.estado === null) {
    return evento.mensaje
  }
  return `${accionDeFase(evento.estado)} la fase ${evento.fase}: ${evento.mensaje}`
}

function accionDeFase(estado: EstadoEjecucion): string {
  switch (estado) {
    case 'en_curso':
      return 'Empieza'
    case 'completada':
      return 'Termina'
    case 'fallida':
      return 'Falla'
    case 'cancelada':
      return 'Se cancela'
  }
}

function Insignia({ estado, conexion }: { estado: EstadoEjecucion; conexion: ConexionEventos }) {
  if (estado === 'completada') return <span className="estado estado--ok">Completada</span>
  if (estado === 'fallida') return <span className="estado estado--error">Fallida</span>
  if (estado === 'cancelada') return <span className="estado">Cancelada</span>
  if (conexion === 'reconectando') return <span className="estado">Reconectando…</span>
  if (conexion === 'perdida') return <span className="estado estado--error">Sin conexión</span>
  return <span className="estado estado--curso">En curso</span>
}
