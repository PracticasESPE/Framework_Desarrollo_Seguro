import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { PropuestaDeCorreccion, ResultadoCorrecciones } from './api'
import { Correcciones } from './componentes/Correcciones'

const ID = 'a'.repeat(32)

const LISTA: PropuestaDeCorreccion = {
  id: 1,
  estado: 'lista',
  severidad: 'alta',
  servicio: 'recetas',
  archivo: 'recetas/src/archivo-receta.service.ts',
  hallazgos: ["'receta' is assigned a value but never used."],
  explicacion: 'Comprueba que la receta exista antes de guardar su archivo.',
  diff: [
    '--- recetas/src/archivo-receta.service.ts',
    '+++ recetas/src/archivo-receta.service.ts',
    '@@ -1,2 +1,3 @@',
    ' const receta = await buscar();',
    '-return;',
    '+if (!receta) throw new NotFoundException();',
  ].join('\n'),
  motivo: null,
}

const MANUAL: PropuestaDeCorreccion = {
  id: 2,
  estado: 'manual',
  severidad: 'media',
  servicio: 'usuarios',
  archivo: 'usuarios/src/usuario.service.ts',
  hallazgos: ['Validar la contraseña <script>'],
  explicacion: null,
  diff: null,
  motivo: 'La propuesta no pasó las comprobaciones: fallan las pruebas del servicio',
}

function resultado(...propuestas: PropuestaDeCorreccion[]): ResultadoCorrecciones {
  return { documento: 'farmacia.md', carpeta: 'abc-20261130-155941', propuestas }
}

function responder(cuerpo: unknown, status = 200) {
  return vi.spyOn(globalThis, 'fetch').mockResolvedValue(
    new Response(JSON.stringify(cuerpo), { status, headers: { 'Content-Type': 'application/json' } }),
  )
}

function mostrar(...propuestas: PropuestaDeCorreccion[]) {
  const onCambio = vi.fn()
  render(<Correcciones documento={ID} resultado={resultado(...propuestas)} onCambio={onCambio} />)
  return { onCambio, usuario: userEvent.setup() }
}

afterEach(() => vi.restoreAllMocks())

describe('Correcciones propuestas (fase 6)', () => {
  it('cada propuesta se ve con lo que corrige, la explicación y el cambio línea a línea', () => {
    mostrar(LISTA)

    const propuesta = screen.getByRole('listitem', { name: LISTA.archivo! })
    expect(propuesta).toHaveTextContent("'receta' is assigned a value but never used.")
    expect(propuesta).toHaveTextContent('Comprueba que la receta exista')
    expect(within(propuesta).getByText('+if (!receta) throw new NotFoundException();')).toHaveClass(
      'diff__linea--mas',
    )
    expect(within(propuesta).getByText('-return;')).toHaveClass('diff__linea--menos')
    expect(within(propuesta).getByRole('button', { name: 'Aplicar' })).toBeEnabled()
    expect(within(propuesta).getByRole('button', { name: 'Descartar' })).toBeEnabled()
  })

  it('lo que queda para una persona dice por qué y no se puede aplicar', () => {
    mostrar(MANUAL)

    const propuesta = screen.getByRole('listitem', { name: MANUAL.archivo! })
    expect(propuesta).toHaveTextContent('Revisión manual')
    expect(propuesta).toHaveTextContent('fallan las pruebas del servicio')
    expect(propuesta).toHaveTextContent('Validar la contraseña <script>')
    expect(within(propuesta).queryByRole('button')).toBeNull()
  })

  it('aplicar se lo pide al motor, muestra cómo quedó y avisa a la página', async () => {
    const fetchSimulado = responder(resultado({ ...LISTA, estado: 'aplicada' }))
    const { onCambio, usuario } = mostrar(LISTA)

    await usuario.click(screen.getByRole('button', { name: 'Aplicar' }))

    expect(fetchSimulado).toHaveBeenCalledWith(
      `/documentos/${ID}/correcciones/1`,
      expect.objectContaining({ method: 'POST', body: JSON.stringify({ accion: 'aplicar' }) }),
    )
    expect(await screen.findByText('Aplicada')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Aplicar' })).toBeNull()
    expect(onCambio).toHaveBeenCalledOnce()
  })

  it('después de aplicar algo recuerda volver a pasar el Gate 1', () => {
    mostrar({ ...LISTA, estado: 'aplicada' }, MANUAL)

    expect(screen.getByRole('link', { name: 'Volver a pasar el Gate 1' })).toHaveAttribute(
      'href',
      `#/documentos/${ID}/fase/4`,
    )
  })

  it('sin nada aplicado no menciona el Gate 1', () => {
    mostrar(LISTA, MANUAL)

    expect(screen.queryByRole('link', { name: /Gate 1/ })).toBeNull()
  })

  it('descartar se lo pide al motor', async () => {
    const fetchSimulado = responder(resultado({ ...LISTA, estado: 'descartada' }))
    const { usuario } = mostrar(LISTA)

    await usuario.click(screen.getByRole('button', { name: 'Descartar' }))

    expect(fetchSimulado).toHaveBeenCalledWith(
      `/documentos/${ID}/correcciones/1`,
      expect.objectContaining({ body: JSON.stringify({ accion: 'descartar' }) }),
    )
    expect(await screen.findByText('Descartada')).toBeInTheDocument()
  })

  it('si el motor no la puede aplicar, dice por qué y la propuesta sigue ahí', async () => {
    responder({ detail: 'El archivo cambió desde que se hizo la propuesta' }, 409)
    const { onCambio, usuario } = mostrar(LISTA)

    await usuario.click(screen.getByRole('button', { name: 'Aplicar' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('El archivo cambió')
    expect(screen.getByRole('button', { name: 'Aplicar' })).toBeEnabled()
    expect(onCambio).not.toHaveBeenCalled()
  })

  it('sin hallazgos que corregir lo dice', () => {
    mostrar()

    expect(screen.getByText('No había hallazgos que corregir.')).toBeInTheDocument()
  })
})
