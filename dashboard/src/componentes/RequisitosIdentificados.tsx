import type { ResumenFase1, TipoRequisito } from '../api'
import { TarjetaResultado } from './TarjetaResultado'

interface Props {
  resumen: ResumenFase1
  incrustado?: boolean
  /** Reconstruido del disco: no sabe cuántas unidades se descartaron ni si se registró en Neo4j. */
  desdeDisco?: boolean
}

const NOMBRE_TIPO: Record<TipoRequisito, string> = {
  funcional: 'Requisito funcional',
  no_funcional: 'Requisito no funcional',
  seguridad: 'Requisito de seguridad',
}

/** Resultado de la fase 1. El texto viene del documento del cliente: React lo escapa al mostrarlo. */
export function RequisitosIdentificados({ resumen, incrustado = false, desdeDisco = false }: Props) {
  const etiquetas = Object.entries(resumen.etiquetas)
  return (
    <TarjetaResultado
      idTitulo="titulo-requisitos"
      plegable
      titulo="Requisitos identificados"
      incrustado={incrustado}
    >
      <dl className="cifras">
        <div>
          <dt>Total</dt>
          <dd>{resumen.requisitos.length}</dd>
        </div>
        <div>
          <dt>Funcionales</dt>
          <dd>{resumen.funcionales}</dd>
        </div>
        <div>
          <dt>No funcionales</dt>
          <dd>{resumen.no_funcionales}</dd>
        </div>
        {resumen.seguridad !== undefined && (
          <div>
            <dt>De seguridad</dt>
            <dd>{resumen.seguridad}</dd>
          </div>
        )}
        {!desdeDisco && (
          <div>
            <dt>Descartados</dt>
            <dd>{resumen.descartadas}</dd>
          </div>
        )}
      </dl>

      {desdeDisco && resumen.seguridad === undefined && (
        <p className="tarjeta__intro">
          Se procesó antes de que la fase 1 separara los requisitos de seguridad: los que haya
          están entre los no funcionales. Vuelve a procesar el documento para verlos aparte.
        </p>
      )}

      {etiquetas.length > 0 && (
        <ul className="chips" aria-label="Etiquetas de seguridad">
          {etiquetas.map(([etiqueta, veces]) => (
            <li key={etiqueta} className="chip">
              {legible(etiqueta)} <span className="chip__numero">{veces}</span>
            </li>
          ))}
        </ul>
      )}

      <div className="tabla-contenedor">
        <table className="tabla tabla--requisitos">
          <thead>
            <tr>
              <th scope="col">Id</th>
              <th scope="col">Requisito</th>
              <th scope="col">Servicio</th>
              <th scope="col">Etiquetas</th>
            </tr>
          </thead>
          <tbody>
            {resumen.requisitos.map((requisito) => (
              <tr key={requisito.id}>
                <td>
                  <span className={`tipo tipo--${requisito.tipo}`} title={NOMBRE_TIPO[requisito.tipo]}>
                    {requisito.id}
                  </span>
                </td>
                <td className="tabla__texto tabla__requisito">
                  {requisito.texto}
                  <span className="tabla__ubicacion">Sección {requisito.ubicacion}</span>
                </td>
                <td>{requisito.servicio_sugerido}</td>
                <td className="tabla__texto">{requisito.etiquetas.map(legible).join(', ')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="vacio">
        Guardado en <code>salida/requisitos/{resumen.archivo}</code>
      </p>
      {desdeDisco ? null : resumen.ejecucion_neo4j ? (
        <p className="vacio">
          Registrados en Neo4j en la ejecución <code>{resumen.ejecucion_neo4j}</code>
        </p>
      ) : (
        <p className="vacio">
          Sin registrar en Neo4j: el motivo está en el registro de eventos.
        </p>
      )}
    </TarjetaResultado>
  )
}

function legible(etiqueta: string): string {
  return etiqueta.replaceAll('_', ' ')
}
