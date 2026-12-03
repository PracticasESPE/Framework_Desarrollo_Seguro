import { useEffect, useRef, useState } from 'react'
import {
  borrarDocumento,
  borrarGeneracionesAnteriores,
  mensajeDeError,
  obtenerEspacio,
  type DocumentoCargado,
  type EspacioDocumento,
} from '../api'
import { formatearTamano } from '../validacion'

interface Props {
  documento: DocumentoCargado
  /** El motor está procesando este documento: no se puede borrar nada hasta que termine. */
  procesando: boolean
  /** Cambia al empezar o terminar una ejecución: una generación nueva cambia el espacio. */
  version: string
  onBorrado: (bytesLiberados: number) => void
}

type Lectura = { tipo: 'cargando' } | { tipo: 'listo'; espacio: EspacioDocumento } | { tipo: 'error' }

/** Cuánto ocupa el documento en disco y cómo liberarlo: sus generaciones anteriores o todo. */
export function GestionDocumento({ documento, procesando, version, onBorrado }: Props) {
  const [lectura, releer] = useLecturaEspacio(documento.id, version)
  const espacio = lectura.tipo === 'listo' ? lectura.espacio : null

  return (
    <section className="tarjeta gestion" aria-labelledby="titulo-espacio">
      <h2 id="titulo-espacio">Espacio en disco</h2>
      <TotalEnDisco lectura={lectura} />
      <BorrarAnteriores
        id={documento.id}
        espacio={espacio}
        procesando={procesando}
        onBorradas={releer}
      />
      {procesando && (
        <p className="gestion__nota">
          No se puede borrar nada mientras el motor lo procesa. Espera a que termine o cancélalo.
        </p>
      )}
      <BorrarDocumento
        documento={documento}
        espacio={espacio}
        procesando={procesando}
        onBorrado={onBorrado}
      />
    </section>
  )
}

function TotalEnDisco({ lectura }: { lectura: Lectura }) {
  if (lectura.tipo === 'cargando') return <p className="vacio">Calculando cuánto ocupa…</p>
  if (lectura.tipo === 'error') {
    return <p className="vacio">No se pudo calcular cuánto ocupa. Recarga la página para intentarlo de nuevo.</p>
  }
  return (
    <p className="gestion__total">
      <strong>{formatearTamano(lectura.espacio.bytes)}</strong> entre el original, los requisitos,
      la arquitectura y los microservicios generados. Las dependencias que comparten todos los
      servicios no cuentan.
    </p>
  )
}

interface PropsAnteriores {
  id: string
  espacio: EspacioDocumento | null
  procesando: boolean
  onBorradas: () => void
}

/** Las generaciones de la fase 3 que ya no se usan; el aviso o el error, junto a su botón. */
function BorrarAnteriores({ id, espacio, procesando, onBorradas }: PropsAnteriores) {
  const [borrando, setBorrando] = useState(false)
  const [liberado, setLiberado] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function borrar() {
    setError(null)
    setBorrando(true)
    try {
      const { bytes_liberados, borradas } = await borrarGeneracionesAnteriores(id)
      setLiberado(`${textoBorradas(borradas)} y se liberaron ${formatearTamano(bytes_liberados)}.`)
      onBorradas()
    } catch (fallo) {
      setError(mensajeDeError(fallo, 'No se pudieron borrar las generaciones anteriores'))
    } finally {
      setBorrando(false)
    }
  }

  return (
    <>
      {espacio && espacio.generaciones_anteriores > 0 && (
        <div className="gestion__fila">
          <p>
            {textoAnteriores(espacio)}. La última se conserva: es la que usan el Gate 1 y la
            reanudación de la fase 3.
          </p>
          <button
            type="button"
            className="boton boton--secundario"
            disabled={procesando || borrando}
            onClick={() => void borrar()}
          >
            {borrando ? 'Borrando…' : 'Borrar generaciones anteriores'}
          </button>
        </div>
      )}
      {liberado && (
        <p className="gestion__hecho" role="status">
          {liberado}
        </p>
      )}
      {error && (
        <p className="aviso aviso--error" role="alert">
          {error}
        </p>
      )}
    </>
  )
}

