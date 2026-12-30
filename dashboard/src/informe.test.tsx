import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { InformeEvidencia } from './api'
import { InformeDocumento } from './componentes/InformeDocumento'

const ID = 'a'.repeat(32)

const INFORME: InformeEvidencia = {
  fecha: '2026-12-30T17:00:00Z',
  metricas: {
    seguridad: {
      gates: [
        { gate: 1, aprobado: true, hallazgos: { alta: 0 }, exceptuados: 0, justificacion: 'bien' },
        { gate: 2, aprobado: false, hallazgos: null, exceptuados: 0, justificacion: 'TLS' },
      ],
    },
    calidad: { entidades: 31, entidades_con_logica: 26, pruebas: null, pruebas_fallidas: null },
    arquitectura: { requisitos_trazados_pct: 88.6 },
    eficiencia: { tokens: null },
  },
  matriz: {
    filas: [
      {
        id: 'RF-03',
        texto: 'El paciente se registra <script>',
        decisiones: ['D-01'],
        servicios: ['auth'],
        archivos: ['auth/src/cuenta.service.ts'],
        controles: ['ASVS-V3.5.3'],
        cobertura: 'implementado',
      },
    ],
    por_cobertura: { implementado: 1, pendiente: 0 },
    explicacion: { implementado: 'La lógica declara que lo cumple', pendiente: 'Falta' },
  },
  avisos: ['Sin PDF: a este equipo le faltan las librerías de Pango.'],
  formatos: ['html', 'json'],
  vigente: true,
}

function json(cuerpo: unknown, status = 200) {
  return new Response(JSON.stringify(cuerpo), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function mostrar(procesando = false) {
  render(<InformeDocumento id={ID} procesando={procesando} version="1" />)
}

afterEach(() => vi.restoreAllMocks())

describe('Informe de evidencia', () => {
  it('sin informe se ofrece generarlo y, al hacerlo, muestra gates, métricas y matriz', async () => {
    const api = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(json({ detail: 'Todavía no se ha generado el informe' }, 404))
      .mockResolvedValueOnce(json(INFORME))
    mostrar()
    await userEvent.click(await screen.findByRole('button', { name: 'Generar informe' }))

    expect(await screen.findByText('26 de 31')).toBeInTheDocument()
    expect(api).toHaveBeenLastCalledWith(`/documentos/${ID}/informe`, { method: 'POST' })
    expect(screen.getByText('Gate 2').nextSibling).toHaveTextContent('Rechazado')
    expect(screen.getByText(/Sin PDF/)).toBeInTheDocument()
    const tabla = screen.getByRole('table', { hidden: true })
    expect(within(tabla).getByText('cuenta.service.ts')).toBeInTheDocument()
    expect(within(tabla).getByText('El paciente se registra <script>')).toBeInTheDocument()
  })

  it('un dato que falta dice «Sin datos», no cero', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(INFORME))
    mostrar()
    expect((await screen.findByText('Pruebas en verde')).nextSibling).toHaveTextContent('Sin datos')
    expect(screen.getByText('Tokens del LLM').nextSibling).toHaveTextContent('Sin datos')
  })

  it('solo ofrece descargar los formatos que existen', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(INFORME))
    mostrar()
    expect(await screen.findByRole('button', { name: 'Descargar HTML' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: 'Descargar PDF' })).not.toBeInTheDocument()
  })

  it('avisa si quedó desactualizado', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json({ ...INFORME, vigente: false }))
    mostrar()
    expect(await screen.findByText('Desactualizado')).toBeInTheDocument()
  })

  it('no se genera mientras el motor procesa el documento', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json({ detail: '' }, 404))
    mostrar(true)
    expect(await screen.findByRole('button', { name: 'Generar informe' })).toBeDisabled()
  })

  it('si falla, dice el motivo del motor', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(json({ detail: '' }, 404))
      .mockResolvedValueOnce(json({ detail: 'El motor está trabajando con este documento' }, 409))
    mostrar()
    await userEvent.click(await screen.findByRole('button', { name: 'Generar informe' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('El motor está trabajando')
  })
})
