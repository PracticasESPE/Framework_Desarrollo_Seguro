import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { DocumentoCargado, EstadoDocumento, FaseDelDocumento, ResumenFase3 } from '../api'
import { resumenDeEstado } from '../estadoDocumento'
import { DocumentosCargados } from './DocumentosCargados'

const DOCUMENTO: DocumentoCargado = {
  id: 'a'.repeat(32),
  nombre: 'citas.docx',
  formato: 'docx',
  tamano: 2048,
  sha256: 'c'.repeat(64),
  fecha: '2026-11-26T15:00:00Z',
}

const SERVICIOS = {
  documento: 'citas.docx',
  carpeta: 'x-2026',
  servicios: [],
  completos: 4,
} as unknown as ResumenFase3

function fase(
  numero: 1 | 2 | 3 | 4,
  estado: FaseDelDocumento['estado'],
  detalle: string | null = null,
): FaseDelDocumento {
  return {
    fase: numero,
    nombre: ['Requisitos', 'Arquitectura', 'Microservicios'][numero - 1],
    estado,
    detalle,
  }
}

function estado(...fases: FaseDelDocumento[]): EstadoDocumento {
  return { documento: DOCUMENTO.id, fases, servicios: null, gate1: null }
}

function simular(respuesta: EstadoDocumento | 'falla') {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(() =>
    respuesta === 'falla'
      ? Promise.reject(new Error('sin motor'))
      : Promise.resolve(
          new Response(JSON.stringify(respuesta), {
            headers: { 'Content-Type': 'application/json' },
          }),
        ),
  )
}

afterEach(() => vi.restoreAllMocks())

describe('resumenDeEstado', () => {
  it('dice qué falta en cada caso', () => {
    expect(resumenDeEstado(undefined).texto).toBe('')
    expect(
      resumenDeEstado(estado(fase(1, 'pendiente'), fase(2, 'pendiente'), fase(3, 'pendiente'))),
    ).toEqual({
      texto: 'Sin procesar',
      clase: '',
    })
    expect(
      resumenDeEstado(estado(fase(1, 'completada'), fase(2, 'pendiente'), fase(3, 'pendiente')))
        .texto,
    ).toBe('Falta la fase 2')
    expect(
      resumenDeEstado(
        estado(
          fase(1, 'completada'),
          fase(2, 'completada'),
          fase(3, 'incompleta', '4 de 6 servicios'),
        ),
      ).texto,
    ).toBe('Fase 3 incompleta (4 de 6 servicios)')
    expect(
      resumenDeEstado(estado(fase(1, 'completada'), fase(2, 'completada'), fase(3, 'completada')))
        .texto,
    ).toBe('Las 3 fases hechas')
    expect(
      resumenDeEstado(estado(fase(1, 'completada'), fase(2, 'en_curso'), fase(3, 'pendiente')))
        .texto,
    ).toBe('En curso: fase 2')
  })
})

