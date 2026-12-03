import type { HallazgoGate1, ResultadoGate1, ServicioRevisado } from '../api'
import { TarjetaResultado } from './TarjetaResultado'

/** Cuántos hallazgos de cada servicio se muestran; el resto queda en los SARIF del servicio. */
const MAXIMO_HALLAZGOS = 10

const NOMBRE_HERRAMIENTA = new Map([
  ['eslint', 'ESLint'],
  ['semgrep', 'Semgrep'],
  ['gitleaks', 'Gitleaks'],
  ['trivy-fs', 'Trivy (dependencias)'],
  ['trivy-config', 'Trivy (Dockerfile)'],
  ['hadolint', 'Hadolint'],
])

const ORDEN_SEVERIDAD = ['critica', 'alta', 'media', 'baja']

/** Las críticas y altas bloquean; las medias avisan; las bajas no destacan. */
function claseSeveridad(severidad: string): string {
  if (severidad === 'critica' || severidad === 'alta') return 'estado--error'
  if (severidad === 'media') return 'estado--aviso'
  return ''
}

function duracion(segundos: number): string {
  if (segundos < 90) return `${Math.round(segundos)} s`
  return `${Math.round(segundos / 60)} min`
}

/**
 * Resultado de la fase 4: la decisión del Gate 1 de cada servicio generado, con lo que encontró
 * cada herramienta. Las reglas, rutas y mensajes de los hallazgos son texto de las herramientas
 * (React lo escapa); el código analizado no se muestra aquí.
 */
export function Gate1Servicios({
  resultado,
  incrustado = false,
}: {
  resultado: ResultadoGate1
  incrustado?: boolean
}) {
  const total = resultado.servicios.length
  const rechazados = resultado.servicios.filter((s) => s.aprobado === false).length
  const hallazgos = resultado.servicios.reduce((suma, s) => suma + s.hallazgos, 0)
  const todos = resultado.aprobados === total

  return (
    <TarjetaResultado
      id="gate1-servicios"
      idTitulo="titulo-gate1"
      titulo="Gate 1: análisis estático"
      incrustado={incrustado}
      insignia={
        <span className={`estado ${todos ? 'estado--ok' : 'estado--aviso'}`}>
          {resultado.aprobados} de {total} {total === 1 ? 'aprobado' : 'aprobados'}
        </span>
      }
    >
      <p className="tarjeta__intro">
        De <strong>{resultado.documento}</strong>, sobre{' '}
        <code>salida/servicios/{resultado.carpeta}</code>. OPA decide cada servicio con la política
        del Gate 1.
        {resultado.segundos > 0 && ` El análisis tardó ${duracion(resultado.segundos)}.`}
      </p>

      <dl className="cifras">
        <div>
          <dt>Servicios</dt>
          <dd>{total}</dd>
        </div>
        <div>
          <dt>Aprobados</dt>
          <dd>{resultado.aprobados}</dd>
        </div>
        <div>
          <dt>Rechazados</dt>
          <dd>{rechazados}</dd>
        </div>
        <div>
          <dt>Hallazgos</dt>
          <dd>{hallazgos}</dd>
        </div>
      </dl>

      {resultado.servicios.map((servicio) => (
        <ServicioGate1 key={servicio.servicio} servicio={servicio} />
      ))}
    </TarjetaResultado>
  )
}

/** «A», «A y B», «A, B y C». */
function unir(lista: string[]): string {
  if (lista.length < 2) return lista.join('')
  return `${lista.slice(0, -1).join(', ')} y ${lista[lista.length - 1]}`
}

/**
 * Qué dijo cada herramienta, con lo que importa primero: las que encontraron algo, las que no
 * terminaron y, en una sola línea, las que no encontraron nada (casi siempre la mayoría).
 */
function ResumenHerramientas({ servicio }: { servicio: ServicioRevisado }) {
  const entradas = Object.entries(servicio.herramientas)
  const nombre = (herramienta: string) => NOMBRE_HERRAMIENTA.get(herramienta) ?? herramienta
  const conHallazgos = entradas.flatMap(([herramienta, resultado]) =>
    typeof resultado !== 'string' && resultado.length > 0
      ? [`${nombre(herramienta)} (${resultado.length})`]
      : [],
  )
  const sinResultado = entradas.flatMap(([herramienta, resultado]) =>
    typeof resultado === 'string' ? [{ herramienta: nombre(herramienta), motivo: resultado }] : [],
  )
  const limpias = entradas.flatMap(([herramienta, resultado]) =>
    typeof resultado !== 'string' && resultado.length === 0 ? [nombre(herramienta)] : [],
  )
  return (
    <ul className="pasos" aria-label={`Herramientas sobre ${servicio.servicio}`}>
      {conHallazgos.length > 0 && <li>Con hallazgos: {unir(conHallazgos)}.</li>}
      {sinResultado.map(({ herramienta, motivo }) => (
        <li key={herramienta}>
          {herramienta}: {motivo}
        </li>
      ))}
      {limpias.length > 0 && <li>Sin hallazgos: {unir(limpias)}.</li>}
    </ul>
  )
}

