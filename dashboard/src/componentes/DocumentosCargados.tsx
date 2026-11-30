import { useEffect, useState } from 'react'
import { obtenerEstadoDocumento } from '../api'
import { resumenDeEstado, tieneDetalle } from '../estadoDocumento'
import type {
  DocumentoCargado,
  EstadoDocumento,
  EstadoFaseDocumento,
  FaseDelDocumento,
  ResultadoGate1,
  ResumenFase3,
} from '../api'
import { formatearTamano } from '../validacion'
import { DetalleFase } from './DetalleFase'

const FECHA = new Intl.DateTimeFormat('es-EC', { dateStyle: 'short', timeStyle: 'short' })

const ETIQUETA_ESTADO: Record<EstadoFaseDocumento, string> = {
  completada: 'Hecha',
  incompleta: 'Incompleta',
  con_hallazgos: 'Con hallazgos',
  en_curso: 'En curso',
  pendiente: 'Pendiente',
}

const CLASE_ESTADO: Record<EstadoFaseDocumento, string> = {
  completada: 'estado--ok',
  incompleta: 'estado--aviso',
  con_hallazgos: 'estado--aviso',
  en_curso: 'estado--curso',
  pendiente: '',
}

interface Props {
  documentos: DocumentoCargado[]
  /** Hay una ejecución en curso: el motor procesa una a la vez. */
  ocupado?: boolean
  /** Cambia cuando termina una ejecución: se vuelve a leer qué fases tiene cada documento. */
  version?: string | number
  /** Fase 1. */
  onProcesar?: (documento: DocumentoCargado) => void
  /** Fase 2: parte de los requisitos que dejó la fase 1. */
  onProponer?: (documento: DocumentoCargado) => void
  /** Fase 3: parte de la arquitectura aprobada. Con `reanudar`, solo genera lo que falta. */
  onGenerar?: (documento: DocumentoCargado, reanudar: boolean) => void
  /** Muestra el resultado guardado de la fase 3, sin ejecutarla otra vez. */
  onVerServicios?: (documento: DocumentoCargado, resumen: ResumenFase3) => void
  /** Fase 4: el Gate 1 sobre los servicios de la última generación; no usa el LLM. */
  onGate1?: (documento: DocumentoCargado) => void
  /** Muestra el resultado guardado del Gate 1, sin ejecutarlo otra vez. */
  onVerGate1?: (documento: DocumentoCargado, resultado: ResultadoGate1) => void
  /** Qué fases tiene el documento que está abierto, para la lista de fases del pipeline. */
  onEstadoAbierto?: (estado: EstadoDocumento | undefined) => void
}

/**
 * Los documentos cargados y, al abrir uno, lo que se hizo con él: qué fases están hechas, cuáles
 * faltan y desde dónde seguir sin repetir lo que ya se pagó en llamadas al LLM. El estado sale del
 * disco, así que sigue ahí aunque se reinicie la API o se recargue la página.
 */
