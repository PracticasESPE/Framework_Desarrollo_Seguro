import type { EventoEjecucion, Fase } from '../api'
import { finDe, type EjecucionSeguida } from '../progreso'
import { enlace } from '../ruta'

const TEXTO_FIN = {
  completada: 'terminó bien',
  fallida: 'falló',
  cancelada: 'se canceló',
  // Sin evento «fin»: se perdió la conexión con el motor antes de saber cómo terminó.
  en_curso: 'dejó de llegar al dashboard porque se perdió la conexión',
}

interface Props {
  seguida: EjecucionSeguida | null
  eventos: EventoEjecucion[]
  terminada: boolean
  fases: Fase[]
}

/** Qué está haciendo el motor ahora: procesa un documento a la vez. */
export function ActividadMotor({ seguida, eventos, terminada, fases }: Props) {
  const nombreFase = (numero: number) => fases.find((f) => f.numero === numero)?.nombre ?? ''

  return (
    <section className="tarjeta actividad" aria-labelledby="titulo-actividad">
      <h2 id="titulo-actividad">Actividad del motor</h2>
      {seguida && !terminada ? (
        <>
          <p className="actividad__estado actividad__estado--ocupado">Procesando</p>
          <p>
            <strong>{seguida.nombreDocumento}</strong>
            <span className="actividad__fase">
              Fase {seguida.fase}: {nombreFase(seguida.fase)}
            </span>
          </p>
          <progress
            className="progreso__barra"
            max={100}
            value={Math.round(progresoDe(eventos) * 100)}
            aria-label="Progreso de la ejecución en curso"
          />
          <a href={enlaceDe(seguida)}>Ver el progreso</a>
        </>
      ) : (
        <>
          <p className="actividad__estado">Libre</p>
          {seguida ? (
            <p className="tarjeta__intro">
              Lo último: la fase {seguida.fase} de <strong>{seguida.nombreDocumento}</strong>{' '}
              {TEXTO_FIN[finDe(eventos)?.estado ?? 'en_curso']}.{' '}
              <a href={enlaceDe(seguida)}>Abrir el documento</a>
            </p>
          ) : (
            <p className="tarjeta__intro">
              Sube un documento o abre uno reciente para seguir con su pipeline.
            </p>
          )}
        </>
      )}
    </section>
  )
}

function enlaceDe(seguida: EjecucionSeguida): string {
  return enlace({ pagina: 'documento', id: seguida.documento, fase: seguida.fase })
}

function progresoDe(eventos: EventoEjecucion[]): number {
  return eventos.findLast((evento) => evento.progreso !== null)?.progreso ?? 0
}
