import { useEffect, useState } from 'react'
import {
  cancelarEjecucion,
  iniciarEjecucion,
  iniciarFase2,
  iniciarFase3,
  iniciarFase4,
  listarDocumentos,
  listarEjecuciones,
  obtenerFases,
  obtenerSalud,
  type DocumentoCargado,
  type Ejecucion,
  type Fase,
  type Salud,
} from './api'
import { Documento } from './paginas/Documento'
import { Documentos } from './paginas/Documentos'
import { Inicio } from './paginas/Inicio'
import { ejecucionARecuperar, finDe, useEventosEjecucion, type EjecucionSeguida } from './progreso'
import { enlace, navegar, useRuta, type Ruta } from './ruta'
import { formatearTamano } from './validacion'

type Conexion = { tipo: 'conectando' } | { tipo: 'conectado'; salud: Salud } | { tipo: 'sin-conexion' }

/** Por qué el motor no pudo lanzar una fase de un documento. */
interface Fallo {
  documento: string
  fase: number
  mensaje: string
}

/** Cómo se lanza cada fase en el motor; la 3 puede reanudar los servicios que faltan. */
const INICIAR = new Map<number, (documento: string, reanudar: boolean) => Promise<Ejecucion>>([
  [1, (documento) => iniciarEjecucion(documento)],
  [2, (documento) => iniciarFase2(documento)],
  [3, (documento, reanudar) => iniciarFase3(documento, reanudar)],
  [4, (documento) => iniciarFase4(documento)],
])

export default function App() {
  const ruta = useRuta()
  const [conexion, setConexion] = useState<Conexion>({ tipo: 'conectando' })
  const [fases, setFases] = useState<Fase[]>([])
  const [documentos, setDocumentos] = useState<DocumentoCargado[]>([])
  // El motor procesa un documento a la vez: el dashboard sigue una sola ejecución.
  const [seguida, setSeguida] = useState<EjecucionSeguida | null>(null)
  const [lanzando, setLanzando] = useState(false)
  const [fallo, setFallo] = useState<Fallo | null>(null)
  // Lo que se dice en la lista de documentos al volver de borrar uno.
  const [avisoBorrado, setAvisoBorrado] = useState<string | null>(null)
  const { eventos, conexion: conexionEventos } = useEventosEjecucion(seguida?.id ?? null)
  const terminada = finDe(eventos) !== null || conexionEventos === 'perdida'
  const ocupado = lanzando || (seguida !== null && !terminada)
  // Cambia cuando una ejecución empieza o termina: las páginas releen lo que dejó en disco.
  const version = `${seguida?.id}:${terminada}`

  async function lanzar(documento: DocumentoCargado, fase: number, reanudar = false) {
    const iniciar = INICIAR.get(fase)
    if (!iniciar) return
    setFallo(null)
    setLanzando(true)
    navegar({ pagina: 'documento', id: documento.id, fase })
    try {
      const ejecucion = await iniciar(documento.id, reanudar)
      setSeguida({ id: ejecucion.id, documento: documento.id, nombreDocumento: documento.nombre, fase })
    } catch (error) {
      const mensaje = error instanceof Error ? error.message : `No se pudo iniciar la fase ${fase}`
      setFallo({ documento: documento.id, fase, mensaje })
    } finally {
      setLanzando(false)
    }
  }

  useEffect(() => {
    let vigente = true
    Promise.all([obtenerSalud(), obtenerFases(), listarDocumentos(), listarEjecuciones()])
      .then(([salud, fasesDelMotor, cargados, ejecuciones]) => {
        if (!vigente) return
        setConexion({ tipo: 'conectado', salud })
        setFases(fasesDelMotor)
        setDocumentos(cargados)
        // Al recargar se vuelve a seguir la última ejecución que recuerda el motor.
        setSeguida(ejecucionARecuperar(ejecuciones))
      })
      .catch(() => {
        if (vigente) setConexion({ tipo: 'sin-conexion' })
      })
    return () => {
      vigente = false
    }
  }, [])

  // Al cambiar de página se empieza por arriba; al cambiar de fase, no.
  const idPagina = ruta.pagina === 'documento' ? ruta.id : ruta.pagina
  useEffect(() => {
    document.scrollingElement?.scrollTo?.({ top: 0 })
  }, [idPagina])
  // El aviso de borrado vale para la visita a la lista que sigue al borrado, no para las demás.
  const [paginaAnterior, setPaginaAnterior] = useState(ruta.pagina)
  if (ruta.pagina !== paginaAnterior) {
    setPaginaAnterior(ruta.pagina)
    if (ruta.pagina !== 'documentos') setAvisoBorrado(null)
  }

  function renombrado(documento: DocumentoCargado) {
    setDocumentos((previos) => previos.map((d) => (d.id === documento.id ? documento : d)))
    setSeguida((actual) =>
      actual?.documento === documento.id ? { ...actual, nombreDocumento: documento.nombre } : actual,
    )
  }

  function borrado(documento: DocumentoCargado, bytesLiberados: number) {
    setDocumentos((previos) => previos.filter((d) => d.id !== documento.id))
    // El motor olvida sus ejecuciones: la actividad no debe enlazar a un documento que ya no está.
    setSeguida((actual) => (actual?.documento === documento.id ? null : actual))
    setAvisoBorrado(
      `Se borró ${documento.nombre} y se liberaron ${formatearTamano(bytesLiberados)}.`,
    )
    navegar({ pagina: 'documentos' })
  }

  function pagina() {
    switch (ruta.pagina) {
      case 'inicio':
        return (
          <Inicio
            documentos={documentos}
            fases={fases}
            seguida={seguida}
            eventos={eventos}
            terminada={terminada}
            ocupado={ocupado}
            version={version}
            onCargado={(documento) => setDocumentos((previos) => [documento, ...previos])}
            onProcesar={(documento) => void lanzar(documento, 1)}
          />
        )
      case 'documentos':
        return <Documentos documentos={documentos} version={version} aviso={avisoBorrado} />
      case 'documento': {
        const documento = documentos.find((d) => d.id === ruta.id)
        if (!documento) return <DocumentoAusente conexion={conexion} />
        return (
          <Documento
            key={documento.id}
            documento={documento}
            fases={fases}
            faseElegida={ruta.fase}
            seguimiento={{ seguida, eventos, conexion: conexionEventos, terminada }}
            ocupado={ocupado}
            fallo={fallo?.documento === documento.id ? fallo : null}
            version={version}
            onLanzar={(fase, reanudar) => void lanzar(documento, fase, reanudar)}
            onCancelar={async () => {
              if (seguida) await cancelarEjecucion(seguida.id)
            }}
            onRenombrado={renombrado}
            onBorrado={(bytes) => borrado(documento, bytes)}
          />
        )
      }
    }
  }

  return (
    <div className="pagina">
      <Cabecera ruta={ruta} conexion={conexion} />
      {conexion.tipo === 'sin-conexion' && (
        <p className="aviso aviso--error" role="alert">
          No se pudo conectar con la API del motor. Levántala desde la carpeta del proyecto con{' '}
          <code>uv run python -m orchestrator.cli api</code>.
        </p>
      )}
      <main>{pagina()}</main>
      <footer className="pie">ESPE, Ingeniería de Software</footer>
    </div>
  )
}

