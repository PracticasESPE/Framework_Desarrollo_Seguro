import type { EstadoDocumento } from './api'
import type { EstadoFase } from './progreso'

/** La fase que sigue para el documento: lo que la persona tiene pendiente. */
export function resumenDeEstado(estado: EstadoDocumento | undefined): {
  texto: string
  clase: string
} {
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

/** Si la fase dejó algo que mostrar: las fases 3 y 4 lo traen en el estado; las 1 y 2, del disco. */
export function tieneDetalle(fase: number, estado: EstadoDocumento): boolean {
  const de = estado.fases.find((f) => f.fase === fase)
  if (!de || de.estado === 'pendiente') return false
  if (fase === 3) return estado.servicios !== null
  if (fase === 4) return estado.gate1 !== null
  return true
}

/**
 * Lo que dejó cada fase en disco para el documento, con la forma que usa la lista de fases del
 * pipeline: así muestra las fases hechas aunque no se hayan ejecutado en esta sesión. Lo que
 * llega por eventos en esta sesión tiene prioridad sobre esto.
 */
export function fasesDeDisco(estado: EstadoDocumento | undefined): Map<number, EstadoFase> {
  const fases = new Map<number, EstadoFase>()
  for (const fase of estado?.fases ?? []) {
    if (
      fase.estado === 'completada' ||
      fase.estado === 'incompleta' ||
      fase.estado === 'con_hallazgos'
    ) {
      fases.set(fase.fase, { estado: 'completada', mensaje: fase.detalle ?? '', progreso: 1 })
    }
  }
  return fases
}
