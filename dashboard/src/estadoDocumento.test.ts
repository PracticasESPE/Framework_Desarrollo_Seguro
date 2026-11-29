import { describe, expect, it } from 'vitest'
import type { EstadoDocumento, FaseDelDocumento } from './api'
import { fasesDeDisco, resumenDeEstado } from './estadoDocumento'

function fase(
  numero: 1 | 2 | 3 | 4,
  estado: FaseDelDocumento['estado'],
  detalle: string | null = null,
): FaseDelDocumento {
  return { fase: numero, nombre: `Fase ${numero}`, estado, detalle }
}

function documento(...fases: FaseDelDocumento[]): EstadoDocumento {
  return { documento: 'x', fases, servicios: null, gate1: null }
}

describe('resumenDeEstado con la fase 4', () => {
  it('dice qué falta del Gate 1 y cómo terminó', () => {
    const hechas = [fase(1, 'completada'), fase(2, 'completada'), fase(3, 'completada')]
    // Lo que falta no se destaca: solo lo que salió mal o quedó a medias.
    expect(resumenDeEstado(documento(...hechas, fase(4, 'pendiente')))).toEqual({
      texto: 'Falta el Gate 1',
      clase: '',
    })
    expect(
      resumenDeEstado(documento(...hechas, fase(4, 'con_hallazgos', '4 de 6 servicios aprobados'))),
    ).toEqual({ texto: 'Gate 1: 4 de 6 servicios aprobados', clase: 'estado--aviso' })
    expect(
      resumenDeEstado(documento(...hechas, fase(4, 'completada', '6 de 6 aprobados'))),
    ).toEqual({
      texto: 'Las 4 fases hechas',
      clase: 'estado--ok',
    })
    expect(resumenDeEstado(documento(...hechas, fase(4, 'en_curso'))).texto).toBe(
      'En curso: fase 4',
    )
  })

  it('una fase 3 incompleta pesa más que el Gate 1 pendiente', () => {
    const estado = documento(
      fase(1, 'completada'),
      fase(2, 'completada'),
      fase(3, 'incompleta', '4 de 6 servicios'),
      fase(4, 'pendiente'),
    )
    expect(resumenDeEstado(estado).texto).toBe('Fase 3 incompleta (4 de 6 servicios)')
  })
})

describe('fasesDeDisco', () => {
  it('marca como completadas las fases que dejaron algo en disco, con su detalle', () => {
    const fases = fasesDeDisco(
      documento(
        fase(1, 'completada', '5 requisitos'),
        fase(2, 'pendiente'),
        fase(3, 'incompleta', '4 de 6 servicios'),
        fase(4, 'con_hallazgos', '2 de 4 servicios aprobados'),
      ),
    )
    expect([...fases.keys()]).toEqual([1, 3, 4])
    expect(fases.get(1)).toEqual({ estado: 'completada', mensaje: '5 requisitos', progreso: 1 })
    expect(fases.get(4)?.mensaje).toBe('2 de 4 servicios aprobados')
  })

  it('sin estado no hay fases', () => {
    expect(fasesDeDisco(undefined).size).toBe(0)
  })
})