export function DocumentosCargados({
  documentos,
  ocupado = false,
  version = 0,
  onProcesar,
  onProponer,
  onGenerar,
  onVerServicios,
  onGate1,
  onVerGate1,
  onEstadoAbierto,
}: Props) {
  const [estados, setEstados] = useState<Map<string, EstadoDocumento>>(new Map())
  const [abierto, setAbierto] = useState<string | null>(null)

  useEffect(() => {
    let vigente = true
    void Promise.all(
      documentos.map((documento) =>
        obtenerEstadoDocumento(documento.id).then(
          (estado) => [documento.id, estado] as const,
          () => null,
        ),
      ),
    ).then((resultados) => {
      if (!vigente) return
      setEstados(new Map(resultados.filter((r): r is [string, EstadoDocumento] => r !== null)))
    })
    return () => {
      vigente = false
    }
  }, [documentos, version])

  const estadoAbierto = abierto === null ? undefined : estados.get(abierto)
  useEffect(() => {
    onEstadoAbierto?.(estadoAbierto)
  }, [estadoAbierto, onEstadoAbierto])


  const columnas = 5
  return (
    <section className="tarjeta" aria-labelledby="titulo-documentos">
      <h2 id="titulo-documentos">Documentos cargados</h2>
      {documentos.length === 0 ? (
        <p className="vacio">Todavía no se ha cargado ningún documento.</p>
      ) : (
        <>
          <p className="tarjeta__intro">
            Abre un documento para ver qué fases ya se hicieron y seguir desde donde quedó.
          </p>
          <div className="tabla-contenedor">
            <table className="tabla tabla--documentos">
              <thead>
                <tr>
                  <th scope="col">Nombre</th>
                  <th scope="col">Archivo</th>
                  <th scope="col">Cargado</th>
                  <th scope="col">Estado</th>
                  {onProcesar && (
                    <th scope="col">
                      <span className="oculto">Acción</span>
                    </th>
                  )}
                </tr>
              </thead>
              <tbody>
                {documentos.map((documento) => {
                  const estado = estados.get(documento.id)
                  const resumen = resumenDeEstado(estado)
                  const idDetalle = `detalle-${documento.id}`
                  const esta = abierto === documento.id
                  return [
                    <tr key={documento.id} className={esta ? 'tabla__fila--abierta' : undefined}>
                      <td className="tabla__nombre">
                        <button
                          type="button"
                          className="desplegable"
                          aria-expanded={esta}
                          aria-controls={esta ? idDetalle : undefined}
                          onClick={() => setAbierto(esta ? null : documento.id)}
                        >
                          <span className="desplegable__flecha" aria-hidden="true" />
                          {documento.nombre}
                        </button>
                      </td>
                      <td>
                        {documento.formato.toUpperCase()} · {formatearTamano(documento.tamano)}
                      </td>
                      <td>{FECHA.format(new Date(documento.fecha))}</td>
                      <td>
                        {resumen.texto && (
                          <span className={`estado estado--fila ${resumen.clase}`}>
                            {resumen.texto}
                          </span>
                        )}
                      </td>
                      {onProcesar && (
                        <td>
                          <button
                            type="button"
                            className="boton boton--secundario"
                            disabled={ocupado}
                            onClick={() => onProcesar(documento)}
                            aria-label={`Procesar ${documento.nombre}`}
                          >
                            Procesar
                          </button>
                        </td>
                      )}
                    </tr>,
                    esta && (
                      <tr key={`${documento.id}-detalle`} className="tabla__detalle">
                        <td colSpan={onProcesar ? columnas : columnas - 1} id={idDetalle}>
                          <DetalleDocumento
                            documento={documento}
                            estado={estado}
                            ocupado={ocupado}
                            onProponer={onProponer}
                            onGenerar={onGenerar}
                            onVerServicios={onVerServicios}
                            onGate1={onGate1}
                            onVerGate1={onVerGate1}
                          />
                        </td>
                      </tr>
                    ),
                  ]
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}

interface DetalleProps {
  documento: DocumentoCargado
  estado: EstadoDocumento | undefined
  ocupado: boolean
  onProponer?: Props['onProponer']
  onGenerar?: Props['onGenerar']
  onVerServicios?: Props['onVerServicios']
  onGate1?: Props['onGate1']
  onVerGate1?: Props['onVerGate1']
}

function DetalleDocumento({
  documento,
  estado,
  ocupado,
  onProponer,
  onGenerar,
  onVerServicios,
  onGate1,
  onVerGate1,
}: DetalleProps) {
  // Las fases cuyo detalle está desplegado; cada una se abre y cierra por separado.
  const [desplegadas, setDesplegadas] = useState<Set<number>>(new Set())
  if (!estado) {
    return <p className="vacio">No se pudo leer qué fases tiene este documento.</p>
  }
  const alternar = (fase: number) =>
    setDesplegadas((previas) => {
      const nuevas = new Set(previas)
      if (!nuevas.delete(fase)) nuevas.add(fase)
      return nuevas
    })
  const de = (fase: number) => estado.fases.find((f) => f.fase === fase)
  const hecha = (fase: number) =>
    ['completada', 'incompleta', 'con_hallazgos'].includes(de(fase)?.estado ?? '')
  const libre = (fase: FaseDelDocumento) => fase.estado !== 'en_curso' && !ocupado

  return (
    <div className="detalle-documento">
      <ol className="fases-documento" aria-label={`Fases de ${documento.nombre}`}>
        {estado.fases.map((fase) => (
          <li key={fase.fase} className="fases-documento__fase">
            <div className="fases-documento__titulo">
              {tieneDetalle(fase.fase, estado) ? (
                <button
                  type="button"
                  className="desplegable fases-documento__nombre"
                  aria-expanded={desplegadas.has(fase.fase)}
                  aria-controls={`detalle-fase-${documento.id}-${fase.fase}`}
                  onClick={() => alternar(fase.fase)}
                >
                  <span className="desplegable__flecha" aria-hidden="true" />
                  Fase {fase.fase} · {fase.nombre}
                </button>
              ) : (
                <span className="fases-documento__nombre">
                  Fase {fase.fase} · {fase.nombre}
                </span>
              )}
              <span className={`estado estado--fila ${CLASE_ESTADO[fase.estado]}`}>
                {ETIQUETA_ESTADO[fase.estado]}
              </span>
            </div>
            <p className="fases-documento__detalle">
              {fase.detalle ?? textoSinHacer(fase.fase, hecha(fase.fase - 1))}
              {tieneDetalle(fase.fase, estado) && !desplegadas.has(fase.fase) && (
                <span className="fases-documento__ayuda"> · Haz clic en la fase para ver todo el detalle.</span>
              )}
            </p>
            {desplegadas.has(fase.fase) && (
              <div id={`detalle-fase-${documento.id}-${fase.fase}`}>
                <DetalleFase
                  key={`${fase.estado}|${fase.detalle}`}
                  documento={documento}
                  fase={fase.fase}
                  estado={estado}
                />
              </div>
            )}
            <div className="acciones">
              {fase.fase === 2 && hecha(1) && fase.estado !== 'completada' && onProponer && (
                <button
                  type="button"
                  className="boton"
                  disabled={!libre(fase)}
                  onClick={() => onProponer(documento)}
                  aria-label={`Proponer la arquitectura de ${documento.nombre}`}
                >
                  Proponer la arquitectura
                </button>
              )}
              {fase.fase === 3 && hecha(2) && fase.estado === 'pendiente' && onGenerar && (
                <button
                  type="button"
                  className="boton"
                  disabled={!libre(fase)}
                  onClick={() => onGenerar(documento, false)}
                  aria-label={`Generar los microservicios de ${documento.nombre}`}
                >
                  Generar los microservicios
                </button>
              )}
              {fase.fase === 3 && fase.estado === 'incompleta' && onGenerar && (
                <>
                  <button
                    type="button"
                    className="boton"
                    disabled={!libre(fase)}
                    onClick={() => onGenerar(documento, true)}
                    aria-label={`Generar los servicios que faltan de ${documento.nombre}`}
                  >
                    Generar los que faltan
                  </button>
                  <button
                    type="button"
                    className="boton boton--secundario"
                    disabled={!libre(fase)}
                    onClick={() => onGenerar(documento, false)}
                    aria-label={`Volver a generar todos los servicios de ${documento.nombre}`}
                  >
                    Volver a generar todos
                  </button>
                </>
              )}
              {fase.fase === 3 && estado.servicios && onVerServicios && (
                <button
                  type="button"
                  className="boton boton--secundario"
                  onClick={() => estado.servicios && onVerServicios(documento, estado.servicios)}
                  aria-label={`Ver los servicios generados de ${documento.nombre}`}
                >
                  Ver los servicios
                </button>
              )}
              {fase.fase === 4 && hecha(3) && fase.estado === 'pendiente' && onGate1 && (
                <button
                  type="button"
                  className="boton"
                  disabled={!libre(fase)}
                  onClick={() => onGate1(documento)}
                  aria-label={`Pasar el Gate 1 a ${documento.nombre}`}
                >
                  Pasar el Gate 1
                </button>
              )}
              {fase.fase === 4 && hecha(4) && onGate1 && (
                <button
                  type="button"
                  className="boton boton--secundario"
                  disabled={!libre(fase)}
                  onClick={() => onGate1(documento)}
                  aria-label={`Volver a pasar el Gate 1 a ${documento.nombre}`}
                >
                  Volver a pasar el Gate 1
                </button>
              )}
              {fase.fase === 4 && estado.gate1 && onVerGate1 && (
                <button
                  type="button"
                  className="boton boton--secundario"
                  onClick={() => estado.gate1 && onVerGate1(documento, estado.gate1)}
                  aria-label={`Ver los hallazgos del Gate 1 de ${documento.nombre}`}
                >
                  Ver los hallazgos
                </button>
              )}
            </div>
          </li>
        ))}
      </ol>
      <p className="detalle-documento__huella">
        SHA-256 <code title={documento.sha256}>{documento.sha256.slice(0, 16)}…</code>
      </p>
    </div>
  )
}

/** Lo que se muestra de una fase que todavía no se hizo, según si la anterior ya está. */
function textoSinHacer(fase: number, anteriorHecha: boolean): string {
  if (fase === 1) return 'Todavía no se ha procesado: usa «Procesar».'
  return anteriorHecha ? 'Lista para empezar.' : `Primero hay que terminar la fase ${fase - 1}.`
}
