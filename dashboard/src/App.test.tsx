import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import type {
  DocumentoCargado,
  Ejecucion,
  ResultadoGate1,
  ResumenFase1,
  ResumenFase2,
  ResumenFase3,
} from './api'
import { EventSourceSimulado, evento } from './pruebas/eventSourceSimulado'

function json(cuerpo: unknown): Response {
  return new Response(JSON.stringify(cuerpo), { headers: { 'Content-Type': 'application/json' } })
}

function respuestaJson(cuerpo: unknown, status: number): Response {
  return new Response(JSON.stringify(cuerpo), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const FASES = [
  { numero: 1, nombre: 'Adquisición de requisitos', es_gate: false },
  { numero: 2, nombre: 'Análisis y propuesta arquitectónica', es_gate: false },
  { numero: 3, nombre: 'Generación de la estructura interna', es_gate: false },
  { numero: 4, nombre: 'Security Gate 1: análisis estático', es_gate: true },
]

const DOCUMENTO: DocumentoCargado = {
  id: 'f'.repeat(32),
  nombre: 'tienda.docx',
  formato: 'docx',
  tamano: 40960,
  sha256: 'b'.repeat(64),
  fecha: '2026-11-06T15:00:00Z',
}

const EJECUCION: Ejecucion = {
  id: 'e'.repeat(32),
  documento: DOCUMENTO.id,
  nombre_documento: DOCUMENTO.nombre,
  estado: 'en_curso',
  fase_actual: null,
  progreso: null,
  mensaje: null,
  cancelacion_pedida: false,
  inicio: '2026-11-09T15:00:00Z',
  fin: null,
}

const EJECUCION_FASE2: Ejecucion = {
  ...EJECUCION,
  id: 'd'.repeat(32),
  fase_actual: 2,
  inicio: '2026-11-09T15:10:00Z',
}

const ARQUITECTURA: ResumenFase2 = {
  aprobada: true,
  justificacion: 'Arquitectura aprobada: cumple las 4 reglas',
  intentos: [
    {
      numero: 1,
      origen: 'llm',
      aprobado: false,
      justificacion: 'Arquitectura rechazada',
      bloqueantes: ['Los servicios pedidos, usuarios comparten la base de datos usuarios_db'],
      advertencias: [],
    },
    {
      numero: 2,
      origen: 'llm',
      aprobado: true,
      justificacion: 'Arquitectura aprobada: cumple las 4 reglas',
      bloqueantes: [],
      advertencias: [],
    },
  ],
  servicios: [
    {
      nombre: 'usuarios',
      contexto: 'Identidad',
      responsabilidad: 'Registra a los clientes y guarda sus credenciales.',
      base_datos: 'usuarios_db',
      requisitos: ['RF-01'],
      depende_de: [],
      etiquetas: ['autenticacion'],
    },
    {
      nombre: 'pedidos',
      contexto: 'Ventas',
      responsabilidad: 'Gestiona los pedidos del cliente.',
      base_datos: 'pedidos_db',
      requisitos: ['RF-02'],
      depende_de: [
        { servicio: 'usuarios', tipo: 'sincrona', motivo: 'Valida al cliente que hace el pedido.' },
      ],
      etiquetas: [],
    },
  ],
  transversales: ['RNF-01'],
  etiquetas_transversales: ['cifrado_transito'],
  decisiones: [
    {
      id: 'D-01',
      titulo: 'Usuarios y pedidos separados',
      decision: 'Separar el registro de clientes de la gestión de pedidos.',
      justificacion: 'Cada uno cambia por motivos distintos',
      requisitos: ['RF-01', 'RF-02'],
    },
  ],
  patrones: [
    {
      patron: 'api_gateway',
      implementacion: 'traefik',
      motivo: 'Hay requisitos de autenticación y varios servicios',
      controles: ['ASVS-V4.1.1'],
    },
  ],
  archivo_intentos: `${DOCUMENTO.id}.intentos.json`,
  archivo_arquitectura: `${DOCUMENTO.id}.arquitectura.json`,
  adr: [
    {
      archivo: '0001-usuarios-y-pedidos-separados.md',
      titulo: 'Usuarios y pedidos separados',
      redactado_por: 'plantilla del motor',
    },
  ],
  carpeta_adr: `${DOCUMENTO.id}.adr`,
  archivo_diagrama: `${DOCUMENTO.id}.arquitectura.md`,
  diagrama: [
    '# Arquitectura',
    '',
    '## 1. Contexto',
    '',
    '```mermaid',
    'C4Context',
    '    title Contexto',
    '```',
    '',
    '## 2. Contenedores',
    '',
    '```mermaid',
    'flowchart TB',
    '    usuarios["Usuarios"]',
    '```',
    '',
  ].join('\n'),
  ejecucion_neo4j: 'ej-20261111-000000-abcdef',
  decisiones_neo4j: 1,
}

const RESUMEN: ResumenFase1 = {
  archivo: `${DOCUMENTO.id}.modelo_requisitos.json`,
  funcionales: 1,
  no_funcionales: 0,
  descartadas: 2,
  etiquetas: { autenticacion: 1 },
  requisitos: [
    {
      id: 'RF-01',
      tipo: 'funcional',
      texto: 'El cliente se registra con su correo y una contraseña.',
      ubicacion: '3.1',
      actor: 'cliente',
      accion: 'registrarse',
      entidades: ['Cliente'],
      servicio_sugerido: 'usuarios',
      etiquetas: ['autenticacion'],
    },
  ],
  ejecucion_neo4j: 'ej-20261111-000000-abcdef',
}

interface Simulacion {
  /** Respuesta de POST /ejecuciones con la fase 1. */
  alIniciar?: Response
  /** Respuesta de POST /ejecuciones con `fase: 2`. */
  alIniciarFase2?: Response
  /** Respuesta de POST /ejecuciones con `fase: 3`. */
  alIniciarFase3?: Response
  /** Lo que devuelve GET /ejecuciones al cargar la página, de la más reciente a la más antigua. */
  ejecuciones?: Ejecucion[]
  /** Respuesta de POST /ejecuciones con `fase: 4`. */
  alIniciarFase4?: Response
  /** Respuesta de POST /ejecuciones/{id}/cancelar. */
  alCancelar?: Response
  /** Lo que devuelve GET /documentos/{id}/estado (qué fases tiene el documento en disco). */
  estadoDocumento?: unknown
}

/** La petición de POST /ejecuciones que lanza la fase 2. */
function esFase2(init: RequestInit | undefined): boolean {
  return typeof init?.body === 'string' && init.body.includes('"fase":2')
}

/** La petición de POST /ejecuciones que lanza la fase 3. */
function esFase3(init: RequestInit | undefined): boolean {
  return typeof init?.body === 'string' && init.body.includes('"fase":3')
}

/** La petición de POST /ejecuciones que lanza la fase 4 (Gate 1). */
function esFase4(init: RequestInit | undefined): boolean {
  return typeof init?.body === 'string' && init.body.includes('"fase":4')
}

/** El EventSource se abre en un efecto de React: se espera a que existan antes de usarlos. */
async function esperarFuentes(cantidad: number) {
  await waitFor(() => expect(EventSourceSimulado.instancias).toHaveLength(cantidad))
}

/** Responde las rutas de la API del motor como lo haría orchestrator/api.py. */
function simularApi({
  alIniciar,
  alIniciarFase2,
  alIniciarFase3,
  alIniciarFase4,
  ejecuciones = [],
  alCancelar,
  estadoDocumento,
}: Simulacion = {}) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation((entrada, init) => {
    const ruta = typeof entrada === 'string' ? entrada : ''
    if (ruta === '/salud') return Promise.resolve(json({ estado: 'ok', version: '0.1.0' }))
    if (ruta === '/fases') return Promise.resolve(json(FASES))
    if (ruta === '/documentos') return Promise.resolve(json([DOCUMENTO]))
    if (ruta === '/ejecuciones' && init?.method !== 'POST')
      return Promise.resolve(json(ejecuciones))
    if (ruta === '/ejecuciones' && esFase2(init) && alIniciarFase2) {
      return Promise.resolve(alIniciarFase2)
    }
    if (ruta === '/ejecuciones' && esFase4(init) && alIniciarFase4) {
      return Promise.resolve(alIniciarFase4)
    }
    if (ruta === '/ejecuciones' && esFase3(init) && alIniciarFase3) {
      return Promise.resolve(alIniciarFase3)
    }
    if (ruta === '/ejecuciones' && alIniciar) return Promise.resolve(alIniciar)
    if (ruta.endsWith('/cancelar') && alCancelar) return Promise.resolve(alCancelar)
    if (ruta === `/documentos/${DOCUMENTO.id}/estado` && estadoDocumento) {
      return Promise.resolve(json(estadoDocumento))
    }
    return Promise.reject(new Error(`Ruta no simulada: ${ruta}`))
  })
}

/** La lista de documentos empieza oculta: se despliega con su botón, como lo haría la persona. */
async function abrirDocumentos() {
  fireEvent.click(await screen.findByRole('button', { name: /Ver documentos cargados/ }))
}

beforeEach(() => {
  EventSourceSimulado.instancias = []
  vi.stubGlobal('EventSource', EventSourceSimulado)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('App', () => {
  it('muestra el estado del motor, las fases y los documentos cargados', async () => {
    simularApi()

    render(<App />)
    await abrirDocumentos()

    expect(await screen.findByText('Motor v0.1.0')).toBeInTheDocument()
    const fases = screen.getByRole('list')
    expect(within(fases).getAllByRole('listitem')).toHaveLength(4)
    expect(within(fases).getByText('Security Gate 1: análisis estático')).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: 'tienda.docx' })).toBeInTheDocument()
  })

  it('procesa un documento y muestra el progreso en tiempo real', async () => {
    const fetchSimulado = simularApi({ alIniciar: respuestaJson(EJECUCION, 201) })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()

    await usuario.click(await screen.findByRole('button', { name: 'Procesar tienda.docx' }))

    expect(fetchSimulado).toHaveBeenCalledWith(
      '/ejecuciones',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ documento: DOCUMENTO.id }),
      }),
    )
    const fuente = EventSourceSimulado.instancias[0]
    expect(fuente?.url).toBe(`/ejecuciones/${EJECUCION.id}/eventos`)
    if (!fuente) return
    fuente.abrir()
    fuente.emitir(evento({ tipo: 'fase', fase: 1, estado: 'en_curso', mensaje: 'Adquisición' }))
    fuente.emitir(
      evento({
        tipo: 'avance',
        fase: 1,
        mensaje: 'Clasificando «3. Cuenta» (5 unidades)',
        progreso: 0.5,
      }),
    )

    const fases = screen.getByRole('region', { name: 'Fases del pipeline' })
    const fase1 = within(fases).getAllByRole('listitem')[0]
    expect(fase1).toHaveTextContent('En curso')
    expect(fase1).toHaveTextContent('Clasificando «3. Cuenta» (5 unidades)')
    expect(within(fases).getByRole('progressbar', { name: 'Progreso de la fase 1' })).toHaveValue(
      0.5,
    )
    expect(screen.getByRole('progressbar', { name: 'Progreso de la ejecución' })).toHaveValue(50)
    expect(screen.getByRole('log')).toHaveTextContent('Empieza la fase 1: Adquisición')
    expect(screen.getByRole('button', { name: 'Procesar tienda.docx' })).toBeDisabled()

    fuente.emitir(evento({ tipo: 'resultado', fase: 1, progreso: 1, resultado: RESUMEN }))
    fuente.emitir(evento({ tipo: 'fase', fase: 1, estado: 'completada', mensaje: 'Adquisición' }))
    fuente.emitir(evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }))

    expect(screen.getByRole('heading', { name: 'Requisitos identificados' })).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: /El cliente se registra/ })).toBeInTheDocument()
    expect(screen.getByText('RF-01')).toBeInTheDocument()
    expect(screen.getByText('ej-20261111-000000-abcdef')).toBeInTheDocument()
    expect(fase1).toHaveTextContent('Completada')
    expect(fuente.readyState).toBe(EventSourceSimulado.CLOSED)
    expect(screen.getByRole('button', { name: 'Procesar tienda.docx' })).toBeEnabled()
  })

  it('muestra el motivo si el motor no puede iniciar la ejecución', async () => {
    simularApi({ alIniciar: respuestaJson({ detail: 'Ya hay una ejecución en curso (abc)' }, 409) })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()

    await usuario.click(await screen.findByRole('button', { name: 'Procesar tienda.docx' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Ya hay una ejecución en curso')
    expect(EventSourceSimulado.instancias).toHaveLength(0)
  })

  it('avisa si se pierde la conexión con el motor', async () => {
    simularApi({ alIniciar: respuestaJson(EJECUCION, 201) })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await usuario.click(await screen.findByRole('button', { name: 'Procesar tienda.docx' }))
    const fuente = EventSourceSimulado.instancias[0]
    if (!fuente) throw new Error('No se abrió el EventSource')

    fuente.fallar(false)
    expect(screen.getByText('Reconectando…')).toBeInTheDocument()
    fuente.fallar(true)
    expect(screen.getByRole('alert')).toHaveTextContent('Se perdió la conexión con el motor')
    expect(screen.getByRole('button', { name: 'Procesar tienda.docx' })).toBeEnabled()
  })

  it('retoma la ejecución en curso al recargar la página', async () => {
    simularApi({ ejecuciones: [EJECUCION] })
    render(<App />)
    await abrirDocumentos()

    expect(
      await screen.findByRole('heading', { name: 'Progreso de la ejecución' }),
    ).toBeInTheDocument()
    await esperarFuentes(1)
    const fuente = EventSourceSimulado.instancias[0]
    expect(fuente?.url).toBe(`/ejecuciones/${EJECUCION.id}/eventos`)
    fuente?.emitir(evento({ tipo: 'fase', fase: 1, estado: 'en_curso', mensaje: 'Adquisición' }))

    const progreso = screen.getByRole('region', { name: 'Progreso de la ejecución' })
    expect(progreso).toHaveTextContent('tienda.docx')
    expect(screen.getByRole('button', { name: 'Procesar tienda.docx' })).toBeDisabled()
  })

  it('cancela la ejecución en curso', async () => {
    const fetchSimulado = simularApi({
      alIniciar: respuestaJson(EJECUCION, 201),
      alCancelar: respuestaJson({ ...EJECUCION, cancelacion_pedida: true }, 202),
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await usuario.click(await screen.findByRole('button', { name: 'Procesar tienda.docx' }))
    const fuente = EventSourceSimulado.instancias[0]
    if (!fuente) throw new Error('No se abrió el EventSource')
    fuente.emitir(evento({ tipo: 'fase', fase: 1, estado: 'en_curso', mensaje: 'Adquisición' }))

    await usuario.click(screen.getByRole('button', { name: 'Cancelar' }))

    expect(fetchSimulado).toHaveBeenCalledWith(`/ejecuciones/${EJECUCION.id}/cancelar`, {
      method: 'POST',
    })
    expect(screen.getByRole('button', { name: 'Cancelando…' })).toBeDisabled()
    expect(screen.getByText(/se detendrá en cuanto termine el paso en curso/)).toBeInTheDocument()

    const motivo = 'Ejecución cancelada a petición del usuario'
    fuente.emitir(evento({ tipo: 'fase', fase: 1, estado: 'cancelada', mensaje: motivo }))
    fuente.emitir(evento({ tipo: 'fin', estado: 'cancelada', mensaje: motivo }))

    const progreso = screen.getByRole('region', { name: 'Progreso de la ejecución' })
    expect(within(progreso).getByText('Cancelada')).toBeInTheDocument()
    expect(within(progreso).queryByRole('button', { name: 'Cancelar' })).not.toBeInTheDocument()
    const fases = screen.getByRole('region', { name: 'Fases del pipeline' })
    expect(within(fases).getAllByRole('listitem')[0]).toHaveTextContent(`Cancelada${motivo}`)
    expect(screen.getByRole('button', { name: 'Procesar tienda.docx' })).toBeEnabled()
  })

  it('muestra el motivo si no se puede cancelar', async () => {
    simularApi({
      alIniciar: respuestaJson(EJECUCION, 201),
      alCancelar: respuestaJson({ detail: 'La ejecución ya terminó (completada)' }, 409),
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await usuario.click(await screen.findByRole('button', { name: 'Procesar tienda.docx' }))

    await usuario.click(screen.getByRole('button', { name: 'Cancelar' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('La ejecución ya terminó')
    expect(screen.getByRole('button', { name: 'Cancelar' })).toBeEnabled()
  })

  it('avisa cuando la API del motor no está levantada', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))

    render(<App />)
    await abrirDocumentos()

    expect(await screen.findByText('Motor sin conexión')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('uv run python -m orchestrator.cli api')
  })
})

describe('App: fase 2', () => {
  async function terminarLaFase1(usuario: ReturnType<typeof userEvent.setup>) {
    await usuario.click(await screen.findByRole('button', { name: 'Procesar tienda.docx' }))
    const fuente = EventSourceSimulado.instancias[0]
    if (!fuente) throw new Error('No se abrió el EventSource de la fase 1')
    fuente.emitir(evento({ tipo: 'fase', fase: 1, estado: 'en_curso', mensaje: 'Adquisición' }))
    return {
      fuente,
      terminar() {
        fuente.emitir(evento({ tipo: 'resultado', fase: 1, progreso: 1, resultado: RESUMEN }))
        fuente.emitir(
          evento({ tipo: 'fase', fase: 1, estado: 'completada', mensaje: 'Adquisición' }),
        )
        fuente.emitir(
          evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }),
        )
      },
    }
  }

  function llamadasDeFase2(fetchSimulado: ReturnType<typeof simularApi>) {
    return fetchSimulado.mock.calls.filter(([, init]) => esFase2(init))
  }

  it('espera a que se pulse el botón antes de lanzar la fase 2', async () => {
    const fetchSimulado = simularApi({ alIniciar: respuestaJson(EJECUCION, 201) })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    const fase1 = await terminarLaFase1(usuario)

    // Mientras la fase 1 está en marcha no se ofrece la fase 2.
    expect(screen.queryByRole('button', { name: 'Continuar a la fase 2' })).not.toBeInTheDocument()
    fase1.terminar()

    const paso = screen.getByRole('region', { name: 'Siguiente paso: fase 2' })
    expect(paso).toHaveTextContent('Revisa los 1 requisitos de tienda.docx')
    expect(paso).toHaveTextContent('gasta llamadas al LLM')
    expect(within(paso).getByRole('button', { name: 'Continuar a la fase 2' })).toBeEnabled()
    // Con la fase 1 terminada y revisada, el motor no recibió ninguna petición de la fase 2.
    expect(llamadasDeFase2(fetchSimulado)).toHaveLength(0)
    expect(EventSourceSimulado.instancias).toHaveLength(1)
  })

  it('lanza la fase 2 al pulsar el botón y muestra su progreso y la arquitectura', async () => {
    const fetchSimulado = simularApi({
      alIniciar: respuestaJson(EJECUCION, 201),
      alIniciarFase2: respuestaJson(EJECUCION_FASE2, 201),
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    const fase1 = await terminarLaFase1(usuario)
    fase1.terminar()

    await usuario.click(screen.getByRole('button', { name: 'Continuar a la fase 2' }))

    expect(fetchSimulado).toHaveBeenCalledWith(
      '/ejecuciones',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ documento: DOCUMENTO.id, fase: 2 }),
      }),
    )
    const fuente2 = EventSourceSimulado.instancias[1]
    expect(fuente2?.url).toBe(`/ejecuciones/${EJECUCION_FASE2.id}/eventos`)
    if (!fuente2) return
    // El botón desaparece y los requisitos de la fase 1 siguen a la vista.
    expect(screen.queryByRole('button', { name: 'Continuar a la fase 2' })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Requisitos identificados' })).toBeInTheDocument()

    fuente2.abrir()
    fuente2.emitir(
      evento({ tipo: 'fase', fase: 2, estado: 'en_curso', mensaje: 'Análisis', progreso: 0 }),
    )
    fuente2.emitir(
      evento({
        tipo: 'avance',
        fase: 2,
        mensaje: 'Pidiendo al LLM la arquitectura (intento 1 de 3)',
        progreso: 0.25,
      }),
    )

    const fases = screen.getByRole('region', { name: 'Fases del pipeline' })
    const [primera, segunda] = within(fases).getAllByRole('listitem')
    expect(primera).toHaveTextContent('Completada')
    expect(segunda).toHaveTextContent('En curso')
    expect(segunda).toHaveTextContent('Pidiendo al LLM la arquitectura (intento 1 de 3)')
    const progreso = screen.getByRole('region', { name: 'Progreso de la fase 2' })
    expect(within(progreso).getByRole('progressbar')).toHaveValue(25)
    expect(progreso).toHaveTextContent('tienda.docx')
    expect(screen.getByRole('button', { name: 'Procesar tienda.docx' })).toBeDisabled()

    fuente2.emitir(evento({ tipo: 'resultado', fase: 2, progreso: 1, arquitectura: ARQUITECTURA }))
    fuente2.emitir(evento({ tipo: 'fase', fase: 2, estado: 'completada', mensaje: 'Análisis' }))
    fuente2.emitir(evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }))

    const arquitectura = screen.getByRole('region', { name: 'Arquitectura propuesta' })
    expect(arquitectura).toHaveTextContent('Aprobada por OPA')
    expect(arquitectura).toHaveTextContent('usuarios (sincrona)')
    expect(arquitectura).toHaveTextContent('Intento 1: OPA rechaza')
    expect(arquitectura).toHaveTextContent('comparten la base de datos usuarios_db')
    expect(arquitectura).toHaveTextContent('Intento 2: OPA aprueba')
    expect(arquitectura).toHaveTextContent('D-01 · Usuarios y pedidos separados')
    expect(arquitectura).toHaveTextContent('api gateway · traefik')
    expect(arquitectura).toHaveTextContent('0001-usuarios-y-pedidos-separados.md')
    expect(
      within(arquitectura).getByRole('img', { name: /Diagrama de contenedores/ }),
    ).toBeInTheDocument()
    expect(arquitectura).toHaveTextContent('pedidos llama a usuarios')
    expect(arquitectura).toHaveTextContent('Código Mermaid del documento C4')
    const enlaces = within(arquitectura).getAllByRole('link', { name: 'Abrir en Mermaid Live' })
    expect(enlaces).toHaveLength(2)
    expect(enlaces[0]).toHaveAttribute(
      'href',
      expect.stringMatching(/^https:\/\/mermaid\.live\/edit#base64:/),
    )
    expect(enlaces[0]).toHaveAttribute('rel', 'noopener noreferrer')
    expect(arquitectura).toHaveTextContent('1 decisiones registradas en Neo4j')
    expect(within(fases).getAllByRole('listitem')[1]).toHaveTextContent('Completada')
    expect(fuente2.readyState).toBe(EventSourceSimulado.CLOSED)
    // Con la fase 2 completada ya no se ofrece lanzarla otra vez.
    expect(screen.queryByRole('button', { name: /fase 2/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Procesar tienda.docx' })).toBeEnabled()
  })

  it('no ofrece la fase 2 si la fase 1 falló', async () => {
    simularApi({ alIniciar: respuestaJson(EJECUCION, 201) })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    const { fuente } = await terminarLaFase1(usuario)

    const motivo = 'Groq rechazó la clave'
    fuente.emitir(evento({ tipo: 'fase', fase: 1, estado: 'fallida', mensaje: motivo }))
    fuente.emitir(evento({ tipo: 'fin', estado: 'fallida', mensaje: motivo }))

    expect(screen.queryByRole('region', { name: 'Siguiente paso: fase 2' })).not.toBeInTheDocument()
  })

  it('muestra el motivo si el motor no puede lanzar la fase 2 y permite reintentar', async () => {
    simularApi({
      alIniciar: respuestaJson(EJECUCION, 201),
      alIniciarFase2: respuestaJson({ detail: 'Ya hay una ejecución en curso (abc)' }, 409),
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    const fase1 = await terminarLaFase1(usuario)
    fase1.terminar()

    await usuario.click(screen.getByRole('button', { name: 'Continuar a la fase 2' }))

    const paso = screen.getByRole('region', { name: 'Siguiente paso: fase 2' })
    expect(await within(paso).findByRole('alert')).toHaveTextContent(
      'Ya hay una ejecución en curso',
    )
    expect(within(paso).getByRole('button', { name: 'Continuar a la fase 2' })).toBeEnabled()
    expect(EventSourceSimulado.instancias).toHaveLength(1)
  })

  it('si OPA rechaza todas las propuestas, muestra los motivos y deja reintentar', async () => {
    simularApi({
      alIniciar: respuestaJson(EJECUCION, 201),
      alIniciarFase2: respuestaJson(EJECUCION_FASE2, 201),
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    const fase1 = await terminarLaFase1(usuario)
    fase1.terminar()
    await usuario.click(screen.getByRole('button', { name: 'Continuar a la fase 2' }))
    const fuente2 = EventSourceSimulado.instancias[1]
    if (!fuente2) throw new Error('No se abrió el EventSource de la fase 2')

    const rechazada: ResumenFase2 = {
      ...ARQUITECTURA,
      aprobada: false,
      intentos: ARQUITECTURA.intentos.slice(0, 1),
      adr: [],
      archivo_arquitectura: null,
      carpeta_adr: null,
      archivo_diagrama: null,
      diagrama: null,
    }
    const motivo = 'OPA no aprobó ninguna propuesta en 1 intentos: queda para revisión humana'
    fuente2.emitir(evento({ tipo: 'fase', fase: 2, estado: 'en_curso', mensaje: 'Análisis' }))
    fuente2.emitir(evento({ tipo: 'resultado', fase: 2, arquitectura: rechazada }))
    fuente2.emitir(evento({ tipo: 'fase', fase: 2, estado: 'fallida', mensaje: motivo }))
    fuente2.emitir(evento({ tipo: 'fin', estado: 'fallida', mensaje: motivo }))

    const arquitectura = screen.getByRole('region', { name: 'Arquitectura propuesta' })
    expect(arquitectura).toHaveTextContent('Rechazada por OPA')
    expect(arquitectura).toHaveTextContent('queda para revisión humana')
    expect(arquitectura).toHaveTextContent('comparten la base de datos usuarios_db')
    expect(within(arquitectura).queryByRole('img')).not.toBeInTheDocument()
    expect(within(arquitectura).queryByRole('link')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Volver a intentar la fase 2' })).toBeEnabled()
  })

  it('retoma una fase 2 en curso al recargar la página', async () => {
    simularApi({ ejecuciones: [EJECUCION_FASE2] })
    render(<App />)
    await abrirDocumentos()

    expect(await screen.findByRole('region', { name: 'Progreso de la fase 2' })).toBeInTheDocument()
    await esperarFuentes(1)
    expect(EventSourceSimulado.instancias[0]?.url).toBe(
      `/ejecuciones/${EJECUCION_FASE2.id}/eventos`,
    )
    expect(
      screen.queryByRole('region', { name: 'Progreso de la ejecución' }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Procesar tienda.docx' })).toBeDisabled()
  })

  describe('al recargar la página', () => {
    const FASE1_TERMINADA: Ejecucion = {
      ...EJECUCION,
      estado: 'completada',
      fase_actual: 1,
      progreso: 1,
      fin: '2026-11-09T15:05:00Z',
    }
    const FASE2_TERMINADA: Ejecucion = {
      ...EJECUCION_FASE2,
      estado: 'completada',
      progreso: 1,
      fin: '2026-11-09T15:12:00Z',
    }

    function emitirFase1Terminada(fuente: EventSourceSimulado | undefined) {
      fuente?.emitir(evento({ tipo: 'fase', fase: 1, estado: 'en_curso', mensaje: 'Adquisición' }))
      fuente?.emitir(evento({ tipo: 'resultado', fase: 1, progreso: 1, resultado: RESUMEN }))
      fuente?.emitir(
        evento({ tipo: 'fase', fase: 1, estado: 'completada', mensaje: 'Adquisición' }),
      )
      fuente?.emitir(evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }))
    }

    it('recuerda la fase 1 terminada: reaparecen los requisitos y el botón de la fase 2', async () => {
      const fetchSimulado = simularApi({ ejecuciones: [FASE1_TERMINADA] })
      render(<App />)
      await abrirDocumentos()

      await screen.findByRole('region', { name: 'Progreso de la ejecución' })
      await esperarFuentes(1)
      expect(EventSourceSimulado.instancias).toHaveLength(1)
      emitirFase1Terminada(EventSourceSimulado.instancias[0])

      expect(screen.getByRole('heading', { name: 'Requisitos identificados' })).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Continuar a la fase 2' })).toBeEnabled()
      // Recordarla no lanza nada: solo se leyó la lista de ejecuciones.
      expect(fetchSimulado.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(0)
    })

    it('recuerda también la fase 2 terminada y no vuelve a ofrecerla', async () => {
      simularApi({ ejecuciones: [FASE2_TERMINADA, FASE1_TERMINADA] })
      render(<App />)
      await abrirDocumentos()

      await screen.findByRole('region', { name: 'Progreso de la fase 2' })
      await esperarFuentes(2)
      expect(EventSourceSimulado.instancias.map((f) => f.url)).toEqual([
        `/ejecuciones/${FASE1_TERMINADA.id}/eventos`,
        `/ejecuciones/${FASE2_TERMINADA.id}/eventos`,
      ])
      emitirFase1Terminada(EventSourceSimulado.instancias[0])
      const fuente2 = EventSourceSimulado.instancias[1]
      fuente2?.emitir(evento({ tipo: 'fase', fase: 2, estado: 'en_curso', mensaje: 'Análisis' }))
      fuente2?.emitir(evento({ tipo: 'resultado', fase: 2, arquitectura: ARQUITECTURA }))
      fuente2?.emitir(evento({ tipo: 'fase', fase: 2, estado: 'completada', mensaje: 'Análisis' }))
      fuente2?.emitir(
        evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }),
      )

      expect(screen.getByRole('region', { name: 'Arquitectura propuesta' })).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /fase 2/ })).not.toBeInTheDocument()
      const fases = screen.getByRole('region', { name: 'Fases del pipeline' })
      expect(within(fases).getAllByRole('listitem')[1]).toHaveTextContent('Completada')
    })

    it('si la fase 2 está en curso, también recupera los requisitos de la fase 1', async () => {
      simularApi({ ejecuciones: [EJECUCION_FASE2, FASE1_TERMINADA] })
      render(<App />)
      await abrirDocumentos()

      await screen.findByRole('region', { name: 'Progreso de la fase 2' })
      await esperarFuentes(2)
      emitirFase1Terminada(EventSourceSimulado.instancias[0])
      EventSourceSimulado.instancias[1]?.emitir(
        evento({ tipo: 'fase', fase: 2, estado: 'en_curso', mensaje: 'Análisis' }),
      )

      expect(screen.getByRole('heading', { name: 'Requisitos identificados' })).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /fase 2/ })).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Procesar tienda.docx' })).toBeDisabled()
    })

    it('ignora una fase 2 vieja si el documento se volvió a procesar después', async () => {
      const fase1Nueva: Ejecucion = {
        ...FASE1_TERMINADA,
        id: 'c'.repeat(32),
        inicio: '2026-11-09T16:00:00Z',
      }
      simularApi({ ejecuciones: [fase1Nueva, FASE2_TERMINADA, FASE1_TERMINADA] })
      render(<App />)
      await abrirDocumentos()

      await screen.findByRole('region', { name: 'Progreso de la ejecución' })
      await esperarFuentes(1)
      expect(EventSourceSimulado.instancias.map((f) => f.url)).toEqual([
        `/ejecuciones/${fase1Nueva.id}/eventos`,
      ])
      expect(
        screen.queryByRole('region', { name: 'Progreso de la fase 2' }),
      ).not.toBeInTheDocument()
    })

    it('sin ejecuciones recordadas no muestra nada', async () => {
      simularApi({ ejecuciones: [] })
      render(<App />)
      await abrirDocumentos()

      expect(await screen.findByText('Motor v0.1.0')).toBeInTheDocument()
      expect(EventSourceSimulado.instancias).toHaveLength(0)
      expect(screen.queryByRole('region', { name: /Progreso/ })).not.toBeInTheDocument()
    })
  })
})

describe('App: fase 3', () => {
  const EJECUCION_FASE3: Ejecucion = {
    ...EJECUCION,
    id: 'c'.repeat(32),
    fase_actual: 3,
    inicio: '2026-11-09T15:20:00Z',
  }

  const SERVICIOS: ResumenFase3 = {
    documento: 'tienda.docx',
    carpeta: `${DOCUMENTO.id}-20261124-170000`,
    compilado: true,
    advertencias: ['La entidad «cliente» está en usuarios, pedidos'],
    completos: 1,
    uso_llm: {
      groq: { llamadas: 6, desde_cache: 0, tokens_entrada: 10000, tokens_salida: 2345 },
    },
    servicios: [
      {
        servicio: 'usuarios',
        carpeta: 'usuarios',
        puerto: 3001,
        base_datos: 'usuarios_db',
        prefijo: '/api/usuarios',
        entidades: [
          {
            nombre: 'cliente',
            ruta: '/api/usuarios/cliente',
            logica: 'aceptada',
            requisitos: ['RF-01'],
            pendientes: ['Comprobar que el correo no esté en una lista de bloqueo'],
            intentos_logica: 2,
            pruebas_aceptadas: 3,
            pruebas_descartadas: 1,
            detalle: null,
          },
        ],
        archivos: 40,
        estructura_valida: true,
        problemas_estructura: [],
        dependencias_permitidas: true,
        problemas_dependencias: [],
        dependencias_compartidas: true,
        compila: true,
        errores_tsc: [],
        error: null,
        completo: true,
      },
      {
        servicio: 'pedidos',
        carpeta: 'pedidos',
        puerto: 3002,
        base_datos: 'pedidos_db',
        prefijo: '/api/pedidos',
        entidades: [
          {
            nombre: 'pedido',
            ruta: '/api/pedidos/pedido',
            logica: 'omitida',
            requisitos: [],
            pendientes: [],
            intentos_logica: 0,
            pruebas_aceptadas: 0,
            pruebas_descartadas: 0,
            detalle: null,
          },
        ],
        archivos: 0,
        estructura_valida: false,
        problemas_estructura: [],
        dependencias_permitidas: null,
        problemas_dependencias: [],
        dependencias_compartidas: false,
        compila: null,
        errores_tsc: [],
        error: '<script>alert(1)</script> El proveedor no respondió',
        completo: false,
      },
    ],
  }

  /** Lleva el dashboard hasta la fase 2 terminada con la arquitectura `arquitectura`. */
  async function terminarFases1y2(
    usuario: ReturnType<typeof userEvent.setup>,
    arquitectura: ResumenFase2 = ARQUITECTURA,
  ) {
    await usuario.click(await screen.findByRole('button', { name: 'Procesar tienda.docx' }))
    const fuente1 = EventSourceSimulado.instancias[0]
    fuente1?.emitir(evento({ tipo: 'fase', fase: 1, estado: 'en_curso', mensaje: 'Adquisición' }))
    fuente1?.emitir(evento({ tipo: 'resultado', fase: 1, progreso: 1, resultado: RESUMEN }))
    fuente1?.emitir(evento({ tipo: 'fase', fase: 1, estado: 'completada', mensaje: 'Adquisición' }))
    fuente1?.emitir(evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }))
    await usuario.click(screen.getByRole('button', { name: 'Continuar a la fase 2' }))
    const fuente2 = EventSourceSimulado.instancias[1]
    const aprobada = arquitectura.aprobada
    fuente2?.emitir(evento({ tipo: 'fase', fase: 2, estado: 'en_curso', mensaje: 'Análisis' }))
    fuente2?.emitir(evento({ tipo: 'resultado', fase: 2, progreso: 1, arquitectura }))
    fuente2?.emitir(
      evento({
        tipo: 'fase',
        fase: 2,
        estado: aprobada ? 'completada' : 'fallida',
        mensaje: 'Análisis',
      }),
    )
    fuente2?.emitir(
      evento({
        tipo: 'fin',
        estado: aprobada ? 'completada' : 'fallida',
        mensaje: aprobada ? 'Ejecución completada' : 'OPA no aprobó ninguna propuesta',
      }),
    )
  }

  function llamadasDeFase3(fetchSimulado: ReturnType<typeof simularApi>) {
    return fetchSimulado.mock.calls.filter(([, init]) => esFase3(init))
  }

  it('espera a que se pulse el botón antes de generar los servicios', async () => {
    const fetchSimulado = simularApi({
      alIniciar: respuestaJson(EJECUCION, 201),
      alIniciarFase2: respuestaJson(EJECUCION_FASE2, 201),
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await terminarFases1y2(usuario)

    const paso = screen.getByRole('region', { name: 'Siguiente paso: fase 3' })
    expect(paso).toHaveTextContent('sus 2 servicios')
    expect(paso).toHaveTextContent('gasta llamadas al LLM')
    expect(within(paso).getByRole('button', { name: 'Continuar a la fase 3' })).toBeEnabled()
    expect(llamadasDeFase3(fetchSimulado)).toHaveLength(0)
  })

  it('no ofrece la fase 3 si OPA rechazó la arquitectura', async () => {
    simularApi({
      alIniciar: respuestaJson(EJECUCION, 201),
      alIniciarFase2: respuestaJson(EJECUCION_FASE2, 201),
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await terminarFases1y2(usuario, { ...ARQUITECTURA, aprobada: false })

    expect(screen.getByRole('button', { name: 'Volver a intentar la fase 2' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: /fase 3/ })).not.toBeInTheDocument()
  })

  it('lanza la fase 3, muestra su progreso y los servicios generados', async () => {
    const fetchSimulado = simularApi({
      alIniciar: respuestaJson(EJECUCION, 201),
      alIniciarFase2: respuestaJson(EJECUCION_FASE2, 201),
      alIniciarFase3: respuestaJson(EJECUCION_FASE3, 201),
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await terminarFases1y2(usuario)

    await usuario.click(screen.getByRole('button', { name: 'Continuar a la fase 3' }))

    expect(fetchSimulado).toHaveBeenCalledWith(
      '/ejecuciones',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ documento: DOCUMENTO.id, fase: 3 }),
      }),
    )
    const fuente3 = EventSourceSimulado.instancias[2]
    expect(fuente3?.url).toBe(`/ejecuciones/${EJECUCION_FASE3.id}/eventos`)
    if (!fuente3) return
    expect(screen.queryByRole('button', { name: 'Continuar a la fase 3' })).not.toBeInTheDocument()
    // La arquitectura de la fase 2 sigue a la vista mientras se generan los servicios.
    expect(screen.getByRole('region', { name: 'Arquitectura propuesta' })).toBeInTheDocument()

    fuente3.abrir()
    fuente3.emitir(evento({ tipo: 'fase', fase: 3, estado: 'en_curso', mensaje: 'Generación' }))
    fuente3.emitir(
      evento({
        tipo: 'avance',
        fase: 3,
        mensaje: 'usuarios (1/2): lógica de negocio de cliente',
        progreso: 0.4,
      }),
    )
    const progreso = screen.getByRole('region', { name: 'Progreso de la fase 3' })
    expect(within(progreso).getByRole('progressbar')).toHaveValue(40)
    const fases = screen.getByRole('region', { name: 'Fases del pipeline' })
    const tercera = within(fases).getAllByRole('listitem')[2]
    expect(tercera).toHaveTextContent('En curso')
    expect(tercera).toHaveTextContent('usuarios (1/2): lógica de negocio de cliente')
    expect(screen.getByRole('button', { name: 'Procesar tienda.docx' })).toBeDisabled()

    fuente3.emitir(evento({ tipo: 'resultado', fase: 3, progreso: 1, servicios: SERVICIOS }))
    fuente3.emitir(evento({ tipo: 'fase', fase: 3, estado: 'completada', mensaje: 'Generación' }))
    fuente3.emitir(evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }))

    const servicios = screen.getByRole('region', { name: 'Microservicios generados' })
    expect(servicios).toHaveTextContent('1 de 2 completos')
    expect(servicios).toHaveTextContent(`salida/servicios/${SERVICIOS.carpeta}`)
    expect(servicios).toHaveTextContent('La entidad «cliente» está en usuarios, pedidos')
    const usuarios = within(servicios).getByRole('article', { name: 'usuarios' })
    expect(usuarios).toHaveTextContent('Completo')
    expect(usuarios).toHaveTextContent('Puerto 3001')
    expect(usuarios).toHaveTextContent('coincide con la plantilla')
    expect(usuarios).toHaveTextContent('instaladas una vez para todos los servicios')
    expect(usuarios).toHaveTextContent('compila con tsc')
    const fila = within(usuarios).getByRole('row', { name: /cliente/ })
    expect(fila).toHaveTextContent('/api/usuarios/cliente')
    expect(fila).toHaveTextContent('Aceptada (2 intentos)')
    expect(fila).toHaveTextContent(
      'Pendiente: Comprobar que el correo no esté en una lista de bloqueo',
    )
    expect(fila).toHaveTextContent('3 aceptadas, 1 descartadas')
    const pedidos = within(servicios).getByRole('article', { name: 'pedidos' })
    expect(pedidos).toHaveTextContent('Incompleto')
    expect(pedidos).toHaveTextContent('Estructura: no se generó')
    expect(pedidos).toHaveTextContent('Compilación: no se compiló')
    // El mensaje de error se muestra como texto, nunca como HTML.
    expect(within(pedidos).getByRole('alert')).toHaveTextContent('<script>alert(1)</script>')
    expect(pedidos.querySelector('script')).toBeNull()
    expect(within(fases).getAllByRole('listitem')[2]).toHaveTextContent('Completada')
    expect(screen.queryByRole('button', { name: /fase 3/ })).not.toBeInTheDocument()
    expect(servicios).toHaveTextContent(/Tokens del LLM\s*12.?345/)
  })

  it('si quedaron servicios sin completar, ofrece generar solo esos', async () => {
    const fetchSimulado = simularApi({
      alIniciar: respuestaJson(EJECUCION, 201),
      alIniciarFase2: respuestaJson(EJECUCION_FASE2, 201),
      alIniciarFase3: respuestaJson(EJECUCION_FASE3, 201),
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await terminarFases1y2(usuario)
    await usuario.click(screen.getByRole('button', { name: 'Continuar a la fase 3' }))
    const fuente3 = EventSourceSimulado.instancias[2]
    fuente3?.emitir(evento({ tipo: 'fase', fase: 3, estado: 'en_curso', mensaje: 'Generación' }))
    fuente3?.emitir(evento({ tipo: 'resultado', fase: 3, progreso: 1, servicios: SERVICIOS }))
    fuente3?.emitir(evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }))

    const paso = screen.getByRole('region', { name: 'Siguiente paso: fase 3' })
    expect(paso).toHaveTextContent('Quedó 1 servicio de tienda.docx sin completar')
    expect(within(paso).getByRole('button', { name: 'Volver a generar todos' })).toBeEnabled()
    await usuario.click(within(paso).getByRole('button', { name: 'Generar el servicio que falta' }))

    expect(llamadasDeFase3(fetchSimulado).at(-1)?.[1]).toEqual(
      expect.objectContaining({
        body: JSON.stringify({ documento: DOCUMENTO.id, fase: 3, reanudar: true }),
      }),
    )
  })

  it('desde la lista de documentos reanuda la fase 3 de un documento que quedó a medias', async () => {
    const fetchSimulado = simularApi({
      alIniciarFase3: respuestaJson(EJECUCION_FASE3, 201),
      estadoDocumento: {
        documento: DOCUMENTO.id,
        fases: [
          { fase: 1, nombre: 'Requisitos', estado: 'completada', detalle: '5 requisitos' },
          { fase: 2, nombre: 'Arquitectura', estado: 'completada', detalle: '6 servicios' },
          { fase: 3, nombre: 'Microservicios', estado: 'incompleta', detalle: '4 de 6 servicios' },
        ],
        servicios: SERVICIOS,
      },
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()

    expect(await screen.findByText('Fase 3 incompleta (4 de 6 servicios)')).toBeInTheDocument()
    await usuario.click(screen.getByRole('button', { name: 'tienda.docx' }))
    await usuario.click(
      screen.getByRole('button', { name: 'Generar los servicios que faltan de tienda.docx' }),
    )

    expect(llamadasDeFase3(fetchSimulado).at(-1)?.[1]).toEqual(
      expect.objectContaining({
        body: JSON.stringify({ documento: DOCUMENTO.id, fase: 3, reanudar: true }),
      }),
    )
    expect(await screen.findByRole('region', { name: 'Progreso de la fase 3' })).toBeInTheDocument()
  })

  it('desde la lista de documentos muestra los servicios que ya estaban generados', async () => {
    simularApi({
      estadoDocumento: {
        documento: DOCUMENTO.id,
        fases: [
          { fase: 1, nombre: 'Requisitos', estado: 'completada', detalle: '5 requisitos' },
          { fase: 2, nombre: 'Arquitectura', estado: 'completada', detalle: '6 servicios' },
          { fase: 3, nombre: 'Microservicios', estado: 'completada', detalle: '1 de 1 servicios' },
        ],
        servicios: SERVICIOS,
      },
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await usuario.click(await screen.findByRole('button', { name: 'tienda.docx' }))
    expect(
      screen.queryByRole('region', { name: 'Microservicios generados' }),
    ).not.toBeInTheDocument()
    await usuario.click(
      screen.getByRole('button', { name: 'Ver los servicios generados de tienda.docx' }),
    )
    expect(screen.getByRole('region', { name: 'Microservicios generados' })).toBeInTheDocument()
  })

  it('muestra el motivo si el motor no puede lanzar la fase 3 y permite reintentar', async () => {
    simularApi({
      alIniciar: respuestaJson(EJECUCION, 201),
      alIniciarFase2: respuestaJson(EJECUCION_FASE2, 201),
      alIniciarFase3: respuestaJson(
        { detail: 'Falta la fase 2: propón y aprueba la arquitectura' },
        409,
      ),
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await terminarFases1y2(usuario)

    await usuario.click(screen.getByRole('button', { name: 'Continuar a la fase 3' }))

    const paso = screen.getByRole('region', { name: 'Siguiente paso: fase 3' })
    expect(await within(paso).findByRole('alert')).toHaveTextContent('Falta la fase 2')
    expect(within(paso).getByRole('button', { name: 'Continuar a la fase 3' })).toBeEnabled()
    expect(EventSourceSimulado.instancias).toHaveLength(2)
  })

  it('si la fase 3 falla, deja volver a intentarla', async () => {
    simularApi({
      alIniciar: respuestaJson(EJECUCION, 201),
      alIniciarFase2: respuestaJson(EJECUCION_FASE2, 201),
      alIniciarFase3: respuestaJson(EJECUCION_FASE3, 201),
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await terminarFases1y2(usuario)
    await usuario.click(screen.getByRole('button', { name: 'Continuar a la fase 3' }))
    const fuente3 = EventSourceSimulado.instancias[2]
    const motivo = 'Ningún servicio se completó: 0 de 2 servicios generados y verificados'
    fuente3?.emitir(evento({ tipo: 'fase', fase: 3, estado: 'en_curso', mensaje: 'Generación' }))
    fuente3?.emitir(evento({ tipo: 'fase', fase: 3, estado: 'fallida', mensaje: motivo }))
    fuente3?.emitir(evento({ tipo: 'fin', estado: 'fallida', mensaje: motivo }))

    const progreso = screen.getByRole('region', { name: 'Progreso de la fase 3' })
    expect(within(progreso).getByRole('alert')).toHaveTextContent(motivo)
    expect(screen.getByRole('button', { name: 'Volver a intentar la fase 3' })).toBeEnabled()
  })

  it('retoma una fase 3 en curso al recargar la página', async () => {
    const FASE1: Ejecucion = { ...EJECUCION, estado: 'completada', fase_actual: 1 }
    const FASE2: Ejecucion = { ...EJECUCION_FASE2, estado: 'completada' }
    simularApi({ ejecuciones: [EJECUCION_FASE3, FASE2, FASE1] })
    render(<App />)
    await abrirDocumentos()

    expect(await screen.findByRole('region', { name: 'Progreso de la fase 3' })).toBeInTheDocument()
    await esperarFuentes(3)
    const urls = EventSourceSimulado.instancias.map((fuente) => fuente.url)
    expect(urls).toContain(`/ejecuciones/${EJECUCION_FASE3.id}/eventos`)
    expect(urls).toContain(`/ejecuciones/${FASE1.id}/eventos`)
    expect(screen.getByRole('button', { name: 'Procesar tienda.docx' })).toBeDisabled()
  })
})

describe('App: fase 4 (Gate 1)', () => {
  const EJECUCION_FASE4: Ejecucion = {
    ...EJECUCION,
    id: 'b'.repeat(32),
    fase_actual: 4,
    inicio: '2026-11-09T15:40:00Z',
  }

  const GATE1: ResultadoGate1 = {
    documento: 'tienda.docx',
    carpeta: `${DOCUMENTO.id}-20261124-170000`,
    segundos: 245,
    aprobados: 1,
    servicios: [
      {
        servicio: 'usuarios',
        aprobado: true,
        justificacion: 'Gate 1 aprobado',
        bloqueantes: [],
        compila: true,
        hallazgos: 0,
        herramientas: {
          eslint: [],
          semgrep: [],
          hadolint: 'sin resultado (la herramienta no terminó)',
        },
      },
      {
        servicio: 'pedidos',
        aprobado: false,
        justificacion: 'Gate 1 rechazado',
        bloqueantes: ['ESLint: 1 error de @typescript-eslint/no-unused-vars'],
        compila: true,
        hallazgos: 2,
        herramientas: {
          eslint: [
            {
              regla: '@typescript-eslint/no-unused-vars',
              severidad: 'alta',
              archivo: 'salida/servicios/x/pedidos/src/pedido.service.ts',
              linea: 153,
              mensaje: "'actual' is defined but never used.",
            },
          ],
          semgrep: [
            {
              regla: 'prisma-findmany-sin-limite',
              severidad: 'baja',
              archivo: null,
              linea: null,
              mensaje: 'findMany sin take',
            },
          ],
        },
      },
    ],
  }

  const ESTADO_CON_FASE3 = {
    documento: DOCUMENTO.id,
    fases: [
      { fase: 1, nombre: 'Requisitos', estado: 'completada', detalle: '5 requisitos' },
      { fase: 2, nombre: 'Arquitectura', estado: 'completada', detalle: '2 servicios' },
      { fase: 3, nombre: 'Microservicios', estado: 'completada', detalle: '2 de 2 servicios' },
      { fase: 4, nombre: 'Gate 1', estado: 'pendiente', detalle: null },
    ],
    servicios: null,
    gate1: null,
  }

  async function abrirDocumento(usuario: ReturnType<typeof userEvent.setup>) {
    await usuario.click(await screen.findByRole('button', { name: 'tienda.docx' }))
  }

  it('desde la lista pasa el Gate 1 y muestra el avance y la decisión de cada servicio', async () => {
    const fetchSimulado = simularApi({
      alIniciarFase4: respuestaJson(EJECUCION_FASE4, 201),
      estadoDocumento: ESTADO_CON_FASE3,
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await abrirDocumento(usuario)

    await usuario.click(screen.getByRole('button', { name: 'Pasar el Gate 1 a tienda.docx' }))

    expect(fetchSimulado.mock.calls.filter(([, init]) => esFase4(init)).at(-1)?.[1]).toEqual(
      expect.objectContaining({ body: JSON.stringify({ documento: DOCUMENTO.id, fase: 4 }) }),
    )
    await esperarFuentes(1)
    const fuente = EventSourceSimulado.instancias[0]
    expect(fuente?.url).toBe(`/ejecuciones/${EJECUCION_FASE4.id}/eventos`)
    fuente?.emitir(evento({ tipo: 'fase', fase: 4, estado: 'en_curso', mensaje: 'Gate 1' }))
    fuente?.emitir(
      evento({ tipo: 'avance', fase: 4, progreso: 0.45, mensaje: 'pedidos (2/2): Semgrep' }),
    )

    const progreso = screen.getByRole('region', { name: 'Progreso del Gate 1' })
    expect(progreso).toHaveTextContent('pedidos (2/2): Semgrep')
    expect(within(progreso).getByRole('button', { name: 'Cancelar' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Pasar el Gate 1 a tienda.docx' })).toBeDisabled()

    fuente?.emitir(
      evento({
        tipo: 'resultado',
        fase: 4,
        progreso: 1,
        mensaje: '1 de 2 servicios aprobados',
        gate1: GATE1,
      }),
    )
    fuente?.emitir(evento({ tipo: 'fase', fase: 4, estado: 'completada', mensaje: 'Gate 1' }))
    fuente?.emitir(evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }))

    const gate1 = screen.getByRole('region', { name: 'Gate 1: análisis estático' })
    expect(gate1).toHaveTextContent('1 de 2 aprobados')
    const usuarios = within(gate1).getByRole('article', { name: 'usuarios' })
    expect(usuarios).toHaveTextContent('Aprobado')
    expect(usuarios).toHaveTextContent('Hadolint: sin resultado (la herramienta no terminó)')
    // Lo limpio va en una sola línea, no una viñeta por herramienta.
    expect(usuarios).toHaveTextContent('Sin hallazgos: ESLint y Semgrep.')
    expect(usuarios).not.toHaveTextContent('ESLint: sin hallazgos')
    const pedidos = within(gate1).getByRole('article', { name: 'pedidos' })
    expect(pedidos).toHaveTextContent('Rechazado')
    expect(pedidos).toHaveTextContent('Con hallazgos: ESLint (1) y Semgrep (1).')
    expect(pedidos).toHaveTextContent('ESLint: 1 error de @typescript-eslint/no-unused-vars')
    // Primero la más grave, y la ruta sin la carpeta de la máquina.
    const lista = within(pedidos).getByRole('list', { name: 'Hallazgos de pedidos' })
    const hallazgos = within(lista).getAllByRole('listitem')
    expect(hallazgos[0]).toHaveTextContent('altaESLint@typescript-eslint/no-unused-vars')
    expect(hallazgos[0]).toHaveTextContent('src/pedido.service.ts:153')
    expect(hallazgos[0]).not.toHaveTextContent('salida/servicios')
    expect(hallazgos[1]).toHaveTextContent('bajaSemgrep')
    // Ya terminó: se puede volver a pasar.
    expect(screen.getByRole('button', { name: 'Pasar el Gate 1 a tienda.docx' })).toBeEnabled()
    const fases = screen.getByRole('region', { name: 'Fases del pipeline' })
    expect(within(fases).getAllByRole('listitem')[3]).toHaveTextContent('Completada')
  })

  it('si el motor no puede lanzar el Gate 1, muestra el motivo aunque se lance desde la lista', async () => {
    simularApi({
      alIniciarFase4: respuestaJson({ detail: 'Falta la fase 3: genera los microservicios' }, 409),
      estadoDocumento: ESTADO_CON_FASE3,
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await abrirDocumento(usuario)

    await usuario.click(screen.getByRole('button', { name: 'Pasar el Gate 1 a tienda.docx' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Falta la fase 3')
    expect(EventSourceSimulado.instancias).toHaveLength(0)
    expect(screen.getByRole('button', { name: 'Pasar el Gate 1 a tienda.docx' })).toBeEnabled()
  })

  it('muestra el Gate 1 guardado en disco sin ejecutarlo otra vez', async () => {
    const fetchSimulado = simularApi({
      estadoDocumento: {
        ...ESTADO_CON_FASE3,
        fases: [
          ...ESTADO_CON_FASE3.fases.slice(0, 3),
          {
            fase: 4,
            nombre: 'Gate 1',
            estado: 'con_hallazgos',
            detalle: '1 de 2 servicios aprobados',
          },
        ],
        gate1: GATE1,
      },
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()

    await abrirDocumento(usuario)
    // Con el documento abierto, la lista de fases refleja lo que hay en disco.
    const fases = screen.getByRole('region', { name: 'Fases del pipeline' })
    expect(within(fases).getAllByRole('listitem')[0]).toHaveTextContent('Completada')
    expect(
      screen.queryByRole('region', { name: 'Gate 1: análisis estático' }),
    ).not.toBeInTheDocument()

    await usuario.click(
      screen.getByRole('button', { name: 'Ver los hallazgos del Gate 1 de tienda.docx' }),
    )

    expect(screen.getByRole('region', { name: 'Gate 1: análisis estático' })).toHaveTextContent(
      'pedidos',
    )
    expect(fetchSimulado.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(0)
    expect(EventSourceSimulado.instancias).toHaveLength(0)
  })

  it('tras generar de nuevo los servicios, deja de mostrar el Gate 1 anterior', async () => {
    simularApi({
      alIniciarFase3: respuestaJson(
        { ...EJECUCION_FASE4, id: 'a'.repeat(32), fase_actual: 3 },
        201,
      ),
      estadoDocumento: {
        ...ESTADO_CON_FASE3,
        fases: [
          ...ESTADO_CON_FASE3.fases.slice(0, 2),
          { fase: 3, nombre: 'Microservicios', estado: 'incompleta', detalle: '1 de 2 servicios' },
          {
            fase: 4,
            nombre: 'Gate 1',
            estado: 'con_hallazgos',
            detalle: '1 de 2 servicios aprobados',
          },
        ],
        servicios: { documento: 'tienda.docx', carpeta: 'x', servicios: [], completos: 1 },
        gate1: GATE1,
      },
    })
    const usuario = userEvent.setup()
    render(<App />)
    await abrirDocumentos()
    await abrirDocumento(usuario)

    await usuario.click(
      screen.getByRole('button', { name: 'Ver los hallazgos del Gate 1 de tienda.docx' }),
    )
    expect(screen.getByRole('region', { name: 'Gate 1: análisis estático' })).toBeInTheDocument()

    await usuario.click(
      screen.getByRole('button', { name: 'Generar los servicios que faltan de tienda.docx' }),
    )

    expect(
      screen.queryByRole('region', { name: 'Gate 1: análisis estático' }),
    ).not.toBeInTheDocument()
  })

  describe('al recargar la página', () => {
    const FASE3: Ejecucion = {
      ...EJECUCION,
      id: 'c'.repeat(32),
      fase_actual: 3,
      inicio: '2026-11-09T15:20:00Z',
      estado: 'completada',
      fin: '2026-11-09T15:30:00Z',
    }
    const FASE4_TERMINADA: Ejecucion = {
      ...EJECUCION_FASE4,
      estado: 'completada',
      fin: '2026-11-09T15:50:00Z',
    }

    it('recupera el Gate 1 aunque la sesión no recuerde las fases anteriores', async () => {
      simularApi({ ejecuciones: [FASE4_TERMINADA] })
      render(<App />)
      await abrirDocumentos()

      await esperarFuentes(1)
      expect(EventSourceSimulado.instancias[0]?.url).toBe(
        `/ejecuciones/${FASE4_TERMINADA.id}/eventos`,
      )
      EventSourceSimulado.instancias[0]?.emitir(
        evento({ tipo: 'resultado', fase: 4, progreso: 1, gate1: GATE1 }),
      )
      EventSourceSimulado.instancias[0]?.emitir(
        evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }),
      )
      expect(screen.getByRole('region', { name: 'Gate 1: análisis estático' })).toBeInTheDocument()
    })

    it('ignora una fase 3 anterior si el documento se volvió a procesar después', async () => {
      const fase1Nueva: Ejecucion = {
        ...EJECUCION,
        id: 'a'.repeat(32),
        estado: 'completada',
        fase_actual: 1,
        inicio: '2026-11-09T16:00:00Z',
        fin: '2026-11-09T16:05:00Z',
      }
      simularApi({ ejecuciones: [fase1Nueva, FASE3] })
      render(<App />)
      await abrirDocumentos()

      await esperarFuentes(1)
      expect(EventSourceSimulado.instancias.map((f) => f.url)).toEqual([
        `/ejecuciones/${fase1Nueva.id}/eventos`,
      ])
      expect(
        screen.queryByRole('region', { name: 'Progreso de la fase 3' }),
      ).not.toBeInTheDocument()
    })

    it('ignora un Gate 1 anterior a un procesamiento nuevo, aunque no recuerde la fase 3', async () => {
      const fase1Nueva: Ejecucion = {
        ...EJECUCION,
        id: 'a'.repeat(32),
        estado: 'completada',
        fase_actual: 1,
        inicio: '2026-11-09T16:00:00Z',
        fin: '2026-11-09T16:05:00Z',
      }
      simularApi({ ejecuciones: [fase1Nueva, FASE4_TERMINADA] })
      render(<App />)
      await abrirDocumentos()

      await esperarFuentes(1)
      expect(screen.queryByRole('region', { name: 'Progreso del Gate 1' })).not.toBeInTheDocument()
    })

    it('ignora un Gate 1 anterior a la última generación de servicios', async () => {
      const gateViejo: Ejecucion = { ...FASE4_TERMINADA, inicio: '2026-11-09T15:10:00Z' }
      simularApi({ ejecuciones: [FASE3, gateViejo] })
      render(<App />)
      await abrirDocumentos()

      await esperarFuentes(1)
      expect(EventSourceSimulado.instancias[0]?.url).toBe(`/ejecuciones/${FASE3.id}/eventos`)
      expect(screen.queryByRole('region', { name: 'Progreso del Gate 1' })).not.toBeInTheDocument()
    })
  })
})