function etiquetaDecision(aprobado: boolean | null): {
  texto: string
  clase: string
} {
  if (aprobado === true) return { texto: 'Aprobado', clase: 'estado--ok' }
  if (aprobado === false) return { texto: 'Rechazado', clase: 'estado--error' }
  return { texto: 'Sin decisión', clase: 'estado--aviso' }
}

function ServicioGate1({ servicio }: { servicio: ServicioRevisado }) {
  const titulo = `gate1-${servicio.servicio}`
  const decision = etiquetaDecision(servicio.aprobado)
  const lista = hallazgosOrdenados(servicio)
  return (
    <article className="servicio" aria-labelledby={titulo}>
      <div className="tarjeta__cabecera">
        <h3 id={titulo}>{servicio.servicio}</h3>
        <span className={`estado ${decision.clase}`}>{decision.texto}</span>
      </div>
      <p className="tarjeta__intro">
        {servicio.justificacion}. {servicio.compila ? 'Compila con tsc.' : 'No compila con tsc.'}
      </p>

      {servicio.bloqueantes.length > 0 && (
        <div className="aviso aviso--error" role="note">
          <p className="aviso__titulo">Lo que bloquea el servicio</p>
          <ul>
            {servicio.bloqueantes.map((motivo, posicion) => (
              <li key={posicion}>{motivo}</li>
            ))}
          </ul>
        </div>
      )}

      <ResumenHerramientas servicio={servicio} />

      {lista.length > 0 && (
        <ul className="hallazgos" aria-label={`Hallazgos de ${servicio.servicio}`}>
          {lista.slice(0, MAXIMO_HALLAZGOS).map(({ herramienta, hallazgo }, posicion) => (
            <li key={posicion} className="hallazgo">
              <div className="hallazgo__cabecera">
                <span className={`estado estado--fila ${claseSeveridad(hallazgo.severidad)}`}>
                  {hallazgo.severidad}
                </span>
                <strong>{NOMBRE_HERRAMIENTA.get(herramienta) ?? herramienta}</strong>
                <code>{hallazgo.regla}</code>
              </div>
              <p className="hallazgo__donde">
                <code>{ubicacion(hallazgo)}</code>
              </p>
              <p className="hallazgo__mensaje">{hallazgo.mensaje}</p>
            </li>
          ))}
        </ul>
      )}
      {lista.length > MAXIMO_HALLAZGOS && (
        <p className="vacio">y {lista.length - MAXIMO_HALLAZGOS} más, en los SARIF del servicio.</p>
      )}
    </article>
  )
}

function hallazgosOrdenados(
  servicio: ServicioRevisado,
): { herramienta: string; hallazgo: HallazgoGate1 }[] {
  const todos = Object.entries(servicio.herramientas).flatMap(([herramienta, resultado]) =>
    typeof resultado === 'string' ? [] : resultado.map((hallazgo) => ({ herramienta, hallazgo })),
  )
  const peso = (severidad: string) => {
    const posicion = ORDEN_SEVERIDAD.indexOf(severidad)
    return posicion === -1 ? ORDEN_SEVERIDAD.length : posicion
  }
  return todos.sort((a, b) => peso(a.hallazgo.severidad) - peso(b.hallazgo.severidad))
}

/** La ruta de un hallazgo sin la carpeta de la máquina: lo que viene después de «src/» o el nombre. */
function ubicacion(hallazgo: HallazgoGate1): string {
  if (!hallazgo.archivo) return '-'
  const ruta = hallazgo.archivo.replaceAll('\\', '/')
  const corte = ruta.lastIndexOf('/src/')
  const visible = corte >= 0 ? ruta.slice(corte + 1) : ruta.split('/').slice(-2).join('/')
  return hallazgo.linea ? `${visible}:${hallazgo.linea}` : visible
}