describe('DocumentosCargados: fase 4', () => {
  const HECHAS = [
    fase(1, 'completada', '5'),
    fase(2, 'completada', '6 servicios'),
    fase(3, 'completada', '6 de 6 servicios'),
  ]

  it('ofrece pasar el Gate 1 cuando los servicios están generados', async () => {
    simular(estado(...HECHAS, fase(4, 'pendiente')))
    const alGate1 = vi.fn()
    const usuario = userEvent.setup()
    render(<DocumentosCargados documentos={[DOCUMENTO]} onGate1={alGate1} />)
    expect(await screen.findByText('Falta el Gate 1')).toBeInTheDocument()
    await usuario.click(screen.getByRole('button', { name: /citas\.docx/ }))
    expect(screen.getByText('Lista para empezar.')).toBeInTheDocument()
    await usuario.click(screen.getByRole('button', { name: 'Pasar el Gate 1 a citas.docx' }))
    expect(alGate1).toHaveBeenCalledWith(DOCUMENTO)
    expect(screen.queryByRole('button', { name: /Ver los hallazgos/ })).not.toBeInTheDocument()
  })

  it('sin servicios generados, el Gate 1 espera a la fase 3', async () => {
    simular(
      estado(
        fase(1, 'completada', '5'),
        fase(2, 'completada', '6'),
        fase(3, 'pendiente'),
        fase(4, 'pendiente'),
      ),
    )
    const usuario = userEvent.setup()
    render(<DocumentosCargados documentos={[DOCUMENTO]} onGate1={vi.fn()} />)
    await usuario.click(await screen.findByRole('button', { name: /citas\.docx/ }))
    expect(screen.getByText('Primero hay que terminar la fase 3.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Pasar el Gate 1/ })).not.toBeInTheDocument()
  })

  it('con hallazgos permite volver a pasarlo o verlos, y no si hay otra ejecución en curso', async () => {
    const resultado = {
      documento: 'citas.docx',
      carpeta: 'x',
      servicios: Array.from({ length: 6 }, (_, posicion) => ({
        servicio: `servicio-${posicion}`,
        aprobado: posicion < 4,
        justificacion: '',
        bloqueantes: [],
        compila: true,
        herramientas: {},
        hallazgos: 0,
      })),
      segundos: 1,
      aprobados: 4,
    }
    simular({
      ...estado(...HECHAS, fase(4, 'con_hallazgos', '4 de 6 servicios aprobados')),
      gate1: resultado,
    })
    const alGate1 = vi.fn()
    const alVer = vi.fn()
    const usuario = userEvent.setup()
    const { rerender } = render(
      <DocumentosCargados documentos={[DOCUMENTO]} onGate1={alGate1} onVerGate1={alVer} />,
    )
    expect(await screen.findByText('Gate 1: 4 de 6 aprobados')).toBeInTheDocument()
    await usuario.click(screen.getByRole('button', { name: /citas\.docx/ }))
    await usuario.click(
      screen.getByRole('button', { name: 'Ver los hallazgos del Gate 1 de citas.docx' }),
    )
    expect(alVer).toHaveBeenCalledWith(DOCUMENTO, resultado)
    await usuario.click(
      screen.getByRole('button', { name: 'Volver a pasar el Gate 1 a citas.docx' }),
    )
    expect(alGate1).toHaveBeenCalledWith(DOCUMENTO)

    rerender(
      <DocumentosCargados documentos={[DOCUMENTO]} ocupado onGate1={alGate1} onVerGate1={alVer} />,
    )
    expect(
      screen.getByRole('button', { name: 'Volver a pasar el Gate 1 a citas.docx' }),
    ).toBeDisabled()
    // Verlo no gasta nada: sigue disponible.
    expect(
      screen.getByRole('button', { name: 'Ver los hallazgos del Gate 1 de citas.docx' }),
    ).toBeEnabled()
  })

  it('avisa al padre de las fases del documento abierto', async () => {
    simular(estado(...HECHAS, fase(4, 'pendiente')))
    const alAbrir = vi.fn<(estado: EstadoDocumento | undefined) => void>()
    const usuario = userEvent.setup()
    render(<DocumentosCargados documentos={[DOCUMENTO]} onEstadoAbierto={alAbrir} />)
    await screen.findByText('Falta el Gate 1')
    expect(alAbrir).toHaveBeenLastCalledWith(undefined)
    await usuario.click(screen.getByRole('button', { name: /citas\.docx/ }))
    expect(alAbrir.mock.lastCall?.[0]?.fases).toHaveLength(4)
  })
})

describe('DocumentosCargados', () => {
  it('muestra el estado de cada documento sin abrirlo', async () => {
    simular(
      estado(
        fase(1, 'completada', '5 requisitos'),
        fase(2, 'completada', '3 servicios'),
        fase(3, 'incompleta', '2 de 3 servicios'),
      ),
    )
    render(<DocumentosCargados documentos={[DOCUMENTO]} />)
    expect(await screen.findByText('Fase 3 incompleta (2 de 3 servicios)')).toBeInTheDocument()
  })

  it('al abrir un documento lista sus fases y detalles', async () => {
    simular(
      estado(fase(1, 'completada', '5 requisitos'), fase(2, 'pendiente'), fase(3, 'pendiente')),
    )
    const usuario = userEvent.setup()
    render(<DocumentosCargados documentos={[DOCUMENTO]} />)
    const abrir = await screen.findByRole('button', { name: /citas\.docx/ })
    expect(abrir).toHaveAttribute('aria-expanded', 'false')
    await usuario.click(abrir)
    expect(abrir).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('5 requisitos')).toBeInTheDocument()
    expect(screen.getByText('Lista para empezar.')).toBeInTheDocument()
    expect(screen.getByText('Primero hay que terminar la fase 2.')).toBeInTheDocument()
  })

  it('ofrece seguir con la fase 2 y con la 3 solo cuando la anterior está hecha', async () => {
    simular(
      estado(fase(1, 'completada', '5 requisitos'), fase(2, 'pendiente'), fase(3, 'pendiente')),
    )
    const alProponer = vi.fn()
    const alGenerar = vi.fn()
    const usuario = userEvent.setup()
    render(
      <DocumentosCargados documentos={[DOCUMENTO]} onProponer={alProponer} onGenerar={alGenerar} />,
    )
    await usuario.click(await screen.findByRole('button', { name: /citas\.docx/ }))
    expect(
      screen.queryByRole('button', { name: /Generar los microservicios/ }),
    ).not.toBeInTheDocument()
    await usuario.click(
      screen.getByRole('button', { name: 'Proponer la arquitectura de citas.docx' }),
    )
    expect(alProponer).toHaveBeenCalledWith(DOCUMENTO)
    expect(alGenerar).not.toHaveBeenCalled()
  })

  it('reanuda la fase 3 incompleta o la repite entera, y muestra lo guardado', async () => {
    simular({
      ...estado(
        fase(1, 'completada', '5'),
        fase(2, 'completada', '6 servicios'),
        fase(3, 'incompleta', '4 de 6 servicios'),
      ),
      servicios: SERVICIOS,
    })
    const alGenerar = vi.fn()
    const alVer = vi.fn()
    const usuario = userEvent.setup()
    render(
      <DocumentosCargados documentos={[DOCUMENTO]} onGenerar={alGenerar} onVerServicios={alVer} />,
    )
    await usuario.click(await screen.findByRole('button', { name: /citas\.docx/ }))

    await usuario.click(
      screen.getByRole('button', { name: 'Generar los servicios que faltan de citas.docx' }),
    )
    expect(alGenerar).toHaveBeenLastCalledWith(DOCUMENTO, true)
    await usuario.click(
      screen.getByRole('button', { name: 'Volver a generar todos los servicios de citas.docx' }),
    )
    expect(alGenerar).toHaveBeenLastCalledWith(DOCUMENTO, false)
    await usuario.click(
      screen.getByRole('button', { name: 'Ver los servicios generados de citas.docx' }),
    )
    expect(alVer).toHaveBeenCalledWith(DOCUMENTO, SERVICIOS)
  })

  it('con una ejecución en curso no deja lanzar otra fase', async () => {
    simular(
      estado(
        fase(1, 'completada', '5'),
        fase(2, 'completada', '6 servicios'),
        fase(3, 'pendiente'),
      ),
    )
    const usuario = userEvent.setup()
    render(<DocumentosCargados documentos={[DOCUMENTO]} ocupado onGenerar={vi.fn()} />)
    await usuario.click(await screen.findByRole('button', { name: /citas\.docx/ }))
    expect(
      screen.getByRole('button', { name: 'Generar los microservicios de citas.docx' }),
    ).toBeDisabled()
  })

  it('si el motor no responde, lo dice al abrir el documento', async () => {
    simular('falla')
    const usuario = userEvent.setup()
    render(<DocumentosCargados documentos={[DOCUMENTO]} />)
    await usuario.click(await screen.findByRole('button', { name: /citas\.docx/ }))
    await waitFor(() =>
      expect(
        screen.getByText('No se pudo leer qué fases tiene este documento.'),
      ).toBeInTheDocument(),
    )
  })
})
