import { useId, useState, type ReactNode } from 'react'

interface Props {
  /** Id de la tarjeta, para llevar la vista hasta ella. */
  id?: string
  idTitulo: string
  titulo: string
  /** Lo que acompaña al título: aprobada, «3 de 4 completos»... */
  insignia?: ReactNode
  /**
   * Dentro de la lista de documentos, bajo el título de su fase: sin tarjeta propia, sin título y
   * sin ids, para que el mismo resultado pueda estar también abajo sin repetirlos.
   */
  incrustado?: boolean
  /** Con flecha para recoger o desplegar el contenido. Por defecto, desplegado. */
  plegable?: boolean
  children: ReactNode
}

/** El marco común de los resultados de las fases: una tarjeta, o su contenido dentro de una fase. */
export function TarjetaResultado({
  id,
  idTitulo,
  titulo,
  insignia,
  incrustado = false,
  plegable = false,
  children,
}: Props) {
  const idCuerpo = useId()
  const [recogida, setRecogida] = useState(false)

  if (incrustado) {
    return (
      <div className="detalle-fase" role="region" aria-label={titulo}>
        {insignia && <div className="detalle-fase__insignia">{insignia}</div>}
        {children}
      </div>
    )
  }
  return (
    <section id={id} className="tarjeta" aria-labelledby={idTitulo}>
      <div className="tarjeta__cabecera">
        <h2 id={idTitulo}>{titulo}</h2>
        {insignia}
        {plegable && (
          <button
            type="button"
            className="tarjeta__alternar"
            aria-expanded={!recogida}
            aria-controls={idCuerpo}
            aria-label={
              recogida ? `Desplegar ${titulo.toLowerCase()}` : `Recoger ${titulo.toLowerCase()}`
            }
            onClick={() => setRecogida((previa) => !previa)}
          />
        )}
      </div>
      {plegable ? (
        <div id={idCuerpo} hidden={recogida}>
          {children}
        </div>
      ) : (
        children
      )}
    </section>
  )
}
