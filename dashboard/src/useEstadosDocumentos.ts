import { useEffect, useRef, useState } from 'react'
import { obtenerEstadoDocumento, type DocumentoCargado, type EstadoDocumento } from './api'

/** El estado de un documento, o null si el motor respondió con un error. */
export type LecturaEstado = EstadoDocumento | null

interface Leidos {
  version: string
  estados: Map<string, LecturaEstado>
}

/**
 * Qué fases tiene cada documento, leído del disco del motor. Un documento que aún no ha
 * respondido no aparece en el mapa. Mientras `version` no cambie solo se piden los documentos
 * nuevos; al cambiar (una ejecución empieza o termina) se vuelven a leer todos. Quien llama
 * decide cuántos pide: cada documento es una petición.
 */
export function useEstadosDocumentos(
  documentos: DocumentoCargado[],
  version: string,
): Map<string, LecturaEstado> {
  const leidos = useRef<Leidos>({ version, estados: new Map() })
  const [estados, setEstados] = useState<Map<string, LecturaEstado>>(() => new Map())

  useEffect(() => {
    if (leidos.current.version !== version) leidos.current = { version, estados: new Map() }
    const actuales = leidos.current
    const faltan = documentos.filter((documento) => !actuales.estados.has(documento.id))
    if (faltan.length === 0) return
    let vigente = true
    void Promise.all(faltan.map(leer)).then((resultados) => {
      if (!vigente) return
      for (const [id, estado] of resultados) actuales.estados.set(id, estado)
      setEstados(new Map(actuales.estados))
    })
    return () => {
      vigente = false
    }
  }, [documentos, version])

  return estados
}

function leer(documento: DocumentoCargado): Promise<[string, LecturaEstado]> {
  return obtenerEstadoDocumento(documento.id).then(
    (estado): [string, LecturaEstado] => [documento.id, estado],
    (): [string, LecturaEstado] => [documento.id, null],
  )
}
