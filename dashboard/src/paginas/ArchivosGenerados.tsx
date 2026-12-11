import { useEffect, useState } from 'react'
import { Button } from 'primereact/button'
import { Column } from 'primereact/column'
import { ConfirmDialog } from 'primereact/confirmdialog'
import { DataTable } from 'primereact/datatable'
import { Dialog } from 'primereact/dialog'
import { ContenidoVistaArchivo } from './ContenidoVistaArchivo'
import {
  descargarArchivoGenerado, eliminarArchivoGenerado, listarArchivosGenerados,
  visualizarArchivoGenerado, type ArchivoGenerado, type DocumentoCargado, type VistaArchivo,
} from '../api'

interface Props {
  documentos: DocumentoCargado[]
  version: string
  cargando: boolean
}

const tipos: ReadonlyArray<readonly [string, string]> = [
  ['.modelo_requisitos.json', 'Modelo de requisitos'],
  ['.arquitectura.json', 'Arquitectura'],
  ['.intentos.json', 'Registro de intentos'],
  ['.adr', 'Carpeta de ADR'],
  ['.arquitectura.md', 'Diagrama C4'],
]

export function ArchivosGenerados({ documentos, version, cargando }: Props) {
  const [seleccion, setSeleccion] = useState('')
  const id = documentos.find((documento) => documento.id === seleccion)?.id ?? documentos[0]?.id

  return (
    <section className="tarjeta" aria-labelledby="titulo-archivos">
      <h1 id="titulo-archivos">Repositorio de archivos</h1>
      {id ? (
        <>
          <div className="flex align-items-center flex-wrap gap-2 my-3">
            <label htmlFor="documento-archivos">Documento</label>
            <select id="documento-archivos" className="p-inputtext" value={id}
              onChange={(evento) => setSeleccion(evento.currentTarget.value)}>
              {documentos.map((documento) => (
                <option key={documento.id} value={documento.id}>{documento.nombre}</option>
              ))}
            </select>
          </div>
          <Inventario key={id} id={id} version={version} />
        </>
      ) : (
        <p className="vacio">{cargando ? 'Cargando documentos…' : 'No hay documentos para consultar.'}</p>
      )}
    </section>
  )
}

function nombre(archivo: ArchivoGenerado) {
  return archivo.ruta.split('/').at(-1) ?? archivo.ruta
}

