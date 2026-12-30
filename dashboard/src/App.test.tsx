import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import type {
  DocumentoCargado,
  Ejecucion,
  EspacioDocumento,
  EstadoDocumento,
  EstadoFaseDocumento,
  ResultadoGate1,
  ResumenFase1,
  ResumenFase2,
  ResumenFase3,
} from './api'
import { EventSourceSimulado, evento } from './pruebas/eventSourceSimulado'

const FASES = [
  { numero: 1, nombre: 'Adquisición de requisitos', es_gate: false },
  { numero: 2, nombre: 'Análisis y propuesta arquitectónica', es_gate: false },
  { numero: 3, nombre: 'Generación de la estructura interna', es_gate: false },
  { numero: 4, nombre: 'Security Gate 1: análisis estático', es_gate: true },
  { numero: 5, nombre: 'Refinamiento iterativo: identificar y priorizar', es_gate: false },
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

const EJECUCION_FASE3: Ejecucion = { ...EJECUCION, id: 'c'.repeat(32), fase_actual: 3 }

const EJECUCION_FASE4: Ejecucion = { ...EJECUCION, id: 'b'.repeat(32), fase_actual: 4 }

const OTRO: DocumentoCargado = {
  ...DOCUMENTO,
  id: '0'.repeat(32),
  nombre: 'citas.pdf',
  formato: 'pdf',
  fecha: '2026-11-05T15:00:00Z',
}

const NOMBRES = ['Requisitos', 'Arquitectura', 'Microservicios', 'Gate 1']

/** Lo que dejó cada fase en disco (GET /documentos/{id}/estado), de la 1 a la 4. */
function estado(
  estados: EstadoFaseDocumento[],
  extra: Partial<EstadoDocumento> = {},
  detalles: (string | null)[] = [],
): EstadoDocumento {
  return {
    documento: DOCUMENTO.id,
    fases: estados.map((e, posicion) => ({
      fase: (posicion + 1) as 1 | 2 | 3 | 4,
      nombre: NOMBRES.at(posicion) ?? '',
      estado: e,
      detalle: detalles.at(posicion) ?? null,
    })),
    servicios: null,
    gate1: null,
    priorizacion: null,
    correcciones: null,
    integracion: null,
    gate2: null,
    ...extra,
  }
}

const SIN_PROCESAR = estado(['pendiente', 'pendiente', 'pendiente', 'pendiente'])
const CON_FASE1 = estado(['completada', 'pendiente', 'pendiente', 'pendiente'], {}, ['1 requisitos'])
const CON_FASE2 = estado(['completada', 'completada', 'pendiente', 'pendiente'])
const CON_FASE3 = estado(['completada', 'completada', 'completada', 'pendiente'], {
  servicios: SERVICIOS,
})

interface Simulacion {
  documentos?: DocumentoCargado[]
  /** Estado en disco de cada documento, por id; por defecto, sin procesar. */
  estados?: Record<string, EstadoDocumento>
  /** Documentos cuyo estado responde con un error del motor. */
  estadosFallidos?: string[]
  /** Lo que devuelve GET /ejecuciones al cargar la página, de la más reciente a la más antigua. */
  ejecuciones?: Ejecucion[]
  /** Respuesta de POST /ejecuciones según la fase: [cuerpo, código]. */
  alIniciar?: Partial<Record<1 | 2 | 3 | 4 | 5 | 6 | 7 | 8, [unknown, number]>>
  alCancelar?: [unknown, number]
  /** Lo guardado en disco por las fases 1 y 2. */
  requisitos?: unknown
  arquitectura?: unknown
  /** Respuesta de POST /documentos (la carga). */
  alCargar?: DocumentoCargado
  /** GET /documentos/{id}/espacio; por defecto, solo el original. */
  espacio?: EspacioDocumento
  /** Lo que responde /espacio después de borrar las generaciones anteriores. */
  espacioTrasBorrar?: EspacioDocumento
  /** Respuestas de PATCH /documentos/{id}, DELETE /documentos/{id} y de borrar las anteriores. */
  alRenombrar?: [unknown, number]
  alBorrar?: [unknown, number]
  alBorrarAnteriores?: [unknown, number]
}

const SOLO_EL_ORIGINAL: EspacioDocumento = {
  bytes: 40960,
  generaciones: 0,
  generaciones_anteriores: 0,
  bytes_anteriores: 0,
}

const CON_ANTERIORES: EspacioDocumento = {
  bytes: 13 * 1024 * 1024,
  generaciones: 3,
  generaciones_anteriores: 2,
  bytes_anteriores: 8 * 1024 * 1024,
}

function respuesta(cuerpo: unknown, status = 200): Response {
  return new Response(JSON.stringify(cuerpo), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function faseDe(init: RequestInit | undefined): 1 | 2 | 3 | 4 {
  const cuerpo = JSON.parse(typeof init?.body === 'string' ? init.body : '{}') as { fase?: number }
  return (cuerpo.fase ?? 1) as 1 | 2 | 3 | 4
}

/** Responde las rutas de la API del motor como lo haría orchestrator/api.py. */
function simularApi({
  documentos = [DOCUMENTO],
  estados = {},
  estadosFallidos = [],
  ejecuciones = [],
  alIniciar = {},
  alCancelar,
  requisitos,
  arquitectura,
  alCargar,
  espacio = SOLO_EL_ORIGINAL,
  espacioTrasBorrar,
  alRenombrar,
  alBorrar,
  alBorrarAnteriores,
}: Simulacion = {}) {
  let anterioresBorradas = false
  return vi.spyOn(globalThis, 'fetch').mockImplementation((entrada, init) => {
    const ruta = typeof entrada === 'string' ? entrada : ''
    const post = init?.method === 'POST'
    if (ruta === '/acceso/sesion') {
      return Promise.resolve(respuesta({
        usuario: 'operadora',
        roles: ['operador'],
        menu: [{
          codigo: 'framework', titulo: 'Framework', url: null,
          hijos: [
            { codigo: 'usar_framework', titulo: 'Usar el framework', url: '#/', hijos: [] },
            {
              codigo: 'gestion_documentos', titulo: 'Gestión de documentos', url: '#/documentos',
              hijos: [{
                codigo: 'archivos_generados', titulo: 'Repositorio de archivos',
                url: '#/documentos/archivos', hijos: [],
              }],
            },
          ],
        }],
      }))
    }
    if (ruta === '/salud') return Promise.resolve(respuesta({ estado: 'ok', version: '0.1.0' }))
    if (ruta === '/fases') return Promise.resolve(respuesta(FASES))
    if (ruta === '/documentos') return Promise.resolve(respuesta(documentos))
    if (ruta === '/ejecuciones' && !post) return Promise.resolve(respuesta(ejecuciones))
    if (ruta.startsWith('/documentos?nombre=') && alCargar) {
      return Promise.resolve(respuesta(alCargar, 201))
    }
    const lanzada =
      ruta === '/ejecuciones' ? new Map(Object.entries(alIniciar)).get(String(faseDe(init))) : undefined
    if (lanzada) return Promise.resolve(respuesta(...lanzada))
    if (ruta.endsWith('/cancelar') && alCancelar) return Promise.resolve(respuesta(...alCancelar))
    const [, , id, recurso] = ruta.split('/')
    const metodo = init?.method ?? 'GET'
    if (metodo === 'PATCH' && id && !recurso && alRenombrar) {
      return Promise.resolve(respuesta(...alRenombrar))
    }
    if (metodo === 'DELETE' && id && !recurso && alBorrar) return Promise.resolve(respuesta(...alBorrar))
    if (metodo === 'DELETE' && recurso === 'generaciones-anteriores' && alBorrarAnteriores) {
      anterioresBorradas = alBorrarAnteriores[1] < 300
      return Promise.resolve(respuesta(...alBorrarAnteriores))
    }
    if (recurso === 'espacio') {
      return Promise.resolve(respuesta(anterioresBorradas ? (espacioTrasBorrar ?? espacio) : espacio))
    }
    if (recurso === 'estado' && id && estadosFallidos.includes(id)) {
      return Promise.resolve(respuesta({ detail: 'Error interno' }, 500))
    }
    if (recurso === 'estado' && id) {
      return Promise.resolve(respuesta(new Map(Object.entries(estados)).get(id) ?? { ...SIN_PROCESAR, documento: id }))
    }
    if (recurso === 'requisitos' && requisitos) return Promise.resolve(respuesta(requisitos))
    if (recurso === 'arquitectura' && arquitectura) return Promise.resolve(respuesta(arquitectura))
    if (['requisitos', 'arquitectura', 'informe'].includes(recurso ?? '')) {
      return Promise.resolve(respuesta({ detail: 'No existe' }, 404))
    }
    return Promise.reject(new Error(`Ruta no simulada: ${ruta}`))
  })
}

function llamadasDeFase(fetchSimulado: ReturnType<typeof simularApi>, fase: number) {
  return fetchSimulado.mock.calls.filter(
    ([ruta, init]) => ruta === '/ejecuciones' && init?.method === 'POST' && faseDe(init) === fase,
  )
}

/** Abre la App en la página que se indique, como si se escribiera la URL. */
function abrir(hash = '#/') {
  window.location.hash = hash
  return { usuario: userEvent.setup(), ...render(<App />) }
}

const PAGINA = `#/documentos/${DOCUMENTO.id}`

/** El EventSource se abre en un efecto de React: se espera a que exista antes de usarlo. */
async function fuente(posicion = 0) {
  await waitFor(() => expect(EventSourceSimulado.instancias.length).toBeGreaterThan(posicion))
  const encontrada = EventSourceSimulado.instancias.at(posicion)
  if (!encontrada) throw new Error('No se abrió el EventSource')
  return encontrada
}

function pista() {
  return screen.getByRole('navigation', { name: 'Fases de tienda.docx' })
}

function pasoDe(numero: number) {
  return within(pista()).getByRole('link', {
    name: (nombre) => nombre.startsWith(`Fase ${numero}:`),
  })
}

beforeEach(() => {
  EventSourceSimulado.instancias = []
  vi.stubGlobal('EventSource', EventSourceSimulado)
})

afterEach(() => {
  vi.unstubAllGlobals()
  window.location.hash = ''
})

it('abre el inventario desde el submenú y cambia de documento', async () => {
  const api = simularApi({ documentos: [DOCUMENTO, OTRO] })
  const atender = api.getMockImplementation()!
  const ruta = `salida/requisitos/${DOCUMENTO.id}.modelo_requisitos.json`
  const carpeta = `salida/arquitectura/${DOCUMENTO.id}.adr`
  const subcarpeta = `${carpeta}/decisiones`
  api.mockImplementation((entrada, init) => {
    if (entrada === `/documentos/${DOCUMENTO.id}/archivos/vista?${new URLSearchParams({ ruta }).toString()}`) {
      return Promise.resolve(respuesta({ tipo: 'texto', texto: '{"requisitos":[]}', entradas: [], truncado: false }))
    }
    if (entrada === `/documentos/${DOCUMENTO.id}/archivos`) {
      return Promise.resolve(respuesta([
        { ruta, fase: 1, carpeta: false }, { ruta: carpeta, fase: 2, carpeta: true },
      ]))
    }
    if (entrada === `/documentos/${DOCUMENTO.id}/archivos?${new URLSearchParams({ carpeta }).toString()}`) {
      return Promise.resolve(respuesta([{ ruta: subcarpeta, fase: 2, carpeta: true }]))
    }
    if (entrada === `/documentos/${DOCUMENTO.id}/archivos?${new URLSearchParams({ carpeta: subcarpeta }).toString()}`) {
      return Promise.resolve(respuesta([{ ruta: `${subcarpeta}/decision.md`, fase: 2, carpeta: false }]))
    }
    if (entrada === `/documentos/${DOCUMENTO.id}/archivos?${new URLSearchParams({ ruta }).toString()}` &&
        init?.method === 'DELETE') return Promise.resolve(respuesta({ borradas: 1 }))
    if (entrada === `/documentos/${OTRO.id}/archivos`) return Promise.resolve(respuesta([]))
    return atender(entrada, init)
  })
  const { usuario } = abrir()
  const desplegable = await screen.findByRole('button', { name: 'Submenú de Gestión de documentos' })
  expect(desplegable).toHaveAttribute('aria-expanded', 'true')
  await usuario.click(desplegable)
  expect(screen.queryByRole('link', { name: 'Repositorio de archivos' })).not.toBeInTheDocument()
  await usuario.click(desplegable)
  await usuario.click(await screen.findByRole('link', { name: 'Repositorio de archivos' }))
  expect(await screen.findByRole('heading', { name: 'Repositorio de archivos' })).toBeInTheDocument()
  expect(await screen.findByText(ruta)).toBeInTheDocument()
  expect(screen.getByRole('button', { name: `Descargar ${ruta}` })).toBeInTheDocument()
  await usuario.click(screen.getByRole('button', { name: `Visualizar ${ruta}` }))
  expect(await screen.findByText(/"requisitos": \[\]/)).toBeInTheDocument()
  await usuario.keyboard('{Escape}')
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  await usuario.click(screen.getByRole('button', { name: `Eliminar ${ruta}` }))
  await usuario.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Eliminar' }))
  expect(await screen.findByText('Archivo eliminado.')).toBeInTheDocument()
  await usuario.click(screen.getByRole('button', { name: `Abrir carpeta ${carpeta}` }))
  await usuario.click(await screen.findByRole('button', { name: 'decisiones/' }))
  expect(await screen.findByText('decision.md')).toBeInTheDocument()
  await usuario.click(screen.getByRole('button', { name: 'Subir un nivel' }))
  expect(await screen.findByRole('button', { name: 'decisiones/' })).toBeInTheDocument()
  await usuario.selectOptions(screen.getByRole('combobox', { name: 'Documento' }), OTRO.id)
  expect(await screen.findByText('Este documento todavía no tiene archivos generados.')).toBeInTheDocument()
}, 20_000) // recorre el menú, la tabla y la vista previa: bajo carga supera los 5 s por defecto

it('solicita acceso al abrir el panel y muestra solo las opciones de la sesión', async () => {
  const api = simularApi()
  const motor = api.getMockImplementation()!
  api.mockImplementation((entrada, init) => {
    if (entrada === '/acceso/sesion') return Promise.resolve(respuesta({}, 401))
    if (entrada === '/acceso/login') {
      return Promise.resolve(respuesta({
        usuario: 'ana', roles: ['operador'],
        menu: [{ codigo: 'usar_framework', titulo: 'Usar el framework', url: '#/', hijos: [] }],
      }))
    }
    if (entrada === '/acceso/logout') return Promise.resolve(new Response(null, { status: 204 }))
    return motor(entrada, init)
  })
  const { usuario } = abrir()
  expect(await screen.findByRole('heading', { name: 'Iniciar sesión' })).toBeInTheDocument()
  expect(api).not.toHaveBeenCalledWith('/documentos')
  await usuario.type(screen.getByLabelText('Usuario'), 'ana')
  await usuario.type(screen.getByLabelText('Contraseña'), 'contraseña-de-prueba')
  await usuario.click(screen.getByRole('button', { name: 'Ingresar' }))
  const menu = await screen.findByRole('navigation', { name: 'Menú principal' })
  expect(within(menu).getByRole('link', { name: 'Usar el framework' })).toBeInTheDocument()
  expect(within(menu).queryByRole('link', { name: 'Gestión de documentos' })).toBeNull()
  await usuario.click(screen.getByRole('button', { name: 'Cerrar sesión' }))
  expect(await screen.findByRole('heading', { name: 'Iniciar sesión' })).toBeInTheDocument()
})

describe('Inicio', () => {
  it('muestra el estado del motor, la carga y solo los 3 documentos más recientes', async () => {
    const documentos = [OTRO, DOCUMENTO, ...['1', '2'].map((c, posicion) => ({
      ...DOCUMENTO,
      id: c.repeat(32),
      nombre: `viejo-${posicion}.md`,
      fecha: `2026-10-0${posicion + 1}T10:00:00Z`,
    }))]
    simularApi({ documentos, estados: { [DOCUMENTO.id]: CON_FASE1 } })
    abrir()

    expect(await screen.findByText('Motor v0.1.0')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Documento de requisitos' })).toBeInTheDocument()
    const recientes = screen.getByRole('region', { name: 'Documentos recientes' })
    const enlaces = within(recientes).getAllByRole('link', { name: /\.(docx|pdf|md)/ })
    expect(enlaces.map((e) => e.textContent)).toEqual([
      expect.stringContaining('tienda.docx'),
      expect.stringContaining('citas.pdf'),
      expect.stringContaining('viejo-1.md'),
    ])
    expect(enlaces[0]).toHaveAttribute('href', PAGINA)
    expect(await within(recientes).findByText('Falta la fase 2')).toBeInTheDocument()
    expect(within(recientes).getByRole('link', { name: /Ver todos los documentos/ })).toHaveTextContent(
      '4',
    )
  })

  it('«Ver todos los documentos» lleva a la lista con todos y en qué fase va cada uno', async () => {
    simularApi({
      documentos: [DOCUMENTO, OTRO],
      estados: { [DOCUMENTO.id]: CON_FASE3 },
    })
    const { usuario } = abrir()

    await usuario.click(await screen.findByRole('link', { name: /Ver todos los documentos/ }))

    const lista = await screen.findByRole('region', { name: 'Documentos cargados' })
    expect(within(lista).getByRole('link', { name: 'tienda.docx' })).toHaveAttribute('href', PAGINA)
    expect(within(lista).getByRole('link', { name: 'citas.pdf' })).toBeInTheDocument()
    expect(await within(lista).findByText('Falta el Gate 1')).toBeInTheDocument()
    expect(within(lista).getAllByText('Sin procesar')).toHaveLength(1)
    expect(
      within(lista).getByRole('img', { name: 'fase 1 hecha, fase 2 hecha, fase 3 hecha, fase 4 pendiente' }),
    ).toBeInTheDocument()
  })

  it('la lista enseña 20 documentos y lee el estado solo de esos; «Mostrar más» enseña el resto', async () => {
    const muchos = Array.from({ length: 25 }, (_, i) => ({
      ...DOCUMENTO,
      id: i.toString(16).padStart(32, '0'),
      nombre: `documento-${i + 1}.docx`,
    }))
    const fetchSimulado = simularApi({ documentos: muchos })
    const { usuario } = abrir('#/documentos')
    const lecturas = () =>
      fetchSimulado.mock.calls.filter(([ruta]) => typeof ruta === 'string' && ruta.endsWith('/estado')).length

    const lista = await screen.findByRole('region', { name: 'Documentos cargados' })
    await waitFor(() => expect(within(lista).getAllByText('Sin procesar')).toHaveLength(20))
    expect(within(lista).getAllByRole('row')).toHaveLength(21)
    expect(lecturas()).toBe(20)

    await usuario.click(within(lista).getByRole('button', { name: 'Mostrar 5 más' }))

    await waitFor(() => expect(within(lista).getAllByText('Sin procesar')).toHaveLength(25))
    expect(lecturas()).toBe(25)
    expect(within(lista).queryByRole('button', { name: /Mostrar/ })).not.toBeInTheDocument()
  })

  it('si no se pudo leer el estado de un documento, la fila lo dice', async () => {
    simularApi({ documentos: [DOCUMENTO, OTRO], estadosFallidos: [OTRO.id] })
    abrir('#/documentos')
    const lista = await screen.findByRole('region', { name: 'Documentos cargados' })
    const fila = await within(lista).findByRole('row', { name: /citas\.pdf/ })
    expect(await within(fila).findByText('No se pudo leer el estado')).toBeInTheDocument()
    expect(within(lista).getByRole('row', { name: /tienda\.docx/ })).toHaveTextContent('Sin procesar')
  })

  it('el nombre de cada documento es el encabezado de su fila, para lectores de pantalla', async () => {
    simularApi({ documentos: [DOCUMENTO, OTRO] })
    abrir('#/documentos')
    const lista = await screen.findByRole('region', { name: 'Documentos cargados' })
    const nombre = await within(lista).findByRole('rowheader', { name: /citas\.pdf/ })
    expect(nombre.closest('tr')).toHaveTextContent('citas.pdf')
    expect(within(lista).getAllByRole('rowheader')).toHaveLength(2)
  })

  it('sin documentos invita a subir el primero', async () => {
    simularApi({ documentos: [] })
    abrir()
    expect(
      await screen.findByText(/Todavía no has cargado ningún documento/),
    ).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Ver todos los documentos/ })).not.toBeInTheDocument()
  })

  it('al subir un documento ofrece procesarlo, y procesarlo abre su página en la fase 1', async () => {
    simularApi({ documentos: [], alCargar: DOCUMENTO, alIniciar: { 1: [EJECUCION, 201] } })
    const { usuario } = abrir()
    const archivo = new File(['El cliente se registra.'], 'tienda.docx')

    await usuario.upload(await screen.findByLabelText(/Arrastra el documento aquí/), archivo)
    expect(await screen.findByText('Documento recibido')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Abrir el documento' })).toHaveAttribute('href', PAGINA)
    await usuario.click(screen.getByRole('button', { name: 'Procesar documento' }))

    await waitFor(() => expect(window.location.hash).toBe(`${PAGINA}/fase/1`))
    expect(await screen.findByRole('heading', { name: 'tienda.docx', level: 1 })).toBeInTheDocument()
    expect(await fuente()).toHaveProperty('url', `/ejecuciones/${EJECUCION.id}/eventos`)
  })

  it('cuenta qué está procesando el motor y lleva a ese documento', async () => {
    simularApi({ ejecuciones: [EJECUCION_FASE2] })
    abrir()
    const actividad = await screen.findByRole('region', { name: 'Actividad del motor' })
    ;(await fuente()).emitir(evento({ tipo: 'avance', fase: 2, mensaje: 'Proponiendo', progreso: 0.3 }))

    expect(actividad).toHaveTextContent('Procesando')
    expect(actividad).toHaveTextContent('tienda.docx')
    expect(within(actividad).getByRole('progressbar')).toHaveValue(30)
    expect(within(actividad).getByRole('link', { name: 'Ver el progreso' })).toHaveAttribute(
      'href',
      `${PAGINA}/fase/2`,
    )
  })

  it('avisa cuando la API no permite comprobar la sesión', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    abrir()
    expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo comprobar la sesión')
  })

  it('avisa cuando el motor no responde aunque la sesión sea válida', async () => {
    const api = simularApi()
    const atender = api.getMockImplementation()!
    api.mockImplementation((entrada, init) =>
      entrada === '/documentos' ? Promise.reject(new TypeError('Failed to fetch')) : atender(entrada, init),
    )
    abrir()
    expect(await screen.findByText('Motor sin conexión')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('uv run python -m orchestrator.cli api')
  })
})

describe('Página del documento', () => {
  it('cada documento tiene su propia pista de fases', async () => {
    simularApi({
      documentos: [DOCUMENTO, OTRO],
      estados: { [DOCUMENTO.id]: CON_FASE2, [OTRO.id]: { ...SIN_PROCESAR, documento: OTRO.id } },
    })
    const { usuario } = abrir(PAGINA)

    await waitFor(() => expect(pasoDe(2)).toHaveAccessibleName(/Hecha$/))
    // El nombre que se ve en la pista va primero en el nombre accesible (control por voz).
    expect(pasoDe(1)).toHaveAccessibleName('Fase 1: Requisitos (Adquisición de requisitos). Hecha')
    // Sin fase en la URL se abre la primera que falta.
    expect(pasoDe(3)).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('region', { name: 'Generación de la estructura interna' })).toBeInTheDocument()
    // Las fases que el dashboard no lanza todavía se distinguen de las pendientes.
    expect(pasoDe(5)).toHaveAccessibleName(/Aún no disponible$/)

    await usuario.click(screen.getByRole('link', { name: 'Gestión de documentos', current: 'page' }))
    await usuario.click(await screen.findByRole('link', { name: 'citas.pdf' }))
    const otra = await screen.findByRole('navigation', { name: 'Fases de citas.pdf' })
    await waitFor(() =>
      expect(within(otra).getByRole('link', { name: /^Fase 2:/ })).toHaveAccessibleName(/Pendiente$/),
    )
    expect(within(otra).getByRole('link', { name: /^Fase 1:/ })).toHaveAttribute('aria-current', 'page')
  })

  it('las fases se eligen en la pista sin desplegar nada hacia abajo', async () => {
    simularApi({ estados: { [DOCUMENTO.id]: CON_FASE1 }, requisitos: { requisitos: RESUMEN.requisitos } })
    const { usuario } = abrir(PAGINA)

    await usuario.click(await screen.findByRole('link', { name: /^Fase 1:/ }))

    await waitFor(() => expect(pasoDe(1)).toHaveAttribute('aria-current', 'page'))
    expect(window.location.hash).toBe(`${PAGINA}/fase/1`)
    const requisitos = await screen.findByRole('region', { name: 'Requisitos identificados' })
    expect(requisitos).toHaveTextContent('El cliente se registra con su correo y una contraseña.')
    // Del disco no se sabe cuántas unidades se descartaron ni si se registró en Neo4j.
    expect(requisitos).not.toHaveTextContent('Descartados')
    expect(requisitos).not.toHaveTextContent('Neo4j')
    expect(screen.queryByRole('region', { name: 'Análisis y propuesta arquitectónica' })).toBeNull()
  })

  it('una fase sin la anterior hecha dice qué falta y lleva hasta ella', async () => {
    simularApi()
    abrir(`${PAGINA}/fase/3`)
    expect(await screen.findByText(/Primero termina la fase 2/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Ir a la fase 2' })).toHaveAttribute(
      'href',
      `${PAGINA}/fase/2`,
    )
    expect(screen.queryByRole('button', { name: 'Generar los microservicios' })).toBeNull()
  })

  it('una fase que el dashboard no lanza lo dice en vez de ofrecer botones', async () => {
    simularApi()
    abrir(`${PAGINA}/fase/5`)
    expect(await screen.findByText(/todavía no se lanza desde el dashboard/)).toBeInTheDocument()
    const panel = screen.getByRole('region', { name: FASES[4].nombre })
    expect(within(panel).queryByRole('button')).toBeNull()
  })

  it('un enlace a un documento que no existe lo dice', async () => {
    simularApi()
    abrir(`#/documentos/${'9'.repeat(32)}`)
    expect(
      await screen.findByRole('heading', { name: 'No encontramos ese documento' }),
    ).toBeInTheDocument()
  })

  it('sin conexión con el motor no dice que el documento no existe', async () => {
    const api = simularApi()
    const atender = api.getMockImplementation()!
    api.mockImplementation((entrada, init) =>
      entrada === '/acceso/sesion' ? atender(entrada, init) : Promise.reject(new TypeError('Failed to fetch')),
    )
    abrir(PAGINA)
    expect(
      await screen.findByRole('heading', { name: 'No se pudo cargar el documento' }),
    ).toBeInTheDocument()
    expect(screen.queryByText('No encontramos ese documento')).not.toBeInTheDocument()
  })

  it('si el motor no responde con el estado, lo dice', async () => {
    const fetchSimulado = simularApi()
    const original = fetchSimulado.getMockImplementation()
    fetchSimulado.mockImplementation((entrada, init) =>
      typeof entrada === 'string' && entrada.endsWith('/estado')
        ? Promise.reject(new Error('sin motor'))
        : (original?.(entrada, init) ?? Promise.reject(new Error('sin simulación'))),
    )
    abrir(PAGINA)
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'No se pudo leer qué fases tiene este documento',
    )
  })
})

describe('Fase 1', () => {
  it('procesa el documento y muestra el progreso en tiempo real, en su pista y en su panel', async () => {
    const fetchSimulado = simularApi({ alIniciar: { 1: [EJECUCION, 201] } })
    const { usuario } = abrir(PAGINA)

    await usuario.click(await screen.findByRole('button', { name: 'Procesar el documento' }))

    expect(fetchSimulado).toHaveBeenCalledWith(
      '/ejecuciones',
      expect.objectContaining({ method: 'POST', body: JSON.stringify({ documento: DOCUMENTO.id }) }),
    )
    const eventos = await fuente()
    expect(eventos.url).toBe(`/ejecuciones/${EJECUCION.id}/eventos`)
    eventos.abrir()
    eventos.emitir(evento({ tipo: 'fase', fase: 1, estado: 'en_curso', mensaje: 'Adquisición' }))
    eventos.emitir(
      evento({ tipo: 'avance', fase: 1, mensaje: 'Clasificando «3. Cuenta»', progreso: 0.5 }),
    )

    expect(pasoDe(1)).toHaveAccessibleName(/En curso$/)
    expect(pasoDe(1)).toHaveTextContent('50 %')
    expect(screen.getByRole('progressbar', { name: 'Progreso de la ejecución' })).toHaveValue(50)
    expect(screen.getByRole('log')).toHaveTextContent('Empieza la fase 1: Adquisición')
    expect(screen.getByRole('button', { name: 'Procesar el documento' })).toBeDisabled()

    eventos.emitir(evento({ tipo: 'resultado', fase: 1, progreso: 1, resultado: RESUMEN }))
    eventos.emitir(evento({ tipo: 'fase', fase: 1, estado: 'completada', mensaje: 'Adquisición' }))
    eventos.emitir(evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }))

    const requisitos = screen.getByRole('region', { name: 'Requisitos identificados' })
    expect(requisitos).toHaveTextContent('El cliente se registra')
    expect(requisitos).toHaveTextContent('ej-20261111-000000-abcdef')
    expect(eventos.readyState).toBe(EventSourceSimulado.CLOSED)
    expect(screen.getByRole('button', { name: 'Procesar el documento' })).toBeEnabled()
    // Al terminar se vuelve a leer del disco lo que dejó la fase.
    await waitFor(() =>
      expect(
        fetchSimulado.mock.calls.filter(([ruta]) => ruta === `/documentos/${DOCUMENTO.id}/estado`)
          .length,
      ).toBeGreaterThanOrEqual(3),
    )
  })

  it('muestra el motivo si el motor no puede iniciar la ejecución', async () => {
    simularApi({ alIniciar: { 1: [{ detail: 'Ya hay una ejecución en curso (abc)' }, 409] } })
    const { usuario } = abrir(PAGINA)

    await usuario.click(await screen.findByRole('button', { name: 'Procesar el documento' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Ya hay una ejecución en curso')
    expect(EventSourceSimulado.instancias).toHaveLength(0)
    expect(screen.getByRole('button', { name: 'Procesar el documento' })).toBeEnabled()
  })

  it('avisa si se pierde la conexión con el motor', async () => {
    simularApi({ alIniciar: { 1: [EJECUCION, 201] } })
    const { usuario } = abrir(PAGINA)
    await usuario.click(await screen.findByRole('button', { name: 'Procesar el documento' }))
    const eventos = await fuente()

    eventos.fallar(false)
    expect(screen.getByText('Reconectando…')).toBeInTheDocument()
    eventos.fallar(true)
    expect(screen.getByRole('alert')).toHaveTextContent('Se perdió la conexión con el motor')
    expect(screen.getByRole('button', { name: 'Procesar el documento' })).toBeEnabled()
  })

  it('si el seguimiento se corta porque la sesión venció, vuelve al inicio de sesión', async () => {
    const api = simularApi({ alIniciar: { 1: [EJECUCION, 201] } })
    const atender = api.getMockImplementation()!
    const { usuario } = abrir(PAGINA)
    await usuario.click(await screen.findByRole('button', { name: 'Procesar el documento' }))
    const eventos = await fuente()

    // EventSource no expone el 401: solo se cierra. La sesión se comprueba aparte.
    api.mockImplementation((entrada, init) =>
      entrada === '/acceso/sesion'
        ? Promise.resolve(new Response('{}', { status: 401 }))
        : atender(entrada, init),
    )
    eventos.fallar(true)

    expect(await screen.findByRole('heading', { name: 'Iniciar sesión' })).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Tu sesión terminó')
  })

  it('retoma la ejecución en curso al recargar la página', async () => {
    simularApi({ ejecuciones: [EJECUCION] })
    abrir(PAGINA)

    const eventos = await fuente()
    expect(eventos.url).toBe(`/ejecuciones/${EJECUCION.id}/eventos`)
    eventos.emitir(evento({ tipo: 'fase', fase: 1, estado: 'en_curso', mensaje: 'Adquisición' }))

    const progreso = await screen.findByRole('region', { name: 'Progreso de la ejecución' })
    expect(progreso).toHaveTextContent('tienda.docx')
    expect(pasoDe(1)).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('button', { name: 'Procesar el documento' })).toBeDisabled()
  })

  it('al recargar justo después de lanzar la fase 3, la sigue en la fase 3 y no en la 1', async () => {
    // El motor aún no publicó nada: fase_actual es null, pero sabe qué fase se pidió, y por eso
    // el estado del documento ya la da en curso (tests/test_gestion_documentos.py).
    simularApi({
      estados: { [DOCUMENTO.id]: estado(['completada', 'completada', 'en_curso', 'pendiente']) },
      ejecuciones: [{ ...EJECUCION, fase: 3, fase_actual: null }],
    })
    abrir(PAGINA)

    await fuente()
    await waitFor(() => expect(pasoDe(3)).toHaveAttribute('aria-current', 'page'))
    expect(pasoDe(3)).toHaveAccessibleName(/En curso$/)
    expect(await screen.findByRole('region', { name: 'Progreso de la fase 3' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Progreso de la ejecución' })).toBeNull()
  })

  it('al recargar sin ejecución en marcha, las fases hechas siguen ahí, leídas del disco', async () => {
    simularApi({
      estados: { [DOCUMENTO.id]: CON_FASE2 },
      ejecuciones: [{ ...EJECUCION_FASE2, estado: 'completada', fin: '2026-11-09T15:20:00Z' }],
      arquitectura: ARQUITECTURA,
    })
    abrir(`${PAGINA}/fase/2`)

    expect(
      await screen.findByRole('region', { name: 'Análisis y propuesta arquitectónica' }),
    ).toBeInTheDocument()
    await waitFor(() => expect(pasoDe(1)).toHaveAccessibleName(/Hecha$/))
    expect(pasoDe(2)).toHaveAccessibleName(/Hecha$/)
  })

  it('cancela la ejecución en curso', async () => {
    const fetchSimulado = simularApi({
      alIniciar: { 1: [EJECUCION, 201] },
      alCancelar: [{ ...EJECUCION, cancelacion_pedida: true }, 202],
    })
    const { usuario } = abrir(PAGINA)
    await usuario.click(await screen.findByRole('button', { name: 'Procesar el documento' }))
    const eventos = await fuente()
    eventos.emitir(evento({ tipo: 'fase', fase: 1, estado: 'en_curso', mensaje: 'Adquisición' }))

    await usuario.click(screen.getByRole('button', { name: 'Cancelar' }))

    expect(fetchSimulado).toHaveBeenCalledWith(`/ejecuciones/${EJECUCION.id}/cancelar`, {
      method: 'POST',
    })
    expect(screen.getByRole('button', { name: 'Cancelando…' })).toBeDisabled()
    expect(screen.getByText(/se detendrá en cuanto termine el paso en curso/)).toBeInTheDocument()
    const motivo = 'Ejecución cancelada a petición del usuario'
    eventos.emitir(evento({ tipo: 'fase', fase: 1, estado: 'cancelada', mensaje: motivo }))
    eventos.emitir(evento({ tipo: 'fin', estado: 'cancelada', mensaje: motivo }))

    const progreso = screen.getByRole('region', { name: 'Progreso de la ejecución' })
    expect(within(progreso).getByText('Cancelada')).toBeInTheDocument()
    expect(within(progreso).queryByRole('button', { name: 'Cancelar' })).not.toBeInTheDocument()
    expect(pasoDe(1)).toHaveAccessibleName(/Cancelada$/)
    expect(screen.getByRole('button', { name: 'Procesar el documento' })).toBeEnabled()
  })

  it('muestra el motivo si no se puede cancelar', async () => {
    simularApi({
      alIniciar: { 1: [EJECUCION, 201] },
      alCancelar: [{ detail: 'La ejecución ya terminó (completada)' }, 409],
    })
    const { usuario } = abrir(PAGINA)
    await usuario.click(await screen.findByRole('button', { name: 'Procesar el documento' }))
    await fuente()

    await usuario.click(screen.getByRole('button', { name: 'Cancelar' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('La ejecución ya terminó')
    expect(screen.getByRole('button', { name: 'Cancelar' })).toBeEnabled()
  })

  it('con otro documento en proceso, avisa y no deja lanzar fases de este', async () => {
    simularApi({
      documentos: [DOCUMENTO, OTRO],
      ejecuciones: [{ ...EJECUCION, documento: OTRO.id, nombre_documento: OTRO.nombre }],
    })
    abrir(PAGINA)

    const aviso = await screen.findByRole('status')
    expect(aviso).toHaveTextContent('El motor está procesando la fase 1 de citas.pdf')
    expect(within(aviso).getByRole('link', { name: 'Ver ese documento' })).toHaveAttribute(
      'href',
      `#/documentos/${OTRO.id}/fase/1`,
    )
    expect(await screen.findByRole('button', { name: 'Procesar el documento' })).toBeDisabled()
    // La ejecución del otro documento no aparece en la pista de este.
    expect(pasoDe(1)).toHaveAccessibleName(/Pendiente$/)
  })
})

describe('Fase 2', () => {
  it('antes de lanzarla explica lo que cuesta y espera a que se pulse', async () => {
    const fetchSimulado = simularApi({ estados: { [DOCUMENTO.id]: CON_FASE1 } })
    abrir(`${PAGINA}/fase/2`)

    expect(await screen.findByText(/gasta llamadas al LLM, por eso no empieza sola/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Proponer la arquitectura' })).toBeEnabled()
    expect(llamadasDeFase(fetchSimulado, 2)).toHaveLength(0)
  })

  it('la lanza y muestra su progreso y la arquitectura', async () => {
    const fetchSimulado = simularApi({
      estados: { [DOCUMENTO.id]: CON_FASE1 },
      alIniciar: { 2: [EJECUCION_FASE2, 201] },
    })
    const { usuario } = abrir(`${PAGINA}/fase/2`)

    await usuario.click(await screen.findByRole('button', { name: 'Proponer la arquitectura' }))

    expect(llamadasDeFase(fetchSimulado, 2)[0]?.[1]).toEqual(
      expect.objectContaining({ body: JSON.stringify({ documento: DOCUMENTO.id, fase: 2 }) }),
    )
    const eventos = await fuente()
    eventos.emitir(evento({ tipo: 'fase', fase: 2, estado: 'en_curso', mensaje: 'Análisis' }))
    expect(await screen.findByRole('region', { name: 'Progreso de la fase 2' })).toBeInTheDocument()
    expect(pasoDe(2)).toHaveAccessibleName(/En curso$/)

    eventos.emitir(evento({ tipo: 'resultado', fase: 2, progreso: 1, arquitectura: ARQUITECTURA }))
    eventos.emitir(evento({ tipo: 'fase', fase: 2, estado: 'completada', mensaje: 'Análisis' }))
    eventos.emitir(evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }))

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
    expect(eventos.readyState).toBe(EventSourceSimulado.CLOSED)
  })

  it('si OPA rechaza todas las propuestas, muestra los motivos y deja reintentar', async () => {
    simularApi({ estados: { [DOCUMENTO.id]: CON_FASE1 }, alIniciar: { 2: [EJECUCION_FASE2, 201] } })
    const { usuario } = abrir(`${PAGINA}/fase/2`)
    await usuario.click(await screen.findByRole('button', { name: 'Proponer la arquitectura' }))
    const eventos = await fuente()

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
    eventos.emitir(evento({ tipo: 'fase', fase: 2, estado: 'en_curso', mensaje: 'Análisis' }))
    eventos.emitir(evento({ tipo: 'resultado', fase: 2, arquitectura: rechazada }))
    eventos.emitir(evento({ tipo: 'fase', fase: 2, estado: 'fallida', mensaje: motivo }))
    eventos.emitir(evento({ tipo: 'fin', estado: 'fallida', mensaje: motivo }))

    const arquitectura = screen.getByRole('region', { name: 'Arquitectura propuesta' })
    expect(arquitectura).toHaveTextContent('Rechazada por OPA')
    expect(arquitectura).toHaveTextContent('comparten la base de datos usuarios_db')
    expect(pasoDe(2)).toHaveAccessibleName(/Fallida$/)
    expect(screen.getByRole('button', { name: 'Proponer la arquitectura' })).toBeEnabled()
  })

  it('una vez hecha, muestra la arquitectura guardada en disco', async () => {
    simularApi({ estados: { [DOCUMENTO.id]: CON_FASE2 }, arquitectura: ARQUITECTURA })
    abrir(`${PAGINA}/fase/2`)

    const arquitectura = await screen.findByRole('region', { name: 'Arquitectura propuesta' })
    expect(arquitectura).toHaveTextContent('Registra a los clientes y guarda sus credenciales.')
    expect(screen.queryByRole('button', { name: 'Proponer la arquitectura' })).toBeNull()
  })

  it('si el detalle guardado no se puede leer, lo dice en vez de quedarse cargando', async () => {
    simularApi({ estados: { [DOCUMENTO.id]: CON_FASE2 } })
    abrir(`${PAGINA}/fase/2`)
    expect(await screen.findByRole('alert')).toHaveTextContent('No existe')
  })
})

describe('Fase 3', () => {
  it('genera los microservicios y muestra los servicios, con el texto del motor escapado', async () => {
    const fetchSimulado = simularApi({
      estados: { [DOCUMENTO.id]: CON_FASE2 },
      alIniciar: { 3: [EJECUCION_FASE3, 201] },
    })
    const { usuario } = abrir(`${PAGINA}/fase/3`)

    await usuario.click(await screen.findByRole('button', { name: 'Generar los microservicios' }))

    expect(llamadasDeFase(fetchSimulado, 3)[0]?.[1]).toEqual(
      expect.objectContaining({ body: JSON.stringify({ documento: DOCUMENTO.id, fase: 3 }) }),
    )
    const eventos = await fuente()
    eventos.emitir(evento({ tipo: 'avance', fase: 3, mensaje: 'usuarios (1/2)', progreso: 0.4 }))
    const progreso = await screen.findByRole('region', { name: 'Progreso de la fase 3' })
    expect(within(progreso).getByRole('progressbar')).toHaveValue(40)

    eventos.emitir(evento({ tipo: 'resultado', fase: 3, progreso: 1, servicios: SERVICIOS }))
    eventos.emitir(evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }))

    const servicios = screen.getByRole('region', { name: 'Microservicios generados' })
    expect(servicios).toHaveTextContent('1 de 2 completos')
    expect(servicios).toHaveTextContent(`salida/servicios/${SERVICIOS.carpeta}`)
    expect(servicios).toHaveTextContent('La entidad «cliente» está en usuarios, pedidos')
    expect(servicios).toHaveTextContent(/Tokens del LLM\s*12.?345/)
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
    expect(within(pedidos).getByRole('alert')).toHaveTextContent('<script>alert(1)</script>')
    expect(pedidos.querySelector('script')).toBeNull()
  })

  it('si quedó incompleta, reanuda solo lo que falta o la repite entera', async () => {
    const fetchSimulado = simularApi({
      estados: {
        [DOCUMENTO.id]: estado(['completada', 'completada', 'incompleta', 'pendiente'], {
          servicios: SERVICIOS,
        }),
      },
      alIniciar: { 3: [EJECUCION_FASE3, 201] },
    })
    const { usuario } = abrir(`${PAGINA}/fase/3`)

    // Lo ya generado se ve sin volver a pedir nada.
    expect(await screen.findByRole('region', { name: 'Microservicios generados' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Volver a generar todos' })).toBeEnabled()
    await usuario.click(screen.getByRole('button', { name: 'Generar el servicio que falta' }))

    expect(llamadasDeFase(fetchSimulado, 3)[0]?.[1]).toEqual(
      expect.objectContaining({
        body: JSON.stringify({ documento: DOCUMENTO.id, fase: 3, reanudar: true }),
      }),
    )
  })
})

describe('Fase 4 (Gate 1)', () => {
  it('explica cómo conseguir las herramientas que faltan y no ofrece lanzar el Gate 1', async () => {
    const api = simularApi({ estados: { [DOCUMENTO.id]: CON_FASE3 } })
    const atender = api.getMockImplementation()!
    api.mockImplementation((entrada, init) =>
      entrada === '/fases'
        ? Promise.resolve(
            new Response(
              JSON.stringify(FASES.map((f) => (f.numero === 4 ? { ...f, disponible_aqui: false } : f))),
              { status: 200 },
            ),
          )
        : atender(entrada, init),
    )
    abrir(`${PAGINA}/fase/4`)

    const aviso = await screen.findByText(/le faltan herramientas para esta fase/)
    expect(aviso).toHaveTextContent('docker compose up -d --build --wait api')
    expect(aviso).not.toHaveTextContent('no corre dentro del contenedor')
    expect(screen.queryByRole('button', { name: /Gate 1/ })).not.toBeInTheDocument()
  })

  it('avisa de cuánto tarda, lo pasa y muestra la decisión de cada servicio', async () => {
    const fetchSimulado = simularApi({
      estados: { [DOCUMENTO.id]: CON_FASE3 },
      alIniciar: { 4: [EJECUCION_FASE4, 201] },
    })
    const { usuario } = abrir(`${PAGINA}/fase/4`)

    expect(await screen.findByText(/calcula 2 minutos para este documento/)).toBeInTheDocument()
    await usuario.click(screen.getByRole('button', { name: 'Pasar el Gate 1' }))

    expect(llamadasDeFase(fetchSimulado, 4)[0]?.[1]).toEqual(
      expect.objectContaining({ body: JSON.stringify({ documento: DOCUMENTO.id, fase: 4 }) }),
    )
    const eventos = await fuente()
    eventos.emitir(evento({ tipo: 'avance', fase: 4, progreso: 0.45, mensaje: 'pedidos (2/2): Semgrep' }))
    const progreso = await screen.findByRole('region', { name: 'Progreso del Gate 1' })
    expect(progreso).toHaveTextContent('pedidos (2/2): Semgrep')
    expect(screen.getByRole('button', { name: 'Pasar el Gate 1' })).toBeDisabled()

    eventos.emitir(evento({ tipo: 'resultado', fase: 4, progreso: 1, gate1: GATE1 }))
    eventos.emitir(evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }))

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
    expect(screen.getByRole('button', { name: 'Pasar el Gate 1' })).toBeEnabled()
  })

  it('muestra el motivo si el motor no puede lanzarlo', async () => {
    simularApi({
      estados: { [DOCUMENTO.id]: CON_FASE3 },
      alIniciar: { 4: [{ detail: 'Falta la fase 3: genera los microservicios' }, 409] },
    })
    const { usuario } = abrir(`${PAGINA}/fase/4`)

    await usuario.click(await screen.findByRole('button', { name: 'Pasar el Gate 1' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Falta la fase 3')
    expect(EventSourceSimulado.instancias).toHaveLength(0)
  })

  it('con hallazgos muestra el Gate 1 guardado y deja volver a pasarlo', async () => {
    simularApi({
      estados: {
        [DOCUMENTO.id]: estado(['completada', 'completada', 'completada', 'con_hallazgos'], {
          servicios: SERVICIOS,
          gate1: GATE1,
        }),
      },
    })
    abrir(`${PAGINA}/fase/4`)

    const gate1 = await screen.findByRole('region', { name: 'Gate 1: análisis estático' })
    expect(gate1).toHaveTextContent('1 de 2 aprobados')
    expect(pasoDe(4)).toHaveAccessibleName(/Con hallazgos$/)
    expect(screen.getByRole('button', { name: 'Volver a pasar el Gate 1' })).toBeEnabled()
  })
})

describe('Fases 5 a 8', () => {
  const nombres = ['Requisitos', 'Arquitectura', 'Microservicios', 'Gate 1', 'Priorizar', 'Corregir', 'Integración', 'Gate 2']
  const numeros = [1, 2, 3, 4, 5, 6, 7, 8] as const
  /** Estado con las primeras `hechas` fases terminadas. */
  const conHechas = (hechas: number) =>
    estado([], {
      servicios: SERVICIOS,
      fases: numeros.map((fase, posicion) => ({
        fase,
        nombre: nombres.at(posicion) ?? '',
        estado: posicion < hechas ? 'completada' : 'pendiente',
        detalle: null,
      })),
    })
  const ONCE_FASES = [
    ...FASES,
    { numero: 6, nombre: 'Refinamiento iterativo: refinar', es_gate: false },
    { numero: 7, nombre: 'Integración del sistema', es_gate: false },
    { numero: 8, nombre: 'Security Gate 2: contratos e integración', es_gate: true },
  ]

  function simular(opciones: Parameters<typeof simularApi>[0], sinHerramientas = false) {
    const api = simularApi(opciones)
    const atender = api.getMockImplementation()!
    api.mockImplementation((entrada, init) =>
      entrada === '/fases'
        ? Promise.resolve(
            respuesta(
              ONCE_FASES.map((f) =>
                f.numero === 8 && sinHerramientas ? { ...f, disponible_aqui: false } : f,
              ),
            ),
          )
        : atender(entrada, init),
    )
    return api
  }

  it('integrar espera a la fase 3, no a la 6', async () => {
    simular({ estados: { [DOCUMENTO.id]: conHechas(2) } })
    abrir(`${PAGINA}/fase/7`)

    expect(await screen.findByText(/Primero termina la fase 3/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Integrar el sistema' })).toBeNull()
  })

  it('lanza la integración y muestra su progreso y su resultado', async () => {
    const fetchSimulado = simular({
      estados: { [DOCUMENTO.id]: conHechas(3) },
      alIniciar: { 7: [{ ...EJECUCION, id: 'e'.repeat(32), fase_actual: 7 }, 201] },
    })
    const { usuario } = abrir(`${PAGINA}/fase/7`)

    await usuario.click(await screen.findByRole('button', { name: 'Integrar el sistema' }))

    expect(llamadasDeFase(fetchSimulado, 7)[0]?.[1]).toEqual(
      expect.objectContaining({ body: JSON.stringify({ documento: DOCUMENTO.id, fase: 7 }) }),
    )
    const eventos = await fuente()
    eventos.emitir(evento({ tipo: 'avance', fase: 7, progreso: 0.3, mensaje: 'Se escriben el Compose' }))
    expect(
      await screen.findByRole('region', { name: 'Progreso de la integración' }),
    ).toHaveTextContent('Se escriben el Compose')
    eventos.emitir(
      evento({
        tipo: 'resultado',
        fase: 7,
        progreso: 1,
        integracion: {
          documento: 'tienda.docx',
          carpeta: 'abc',
          rutas: [{ servicio: 'pedidos', prefijo: '/api/pedidos' }],
          archivos: ['docker-compose.yml'],
          realm: 'abc',
          con_eventos: false,
          env_creado: true,
          omitidos: [],
        },
      }),
    )
    expect(screen.getByRole('region', { name: 'Sistema integrado' })).toHaveTextContent(
      'https://localhost:8443/api/pedidos',
    )
  })

  it('sin Node ni Spectral lo dice y no ofrece pasar el Gate 2', async () => {
    simular({ estados: { [DOCUMENTO.id]: conHechas(7) } }, true)
    abrir(`${PAGINA}/fase/8`)

    expect(await screen.findByText(/Node, Spectral/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Gate 2/ })).not.toBeInTheDocument()
  })

  it('corregir espera a la fase 5', async () => {
    simular({ estados: { [DOCUMENTO.id]: conHechas(4) } })
    abrir(`${PAGINA}/fase/6`)

    expect(await screen.findByText(/Primero termina la fase 5/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Buscar correcciones' })).toBeNull()
  })

  it('con la fase 5 hecha, la 6 explica qué hace y ofrece buscar correcciones', async () => {
    const fetchSimulado = simular({
      estados: { [DOCUMENTO.id]: conHechas(5) },
      alIniciar: { 6: [{ ...EJECUCION, id: 'e'.repeat(32), fase_actual: 6 }, 201] },
    })
    const { usuario } = abrir(`${PAGINA}/fase/6`)

    expect(await screen.findByText(/no cambia nada hasta que tú lo apliques/)).toBeInTheDocument()
    await usuario.click(screen.getByRole('button', { name: 'Buscar correcciones' }))

    expect(llamadasDeFase(fetchSimulado, 6)[0]?.[1]).toEqual(
      expect.objectContaining({ body: JSON.stringify({ documento: DOCUMENTO.id, fase: 6 }) }),
    )
  })

  it('con la fase 3 hecha ofrece continuar a la 4', async () => {
    simular({ estados: { [DOCUMENTO.id]: conHechas(3) } })
    abrir(`${PAGINA}/fase/3`)

    expect(await screen.findByRole('link', { name: 'Continuar a la fase 4: Gate 1' })).toHaveAttribute(
      'href',
      `${PAGINA}/fase/4`,
    )
  })

  it('con la fase 5 hecha ofrece continuar a la 6', async () => {
    simular({ estados: { [DOCUMENTO.id]: conHechas(5) } })
    abrir(`${PAGINA}/fase/5`)

    expect(await screen.findByRole('link', { name: 'Continuar a la fase 6: Corregir' })).toHaveAttribute(
      'href',
      `${PAGINA}/fase/6`,
    )
  })

  it('corregir es opcional: desde la 6 sin hacer se puede seguir a la 7', async () => {
    simular({ estados: { [DOCUMENTO.id]: conHechas(5) } })
    abrir(`${PAGINA}/fase/6`)

    expect(
      await screen.findByRole('link', { name: 'Continuar a la fase 7: Integración' }),
    ).toBeInTheDocument()
  })

  it('una fase pendiente no ofrece continuar', async () => {
    simular({ estados: { [DOCUMENTO.id]: conHechas(4) } })
    abrir(`${PAGINA}/fase/5`)

    await screen.findByRole('button', { name: 'Priorizar los hallazgos' })
    expect(screen.queryByRole('link', { name: /Continuar a la fase/ })).not.toBeInTheDocument()
  })

  it('la última fase del dashboard no ofrece continuar', async () => {
    simular({ estados: { [DOCUMENTO.id]: conHechas(8) } })
    abrir(`${PAGINA}/fase/8`)

    await screen.findByRole('button', { name: 'Volver a pasar el Gate 2' })
    expect(screen.queryByRole('link', { name: /Continuar a la fase/ })).not.toBeInTheDocument()
  })
})

describe('Gestionar el documento', () => {
  it('cambia el nombre desde su página y lo actualiza en todas partes', async () => {
    const fetchSimulado = simularApi({
      alRenombrar: [{ ...DOCUMENTO, nombre: 'tienda-v2.docx' }, 200],
    })
    const { usuario } = abrir(PAGINA)

    await usuario.click(await screen.findByRole('button', { name: 'Cambiar nombre' }))
    const campo = screen.getByRole('textbox', { name: 'Nombre del documento' })
    expect(campo).toHaveValue('tienda.docx')
    expect(campo).toHaveFocus()
    await usuario.clear(campo)
    await usuario.type(campo, 'tienda-v2.docx')
    await usuario.click(screen.getByRole('button', { name: 'Guardar el nombre' }))

    expect(
      await screen.findByRole('heading', { level: 1, name: 'tienda-v2.docx' }),
    ).toBeInTheDocument()
    expect(fetchSimulado).toHaveBeenCalledWith(
      `/documentos/${DOCUMENTO.id}`,
      expect.objectContaining({ method: 'PATCH', body: JSON.stringify({ nombre: 'tienda-v2.docx' }) }),
    )
    expect(screen.getByRole('navigation', { name: 'Fases de tienda-v2.docx' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cambiar nombre' })).toHaveFocus()
    await usuario.click(screen.getByRole('link', { name: 'Gestión de documentos', current: 'page' }))
    const lista = await screen.findByRole('region', { name: 'Documentos cargados' })
    expect(within(lista).getByRole('link', { name: 'tienda-v2.docx' })).toBeInTheDocument()
  })

  it('si el motor rechaza el nombre lo dice; Escape deja el que tenía', async () => {
    simularApi({ alRenombrar: [{ detail: 'El nombre tiene que terminar en .docx' }, 422] })
    const { usuario } = abrir(PAGINA)

    await usuario.click(await screen.findByRole('button', { name: 'Cambiar nombre' }))
    const campo = screen.getByRole('textbox', { name: 'Nombre del documento' })
    await usuario.clear(campo)
    await usuario.type(campo, 'tienda.pdf{Enter}')

    expect(await screen.findByRole('alert')).toHaveTextContent('El nombre tiene que terminar en .docx')
    expect(campo).toHaveAttribute('aria-invalid', 'true')
    await usuario.keyboard('{Escape}')
    expect(screen.getByRole('heading', { level: 1, name: 'tienda.docx' })).toBeInTheDocument()
    expect(screen.queryByRole('textbox', { name: 'Nombre del documento' })).toBeNull()
  })

  it('mientras guarda el nombre no se puede cancelar', async () => {
    const fetchSimulado = simularApi()
    const responder = fetchSimulado.getMockImplementation()!
    fetchSimulado.mockImplementation((entrada, init) =>
      init?.method === 'PATCH' ? new Promise<Response>(() => {}) : responder(entrada, init),
    )
    const { usuario } = abrir(PAGINA)

    await usuario.click(await screen.findByRole('button', { name: 'Cambiar nombre' }))
    await usuario.type(screen.getByRole('textbox', { name: 'Nombre del documento' }), 'x{Enter}')

    expect(await screen.findByRole('button', { name: 'Guardando…' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Cancelar' })).toBeDisabled()
    await usuario.keyboard('{Escape}')
    expect(screen.getByRole('textbox', { name: 'Nombre del documento' })).toBeInTheDocument()
  })

  it('dice cuánto ocupa y borra las generaciones anteriores de la fase 3', async () => {
    const fetchSimulado = simularApi({
      espacio: CON_ANTERIORES,
      alBorrarAnteriores: [{ bytes_liberados: 8 * 1024 * 1024, borradas: 2 }, 200],
      espacioTrasBorrar: { ...SOLO_EL_ORIGINAL, bytes: 6 * 1024 * 1024, generaciones: 1 },
    })
    const { usuario } = abrir(PAGINA)

    const espacio = await screen.findByRole('region', { name: 'Espacio en disco' })
    await waitFor(() => expect(espacio).toHaveTextContent('13.0 MB'))
    expect(espacio).toHaveTextContent('2 generaciones anteriores de los microservicios ocupan 8.0 MB')
    await usuario.click(within(espacio).getByRole('button', { name: 'Borrar generaciones anteriores' }))

    expect(fetchSimulado).toHaveBeenCalledWith(
      `/documentos/${DOCUMENTO.id}/generaciones-anteriores`,
      { method: 'DELETE' },
    )
    expect(await within(espacio).findByRole('status')).toHaveTextContent(
      'Se borraron 2 generaciones anteriores y se liberaron 8.0 MB.',
    )
    // Lo que ocupa ahora lo dice el motor, no una resta en el navegador.
    await waitFor(() => expect(espacio).toHaveTextContent('6.0 MB'))
    expect(within(espacio).queryByRole('button', { name: 'Borrar generaciones anteriores' })).toBeNull()
  })

  it('si no puede borrar las generaciones anteriores lo dice y deja intentarlo de nuevo', async () => {
    simularApi({
      espacio: CON_ANTERIORES,
      alBorrarAnteriores: [{ detail: 'No se pudo mover x: ciérralo si está abierto en otro programa' }, 409],
    })
    const { usuario } = abrir(PAGINA)

    const espacio = await screen.findByRole('region', { name: 'Espacio en disco' })
    const boton = await within(espacio).findByRole('button', { name: 'Borrar generaciones anteriores' })
    await usuario.click(boton)

    expect(await within(espacio).findByRole('alert')).toHaveTextContent('ciérralo si está abierto')
    expect(within(espacio).queryByRole('status')).toBeNull()
    expect(within(espacio).getByRole('button', { name: 'Borrar generaciones anteriores' })).toBeEnabled()
    expect(espacio).toHaveTextContent('13.0 MB')
  })

  it('sin generaciones anteriores no ofrece borrarlas', async () => {
    simularApi()
    abrir(PAGINA)
    const espacio = await screen.findByRole('region', { name: 'Espacio en disco' })
    await waitFor(() => expect(espacio).toHaveTextContent('40.0 KB'))
    expect(within(espacio).queryByRole('button', { name: 'Borrar generaciones anteriores' })).toBeNull()
  })

  it('borra el documento solo tras confirmarlo y vuelve a la lista', async () => {
    const fetchSimulado = simularApi({
      documentos: [DOCUMENTO, OTRO],
      espacio: CON_ANTERIORES,
      alBorrar: [{ bytes_liberados: 13 * 1024 * 1024, borradas: 0 }, 200],
    })
    const { usuario } = abrir(PAGINA)

    const espacio = await screen.findByRole('region', { name: 'Espacio en disco' })
    await usuario.click(within(espacio).getByRole('button', { name: 'Borrar documento' }))
    const confirmacion = screen.getByRole('region', { name: '¿Borrar tienda.docx?' })
    expect(within(confirmacion).getByRole('heading', { name: '¿Borrar tienda.docx?' })).toHaveFocus()
    expect(confirmacion).toHaveTextContent('La trazabilidad registrada en Neo4j se conserva')
    expect(fetchSimulado).not.toHaveBeenCalledWith(`/documentos/${DOCUMENTO.id}`, { method: 'DELETE' })

    await usuario.click(within(confirmacion).getByRole('button', { name: 'Borrar definitivamente' }))

    expect(fetchSimulado).toHaveBeenCalledWith(`/documentos/${DOCUMENTO.id}`, { method: 'DELETE' })
    const lista = await screen.findByRole('region', { name: 'Documentos cargados' })
    expect(window.location.hash).toBe('#/documentos')
    expect(within(lista).queryByRole('link', { name: 'tienda.docx' })).toBeNull()
    expect(within(lista).getByRole('link', { name: 'citas.pdf' })).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(
      'Se borró tienda.docx y se liberaron 13.0 MB.',
    )
  })

  it('cancelar el borrado no borra nada y devuelve el foco', async () => {
    const fetchSimulado = simularApi()
    const { usuario } = abrir(PAGINA)
    const espacio = await screen.findByRole('region', { name: 'Espacio en disco' })
    await usuario.click(within(espacio).getByRole('button', { name: 'Borrar documento' }))
    await usuario.click(screen.getByRole('button', { name: 'Cancelar' }))

    expect(screen.queryByRole('region', { name: '¿Borrar tienda.docx?' })).toBeNull()
    expect(within(espacio).getByRole('button', { name: 'Borrar documento' })).toHaveFocus()
    expect(fetchSimulado.mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(false)
  })

  it('si el motor no puede borrarlo, lo dice y el documento sigue', async () => {
    simularApi({
      alBorrar: [{ detail: 'No se pudo mover 0-usuarios: ciérralo si está abierto en otro programa' }, 409],
    })
    const { usuario } = abrir(PAGINA)
    const espacio = await screen.findByRole('region', { name: 'Espacio en disco' })
    await usuario.click(within(espacio).getByRole('button', { name: 'Borrar documento' }))
    await usuario.click(screen.getByRole('button', { name: 'Borrar definitivamente' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('ciérralo si está abierto')
    expect(window.location.hash).toBe(PAGINA)
    expect(screen.getByRole('heading', { level: 1, name: 'tienda.docx' })).toBeInTheDocument()
  })

  it('mientras el motor procesa el documento no deja borrar nada', async () => {
    simularApi({ espacio: CON_ANTERIORES, ejecuciones: [{ ...EJECUCION, fase: 1 }] })
    abrir(PAGINA)
    await fuente()
    const espacio = await screen.findByRole('region', { name: 'Espacio en disco' })
    await waitFor(() =>
      expect(within(espacio).getByRole('button', { name: 'Borrar documento' })).toBeDisabled(),
    )
    expect(within(espacio).getByRole('button', { name: 'Borrar generaciones anteriores' })).toBeDisabled()
    expect(espacio).toHaveTextContent('mientras el motor lo procesa')
  })
})

describe('Requisitos de seguridad', () => {
  const CON_SEGURIDAD: ResumenFase1 = {
    ...RESUMEN,
    funcionales: 1,
    no_funcionales: 0,
    seguridad: 1,
    requisitos: [
      ...RESUMEN.requisitos,
      {
        id: 'RS-01',
        tipo: 'seguridad',
        texto: 'Las contraseñas se guardan con un algoritmo de hash robusto.',
        ubicacion: '5.1',
        actor: 'sistema',
        accion: 'guardar contraseñas con hash',
        entidades: [],
        servicio_sugerido: 'transversal',
        etiquetas: ['hash_password'],
      },
    ],
  }

  it('la fase 1 separa los requisitos de seguridad de los funcionales y no funcionales', async () => {
    simularApi({ alIniciar: { 1: [EJECUCION, 201] } })
    const { usuario } = abrir(PAGINA)
    await usuario.click(await screen.findByRole('button', { name: 'Procesar el documento' }))
    const eventos = await fuente()
    eventos.emitir(evento({ tipo: 'fase', fase: 1, estado: 'en_curso', mensaje: 'Adquisición' }))
    eventos.emitir(evento({ tipo: 'resultado', fase: 1, progreso: 1, resultado: CON_SEGURIDAD }))
    eventos.emitir(evento({ tipo: 'fin', estado: 'completada', mensaje: 'Ejecución completada' }))

    const requisitos = await screen.findByRole('region', { name: 'Requisitos identificados' })
    expect(within(requisitos).getByText('De seguridad').nextElementSibling).toHaveTextContent('1')
    const fila = within(requisitos).getByRole('row', { name: /RS-01/ })
    expect(within(fila).getByText('RS-01')).toHaveAttribute('title', 'Requisito de seguridad')
  })

  it('un documento procesado antes de que existieran avisa de que hay que volver a procesarlo', async () => {
    simularApi({
      estados: { [DOCUMENTO.id]: CON_FASE1 },
      requisitos: { version_esquema: '1.0', requisitos: RESUMEN.requisitos },
    })
    abrir(`${PAGINA}/fase/1`)
    const requisitos = await screen.findByRole('region', { name: 'Requisitos identificados' })
    expect(requisitos).toHaveTextContent(
      'Se procesó antes de que la fase 1 separara los requisitos de seguridad',
    )
    expect(within(requisitos).queryByText('De seguridad')).toBeNull()
  })

  it('con el esquema actual cuenta los de seguridad leídos del disco', async () => {
    simularApi({
      estados: { [DOCUMENTO.id]: CON_FASE1 },
      requisitos: { version_esquema: '1.1', requisitos: CON_SEGURIDAD.requisitos },
    })
    abrir(`${PAGINA}/fase/1`)
    const requisitos = await screen.findByRole('region', { name: 'Requisitos identificados' })
    expect(within(requisitos).getByText('De seguridad').nextElementSibling).toHaveTextContent('1')
    expect(requisitos).not.toHaveTextContent('Se procesó antes')
  })
})