function Cabecera({ ruta, conexion }: { ruta: Ruta; conexion: Conexion }) {
  const actual = (pagina: Ruta['pagina']) =>
    ruta.pagina === pagina || (pagina === 'documentos' && ruta.pagina === 'documento')
  return (
    <header className="cabecera">
      <a className="marca" href={enlace({ pagina: 'inicio' })}>
        <img className="marca__logo" src="/escudo.svg" alt="" width="40" height="40" />
        <span>
          <span className="marca__nombre">Framework de desarrollo seguro</span>
          <span className="marca__lema">Del documento de requisitos a microservicios seguros</span>
        </span>
      </a>
      <nav className="navegacion" aria-label="Secciones">
        <a href={enlace({ pagina: 'inicio' })} aria-current={actual('inicio') ? 'page' : undefined}>
          Inicio
        </a>
        <a
          href={enlace({ pagina: 'documentos' })}
          aria-current={actual('documentos') ? 'page' : undefined}
        >
          Documentos
        </a>
      </nav>
      <EstadoMotor conexion={conexion} />
    </header>
  )
}

function DocumentoAusente({ conexion }: { conexion: Conexion }) {
  if (conexion.tipo === 'conectando') return <p className="vacio">Cargando el documento…</p>
  // Sin motor no se sabe si el documento existe: el aviso de conexión de arriba dice qué hacer.
  if (conexion.tipo === 'sin-conexion') {
    return (
      <section className="tarjeta" aria-labelledby="titulo-ausente">
        <h1 id="titulo-ausente">No se pudo cargar el documento</h1>
        <p className="tarjeta__intro">
          Cuando la API del motor vuelva a responder, recarga esta página.
        </p>
      </section>
    )
  }
  return (
    <section className="tarjeta" aria-labelledby="titulo-ausente">
      <h1 id="titulo-ausente">No encontramos ese documento</h1>
      <p className="tarjeta__intro">
        El enlace apunta a un documento que el motor no tiene cargado.{' '}
        <a href={enlace({ pagina: 'documentos' })}>Ver todos los documentos</a>
      </p>
    </section>
  )
}

function EstadoMotor({ conexion }: { conexion: Conexion }) {
  switch (conexion.tipo) {
    case 'conectando':
      return <span className="estado estado--motor">Conectando…</span>
    case 'conectado':
      return <span className="estado estado--motor estado--ok">Motor v{conexion.salud.version}</span>
    case 'sin-conexion':
      return <span className="estado estado--motor estado--error">Motor sin conexión</span>
  }
}
