import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { mensajeDeError, renombrarDocumento, type DocumentoCargado } from '../api'

interface Props {
  documento: DocumentoCargado
  idTitulo: string
  onRenombrado: (documento: DocumentoCargado) => void
}

type Edicion =
  | { tipo: 'viendo' }
  | { tipo: 'editando'; error: string | null }
  | { tipo: 'guardando' }

/** El nombre del documento como título de su página, con la opción de cambiarlo ahí mismo. */
export function NombreDocumento({ documento, idTitulo, onRenombrado }: Props) {
  const [edicion, setEdicion] = useState<Edicion>({ tipo: 'viendo' })
  const [nombre, setNombre] = useState(documento.nombre)
  const campo = useRef<HTMLInputElement>(null)
  const boton = useRef<HTMLButtonElement>(null)
  const devolverFoco = useRef(false)
  const idCampo = useId()
  const idError = useId()
  const editando = edicion.tipo !== 'viendo'
  // Mientras se guarda no se cancela: el nombre cambiaría igual al responder el motor.
  const guardando = edicion.tipo === 'guardando'

  useEffect(() => {
    if (editando) {
      // Queda seleccionado el nombre sin la extensión, que es lo que se suele cambiar.
      const punto = documento.nombre.lastIndexOf('.')
      campo.current?.focus()
      campo.current?.setSelectionRange(0, punto > 0 ? punto : documento.nombre.length)
    } else if (devolverFoco.current) {
      devolverFoco.current = false
      boton.current?.focus()
    }
  }, [editando, documento.nombre])

  function abrir() {
    setNombre(documento.nombre)
    setEdicion({ tipo: 'editando', error: null })
  }

  function cerrar() {
    devolverFoco.current = true
    setEdicion({ tipo: 'viendo' })
  }

  async function guardar(evento: FormEvent) {
    evento.preventDefault()
    const limpio = nombre.trim()
    if (!limpio) return setEdicion({ tipo: 'editando', error: 'Escribe un nombre para el documento' })
    if (limpio === documento.nombre) return cerrar()
    setEdicion({ tipo: 'guardando' })
    try {
      onRenombrado(await renombrarDocumento(documento.id, limpio))
      cerrar()
    } catch (error) {
      setEdicion({ tipo: 'editando', error: mensajeDeError(error, 'No se pudo cambiar el nombre') })
    }
  }

  function alPulsarTecla(evento: KeyboardEvent<HTMLFormElement>) {
    if (evento.key === 'Escape' && !guardando) cerrar()
  }

  const error = edicion.tipo === 'editando' ? edicion.error : null
  return (
    <>
      {/* El título sigue existiendo al editar: es el nombre de la página para los lectores. */}
      <div className={editando ? 'oculto' : 'documento__nombre'}>
        <h1 id={idTitulo}>{documento.nombre}</h1>
        {!editando && (
          <button ref={boton} type="button" className="boton boton--texto" onClick={abrir}>
            Cambiar nombre
          </button>
        )}
      </div>
      {editando && (
        <form
          className="renombrar"
          onSubmit={(evento) => void guardar(evento)}
          onKeyDown={alPulsarTecla}
          noValidate
        >
          <label className="renombrar__etiqueta" htmlFor={idCampo}>
            Nombre del documento
          </label>
          <div className="renombrar__fila">
            <input
              ref={campo}
              id={idCampo}
              className="campo"
              type="text"
              value={nombre}
              maxLength={255}
              autoComplete="off"
              spellCheck={false}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? idError : undefined}
              // readOnly y no disabled: un campo deshabilitado pierde el foco mientras se guarda.
              readOnly={guardando}
              onChange={(evento) => setNombre(evento.target.value)}
            />
            <button type="submit" className="boton" disabled={guardando}>
              {guardando ? 'Guardando…' : 'Guardar el nombre'}
            </button>
            <button
              type="button"
              className="boton boton--secundario"
              onClick={cerrar}
              disabled={guardando}
            >
              Cancelar
            </button>
          </div>
          {error && (
            <p id={idError} className="renombrar__error" role="alert">
              {error}
            </p>
          )}
        </form>
      )}
    </>
  )
}
