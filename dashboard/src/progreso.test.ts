import { describe, expect, it } from 'vitest'
import type { Ejecucion } from './api'
import { ejecucionARecuperar, estadoDeFases, finDe, resultadoDe } from './progreso'
import { evento } from './pruebas/eventSourceSimulado'

const RESUMEN = {
  archivo: 'x.modelo_requisitos.json',
  funcionales: 1,
  no_funcionales: 0,
  descartadas: 0,
  etiquetas: {},
  requisitos: [],
  ejecucion_neo4j: null,
}

describe('estadoDeFases', () => {
  it('sigue el último avance y el estado de cada fase', () => {
    const eventos = [
      evento({ tipo: 'fase', fase: 1, estado: 'en_curso', mensaje: 'Adquisición', progreso: 0 }),
      evento({ tipo: 'avance', fase: 1, mensaje: 'Extrayendo', progreso: 0.1 }),
      evento({ tipo: 'avance', fase: 1, mensaje: 'Clasificando «3. Cuenta»', progreso: 0.5 }),
    ]
    expect(estadoDeFases(eventos).get(1)).toEqual({
      estado: 'en_curso',
      mensaje: 'Clasificando «3. Cuenta»',
      progreso: 0.5,
    })
    expect(estadoDeFases(eventos).has(2)).toBe(false) // sin eventos: pendiente
  })

  it('una fase fallida muestra el motivo', () => {
    const eventos = [
      evento({ tipo: 'fase', fase: 1, estado: 'en_curso', mensaje: 'Adquisición' }),
      evento({ tipo: 'avance', fase: 1, mensaje: 'Clasificando', progreso: 0.4 }),
      evento({ tipo: 'fase', fase: 1, estado: 'fallida', mensaje: 'Groq rechazó la clave' }),
    ]
    expect(estadoDeFases(eventos).get(1)).toEqual({
      estado: 'fallida',
      mensaje: 'Groq rechazó la clave',
      progreso: 0.4,
    })
  })

  it('el evento «fin» no tiene fase y no cambia ninguna', () => {
    const fin = evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' })
    expect(estadoDeFases([fin]).size).toBe(0)
    expect(finDe([fin])).toBe(fin)
  })

  it('devuelve el resultado de la fase', () => {
    expect(resultadoDe([evento({ tipo: 'avance', fase: 1 })])).toBeNull()
    expect(resultadoDe([evento({ tipo: 'resultado', fase: 1, resultado: RESUMEN })])).toBe(RESUMEN)
  })
})

describe('ejecucionARecuperar', () => {
  const base: Ejecucion = {
    id: 'e'.repeat(32),
    documento: 'f'.repeat(32),
    nombre_documento: 'tienda.docx',
    estado: 'completada',
    fase_actual: 2,
    progreso: 1,
    mensaje: null,
    cancelacion_pedida: false,
    inicio: '2026-11-09T15:00:00Z',
    fin: '2026-11-09T15:05:00Z',
  }

  it('prefiere la que está en marcha; si no hay, la más reciente', () => {
    const vieja = { ...base, id: '1'.repeat(32) }
    const enCurso = { ...base, id: '2'.repeat(32), estado: 'en_curso' as const, fase_actual: 3 }
    expect(ejecucionARecuperar([vieja, enCurso])).toEqual({
      id: enCurso.id,
      documento: base.documento,
      nombreDocumento: 'tienda.docx',
      fase: 3,
    })
    expect(ejecucionARecuperar([vieja])?.id).toBe(vieja.id)
    expect(ejecucionARecuperar([])).toBeNull()
  })

  it('una fase 1 que aún no publicó nada no tiene fase_actual', () => {
    expect(ejecucionARecuperar([{ ...base, fase_actual: null }])?.fase).toBe(1)
  })

  it('antes del primer evento usa la fase que se pidió al lanzarla', () => {
    expect(ejecucionARecuperar([{ ...base, fase: 3, fase_actual: null }])?.fase).toBe(3)
  })
})
