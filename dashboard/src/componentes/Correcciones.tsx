import { useId, useState } from 'react'
import {
  decidirCorreccion,
  mensajeDeError,
  type AccionSobrePropuesta,
  type EstadoPropuesta,
  type PropuestaDeCorreccion,
  type ResultadoCorrecciones,
} from '../api'
import { claseSeveridad } from '../hallazgos'
import { enlace } from '../ruta'
import { TarjetaResultado } from './TarjetaResultado'

interface Props {
  /** Id del documento. */
  documento: string
  resultado: ResultadoCorrecciones
  /** Se aplicó o se descartó algo: cambió lo que hay en disco. */
  onCambio: () => void
}

type Envio = { tipo: 'nada' } | { tipo: 'enviando' } | { tipo: 'error'; mensaje: string }

/**
 * Resultado de la fase 6: lo que propone la IA, con su cambio, para aplicarlo o descartarlo.
 * Mensajes, explicaciones y diffs son texto de las herramientas y del LLM (React lo escapa).
 */
export function Correcciones({ documento, resultado, onCambio }: Props) {
  const [propuestas, setPropuestas] = useState(resultado.propuestas)
  const [envio, setEnvio] = useState<Envio>({ tipo: 'nada' })
  const porRevisar = propuestas.filter((p) => p.estado === 'lista').length

  async function decidir(numero: number, accion: AccionSobrePropuesta) {
    setEnvio({ tipo: 'enviando' })
    try {
      setPropuestas((await decidirCorreccion(documento, numero, accion)).propuestas)
      setEnvio({ tipo: 'nada' })
      onCambio()
    } catch (error) {
      setEnvio({ tipo: 'error', mensaje: mensajeDeError(error, 'No se pudo guardar la decisión') })
    }
  }

  return (
    <TarjetaResultado
      id="correcciones"
      idTitulo="titulo-correcciones"
      titulo="Correcciones propuestas"
      incrustado
      insignia={
        porRevisar > 0 ? <span className="estado estado--aviso">{porRevisar} por revisar</span> : null
      }
    >
      {propuestas.length === 0 && <p className="vacio">No había hallazgos que corregir.</p>}
      {envio.tipo === 'error' && (
        <p className="aviso aviso--error" role="alert">
          {envio.mensaje}
        </p>
      )}
      {propuestas.some((p) => p.estado === 'aplicada') && (
        <p className="aviso">
          El código cambió, así que el resultado del Gate 1 ya no vale.{' '}
          <a href={enlace({ pagina: 'documento', id: documento, fase: 4 })}>
            Volver a pasar el Gate 1
          </a>
        </p>
      )}
      <ul className="propuestas">
        {propuestas.map((propuesta) => (
          <Propuesta
            key={propuesta.id}
            propuesta={propuesta}
            ocupado={envio.tipo === 'enviando'}
            onDecidir={(accion) => void decidir(propuesta.id, accion)}
          />
        ))}
      </ul>
    </TarjetaResultado>
  )
}

const ESTADOS: Record<EstadoPropuesta, { texto: string; clase: string }> = {
  lista: { texto: 'Compila y pasa las pruebas', clase: 'estado--ok' },
  aplicada: { texto: 'Aplicada', clase: 'estado--ok' },
  descartada: { texto: 'Descartada', clase: '' },
  manual: { texto: 'Revisión manual', clase: '' },
}

function Propuesta({
  propuesta,
  ocupado,
  onDecidir,
}: {
  propuesta: PropuestaDeCorreccion
  ocupado: boolean
  onDecidir: (accion: AccionSobrePropuesta) => void
}) {
  const idArchivo = useId()
  const { texto, clase } = ESTADOS[propuesta.estado]
  return (
    <li className={`propuesta propuesta--${propuesta.estado}`} aria-labelledby={idArchivo}>
      <div className="propuesta__cabecera">
        <span className={`estado estado--fila ${claseSeveridad(propuesta.severidad)}`}>
          {propuesta.severidad}
        </span>
        <code id={idArchivo}>{propuesta.archivo ?? propuesta.servicio}</code>
        <span className={`estado estado--fila ${clase}`}>{texto}</span>
      </div>
      <ul className="propuesta__hallazgos">
        {propuesta.hallazgos.map((hallazgo, posicion) => (
          <li key={posicion}>{hallazgo}</li>
        ))}
      </ul>
      {propuesta.explicacion && <p className="propuesta__texto">{propuesta.explicacion}</p>}
      {propuesta.motivo && <p className="propuesta__texto">{propuesta.motivo}</p>}
      {propuesta.diff && <Diff texto={propuesta.diff} />}
      {propuesta.estado === 'lista' && (
        <div className="acciones">
          <button type="button" className="boton" disabled={ocupado} onClick={() => onDecidir('aplicar')}>
            Aplicar
          </button>
          <button
            type="button"
            className="boton boton--secundario"
            disabled={ocupado}
            onClick={() => onDecidir('descartar')}
          >
            Descartar
          </button>
        </div>
      )}
    </li>
  )
}

/** Las cabeceras de archivo se omiten: el archivo ya está en el título de la propuesta. */
function Diff({ texto }: { texto: string }) {
  const lineas = texto.split('\n').filter((l) => !l.startsWith('--- ') && !l.startsWith('+++ '))
  return (
    <pre className="diff">
      {lineas.map((linea, posicion) => (
        <span key={posicion} className={`diff__linea ${claseDeLinea(linea)}`}>
          {linea}
        </span>
      ))}
    </pre>
  )
}

function claseDeLinea(linea: string): string {
  if (linea.startsWith('@@')) return 'diff__linea--bloque'
  if (linea.startsWith('+')) return 'diff__linea--mas'
  if (linea.startsWith('-')) return 'diff__linea--menos'
  return ''
}
