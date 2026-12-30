import { useEffect, useState } from 'react'
import {
  descargarInforme,
  generarInforme,
  mensajeDeError,
  obtenerInforme,
  type FormatoInforme,
  type InformeEvidencia,
} from '../api'
import { formatearFecha } from '../formato'

interface Props {
  id: string
  /** El motor está procesando el documento: el informe mezclaría datos de antes y de después. */
  procesando: boolean
  /** Cambia al terminar una fase: el informe puede haber quedado desactualizado. */
  version: string
}

const ARCHIVOS: Record<FormatoInforme, { nombre: string; etiqueta: string }> = {
  html: { nombre: 'informe_evidencia.html', etiqueta: 'Descargar HTML' },
  pdf: { nombre: 'informe_evidencia.pdf', etiqueta: 'Descargar PDF' },
  json: { nombre: 'metricas.json', etiqueta: 'Descargar métricas (JSON)' },
}

/** El cierre del recorrido: gates, métricas y matriz de trazabilidad, con su descarga. */
export function InformeDocumento({ id, procesando, version }: Props) {
  const [informe, setInforme] = useState<InformeEvidencia | null>(null)
  const [ocupado, setOcupado] = useState<'generar' | FormatoInforme | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let vigente = true
    obtenerInforme(id).then(
      (leido) => vigente && setInforme(leido),
      (fallo: unknown) => vigente && setError(mensajeDeError(fallo, 'No se pudo leer el informe')),
    )
    return () => {
      vigente = false
    }
  }, [id, version])

  async function hacer(tarea: 'generar' | FormatoInforme) {
    setError(null)
    setOcupado(tarea)
    try {
      if (tarea === 'generar') setInforme(await generarInforme(id))
      else guardar(await descargarInforme(id, tarea), ARCHIVOS[tarea].nombre)
    } catch (fallo) {
      setError(
        mensajeDeError(
          fallo,
          tarea === 'generar' ? 'No se pudo generar el informe' : 'No se pudo descargar el informe',
        ),
      )
    } finally {
      setOcupado(null)
    }
  }

  return (
    <section className="tarjeta" aria-labelledby="titulo-informe">
      <div className="tarjeta__cabecera">
        <h2 id="titulo-informe">Informe de evidencia</h2>
        {informe && !informe.vigente && (
          <span className="estado estado--aviso">Desactualizado</span>
        )}
      </div>
      <p className="tarjeta__intro">
        {informe
          ? `Generado: ${formatearFecha(informe.fecha)}`
          : 'Reúne el resultado de los gates, las métricas y qué requisitos cumple el código. No usa el LLM.'}
        {informe && !informe.vigente && ' · Una fase cambió algo después: vuelve a generarlo.'}
      </p>
      {informe && <Contenido informe={informe} />}
      <div className="confirmacion__acciones">
        <button
          type="button"
          className={informe ? 'boton boton--secundario' : 'boton'}
          disabled={procesando || ocupado !== null}
          onClick={() => void hacer('generar')}
        >
          {ocupado === 'generar' ? 'Generando…' : informe ? 'Volver a generar' : 'Generar informe'}
        </button>
        {informe?.formatos.map((formato) => (
          <button
            key={formato}
            type="button"
            className="boton boton--secundario"
            disabled={ocupado !== null}
            onClick={() => void hacer(formato)}
          >
            {ocupado === formato ? 'Descargando…' : ARCHIVOS[formato].etiqueta}
          </button>
        ))}
      </div>
      {error && (
        <p className="aviso aviso--error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}

function Contenido({ informe }: { informe: InformeEvidencia }) {
  const { seguridad, calidad, arquitectura, eficiencia } = informe.metricas
  return (
    <>
      {informe.avisos.map((aviso) => (
        <p key={aviso} className="aviso">
          {aviso}
        </p>
      ))}
      <dl className="cifras">
        {seguridad.gates.map((gate) => (
          <div key={gate.gate}>
            <dt>Gate {gate.gate}</dt>
            <dd>{gate.aprobado ? 'Aprobado' : 'Rechazado'}</dd>
          </div>
        ))}
        <Cifra
          nombre="Entidades con lógica"
          valor={`${calidad.entidades_con_logica} de ${calidad.entidades}`}
        />
        <Cifra
          nombre="Pruebas en verde"
          valor={
            calidad.pruebas === null
              ? null
              : `${calidad.pruebas - (calidad.pruebas_fallidas ?? 0)} de ${calidad.pruebas}`
          }
        />
        <Cifra
          nombre="Requisitos trazados"
          valor={
            arquitectura.requisitos_trazados_pct === null
              ? null
              : `${arquitectura.requisitos_trazados_pct.toLocaleString('es-EC')} %`
          }
        />
        <Cifra
          nombre="Tokens del LLM"
          valor={eficiencia.tokens === null ? null : eficiencia.tokens.toLocaleString('es-EC')}
        />
      </dl>
      {informe.matriz && <Matriz matriz={informe.matriz} />}
    </>
  )
}

function Cifra({ nombre, valor }: { nombre: string; valor: string | null }) {
  return (
    <div>
      <dt>{nombre}</dt>
      <dd>{valor ?? 'Sin datos'}</dd>
    </div>
  )
}

function Matriz({ matriz }: { matriz: NonNullable<InformeEvidencia['matriz']> }) {
  return (
    <details>
      <summary>Matriz de trazabilidad: {matriz.filas.length} requisitos</summary>
      <ul>
        {Object.entries(matriz.por_cobertura)
          .filter(([, total]) => total > 0)
          .map(([cobertura, total]) => (
            <li key={cobertura}>
              <strong>
                {total} {cobertura}
              </strong>
              : {matriz.explicacion[cobertura]}
            </li>
          ))}
      </ul>
      <div className="tabla-contenedor">
        <table className="tabla tabla--requisitos">
          <caption className="oculto">Matriz de trazabilidad</caption>
          <thead>
            <tr>
              <th scope="col">Id</th>
              <th scope="col">Cobertura</th>
              <th scope="col">Requisito</th>
              <th scope="col">Decisión</th>
              <th scope="col">Servicio</th>
              <th scope="col">Archivos</th>
            </tr>
          </thead>
          <tbody>
            {matriz.filas.map((fila) => (
              <tr key={fila.id}>
                <th scope="row" className="tabla__nombre">
                  {fila.id}
                </th>
                <td>{fila.cobertura}</td>
                <td className="tabla__texto tabla__requisito">{fila.texto}</td>
                <td>{fila.decisiones.join(', ') || '—'}</td>
                <td>{fila.servicios.join(', ') || '—'}</td>
                <td>{fila.archivos.map((a) => a.split('/').pop()).join(', ') || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}

function guardar(contenido: Blob, nombre: string) {
  const url = URL.createObjectURL(contenido)
  const enlace = document.createElement('a')
  enlace.href = url
  enlace.download = nombre
  enlace.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
