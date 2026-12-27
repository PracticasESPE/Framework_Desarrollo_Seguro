import { useEffect, useState } from 'react'
import {
  avisarSiLaSesionVencio,
  rutaEventos,
  type Ejecucion,
  type EstadoEjecucion,
  type EventoEjecucion,
  type ResultadoGate1,
  type ResultadoGate2,
  type ResultadoPriorizacion,
  type ResultadoSistemaIntegrado,
  type ResumenFase1,
  type ResumenFase2,
  type ResumenFase3,
} from './api'

export interface EstadoFase {
  estado: EstadoEjecucion
  mensaje: string
  progreso: number | null
}

/** Estado de cada fase según los eventos recibidos. Las fases sin eventos están pendientes. */
export function estadoDeFases(eventos: EventoEjecucion[]): Map<number, EstadoFase> {
  const fases = new Map<number, EstadoFase>()
  for (const evento of eventos) {
    if (evento.fase === null) continue
    const anterior = fases.get(evento.fase)
    const progreso = evento.progreso ?? anterior?.progreso ?? null
    if (evento.tipo === 'fase' && evento.estado !== null) {
      // Al empezar o terminar se conserva el último avance; si falla o se cancela, el motivo.
      // Es la misma regla que estado_de_fases en orchestrator/ejecuciones.py.
      const detenida = evento.estado === 'fallida' || evento.estado === 'cancelada'
      const mensaje = detenida ? evento.mensaje : (anterior?.mensaje ?? evento.mensaje)
      fases.set(evento.fase, { estado: evento.estado, mensaje, progreso })
    } else {
      fases.set(evento.fase, {
        estado: anterior?.estado ?? 'en_curso',
        mensaje: evento.mensaje,
        progreso,
      })
    }
  }
  return fases
}

export function resultadoDe(eventos: EventoEjecucion[]): ResumenFase1 | null {
  return eventos.findLast((evento) => evento.resultado !== null)?.resultado ?? null
}

export function arquitecturaDe(eventos: EventoEjecucion[]): ResumenFase2 | null {
  return eventos.findLast((evento) => evento.arquitectura !== null)?.arquitectura ?? null
}

export function serviciosDe(eventos: EventoEjecucion[]): ResumenFase3 | null {
  return eventos.findLast((evento) => evento.servicios !== null)?.servicios ?? null
}

export function gate1De(eventos: EventoEjecucion[]): ResultadoGate1 | null {
  return eventos.findLast((evento) => evento.gate1 !== null)?.gate1 ?? null
}

export function priorizacionDe(eventos: EventoEjecucion[]): ResultadoPriorizacion | null {
  return eventos.findLast((evento) => evento.priorizacion != null)?.priorizacion ?? null
}

export function integracionDe(eventos: EventoEjecucion[]): ResultadoSistemaIntegrado | null {
  return eventos.findLast((evento) => evento.integracion != null)?.integracion ?? null
}

export function gate2De(eventos: EventoEjecucion[]): ResultadoGate2 | null {
  return eventos.findLast((evento) => evento.gate2 != null)?.gate2 ?? null
}

export function finDe(eventos: EventoEjecucion[]): EventoEjecucion | null {
  return eventos.find((evento) => evento.tipo === 'fin') ?? null
}

/** La ejecución que sigue el dashboard: el motor procesa una a la vez. */
export interface EjecucionSeguida {
  id: string
  documento: string
  nombreDocumento: string
  /** Fase que ejecuta. */
  fase: number
}

/**
 * Qué ejecución vuelve a seguir el dashboard al recargar la página: la que está en marcha o, si no
 * hay, la más reciente (el motor las lista de la más reciente a la más antigua). El flujo de eventos
 * reenvía todo lo ocurrido, así que su progreso y su final reaparecen como estaban.
 */
export function ejecucionARecuperar(ejecuciones: Ejecucion[]): EjecucionSeguida | null {
  const ejecucion = ejecuciones.find((e) => e.estado === 'en_curso') ?? ejecuciones[0]
  if (!ejecucion) return null
  return {
    id: ejecucion.id,
    documento: ejecucion.documento,
    nombreDocumento: ejecucion.nombre_documento,
    // La fase pedida se sabe desde que se lanza; fase_actual es null hasta su primer evento.
    // Las ejecuciones de un motor anterior no traen ninguna de las dos: solo podían ser la 1.
    fase: ejecucion.fase ?? ejecucion.fase_actual ?? 1,
  }
}

export type ConexionEventos = 'conectando' | 'abierta' | 'reconectando' | 'cerrada' | 'perdida'

interface Seguimiento {
  id: string | null
  eventos: EventoEjecucion[]
  conexion: ConexionEventos
}

/**
 * Sigue una ejecución con Server-Sent Events hasta el evento «fin». Si se corta la conexión,
 * EventSource se reconecta solo y el motor reenvía lo que faltaba (Last-Event-ID).
 */
export function useEventosEjecucion(idEjecucion: string | null): Omit<Seguimiento, 'id'> {
  const [seguimiento, setSeguimiento] = useState<Seguimiento>({
    id: null,
    eventos: [],
    conexion: 'conectando',
  })

  useEffect(() => {
    if (idEjecucion === null) return
    const fuente = new EventSource(rutaEventos(idEjecucion))
    // Cada cambio se guarda junto al id: al pasar a otra ejecución, lo de la anterior se descarta.
    const actualizar = (cambio: (previo: Seguimiento) => Partial<Seguimiento>) => {
      setSeguimiento((previo) => {
        const base: Seguimiento =
          previo.id === idEjecucion
            ? previo
            : { id: idEjecucion, eventos: [], conexion: 'conectando' }
        return { ...base, ...cambio(base) }
      })
    }

    fuente.onopen = () => actualizar(() => ({ conexion: 'abierta' }))
    fuente.onmessage = (mensaje: MessageEvent<string>) => {
      const evento = JSON.parse(mensaje.data) as EventoEjecucion
      if (evento.tipo === 'fin') fuente.close()
      actualizar((previo) => ({
        eventos: previo.eventos.some((e) => e.id === evento.id)
          ? previo.eventos
          : [...previo.eventos, evento],
        conexion: evento.tipo === 'fin' ? 'cerrada' : previo.conexion,
      }))
    }
    fuente.onerror = () => {
      const cerrada = fuente.readyState === EventSource.CLOSED
      actualizar(() => ({ conexion: cerrada ? 'perdida' : 'reconectando' }))
      if (cerrada) void avisarSiLaSesionVencio()
    }
    return () => fuente.close()
  }, [idEjecucion])

  if (idEjecucion === null || seguimiento.id !== idEjecucion) {
    return { eventos: [], conexion: 'conectando' }
  }
  return { eventos: seguimiento.eventos, conexion: seguimiento.conexion }
}
