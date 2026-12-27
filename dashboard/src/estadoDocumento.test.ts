import { describe, expect, it } from 'vitest'
import type { EstadoDocumento, FaseDelDocumento } from './api'
import { faseSugerida, resumenDeEstado, situacionDeFase } from './estadoDocumento'

function fase(
  numero: 1 | 2 | 3 | 4,
  estado: FaseDelDocumento['estado'],
  detalle: string | null = null,
): FaseDelDocumento {
  return { fase: numero, nombre: `Fase ${numero}`, estado, detalle }
}

function documento(...fases: FaseDelDocumento[]): EstadoDocumento {
  const sinPosteriores = { priorizacion: null, correcciones: null, integracion: null, gate2: null }
  return { documento: 'x', fases, servicios: null, gate1: null, ...sinPosteriores }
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

describe('resumenDeEstado', () => {
  it('dice qué falta en cada caso', () => {
    expect(resumenDeEstado(undefined).texto).toBe('')
    expect(resumenDeEstado(null)).toEqual({
      texto: 'No se pudo leer el estado',
      clase: 'estado--error',
    })
    expect(resumenDeEstado(documento(fase(1, 'pendiente'), fase(2, 'pendiente')))).toEqual({
      texto: 'Sin procesar',
      clase: '',
    })
    expect(resumenDeEstado(documento(fase(1, 'completada'), fase(2, 'pendiente'))).texto).toBe(
      'Falta la fase 2',
    )
    expect(
      resumenDeEstado(documento(fase(1, 'completada'), fase(2, 'completada'), fase(3, 'completada')))
        .texto,
    ).toBe('Las 3 fases hechas')
    expect(resumenDeEstado(documento(fase(1, 'completada'), fase(2, 'en_curso'))).texto).toBe(
      'En curso: fase 2',
    )
  })
})

describe('situacionDeFase', () => {
  const estado = documento(
    fase(1, 'completada', '5 requisitos'),
    fase(2, 'completada'),
    fase(3, 'incompleta', '4 de 6 servicios'),
    fase(4, 'pendiente'),
  )

  it('sale de lo que dejó cada fase en disco', () => {
    expect(situacionDeFase(1, estado)).toEqual({ clave: 'hecha', texto: 'Hecha' })
    expect(situacionDeFase(3, estado)).toEqual({ clave: 'incompleta', texto: 'Incompleta' })
    expect(situacionDeFase(4, estado)).toEqual({ clave: 'pendiente', texto: 'Pendiente' })
  })

  it('las fases que el dashboard todavía no lanza se distinguen de las pendientes', () => {
    expect(situacionDeFase(7, estado)).toEqual({ clave: 'fuera', texto: 'Aún no disponible' })
    // Mientras se lee el estado no se sabe cuáles son: todas pendientes.
    expect(situacionDeFase(7, undefined)).toEqual({ clave: 'pendiente', texto: 'Pendiente' })
  })

  it('lo que llega en vivo del motor pesa más que el disco mientras la fase corre o si falla', () => {
    const vivo = (e: 'en_curso' | 'fallida' | 'cancelada' | 'completada') => ({
      estado: e,
      mensaje: '',
      progreso: 0.4,
    })
    expect(situacionDeFase(4, estado, vivo('en_curso'))).toEqual({ clave: 'en_curso', texto: 'En curso' })
    expect(situacionDeFase(2, estado, vivo('fallida'))).toEqual({ clave: 'fallida', texto: 'Fallida' })
    expect(situacionDeFase(2, estado, vivo('cancelada')).clave).toBe('cancelada')
    // Al terminar bien, manda el disco: la fase 3 puede quedar incompleta aunque la ejecución acabe.
    expect(situacionDeFase(3, estado, vivo('completada')).clave).toBe('incompleta')
    // Si el disco aún dice «en curso» (no se ha vuelto a leer), ya está hecha.
    const releyendo = documento(fase(1, 'en_curso'))
    expect(situacionDeFase(1, releyendo, vivo('completada')).clave).toBe('hecha')
    // Lo mismo si el disco se leyó antes de que empezara: no parpadea a «Pendiente» al terminar.
    expect(situacionDeFase(4, estado, vivo('completada')).clave).toBe('hecha')
  })
})

describe('faseSugerida', () => {
  it('abre la fase en curso o la primera que falta', () => {
    const estado = documento(
      fase(1, 'completada'),
      fase(2, 'completada'),
      fase(3, 'pendiente'),
      fase(4, 'pendiente'),
    )
    expect(faseSugerida(estado)).toBe(3)
    expect(faseSugerida(estado, 2)).toBe(2)
    expect(faseSugerida(undefined)).toBe(1)
  })

  it('con todo hecho abre la última fase', () => {
    const estado = documento(
      fase(1, 'completada'),
      fase(2, 'completada'),
      fase(3, 'completada'),
      fase(4, 'con_hallazgos'),
    )
    expect(faseSugerida(estado)).toBe(4)
  })
})
