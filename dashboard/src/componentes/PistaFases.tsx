import { useEffect, useRef } from 'react'
import type { EstadoDocumento, Fase } from '../api'
import { situacionDeFase } from '../estadoDocumento'
import type { EstadoFase } from '../progreso'
import { enlace } from '../ruta'

/** Nombres cortos para que las 11 fases quepan en una fila; el completo va en el panel. */
const NOMBRE_CORTO: Record<number, string> = {
  1: 'Requisitos',
  2: 'Arquitectura',
  3: 'Microservicios',
  4: 'Gate 1',
  5: 'Priorizar',
  6: 'Corregir',
  7: 'Integración',
  8: 'Gate 2',
  9: 'Pruebas',
  10: 'Contenedores',
  11: 'DAST y Gate 3',
}

interface Props {
  idDocumento: string
  nombreDocumento: string
  fases: Fase[]
  estado: EstadoDocumento | undefined
  /** Lo que llega en vivo de la ejecución de este documento, por fase. */
  vivo: Map<number, EstadoFase>
  activa: number
}

/** El recorrido del documento por el pipeline: cada fase es un enlace a su panel. */
export function PistaFases({ idDocumento, nombreDocumento, fases, estado, vivo, activa }: Props) {
  const actual = useRef<HTMLAnchorElement>(null)

  // En pantallas estrechas la pista se desplaza: la fase abierta queda a la vista.
  useEffect(() => {
    actual.current?.scrollIntoView?.({ block: 'nearest', inline: 'center' })
  }, [activa])

  return (
    <nav className="pista" aria-label={`Fases de ${nombreDocumento}`}>
      <ol className="pista__lista">
        {fases.map((fase) => {
          const situacion = situacionDeFase(fase.numero, estado, vivo.get(fase.numero))
          const esActiva = fase.numero === activa
          const progreso = situacion.clave === 'en_curso' ? vivo.get(fase.numero)?.progreso : null
          const corto = NOMBRE_CORTO[fase.numero] ?? fase.nombre
          return (
            <li
              key={fase.numero}
              className={`pista__paso pista__paso--${situacion.clave}${fase.es_gate ? ' pista__paso--gate' : ''}`}
            >
              <a
                ref={esActiva ? actual : undefined}
                className="pista__enlace"
                href={enlace({ pagina: 'documento', id: idDocumento, fase: fase.numero })}
                aria-current={esActiva ? 'page' : undefined}
                aria-label={`Fase ${fase.numero}: ${nombreCompleto(corto, fase.nombre)}. ${situacion.texto}`}
                title={fase.nombre}
              >
                <span className="pista__marca" aria-hidden="true">
                  {situacion.clave === 'hecha' ? <Visto /> : fase.numero}
                </span>
                <span className="pista__nombre" aria-hidden="true">
                  {corto}
                </span>
                <span className="pista__estado" aria-hidden="true">
                  {progreso != null ? `${Math.round(progreso * 100)} %` : situacion.texto}
                </span>
              </a>
            </li>
          )
        })}
      </ol>
    </nav>
  )
}

/** El nombre visible va primero: quien usa control por voz dice lo que ve en la pista. */
function nombreCompleto(corto: string, nombre: string): string {
  return corto === nombre ? nombre : `${corto} (${nombre})`
}

function Visto() {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14">
      <path d="m3.5 8.5 3 3 6-7" fill="none" stroke="currentColor" strokeWidth="2" />
    </svg>
  )
}
