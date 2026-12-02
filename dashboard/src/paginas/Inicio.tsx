import type { DocumentoCargado, EventoEjecucion, Fase } from '../api'
import { ActividadMotor } from '../componentes/ActividadMotor'
import { CargaDocumento } from '../componentes/CargaDocumento'
import { DocumentosRecientes } from '../componentes/DocumentosRecientes'
import type { EjecucionSeguida } from '../progreso'

interface Props {
  documentos: DocumentoCargado[]
  fases: Fase[]
  seguida: EjecucionSeguida | null
  eventos: EventoEjecucion[]
  terminada: boolean
  ocupado: boolean
  version: string
  onCargado: (documento: DocumentoCargado) => void
  onProcesar: (documento: DocumentoCargado) => void
}

/** Subir un documento nuevo y volver a los últimos; el pipeline de cada uno está en su página. */
export function Inicio(props: Props) {
  const { documentos, fases, seguida, eventos, terminada, ocupado, version } = props
  return (
    <div className="rejilla">
      <h1 className="oculto">Inicio</h1>
      <div className="columna">
        <CargaDocumento
          onCargado={props.onCargado}
          onProcesar={props.onProcesar}
          ocupado={ocupado}
        />
        <DocumentosRecientes documentos={documentos} version={version} />
      </div>
      <aside className="columna" aria-label="El motor y el pipeline">
        <ActividadMotor seguida={seguida} eventos={eventos} terminada={terminada} fases={fases} />
        <RecorridoPipeline fases={fases} />
      </aside>
    </div>
  )
}

/** Las fases por las que pasa cada documento, para quien llega por primera vez. */
function RecorridoPipeline({ fases }: { fases: Fase[] }) {
  return (
    <section className="tarjeta" aria-labelledby="titulo-recorrido">
      <h2 id="titulo-recorrido">Cómo avanza un documento</h2>
      <p className="tarjeta__intro">
        Cada documento recorre estas fases por su cuenta. Ábrelo para ver en cuál va y seguir desde
        ahí.
      </p>
      {fases.length === 0 ? (
        <p className="vacio">Sin datos de las fases.</p>
      ) : (
        <ol className="recorrido">
          {fases.map((fase) => (
            <li key={fase.numero} className={fase.es_gate ? 'recorrido__fase--gate' : undefined}>
              <span className="recorrido__numero" aria-hidden="true">
                {fase.numero}
              </span>
              <span>
                {fase.nombre}
                {fase.es_gate && <span className="oculto"> (gate de seguridad)</span>}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
