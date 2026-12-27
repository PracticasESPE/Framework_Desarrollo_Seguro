import type { HallazgoPriorizado, ResultadoPriorizacion } from '../api'
import { claseSeveridad, NOMBRE_HERRAMIENTA } from '../hallazgos'
import { TarjetaResultado } from './TarjetaResultado'

/**
 * Resultado de la fase 5: lo que hay que corregir en los servicios, de lo más urgente a lo menos.
 * Las reglas, rutas y mensajes son texto de las herramientas y del LLM (React lo escapa).
 */
export function Priorizacion({
  resultado,
  incrustado = false,
}: {
  resultado: ResultadoPriorizacion
  incrustado?: boolean
}) {
  const { total, primeros } = resultado
  const porSeveridad = new Map(Object.entries(resultado.por_severidad))
  const cuantos = (...severidades: string[]) =>
    severidades.reduce((suma, s) => suma + (porSeveridad.get(s) ?? 0), 0)
  const graves = cuantos('critica', 'alta')

  return (
    <TarjetaResultado
      id="priorizacion"
      idTitulo="titulo-priorizacion"
      titulo="Hallazgos por urgencia"
      incrustado={incrustado}
      insignia={<Insignia resultado={resultado} graves={graves} />}
    >
      <p className="tarjeta__intro">
        De <strong>{resultado.documento}</strong>, sobre{' '}
        <code>salida/servicios/{resultado.carpeta}</code>. Junta lo que encontró el Gate 1 (
        {resultado.del_gate1}) con las reglas del documento que la fase 3 dejó sin implementar (
        {resultado.pendientes}). La fase 6 propone cómo corregirlos, en este orden.
      </p>

      {resultado.sin_aprobar > 0 && (
        <p className="aviso">
          {resultado.sin_aprobar === 1
            ? '1 servicio no pasó el Gate 1'
            : `${resultado.sin_aprobar} servicios no pasaron el Gate 1`}
          : revisa en la fase 4 los motivos. Un fallo de compilación o una herramienta que no terminó
          no aparecen en esta lista.
        </p>
      )}

      <dl className="cifras">
        <div>
          <dt>Críticos</dt>
          <dd>{cuantos('critica')}</dd>
        </div>
        <div>
          <dt>Altos</dt>
          <dd>{cuantos('alta')}</dd>
        </div>
        <div>
          <dt>Medios</dt>
          <dd>{cuantos('media')}</dd>
        </div>
        <div>
          <dt>Bajos</dt>
          <dd>{cuantos('baja', 'info')}</dd>
        </div>
      </dl>

      {primeros.length > 0 && (
        <ol className="hallazgos" aria-label="Lista priorizada">
          {primeros.map((hallazgo) => (
            <Puesto key={hallazgo.puesto} hallazgo={hallazgo} />
          ))}
        </ol>
      )}
      {total > primeros.length && (
        <p className="vacio">y {total - primeros.length} más, en refinamiento.json.</p>
      )}
    </TarjetaResultado>
  )
}

function Insignia({ resultado, graves }: { resultado: ResultadoPriorizacion; graves: number }) {
  const { total, sin_aprobar: sinAprobar } = resultado
  if (total === 0) {
    return sinAprobar > 0 ? (
      <span className="estado estado--aviso">Revisar el Gate 1</span>
    ) : (
      <span className="estado estado--ok">Nada que corregir</span>
    )
  }
  return (
    <span className={`estado ${graves > 0 ? 'estado--aviso' : ''}`}>
      {total} {total === 1 ? 'hallazgo' : 'hallazgos'}
    </span>
  )
}

function Puesto({ hallazgo }: { hallazgo: HallazgoPriorizado }) {
  const { archivo, linea } = hallazgo
  return (
    <li className="hallazgo hallazgo--ordenado">
      <span className="hallazgo__puesto">{hallazgo.puesto}</span>
      <div className="hallazgo__cabecera">
        <span className={`estado estado--fila ${claseSeveridad(hallazgo.severidad)}`}>
          {hallazgo.severidad}
        </span>
        <strong>{NOMBRE_HERRAMIENTA.get(hallazgo.herramienta) ?? hallazgo.herramienta}</strong>
        <code>{hallazgo.regla}</code>
        <span className="hallazgo__cwe">{hallazgo.cwe.join(', ') || 'sin CWE'}</span>
      </div>
      {archivo && (
        <p className="hallazgo__donde">
          <code>{linea ? `${archivo}:${linea}` : archivo}</code>
        </p>
      )}
      <p className="hallazgo__mensaje">{hallazgo.mensaje}</p>
    </li>
  )
}
