import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type {
  EstadoDocumento,
  EstadoFaseDocumento,
  FaseDelDocumento,
  ResultadoGate2,
  ResultadoPriorizacion,
  ResultadoSistemaIntegrado,
} from './api'
import { Gate2Sistema } from './componentes/Gate2Sistema'
import { Priorizacion } from './componentes/Priorizacion'
import { SistemaIntegrado } from './componentes/SistemaIntegrado'
import { faseSugerida, resumenDeEstado, tieneDetalle } from './estadoDocumento'

const PRIORIZACION: ResultadoPriorizacion = {
  documento: 'tienda.docx',
  carpeta: 'abc-20261213-101010',
  total: 23,
  del_gate1: 21,
  pendientes: 2,
  sin_aprobar: 1,
  por_severidad: { alta: 1, media: 22 },
  primeros: [
    {
      puesto: 1,
      severidad: 'alta',
      cwe: ['CWE-89'],
      herramienta: 'semgrep',
      regla: 'sql-injection',
      archivo: 'pedidos/src/pedido.service.ts',
      linea: 42,
      mensaje: 'Consulta sin parámetros <script>',
    },
    {
      puesto: 2,
      severidad: 'media',
      cwe: [],
      herramienta: 'generador',
      regla: 'logica-pendiente',
      archivo: 'pedidos/src/pedido.service.ts',
      linea: null,
      mensaje: 'El total no puede ser negativo',
    },
  ],
}

const INTEGRACION: ResultadoSistemaIntegrado = {
  documento: 'tienda.docx',
  carpeta: 'abc-20261213-101010',
  rutas: [
    { servicio: 'usuarios', prefijo: '/api/usuarios' },
    { servicio: 'pedidos', prefijo: '/api/pedidos' },
  ],
  archivos: ['docker-compose.yml', 'traefik/dynamic.yml', '.env'],
  realm: 'abc',
  con_eventos: true,
  env_creado: true,
  omitidos: [],
}

const GATE2: ResultadoGate2 = {
  documento: 'tienda.docx',
  carpeta: 'abc-20261213-101010',
  aprobado: false,
  justificacion: 'Gate 2 rechazado: 1 bloqueante',
  criterios: [
    { regla: 'contrato', cumple: true, detalle: 'Hay un contrato por servicio' },
    { regla: 'spectral', cumple: false, detalle: '1 error de Spectral' },
  ],
  bloqueantes: ['owasp:api2: 1 error'],
  advertencias: ['Keycloak en start-dev'],
  contratos: ['usuarios', 'pedidos'],
  omitidos: [],
  segundos: 95,
}

const SIN_HALLAZGOS: ResultadoPriorizacion = {
  ...PRIORIZACION,
  total: 0,
  del_gate1: 0,
  pendientes: 0,
  por_severidad: {},
  primeros: [],
}

describe('Priorización (fase 5)', () => {
  it('ordena por urgencia con su puesto, severidad, debilidad y lugar', () => {
    render(<Priorizacion resultado={PRIORIZACION} />)

    const tarjeta = screen.getByRole('region', { name: 'Hallazgos por urgencia' })
    expect(tarjeta).toHaveTextContent('23 hallazgos')
    const lista = within(tarjeta).getByRole('list', { name: 'Lista priorizada' })
    const [primero, segundo] = within(lista).getAllByRole('listitem')
    expect(primero).toHaveTextContent('alta')
    expect(primero).toHaveTextContent('CWE-89')
    expect(primero).toHaveTextContent('pedidos/src/pedido.service.ts:42')
    // El texto de las herramientas se muestra, no se interpreta.
    expect(primero).toHaveTextContent('Consulta sin parámetros <script>')
    expect(segundo).toHaveTextContent('Pendiente de la fase 3')
    expect(segundo).toHaveTextContent('sin CWE')
    expect(tarjeta).toHaveTextContent('y 21 más, en refinamiento.json')
  })

  it('sin hallazgos dice que no hay nada que corregir', () => {
    render(<Priorizacion resultado={{ ...SIN_HALLAZGOS, sin_aprobar: 0 }} />)

    expect(screen.getByRole('region', { name: 'Hallazgos por urgencia' })).toHaveTextContent(
      'Nada que corregir',
    )
    expect(screen.queryByRole('list', { name: 'Lista priorizada' })).toBeNull()
  })

  it('sin hallazgos pero con un rechazo, manda a revisar el Gate 1', () => {
    render(<Priorizacion resultado={SIN_HALLAZGOS} />)

    const tarjeta = screen.getByRole('region', { name: 'Hallazgos por urgencia' })
    expect(tarjeta).not.toHaveTextContent('Nada que corregir')
    expect(tarjeta).toHaveTextContent('Revisar el Gate 1')
    expect(tarjeta).toHaveTextContent('1 servicio no pasó el Gate 1: revisa en la fase 4 los motivos.')
  })
})

