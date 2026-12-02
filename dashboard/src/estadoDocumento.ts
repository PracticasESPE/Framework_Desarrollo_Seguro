import type { EstadoDocumento, EstadoFaseDocumento } from './api'
import type { EstadoFase } from './progreso'

/** La fase que sigue para el documento: lo que la persona tiene pendiente. */
export function resumenDeEstado(estado: EstadoDocumento | null | undefined): {
  texto: string
  clase: string
} {
  // null: el motor respondió con un error; undefined: todavía no ha respondido.
  if (estado === null) return { texto: 'No se pudo leer el estado', clase: 'estado--error' }
  if (!estado) return { texto: '', clase: '' }
  const enCurso = estado.fases.find((f) => f.estado === 'en_curso')
  if (enCurso) return { texto: `En curso: fase ${enCurso.fase}`, clase: 'estado--curso' }
  const incompleta = estado.fases.find((f) => f.estado === 'incompleta')
  if (incompleta) {
    return {
      texto: `Fase ${incompleta.fase} incompleta (${incompleta.detalle ?? 'faltan partes'})`,
      clase: 'estado--aviso',
    }
  }
  const pendiente = estado.fases.find((f) => f.estado === 'pendiente')
  if (pendiente) {
    if (pendiente.fase === 1) return { texto: 'Sin procesar', clase: '' }
    // El siguiente paso no es un problema: solo lo que salió mal o quedó a medias se destaca.
    if (pendiente.fase === 4) return { texto: 'Falta el Gate 1', clase: '' }
    return { texto: `Falta la fase ${pendiente.fase}`, clase: '' }
  }
  const conHallazgos = estado.fases.find((f) => f.estado === 'con_hallazgos')
  if (conHallazgos) {
    const gate1 = estado.gate1
    return {
      texto: gate1
        ? `Gate 1: ${gate1.aprobados} de ${gate1.servicios.length} aprobados`
        : `Gate 1: ${conHallazgos.detalle ?? 'con hallazgos'}`,
      clase: 'estado--aviso',
    }
  }
  return { texto: `Las ${estado.fases.length} fases hechas`, clase: 'estado--ok' }
}

function faseDe(estado: EstadoDocumento, numero: number) {
  return estado.fases.find((f) => f.fase === numero)
}

/** Si la fase dejó algo que mostrar: las fases 3 y 4 lo traen en el estado; las 1 y 2, del disco. */
export function tieneDetalle(fase: number, estado: EstadoDocumento): boolean {
  const de = faseDe(estado, fase)
  if (!de || de.estado === 'pendiente') return false
  if (fase === 3) return estado.servicios !== null
  if (fase === 4) return estado.gate1 !== null
  return true
}

const HECHAS: EstadoFaseDocumento[] = ['completada', 'incompleta', 'con_hallazgos']

/** Las fases que dejaron algo en disco: las que se pueden ver y desde las que se puede seguir. */
export function faseHecha(estado: EstadoDocumento, numero: number): boolean {
  const fase = faseDe(estado, numero)
  return fase !== undefined && HECHAS.includes(fase.estado)
}

/** Cómo se ve una fase en la pista del documento. «fuera»: el dashboard todavía no la lanza. */
export type ClaveFase =
  | 'hecha'
  | 'incompleta'
  | 'con_hallazgos'
  | 'en_curso'
  | 'fallida'
  | 'cancelada'
  | 'pendiente'
  | 'fuera'

export interface SituacionFase {
  clave: ClaveFase
  texto: string
}

const DEL_DISCO: Record<EstadoFaseDocumento, SituacionFase> = {
  completada: { clave: 'hecha', texto: 'Hecha' },
  incompleta: { clave: 'incompleta', texto: 'Incompleta' },
  con_hallazgos: { clave: 'con_hallazgos', texto: 'Con hallazgos' },
  en_curso: { clave: 'en_curso', texto: 'En curso' },
  pendiente: { clave: 'pendiente', texto: 'Pendiente' },
}

const EN_VIVO: Partial<Record<EstadoFase['estado'], SituacionFase>> = {
  en_curso: { clave: 'en_curso', texto: 'En curso' },
  fallida: { clave: 'fallida', texto: 'Fallida' },
  cancelada: { clave: 'cancelada', texto: 'Cancelada' },
}

/** Lo que puede decir el disco de una fase cuya ejecución acaba de terminar bien sin releerlo. */
const SIN_RELEER: EstadoFaseDocumento[] = ['en_curso', 'pendiente']

/**
 * La situación de una fase del documento. Mientras corre, o si falla o se cancela, manda lo que
 * llega en vivo del motor; si termina bien, manda el disco, que dice si quedó completa, salvo
 * que aún no se haya vuelto a leer.
 */
export function situacionDeFase(
  numero: number,
  estado: EstadoDocumento | undefined,
  vivo?: EstadoFase,
): SituacionFase {
  const enVivo = vivo && EN_VIVO[vivo.estado]
  if (enVivo) return enVivo
  if (!estado) return DEL_DISCO.pendiente
  const fase = faseDe(estado, numero)
  if (!fase) return { clave: 'fuera', texto: 'Aún no disponible' }
  if (vivo?.estado === 'completada' && SIN_RELEER.includes(fase.estado)) return DEL_DISCO.completada
  return DEL_DISCO[fase.estado]
}

/** La fase que se abre si la URL no pide ninguna: la que corre o la primera que falta. */
export function faseSugerida(estado: EstadoDocumento | undefined, faseEnCurso?: number): number {
  if (faseEnCurso !== undefined) return faseEnCurso
  if (!estado || estado.fases.length === 0) return 1
  const falta = estado.fases.find((f) => !HECHAS.includes(f.estado))
  return (falta ?? estado.fases[estado.fases.length - 1]).fase
}
