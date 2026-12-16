import { useEffect, useState, type ReactNode } from 'react'
import {
  obtenerArquitecturaGuardada,
  obtenerRequisitosGuardados,
  type DocumentoCargado,
  type EstadoDocumento,
} from '../api'
import { ArquitecturaPropuesta } from './ArquitecturaPropuesta'
import { Correcciones } from './Correcciones'
import { Gate1Servicios } from './Gate1Servicios'
import { Gate2Sistema } from './Gate2Sistema'
import { Priorizacion } from './Priorizacion'
import { RequisitosIdentificados } from './RequisitosIdentificados'
import { ServiciosGenerados } from './ServiciosGenerados'
import { SistemaIntegrado } from './SistemaIntegrado'

interface Props {
  documento: DocumentoCargado
  fase: number
  estado: EstadoDocumento
  /** Algo cambió desde el propio resultado: hay que releer el estado del documento. */
  onCambio: () => void
}

/** Todo lo que dejó una fase del documento, sin ejecutarla otra vez: sale de lo guardado en disco. */
export function DetalleFase({ documento, fase, estado, onCambio }: Props) {
  switch (fase) {
    case 1:
      return (
        <Cargado
          cargar={() => obtenerRequisitosGuardados(documento.id)}
          mostrar={(resumen) => (
            <RequisitosIdentificados resumen={resumen} incrustado desdeDisco />
          )}
        />
      )
    case 2:
      return (
        <Cargado
          cargar={() => obtenerArquitecturaGuardada(documento.id)}
          mostrar={(resumen) => <ArquitecturaPropuesta resumen={resumen} incrustado desdeDisco />}
        />
      )
    case 3:
      return estado.servicios ? <ServiciosGenerados resumen={estado.servicios} incrustado /> : null
    case 4:
      return estado.gate1 ? <Gate1Servicios resultado={estado.gate1} incrustado /> : null
    case 5:
      return estado.priorizacion ? (
        <Priorizacion resultado={estado.priorizacion} incrustado />
      ) : null
    case 6:
      return estado.correcciones ? (
        <Correcciones documento={documento.id} resultado={estado.correcciones} onCambio={onCambio} />
      ) : null
    case 7:
      return estado.integracion ? (
        <SistemaIntegrado resultado={estado.integracion} incrustado />
      ) : null
    case 8:
      return estado.gate2 ? <Gate2Sistema resultado={estado.gate2} incrustado /> : null
    default:
      return null
  }
}

type Carga<T> =
  | { tipo: 'cargando' }
  | { tipo: 'listo'; datos: T }
  | { tipo: 'error'; mensaje: string }

function Cargado<T>({
  cargar,
  mostrar,
}: {
  cargar: () => Promise<T>
  mostrar: (datos: T) => ReactNode
}) {
  const [carga, setCarga] = useState<Carga<T>>({ tipo: 'cargando' })

  useEffect(() => {
    let vigente = true
    cargar().then(
      (datos) => vigente && setCarga({ tipo: 'listo', datos }),
      (error: unknown) =>
        vigente &&
        setCarga({
          tipo: 'error',
          mensaje: error instanceof Error ? error.message : 'No se pudo leer el detalle',
        }),
    )
    return () => {
      vigente = false
    }
    // `cargar` es una función nueva en cada render: solo importa al montar.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  if (carga.tipo === 'cargando') return <p className="vacio">Cargando el detalle…</p>
  if (carga.tipo === 'error') {
    return (
      <p className="aviso aviso--error" role="alert">
        {carga.mensaje}
      </p>
    )
  }
  return <>{mostrar(carga.datos)}</>
}
