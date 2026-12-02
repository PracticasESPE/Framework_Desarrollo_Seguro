import { describe, expect, it } from 'vitest'
import { enlace, leerRuta } from './ruta'

const ID = 'a'.repeat(32)

describe('leerRuta', () => {
  it('sin ruta, o con una que no existe, lleva al inicio', () => {
    expect(leerRuta('')).toEqual({ pagina: 'inicio' })
    expect(leerRuta('#/')).toEqual({ pagina: 'inicio' })
    expect(leerRuta('#/otra-cosa')).toEqual({ pagina: 'inicio' })
  })

  it('reconoce la lista de documentos', () => {
    expect(leerRuta('#/documentos')).toEqual({ pagina: 'documentos' })
  })

  it('reconoce un documento, con o sin fase', () => {
    expect(leerRuta(`#/documentos/${ID}`)).toEqual({ pagina: 'documento', id: ID, fase: null })
    expect(leerRuta(`#/documentos/${ID}/fase/3`)).toEqual({ pagina: 'documento', id: ID, fase: 3 })
  })

  it('no acepta ids con otro formato que el del motor', () => {
    expect(leerRuta('#/documentos/../../etc')).toEqual({ pagina: 'inicio' })
    expect(leerRuta(`#/documentos/${'A'.repeat(32)}`)).toEqual({ pagina: 'inicio' })
    expect(leerRuta(`#/documentos/${ID}x`)).toEqual({ pagina: 'inicio' })
  })

  it('una fase que no es un número entero deja elegir la fase a la página', () => {
    expect(leerRuta(`#/documentos/${ID}/fase/abc`)).toEqual({ pagina: 'documento', id: ID, fase: null })
    expect(leerRuta(`#/documentos/${ID}/fase/0`)).toEqual({ pagina: 'documento', id: ID, fase: null })
  })
})

describe('enlace', () => {
  it('es la inversa de leerRuta', () => {
    const rutas = [
      { pagina: 'inicio' },
      { pagina: 'documentos' },
      { pagina: 'documento', id: ID, fase: null },
      { pagina: 'documento', id: ID, fase: 2 },
    ] as const
    for (const ruta of rutas) expect(leerRuta(enlace(ruta))).toEqual(ruta)
  })
})
