import { Button } from 'primereact/button'
import { Column } from 'primereact/column'
import { DataTable } from 'primereact/datatable'
import { useMemo, useState } from 'react'
import type { DocumentoCargado, EstadoDocumento } from '../api'
import { resumenDeEstado, situacionDeFase } from '../estadoDocumento'
import { formatearFecha } from '../formato'
import { enlace } from '../ruta'
import { useEstadosDocumentos, type LecturaEstado } from '../useEstadosDocumentos'
import { formatearTamano } from '../validacion'

/** Cada fila visible pide su estado al motor: la lista crece por tandas, no de golpe. */
const POR_TANDA = 20
type FilaDocumento = DocumentoCargado & { estado: LecturaEstado | undefined }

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
  const filas = useMemo<FilaDocumento[]>(
    () => visibles.map((documento) => ({ ...documento, estado: estados.get(documento.id) })),
    [visibles, estados],
  )
  const siguientes = Math.min(POR_TANDA, documentos.length - visibles.length)

  return (
    <section className="tarjeta" aria-labelledby="titulo-documentos">
      <div className="tarjeta__cabecera">
        <h1 id="titulo-documentos">Documentos cargados</h1>
        <span className="contador">{documentos.length}</span>
        <a className="p-button p-component tarjeta__accion" href={enlace({ pagina: 'inicio' })}>
          <i className="pi pi-upload p-button-icon p-button-icon-left" aria-hidden="true" />
          <span className="p-button-label">Subir un documento</span>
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
        <DataTable value={filas} dataKey="id" size="small" stripedRows
          className="sakai-documentos" pt={{ table: { 'aria-labelledby': 'titulo-documentos' } }}>
          <Column header="Documento" pt={{ bodyCell: { role: 'rowheader' } }}
            body={(documento: DocumentoCargado) => <NombreEnTabla documento={documento} />} />
          <Column header="Cargado" body={(documento: DocumentoCargado) => formatearFecha(documento.fecha)} />
          <Column header="Tamaño" body={(documento: DocumentoCargado) => formatearTamano(documento.tamano)} />
          <Column header="Avance" body={({ estado }: FilaDocumento) => estado && <MiniPista estado={estado} />} />
          <Column header="Estado" body={({ estado }: FilaDocumento) => {
            const resumen = resumenDeEstado(estado)
            return resumen.texto && <span className={`estado ${resumen.clase}`}>{resumen.texto}</span>
          }} />
        </DataTable>
      )}
      {siguientes > 0 && (
        <Button type="button" outlined className="tarjeta__mas" label={`Mostrar ${siguientes} más`}
          onClick={() => setCantidad((actual) => actual + POR_TANDA)} />
      )}
    </section>
  )
}

function NombreEnTabla({ documento }: { documento: DocumentoCargado }) {
  return (
    <div className="tabla__documento">
      <span className={`formato formato--${documento.formato}`} aria-hidden="true">
        {documento.formato.toUpperCase()}
      </span>
      <a href={enlace({ pagina: 'documento', id: documento.id, fase: null })}>
        {documento.nombre}
      </a>
    </div>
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
