import type { EstadoDocumento } from './api'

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
  if (!pendiente) return { texto: 'Las 3 fases hechas', clase: 'estado--ok' }
  if (pendiente.fase === 1) return { texto: 'Sin procesar', clase: '' }
  return { texto: `Falta la fase ${pendiente.fase}`, clase: 'estado--aviso' }
}
