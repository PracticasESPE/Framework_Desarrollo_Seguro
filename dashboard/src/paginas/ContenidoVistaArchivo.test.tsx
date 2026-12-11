import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ContenidoVistaArchivo } from './ContenidoVistaArchivo'

describe('Vista previa por formato', () => {
  it('formatea JSON sin alterar la precisión de sus valores', () => {
    render(<ContenidoVistaArchivo ruta="salida/modelo.json" texto='{"id":9007199254740993}' />)
    expect(screen.getByText(/"id": 9007199254740993/)).toBeInTheDocument()
  })

  it('renderiza Markdown como documento y omite HTML incrustado', () => {
    render(<ContenidoVistaArchivo ruta="salida/arq.md"
      texto={'# Arquitectura\n\n**Contexto**\n\n<img src="https://ejemplo.invalid/imagen" />'} />)
    expect(screen.getByRole('heading', { name: 'Arquitectura' })).toBeInTheDocument()
    expect(screen.getByText('Contexto').tagName).toBe('STRONG')
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
  })

  it('muestra CSV con encabezados y respeta los separadores dentro de comillas', () => {
    render(<ContenidoVistaArchivo ruta="salida/resumen.csv" texto={'Servicio,Estado\n"API, pagos",Listo'} />)
    expect(screen.getByRole('columnheader', { name: 'Servicio' })).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: 'API, pagos' })).toBeInTheDocument()
  })
})
