import type { ResultadoGate2 } from '../api'
import { formatearDuracion } from '../formato'
import { Omitidos } from './Omitidos'
import { TarjetaResultado } from './TarjetaResultado'

/** Cuántos avisos se muestran; los demás quedan en los SARIF del sistema. */
const MAXIMO_AVISOS = 10

/**
 * Resultado de la fase 8: la decisión de OPA sobre el sistema completo, con lo que bloquea y cada
 * criterio. Los motivos vienen de las herramientas (React escapa el texto).
 */
export function Gate2Sistema({
  resultado,
  incrustado = false,
}: {
  resultado: ResultadoGate2
  incrustado?: boolean
}) {
  const { criterios, bloqueantes, advertencias } = resultado
  const cumplidos = criterios.filter((c) => c.cumple).length

  return (
    <TarjetaResultado
      id="gate2-sistema"
      idTitulo="titulo-gate2"
      titulo="Gate 2: contratos e integración"
      incrustado={incrustado}
      insignia={
        <span className={`estado ${resultado.aprobado ? 'estado--ok' : 'estado--error'}`}>
          {resultado.aprobado ? 'Aprobado' : 'Rechazado'}
        </span>
      }
    >
      <p className="tarjeta__intro">
        De <strong>{resultado.documento}</strong>, sobre{' '}
        <code>salida/servicios/{resultado.carpeta}</code>. {resultado.justificacion}.
        {resultado.segundos > 0 && ` Tardó ${formatearDuracion(resultado.segundos)}.`}
      </p>

      <Omitidos servicios={resultado.omitidos} />

      <dl className="cifras">
        <div>
          <dt>Contratos OpenAPI</dt>
          <dd>{resultado.contratos.length}</dd>
        </div>
        <div>
          <dt>Criterios cumplidos</dt>
          <dd>
            {cumplidos} de {criterios.length}
          </dd>
        </div>
        <div>
          <dt>Bloqueantes</dt>
          <dd>{bloqueantes.length}</dd>
        </div>
        <div>
          <dt>Avisos</dt>
          <dd>{advertencias.length}</dd>
        </div>
      </dl>

      {bloqueantes.length > 0 && (
        <div className="aviso aviso--error" role="note">
          <p className="aviso__titulo">Lo que bloquea el sistema</p>
          <ul>
            {bloqueantes.map((motivo, posicion) => (
              <li key={posicion}>{motivo}</li>
            ))}
          </ul>
        </div>
      )}

      <ul className="hallazgos" aria-label="Criterios de OPA">
        {criterios.map((criterio) => (
          <li key={criterio.regla} className="hallazgo">
            <div className="hallazgo__cabecera">
              <span
                className={`estado estado--fila ${criterio.cumple ? 'estado--ok' : 'estado--error'}`}
              >
                {criterio.cumple ? 'Cumple' : 'No cumple'}
              </span>
              <code>{criterio.regla}</code>
            </div>
            <p className="hallazgo__mensaje">{criterio.detalle}</p>
          </li>
        ))}
      </ul>

      {advertencias.length > 0 && (
        <div className="aviso">
          <p className="aviso__titulo">Avisos que no bloquean</p>
          <ul>
            {advertencias.slice(0, MAXIMO_AVISOS).map((motivo, posicion) => (
              <li key={posicion}>{motivo}</li>
            ))}
          </ul>
          {advertencias.length > MAXIMO_AVISOS && (
            <p className="vacio">
              y {advertencias.length - MAXIMO_AVISOS} más, en los SARIF del sistema.
            </p>
          )}
        </div>
      )}
    </TarjetaResultado>
  )
}
