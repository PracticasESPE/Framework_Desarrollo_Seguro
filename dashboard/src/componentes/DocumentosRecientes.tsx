import { useMemo } from 'react'
import type { DocumentoCargado } from '../api'
import { resumenDeEstado } from '../estadoDocumento'
import { formatearFecha } from '../formato'
import { enlace } from '../ruta'
import { useEstadosDocumentos } from '../useEstadosDocumentos'
import { formatearTamano } from '../validacion'

const CANTIDAD_RECIENTES = 3

interface Props {
  documentos: DocumentoCargado[]
  /** Cambia al empezar o terminar una ejecución: se vuelve a leer en qué fase va cada uno. */
  version: string
}

/** Los últimos documentos cargados, con la fase en la que va cada uno; abren su página. */
export function DocumentosRecientes({ documentos, version }: Props) {
  // Memorizado: una lista nueva en cada render volvería a pedir los estados sin parar.
  const recientes = useMemo(
    () =>
      [...documentos]
        .sort((a, b) => b.fecha.localeCompare(a.fecha))
        .slice(0, CANTIDAD_RECIENTES),
    [documentos],
  )
  const estados = useEstadosDocumentos(recientes, version)

  return (
    <section className="tarjeta" aria-labelledby="titulo-recientes">
      <h2 id="titulo-recientes">Documentos recientes</h2>
      {recientes.length === 0 ? (
        <p className="vacio">
          Todavía no has cargado ningún documento. Sube el primero arriba para empezar su pipeline.
        </p>
      ) : (
        <>
          <ul className="recientes">
            {recientes.map((documento) => {
              const resumen = resumenDeEstado(estados.get(documento.id))
              return (
                <li key={documento.id}>
                  <a
                    className="reciente"
                    href={enlace({ pagina: 'documento', id: documento.id, fase: null })}
                  >
                    <span className={`formato formato--${documento.formato}`} aria-hidden="true">
                      {documento.formato.toUpperCase()}
                    </span>
                    <span className="reciente__texto">
                      <span className="reciente__nombre">{documento.nombre}</span>
                      <span className="reciente__meta">
                        <span>{formatearFecha(documento.fecha)}</span>
                        <span>{formatearTamano(documento.tamano)}</span>
                      </span>
                    </span>
                    {resumen.texto && (
                      <span className={`estado ${resumen.clase}`}>{resumen.texto}</span>
                    )}
                  </a>
                </li>
              )
            })}
          </ul>
          <a className="boton boton--secundario boton--ancho" href={enlace({ pagina: 'documentos' })}>
            Ver todos los documentos
            <span className="contador">{documentos.length}</span>
          </a>
        </>
      )}
    </section>
  )
}