interface PropsBorrar {
  documento: DocumentoCargado
  espacio: EspacioDocumento | null
  procesando: boolean
  onBorrado: (bytesLiberados: number) => void
}

/** Borrar el documento pide confirmarlo: no se puede deshacer. */
function BorrarDocumento({ documento, espacio, procesando, onBorrado }: PropsBorrar) {
  const [confirmando, setConfirmando] = useState(false)
  const [borrando, setBorrando] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const titulo = useRef<HTMLHeadingElement>(null)
  const boton = useRef<HTMLButtonElement>(null)
  const devolverFoco = useRef(false)

  useEffect(() => {
    if (confirmando) titulo.current?.focus()
    else if (devolverFoco.current) {
      devolverFoco.current = false
      boton.current?.focus()
    }
  }, [confirmando])

  function cancelar() {
    devolverFoco.current = true
    setConfirmando(false)
  }

  async function borrar() {
    setError(null)
    setBorrando(true)
    try {
      onBorrado((await borrarDocumento(documento.id)).bytes_liberados)
    } catch (fallo) {
      setError(mensajeDeError(fallo, 'No se pudo borrar el documento'))
      setBorrando(false)
    }
  }

  if (!confirmando) {
    return (
      <div className="gestion__peligro">
        <div>
          <h3>Borrar el documento</h3>
          <p>
            Se borran el original y todo lo que generaron sus fases. La trazabilidad registrada en
            Neo4j se conserva.
          </p>
        </div>
        <button
          ref={boton}
          type="button"
          className="boton boton--peligro"
          disabled={procesando}
          onClick={() => setConfirmando(true)}
        >
          Borrar documento
        </button>
      </div>
    )
  }

  return (
    <section className="confirmacion" aria-labelledby="titulo-confirmar-borrado">
      <h3 id="titulo-confirmar-borrado" ref={titulo} tabIndex={-1}>
        ¿Borrar {documento.nombre}?
      </h3>
      <p>
        Se borrarán el documento original, sus requisitos, su arquitectura
        {espacio && espacio.generaciones > 0 && ` y ${textoGeneraciones(espacio.generaciones)}`}
        {espacio && ` (${formatearTamano(espacio.bytes)})`}. No se puede deshacer. La trazabilidad
        registrada en Neo4j se conserva.
      </p>
      <div className="confirmacion__acciones">
        <button
          type="button"
          className="boton boton--peligro-fuerte"
          disabled={borrando || procesando}
          onClick={() => void borrar()}
        >
          {borrando ? 'Borrando…' : 'Borrar definitivamente'}
        </button>
        <button type="button" className="boton boton--secundario" onClick={cancelar} disabled={borrando}>
          Cancelar
        </button>
      </div>
      {error && (
        <p className="aviso aviso--error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}

/** Lo que ocupa el documento: se lee al abrirlo, al empezar o terminar una ejecución y cuando se
 * pide releerlo (tras borrar algo, lo que ocupa lo dice el motor). */
function useLecturaEspacio(id: string, version: string): [Lectura, () => void] {
  const [lectura, setLectura] = useState<Lectura>({ tipo: 'cargando' })
  const [lecturas, setLecturas] = useState(0)

  useEffect(() => {
    let vigente = true
    obtenerEspacio(id).then(
      (espacio) => vigente && setLectura({ tipo: 'listo', espacio }),
      () => vigente && setLectura({ tipo: 'error' }),
    )
    return () => {
      vigente = false
    }
  }, [id, version, lecturas])

  return [lectura, () => setLecturas((n) => n + 1)]
}

function textoAnteriores(espacio: EspacioDocumento): string {
  const n = espacio.generaciones_anteriores
  const cuantas = n === 1 ? '1 generación anterior' : `${n} generaciones anteriores`
  return `${cuantas} de los microservicios ${n === 1 ? 'ocupa' : 'ocupan'} ${formatearTamano(espacio.bytes_anteriores)}`
}

function textoBorradas(n: number): string {
  return n === 1 ? 'Se borró 1 generación anterior' : `Se borraron ${n} generaciones anteriores`
}

function textoGeneraciones(n: number): string {
  return n === 1 ? '1 generación de microservicios' : `${n} generaciones de microservicios`
}
