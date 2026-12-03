import { useMemo, useState } from 'react'
import type { DocumentoCargado, EstadoDocumento } from '../api'
import { resumenDeEstado, situacionDeFase } from '../estadoDocumento'
import { formatearFecha } from '../formato'
import { enlace } from '../ruta'
import { useEstadosDocumentos, type LecturaEstado } from '../useEstadosDocumentos'
import { formatearTamano } from '../validacion'

/** Cada fila visible pide su estado al motor: la lista crece por tandas, no de golpe. */
const POR_TANDA = 20

interface Props {
  documentos: DocumentoCargado[]
  version: string
  /** Qué se acaba de borrar, para confirmarlo al volver a la lista. */
  aviso?: string | null
}

/** Todos los documentos cargados, con en qué fase va cada uno; cada nombre abre su página. */
export function Documentos({ documentos, version, aviso = null }: Props) {
  const [cantidad, setCantidad] = useState(POR_TANDA)
  // Memorizado: una lista nueva en cada render volvería a pedir los estados sin parar.
  const visibles = useMemo(() => documentos.slice(0, cantidad), [documentos, cantidad])
  const estados = useEstadosDocumentos(visibles, version)
  const siguientes = Math.min(POR_TANDA, documentos.length - visibles.length)

  return (
    <section className="tarjeta" aria-labelledby="titulo-documentos">
      <div className="tarjeta__cabecera">
        <h1 id="titulo-documentos">Documentos cargados</h1>
        <span className="contador">{documentos.length}</span>
        <a className="boton tarjeta__accion" href={enlace({ pagina: 'inicio' })}>
          Subir un documento
        </a>
      </div>
      {aviso && (
        <p className="aviso aviso--ok" role="status">
          {aviso}
        </p>
      )}
      {documentos.length === 0 ? (
        <p className="vacio">
          Todavía no se ha cargado ningún documento. Sube el primero desde el inicio.
        </p>
      ) : (
        <div className="tabla-contenedor">
          <table className="tabla tabla--documentos">
            <thead>
              <tr>
                <th scope="col">Documento</th>
                <th scope="col">Cargado</th>
                <th scope="col">Tamaño</th>
                <th scope="col">Avance</th>
                <th scope="col">Estado</th>
              </tr>
            </thead>
            <tbody>
              {visibles.map((documento) => (
                <Fila key={documento.id} documento={documento} estado={estados.get(documento.id)} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {siguientes > 0 && (
        <button
          type="button"
          className="boton boton--secundario tarjeta__mas"
          onClick={() => setCantidad((actual) => actual + POR_TANDA)}
        >
          Mostrar {siguientes} más
        </button>
      )}
    </section>
  )
}

function Fila({ documento, estado }: { documento: DocumentoCargado; estado?: LecturaEstado }) {
  const resumen = resumenDeEstado(estado)
  return (
    <tr>
      <th scope="row">
        <div className="tabla__documento">
          <span className={`formato formato--${documento.formato}`} aria-hidden="true">
            {documento.formato.toUpperCase()}
          </span>
          <a href={enlace({ pagina: 'documento', id: documento.id, fase: null })}>
            {documento.nombre}
          </a>
        </div>
      </th>
      <td>{formatearFecha(documento.fecha)}</td>
      <td>{formatearTamano(documento.tamano)}</td>
      <td>{estado && <MiniPista estado={estado} />}</td>
      <td>{resumen.texto && <span className={`estado ${resumen.clase}`}>{resumen.texto}</span>}</td>
    </tr>
  )
}

/** Una marca por fase que el dashboard lanza, con el color de cómo quedó. */
function MiniPista({ estado }: { estado: EstadoDocumento }) {
  const situaciones = estado.fases.map((fase) => ({
    fase,
    situacion: situacionDeFase(fase.fase, estado),
  }))
  const descripcion = situaciones
    .map(({ fase, situacion }) => `fase ${fase.fase} ${situacion.texto.toLowerCase()}`)
    .join(', ')
  return (
    <span className="mini-pista" role="img" aria-label={descripcion}>
      {situaciones.map(({ fase, situacion }) => (
        <span key={fase.fase} className={`mini-pista__marca mini-pista__marca--${situacion.clave}`} />
      ))}
    </span>
  )
}