function Inventario({ id, version }: { id: string; version: string }) {
  const [niveles, setNiveles] = useState<ArchivoGenerado[]>([])
  const carpeta = niveles.at(-1)?.ruta
  const consultaActual = JSON.stringify([version, carpeta])
  const [resultado, setResultado] = useState<{
    consulta: string; archivos?: ArchivoGenerado[]; error?: string
  } | null>(null)
  const actual = resultado?.consulta === consultaActual ? resultado : null
  const [aviso, setAviso] = useState('')
  const [fallo, setFallo] = useState('')
  const [confirmacion, setConfirmacion] = useState<ArchivoGenerado | null>(null)
  const [vista, setVista] = useState<ArchivoGenerado | null>(null)
  const [ocupado, setOcupado] = useState(false)
  useEffect(() => {
    const consulta = new AbortController()
    listarArchivosGenerados(id, consulta.signal, carpeta)
      .then((archivos) => {
        if (!consulta.signal.aborted) setResultado({ consulta: consultaActual, archivos })
      })
      .catch((error: unknown) => {
        if (!consulta.signal.aborted) setResultado({
          consulta: consultaActual,
          error: error instanceof Error ? error.message : 'No se pudieron consultar los archivos.',
        })
      })
    return () => consulta.abort()
  }, [id, carpeta, consultaActual])

  function navegar(nuevoNivel: ArchivoGenerado[]) {
    setAviso('')
    setFallo('')
    setNiveles(nuevoNivel)
  }

  function abrirCarpeta(archivo: ArchivoGenerado) {
    navegar([...niveles, archivo])
  }

  async function actuar(accion: 'descargar' | 'eliminar', archivo: ArchivoGenerado) {
    setOcupado(true)
    setAviso('')
    setFallo('')
    try {
      if (accion === 'eliminar') {
        await eliminarArchivoGenerado(id, archivo.ruta)
        setResultado((previo) => previo?.consulta === consultaActual && previo.archivos
          ? { ...previo, archivos: previo.archivos.filter((actual) => actual.ruta !== archivo.ruta) }
          : previo)
        setAviso(archivo.carpeta ? 'Carpeta eliminada.' : 'Archivo eliminado.')
      } else {
        const contenido = await descargarArchivoGenerado(id, archivo.ruta)
        const url = URL.createObjectURL(contenido)
        const enlace = document.createElement('a')
        enlace.href = url
        enlace.download = nombre(archivo) + (archivo.carpeta ? '.zip' : '')
        enlace.click()
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
    } catch (error) {
      setFallo(error instanceof Error ? error.message : `No se pudo ${accion} el archivo.`)
    } finally {
      setOcupado(false)
    }
  }

  return (<>
    {niveles.length > 0 && (
      <nav aria-label="Ruta de carpetas" className="flex gap-2 flex-wrap align-items-center mb-3">
        <Button type="button" text icon="pi pi-arrow-up" label="Subir un nivel"
          disabled={ocupado} onClick={() => navegar(niveles.slice(0, -1))} />
        <Button type="button" text label="Archivos del documento" disabled={ocupado} onClick={() => navegar([])} />
        {niveles.map((nivel, pos) => (
          <span key={nivel.ruta} className="flex gap-2 align-items-center">
            <span aria-hidden="true">/</span>
            {pos === niveles.length - 1
              ? <code aria-current="page">{nombre(nivel)}</code>
              : <Button type="button" text label={nombre(nivel)} disabled={ocupado}
                onClick={() => navegar(niveles.slice(0, pos + 1))} />}
          </span>
        ))}
      </nav>
    )}
    {actual?.error && <p role="alert" className="aviso aviso--error">{actual.error}</p>}
    {!actual && <p className="vacio" role="status">Cargando archivos…</p>}
    {aviso && <p role="status" className="aviso aviso--ok">{aviso}</p>}
    {fallo && <p role="alert" className="aviso aviso--error">{fallo}</p>}
    {vista && <VistaPrevia id={id} archivo={vista} onCerrar={() => setVista(null)} />}
    {confirmacion && (
      <ConfirmDialog visible header="Confirmar eliminación"
        message={`¿Eliminar ${confirmacion.ruta}${confirmacion.carpeta ? ' y todo su contenido' : ''}?`}
        rejectLabel="Cancelar" acceptLabel="Eliminar" defaultFocus="reject"
        acceptClassName="p-button-danger"
        onHide={() => setConfirmacion(null)}
        accept={() => void actuar('eliminar', confirmacion)} />
    )}
    {actual?.archivos && <DataTable value={actual.archivos} className="sakai-documentos" dataKey="ruta" size="small" stripedRows
      cellMemo={false}
      emptyMessage={carpeta ? 'Esta carpeta está vacía.' : 'Este documento todavía no tiene archivos generados.'}
      pt={{ table: { 'aria-label': 'Archivos del documento' } }}>
      <Column field="fase" header="Fase" />
      <Column header={carpeta ? 'Nombre' : 'Guardado en'} body={(archivo: ArchivoGenerado) => {
        const etiqueta = carpeta ? nombre(archivo) : archivo.ruta
        return archivo.carpeta
          ? <button type="button" className="enlace-carpeta" disabled={ocupado} onClick={() => abrirCarpeta(archivo)}>
              <i className="pi pi-folder" aria-hidden="true" /> <code>{etiqueta}/</code>
            </button>
          : <code>{etiqueta}</code>
      }} />
      <Column header="Tipo" body={(archivo: ArchivoGenerado) =>
        tipos.find(([sufijo]) => archivo.ruta.endsWith(sufijo))?.[1] ??
        (archivo.carpeta ? 'Carpeta' : 'Archivo')} />
      <Column header="Acciones" body={(archivo: ArchivoGenerado) => (
        <div className="flex gap-2">
          <Button type="button" icon="pi pi-download" text disabled={ocupado}
            aria-label={`Descargar ${archivo.ruta}`} title={archivo.carpeta ? 'Descargar ZIP' : 'Descargar'}
            onClick={() => void actuar('descargar', archivo)} />
          <Button type="button" icon="pi pi-trash" severity="danger" text disabled={ocupado}
            aria-label={`Eliminar ${archivo.ruta}`} title="Eliminar" onClick={() => setConfirmacion(archivo)} />
          <Button type="button" icon={archivo.carpeta ? 'pi pi-folder-open' : 'pi pi-eye'} text disabled={ocupado}
            aria-label={`${archivo.carpeta ? 'Abrir carpeta' : 'Visualizar'} ${archivo.ruta}`}
            title={archivo.carpeta ? 'Abrir carpeta' : 'Visualizar'}
            onClick={() => { if (archivo.carpeta) abrirCarpeta(archivo); else setVista(archivo) }} />
        </div>
      )} />
    </DataTable>}
  </>)
}

function VistaPrevia({
  id, archivo, onCerrar,
}: { id: string; archivo: ArchivoGenerado; onCerrar: () => void }) {
  const [resultado, setResultado] = useState<VistaArchivo | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const consulta = new AbortController()
    visualizarArchivoGenerado(id, archivo.ruta, consulta.signal)
      .then((valor) => { if (!consulta.signal.aborted) setResultado(valor) })
      .catch((fallo: unknown) => {
        if (!consulta.signal.aborted) {
          setError(fallo instanceof Error ? fallo.message : 'No se pudo abrir la vista previa.')
        }
      })
    return () => consulta.abort()
  }, [id, archivo.ruta])

  return (
    <Dialog visible modal header="Visualizar archivo" onHide={onCerrar} className="vista-archivo">
      <p><code>{archivo.ruta}{archivo.carpeta ? '/' : ''}</code></p>
      {error && <p role="alert" className="aviso aviso--error">{error}</p>}
      {!error && !resultado && <p role="status">Cargando vista previa…</p>}
      {resultado?.tipo === 'imagen' && resultado.imagen && (
        <img className="vista-archivo__imagen" src={resultado.imagen} alt={nombre(archivo)} />
      )}
      {resultado?.tipo === 'texto' && (
        resultado.texto
          ? <ContenidoVistaArchivo ruta={archivo.ruta} texto={resultado.texto} />
          : <p>El archivo está vacío.</p>
      )}
      {resultado?.tipo === 'carpeta' && (
        resultado.entradas.length > 0
          ? <ul aria-label="Contenido de la carpeta">{resultado.entradas.map((nombre) => <li key={nombre}><code>{nombre}</code></li>)}</ul>
          : <p>La carpeta no tiene entradas visibles.</p>
      )}
      {resultado?.tipo === 'sin_vista' && <p>Para consultar este formato, usa la opción Descargar.</p>}
      {resultado?.truncado && <p className="aviso">Vista parcial. Descarga el elemento para ver todo su contenido.</p>}
    </Dialog>
  )
}
