import { useEffect, useState } from 'react'
import {
  obtenerEstadoDocumento,
  type DocumentoCargado,
  type EstadoDocumento,
  type EventoEjecucion,
  type Fase,
} from '../api'
import { GestionDocumento } from '../componentes/GestionDocumento'
import { InformeDocumento } from '../componentes/InformeDocumento'
import { NombreDocumento } from '../componentes/NombreDocumento'
import { PanelFase } from '../componentes/PanelFase'
import { PistaFases } from '../componentes/PistaFases'
import { faseSugerida, situacionDeFase } from '../estadoDocumento'
import { formatearFecha } from '../formato'
import {
  estadoDeFases,
  type ConexionEventos,
  type EjecucionSeguida,
  type EstadoFase,
} from '../progreso'
import { enlace } from '../ruta'
import { formatearTamano } from '../validacion'

type Carga = { tipo: 'cargando' } | { tipo: 'listo'; estado: EstadoDocumento } | { tipo: 'error' }

/** La ejecución que sigue el dashboard (de este documento o de otro) y cómo va. */
export interface Seguimiento {
  seguida: EjecucionSeguida | null
  eventos: EventoEjecucion[]
  conexion: ConexionEventos
  terminada: boolean
}

interface Props {
  documento: DocumentoCargado
  fases: Fase[]
  /** La fase que pide la URL; null si la página debe elegirla. */
  faseElegida: number | null
  seguimiento: Seguimiento
  ocupado: boolean
  /** Por qué el motor no pudo lanzar una fase de este documento. */
  fallo: { fase: number; mensaje: string } | null
  /** Cambia al empezar o terminar una ejecución: se vuelve a leer lo que hay en disco. */
  version: string
  onLanzar: (fase: number, reanudar: boolean) => void
  onCancelar: () => Promise<void>
  onRenombrado: (documento: DocumentoCargado) => void
  onBorrado: (bytesLiberados: number) => void
}

/** La página de un documento: su propio recorrido por el pipeline, una fase a la vez. */
export function Documento(props: Props) {
  const { documento, fases, faseElegida, seguimiento, ocupado, fallo, version } = props
  // App monta una página nueva por documento (key), así que el id no cambia aquí.
  // También se relee cuando se decide algo desde el resultado de una fase.
  const [decisiones, setDecisiones] = useState(0)
  const carga = useEstadoDocumento(documento.id, `${version}|${decisiones}`)
  const estado = carga.tipo === 'listo' ? carga.estado : undefined
  const propia = seguimiento.seguida?.documento === documento.id ? seguimiento.seguida : null
  const otra = seguimiento.seguida && !propia && !seguimiento.terminada ? seguimiento.seguida : null
  const vivo = propia ? estadoDeFases(seguimiento.eventos) : new Map<number, EstadoFase>()
  const enCurso = propia && !seguimiento.terminada ? propia.fase : undefined
  const activa = faseElegida ?? faseSugerida(estado, enCurso)
  const fase = fases.find((f) => f.numero === activa)

  return (
    <article className="documento" aria-labelledby="titulo-documento">
      <nav className="migas" aria-label="Estás en">
        <a href={enlace({ pagina: 'documentos' })}>Documentos</a>
        <span aria-hidden="true">/</span>
        <span aria-current="page">{documento.nombre}</span>
      </nav>
      <header className="documento__cabecera">
        <span className={`formato formato--${documento.formato}`} aria-hidden="true">
          {documento.formato.toUpperCase()}
        </span>
        <div className="documento__titulo">
          <NombreDocumento
            documento={documento}
            idTitulo="titulo-documento"
            onRenombrado={props.onRenombrado}
          />
          <p className="documento__meta">
            <span>Cargado el {formatearFecha(documento.fecha)}</span>
            <span>{formatearTamano(documento.tamano)}</span>
            <span>
              SHA-256 <code title={documento.sha256}>{documento.sha256.slice(0, 12)}…</code>
            </span>
          </p>
        </div>
      </header>

      {carga.tipo === 'error' && (
        <p className="aviso aviso--error" role="alert">
          No se pudo leer qué fases tiene este documento. Comprueba que la API del motor esté
          levantada y recarga la página.
        </p>
      )}
      {otra && (
        <p className="aviso" role="status">
          El motor está procesando la fase {otra.fase} de <strong>{otra.nombreDocumento}</strong> y
          procesa un documento a la vez. Podrás lanzar las fases de este cuando termine.{' '}
          <a href={enlace({ pagina: 'documento', id: otra.documento, fase: otra.fase })}>
            Ver ese documento
          </a>
        </p>
      )}

      <PistaFases
        idDocumento={documento.id}
        nombreDocumento={documento.nombre}
        fases={fases}
        estado={estado}
        vivo={vivo}
        activa={activa}
      />
      {fase ? (
        <PanelFase
          documento={documento}
          fase={fase}
          total={fases.length}
          estado={estado}
          situacion={situacionDeFase(fase.numero, estado, vivo.get(fase.numero))}
          ejecucion={
            propia?.fase === fase.numero
              ? {
                  eventos: seguimiento.eventos,
                  conexion: seguimiento.conexion,
                  onCancelar: props.onCancelar,
                }
              : null
          }
          ocupado={ocupado}
          error={fallo?.fase === fase.numero ? fallo.mensaje : null}
          onLanzar={(reanudar) => props.onLanzar(fase.numero, reanudar)}
          onCambio={() => setDecisiones((n) => n + 1)}
        />
      ) : (
        <p className="vacio">El pipeline no tiene una fase {activa}.</p>
      )}
      {estado?.servicios && (
        <InformeDocumento
          id={documento.id}
          procesando={enCurso !== undefined}
          version={`${version}|${decisiones}`}
        />
      )}
      <GestionDocumento
        documento={documento}
        procesando={enCurso !== undefined}
        version={version}
        onBorrado={props.onBorrado}
      />
    </article>
  )
}

/** Lo que dejaron en disco las fases del documento; sigue valiendo tras reiniciar la API. */
function useEstadoDocumento(id: string, version: string): Carga {
  const [carga, setCarga] = useState<Carga>({ tipo: 'cargando' })

  useEffect(() => {
    let vigente = true
    obtenerEstadoDocumento(id).then(
      (estado) => vigente && setCarga({ tipo: 'listo', estado }),
      () => vigente && setCarga({ tipo: 'error' }),
    )
    return () => {
      vigente = false
    }
  }, [id, version])

  return carga
}