describe('servicios fuera del sistema integrado', () => {
  it('las fases 7 y 8 dicen cuáles no entraron', () => {
    render(
      <>
        <SistemaIntegrado resultado={{ ...INTEGRACION, omitidos: ['reportes'] }} />
        <Gate2Sistema resultado={{ ...GATE2, omitidos: ['reportes'] }} />
      </>,
    )

    for (const nombre of ['Sistema integrado', 'Gate 2: contratos e integración']) {
      expect(screen.getByRole('region', { name: nombre })).toHaveTextContent(
        'Quedan fuera por estar incompletos: reportes',
      )
    }
  })
})

describe('Sistema integrado (fase 7)', () => {
  it('muestra la ruta de cada servicio y cómo levantarlo', () => {
    render(<SistemaIntegrado resultado={INTEGRACION} />)

    const tarjeta = screen.getByRole('region', { name: 'Sistema integrado' })
    const rutas = within(tarjeta).getByRole('table', { name: 'Rutas del gateway' })
    expect(rutas).toHaveTextContent('https://localhost:8443/api/pedidos')
    expect(tarjeta).toHaveTextContent('RabbitMQ')
    expect(tarjeta).toHaveTextContent(
      'docker compose -f salida/servicios/abc-20261213-101010/docker-compose.yml up -d --build --wait',
    )
    expect(tarjeta).toHaveTextContent('framework integracion tablas salida/servicios/abc-')
    // Las contraseñas no llegan al panel: solo se dice dónde están.
    expect(tarjeta).toHaveTextContent('.env')
    expect(tarjeta).toHaveTextContent('el panel no lo muestra')
  })
})

describe('Gate 2 (fase 8)', () => {
  it('muestra la decisión, lo que bloquea y cada criterio', () => {
    render(<Gate2Sistema resultado={GATE2} />)

    const tarjeta = screen.getByRole('region', { name: 'Gate 2: contratos e integración' })
    expect(tarjeta).toHaveTextContent('Rechazado')
    expect(within(tarjeta).getByRole('note')).toHaveTextContent('owasp:api2: 1 error')
    const criterios = within(tarjeta).getByRole('list', { name: 'Criterios de OPA' })
    expect(criterios).toHaveTextContent('No cumple')
    expect(criterios).toHaveTextContent('Hay un contrato por servicio')
    expect(tarjeta).toHaveTextContent('Keycloak en start-dev')
  })
})

function fase(
  numero: FaseDelDocumento['fase'],
  estado: EstadoFaseDocumento,
  detalle: string | null = null,
): FaseDelDocumento {
  // Los nombres de los gates, como los manda la API (orchestrator/api.py).
  const nombre = numero === 4 ? 'Gate 1' : numero === 8 ? 'Gate 2' : `Fase ${numero}`
  return { fase: numero, nombre, estado, detalle }
}

function documento(...fases: FaseDelDocumento[]): EstadoDocumento {
  return {
    documento: 'x',
    fases,
    servicios: null,
    gate1: null,
    priorizacion: null,
    correcciones: null,
    integracion: null,
    gate2: null,
  }
}

const HASTA_EL_GATE1 = [
  fase(1, 'completada'),
  fase(2, 'completada'),
  fase(3, 'completada'),
  fase(4, 'con_hallazgos', '2 de 3 servicios aprobados'),
]

describe('estado del documento con las fases 5, 7 y 8', () => {
  it('destaca los hallazgos del gate solo mientras es lo último que se hizo', () => {
    const recien = documento(...HASTA_EL_GATE1, fase(5, 'pendiente'))
    expect(resumenDeEstado(recien).texto).toBe('Gate 1: 2 de 3 servicios aprobados')
    const despues = documento(...HASTA_EL_GATE1, fase(5, 'completada'), fase(7, 'pendiente'))
    expect(resumenDeEstado(despues)).toEqual({ texto: 'Falta la fase 7', clase: '' })
    const antesDelGate2 = documento(
      ...HASTA_EL_GATE1,
      fase(5, 'completada'),
      fase(7, 'completada'),
      fase(8, 'pendiente'),
    )
    expect(resumenDeEstado(antesDelGate2).texto).toBe('Falta el Gate 2')
    const rechazado = documento(
      ...HASTA_EL_GATE1,
      fase(5, 'completada'),
      fase(7, 'completada'),
      fase(8, 'con_hallazgos', 'Rechazado'),
    )
    expect(resumenDeEstado(rechazado)).toEqual({ texto: 'Gate 2: Rechazado', clase: 'estado--aviso' })
  })

  it('abre la primera que falta y sabe cuáles tienen algo que mostrar', () => {
    const estado = documento(...HASTA_EL_GATE1, fase(5, 'pendiente'), fase(7, 'pendiente'))
    expect(faseSugerida(estado)).toBe(5)
    expect(tieneDetalle(5, estado)).toBe(false)
    const conResultado = {
      ...documento(fase(5, 'completada'), fase(7, 'completada'), fase(8, 'completada')),
      priorizacion: PRIORIZACION,
      integracion: INTEGRACION,
    }
    expect(tieneDetalle(5, conResultado)).toBe(true)
    expect(tieneDetalle(7, conResultado)).toBe(true)
    expect(tieneDetalle(8, conResultado)).toBe(false)
  })
})
