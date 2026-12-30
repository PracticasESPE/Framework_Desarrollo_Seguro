// Cliente de la API del motor (orchestrator/api.py). Rutas relativas: el dashboard se sirve desde
// la misma API y en desarrollo Vite las reenvía (vite.config.ts).

export interface Salud {
  estado: string
  version: string
}

export interface Fase {
  numero: number
  nombre: string
  es_gate: boolean
  /** False si esta instalación no puede ejecutarla (el Gate 1 dentro del contenedor). */
  disponible_aqui?: boolean
}

export type Formato = 'pdf' | 'docx' | 'txt' | 'md'

export interface DocumentoCargado {
  id: string
  nombre: string
  formato: Formato
  tamano: number
  sha256: string
  fecha: string
}

export class ErrorApi extends Error {}

async function leer<T>(respuesta: Response): Promise<T> {
  await comprobarRespuesta(respuesta)
  return (await respuesta.json()) as T
}

async function comprobarRespuesta(respuesta: Response): Promise<void> {
  if (!respuesta.ok) {
    if (respuesta.status === 401) window.dispatchEvent(new Event('sesion-vencida'))
    throw new ErrorApi(await motivo(respuesta))
  }
}

export interface OpcionMenu {
  codigo: string
  titulo: string
  url: string | null
  hijos: OpcionMenu[]
}

export interface Sesion {
  usuario: string
  roles: string[]
  menu: OpcionMenu[]
}

export async function obtenerSesion(): Promise<Sesion | null> {
  const respuesta = await fetch('/acceso/sesion')
  return respuesta.status === 401 ? null : leer<Sesion>(respuesta)
}

/**
 * Un EventSource que recibe un 401 solo se cierra, sin decir por qué. Esta comprobación distingue
 * una sesión vencida de una caída del motor: si venció, avisa para volver al inicio de sesión.
 */
export async function avisarSiLaSesionVencio(): Promise<void> {
  try {
    if ((await obtenerSesion()) === null) window.dispatchEvent(new Event('sesion-vencida'))
  } catch {
    // Sin respuesta del motor: es una caída, no una sesión vencida.
  }
}

export async function iniciarSesion(usuario: string, clave: string): Promise<Sesion> {
  const respuesta = await fetch('/acceso/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ usuario, clave }),
  })
  if (!respuesta.ok) throw new ErrorApi(await motivo(respuesta))
  return (await respuesta.json()) as Sesion
}

export async function cerrarSesion(): Promise<void> {
  const respuesta = await fetch('/acceso/logout', { method: 'POST' })
  if (!respuesta.ok) throw new ErrorApi(await motivo(respuesta))
}

async function motivo(respuesta: Response): Promise<string> {
  try {
    const cuerpo = (await respuesta.json()) as { detail?: unknown }
    if (typeof cuerpo.detail === 'string') return cuerpo.detail
  } catch {
    // La respuesta no es JSON: se usa el mensaje genérico.
  }
  return `La API respondió con el código ${respuesta.status}`
}

export async function obtenerSalud(): Promise<Salud> {
  return leer<Salud>(await fetch('/salud'))
}

export async function obtenerFases(): Promise<Fase[]> {
  return leer<Fase[]>(await fetch('/fases'))
}

export async function listarDocumentos(): Promise<DocumentoCargado[]> {
  return leer<DocumentoCargado[]>(await fetch('/documentos'))
}

export interface ArchivoGenerado {
  ruta: string
  fase: number
  carpeta: boolean
}

export async function listarArchivosGenerados(
  id: string, signal: AbortSignal, carpeta?: string,
): Promise<ArchivoGenerado[]> {
  const consulta = carpeta ? `?${new URLSearchParams({ carpeta }).toString()}` : ''
  return leer<ArchivoGenerado[]>(await fetch(`/documentos/${encodeURIComponent(id)}/archivos${consulta}`, { signal }))
}

export async function descargarArchivoGenerado(id: string, ruta: string): Promise<Blob> {
  const parametros = new URLSearchParams({ ruta })
  const respuesta = await fetch(`/documentos/${encodeURIComponent(id)}/archivos/descarga?${parametros.toString()}`)
  await comprobarRespuesta(respuesta)
  return respuesta.blob()
}

export interface VistaArchivo {
  tipo: 'texto' | 'carpeta' | 'imagen' | 'sin_vista'
  texto: string
  entradas: string[]
  truncado: boolean
  imagen?: string | null
}

export async function visualizarArchivoGenerado(id: string, ruta: string, signal: AbortSignal): Promise<VistaArchivo> {
  const parametros = new URLSearchParams({ ruta })
  return leer<VistaArchivo>(await fetch(
    `/documentos/${encodeURIComponent(id)}/archivos/vista?${parametros.toString()}`, { signal },
  ))
}

export async function eliminarArchivoGenerado(id: string, ruta: string): Promise<void> {
  const parametros = new URLSearchParams({ ruta })
  const respuesta = await fetch(`/documentos/${encodeURIComponent(id)}/archivos?${parametros.toString()}`, { method: 'DELETE' })
  await comprobarRespuesta(respuesta)
}

export type EstadoEjecucion = 'en_curso' | 'completada' | 'fallida' | 'cancelada'

export interface Ejecucion {
  id: string
  documento: string
  nombre_documento: string
  estado: EstadoEjecucion
  /** Fase que se pidió al lanzarla; se sabe desde la creación (fase_actual llega después). */
  fase?: number | null
  fase_actual: number | null
  progreso: number | null
  mensaje: string | null
  cancelacion_pedida: boolean
  inicio: string
  fin: string | null
}

export type TipoRequisito = 'funcional' | 'no_funcional' | 'seguridad'

export interface Requisito {
  id: string
  tipo: TipoRequisito
  texto: string
  ubicacion: string
  actor: string
  accion: string
  entidades: string[]
  servicio_sugerido: string
  etiquetas: string[]
}

export interface ResumenFase1 {
  archivo: string
  funcionales: number
  no_funcionales: number
  /** Requisitos de seguridad (RS-NN). Falta en los resultados anteriores a que existieran. */
  seguridad?: number
  descartadas: number
  etiquetas: Record<string, number>
  requisitos: Requisito[]
  /** Ejecución de Neo4j con los nodos Requisito; null si no se registraron. */
  ejecucion_neo4j: string | null
}

export interface IntentoArquitectura {
  numero: number
  /** «llm» si lo propuso el LLM, «inicial» si ya existía. */
  origen: string
  aprobado: boolean
  justificacion: string
  /** Motivos por los que OPA rechazó la propuesta. */
  bloqueantes: string[]
  advertencias: string[]
}

export interface DependenciaPropuesta {
  servicio: string
  tipo: 'sincrona' | 'asincrona'
  motivo: string
}

export interface ServicioPropuesto {
  nombre: string
  contexto: string
  responsabilidad: string
  base_datos: string
  requisitos: string[]
  depende_de: DependenciaPropuesta[]
  etiquetas: string[]
}

export interface DecisionArquitectonica {
  id: string
  titulo: string
  decision: string
  justificacion: string
  requisitos: string[]
}

export interface PatronInferido {
  patron: string
  implementacion: string
  motivo: string
  controles: string[]
}

export interface AdrGenerado {
  archivo: string
  titulo: string
  redactado_por: string
}

/** Resultado de la fase 2 (ResumenFase2 en orchestrator/ejecuciones.py). */
export interface ResumenFase2 {
  aprobada: boolean
  justificacion: string
  intentos: IntentoArquitectura[]
  servicios: ServicioPropuesto[]
  transversales: string[]
  /** Etiquetas de seguridad de los requisitos transversales. */
  etiquetas_transversales: string[]
  decisiones: DecisionArquitectonica[]
  patrones: PatronInferido[]
  archivo_intentos: string
  archivo_arquitectura: string | null
  adr: AdrGenerado[]
  carpeta_adr: string | null
  archivo_diagrama: string | null
  /** Markdown del documento de arquitectura, con los diagramas C4 en Mermaid. */
  diagrama: string | null
  ejecucion_neo4j: string | null
  decisiones_neo4j: number | null
}

/**
 * Qué pasó con la lógica de negocio de una entidad: «aceptada» si el LLM la escribió y pasó el
 * análisis y tsc; «sin_logica» si ningún intento pasó (queda para revisión); «error» si no se
 * pudo pedir; «omitida» si no se llegó a generar.
 */
export type EstadoLogica = 'aceptada' | 'sin_logica' | 'error' | 'omitida'

export interface EntidadGenerada {
  nombre: string
  ruta: string
  logica: EstadoLogica
  requisitos: string[]
  /** Lo que el LLM no pudo implementar en las reglas. */
  pendientes: string[]
  intentos_logica: number
  pruebas_aceptadas: number
  pruebas_descartadas: number
  detalle: string | null
}

export interface ServicioGenerado {
  servicio: string
  carpeta: string
  puerto: number
  base_datos: string
  prefijo: string
  entidades: EntidadGenerada[]
  archivos: number
  estructura_valida: boolean
  problemas_estructura: string[]
  /** null si no se llegó a comprobar. */
  dependencias_permitidas: boolean | null
  problemas_dependencias: string[]
  dependencias_compartidas: boolean
  /** null si no se compiló. */
  compila: boolean | null
  errores_tsc: string[]
  error: string | null
  completo: boolean
}

/** Resultado de la fase 3 (ResultadoSistema en orchestrator/generation/sistema.py). */
export interface ResumenFase3 {
  documento: string
  /** Carpeta de los servicios dentro de salida/servicios. */
  carpeta: string
  compilado: boolean
  servicios: ServicioGenerado[]
  advertencias: string[]
  completos: number
  /** Modelo con el que se pidieron las pruebas Jest (LLM_NIVEL_PRUEBAS). */
  nivel_pruebas?: 'rapido' | 'razonamiento'
  /** Uso del LLM por proveedor; al reanudar suma todas las ejecuciones. */
  uso_llm?: Record<string, UsoLLM>
}

export interface UsoLLM {
  llamadas: number
  desde_cache: number
  tokens_entrada: number
  tokens_salida: number
}

/** Lo que llega en cada evento de /ejecuciones/{id}/eventos (orchestrator/ejecuciones.py). */
export interface EventoEjecucion {
  id: number
  tipo: 'fase' | 'avance' | 'resultado' | 'fin'
  fecha: string
  mensaje: string
  fase: number | null
  estado: EstadoEjecucion | null
  progreso: number | null
  resultado: ResumenFase1 | null
  arquitectura: ResumenFase2 | null
  servicios: ResumenFase3 | null
  gate1: ResultadoGate1 | null
  priorizacion: ResultadoPriorizacion | null
  integracion: ResultadoSistemaIntegrado | null
  gate2: ResultadoGate2 | null
}

/** Lo que dejan las fases 5, 7 y 8 (orchestrator/resultados_fases.py). */
export interface HallazgoPriorizado {
  puesto: number
  severidad: string
  cwe: string[]
  herramienta: string
  regla: string
  archivo: string | null
  linea: number | null
  mensaje: string
}

export interface ResultadoPriorizacion {
  documento: string
  carpeta: string
  total: number
  del_gate1: number
  /** Reglas del documento que la fase 3 dejó sin implementar. */
  pendientes: number
  /** Servicios que el Gate 1 no aprobó; pueden no tener hallazgos. */
  sin_aprobar: number
  por_severidad: Record<string, number>
  /** Los más urgentes, en orden; `total` puede ser mayor. */
  primeros: HallazgoPriorizado[]
}

export type EstadoPropuesta = 'lista' | 'aplicada' | 'descartada' | 'manual'

export interface PropuestaDeCorreccion {
  id: number
  estado: EstadoPropuesta
  severidad: string
  servicio: string
  archivo: string | null
  /** Lo que se pedía corregir en ese archivo. */
  hallazgos: string[]
  explicacion: string | null
  /** El cambio propuesto, en formato unificado; null si queda para revisión manual. */
  diff: string | null
  motivo: string | null
}

export interface ResultadoCorrecciones {
  documento: string
  carpeta: string
  propuestas: PropuestaDeCorreccion[]
}

export interface ResultadoSistemaIntegrado {
  documento: string
  carpeta: string
  rutas: { servicio: string; prefijo: string }[]
  /** Nombres de lo escrito; el contenido del .env nunca llega al dashboard. */
  archivos: string[]
  realm: string
  con_eventos: boolean
  env_creado: boolean
  /** Servicios incompletos, que no entran en el sistema. */
  omitidos: string[]
}

export interface ResultadoGate2 {
  documento: string
  carpeta: string
  aprobado: boolean
  justificacion: string
  criterios: { regla: string; cumple: boolean; detalle: string }[]
  bloqueantes: string[]
  advertencias: string[]
  /** Servicios cuyo contrato OpenAPI se generó. */
  contratos: string[]
  /** Servicios incompletos, que este gate no revisó. */
  omitidos: string[]
  segundos: number
}

/** Lanza la fase 1 con un documento cargado; el progreso se sigue con `rutaEventos`. */
export async function iniciarEjecucion(documento: string): Promise<Ejecucion> {
  const respuesta = await fetch('/ejecuciones', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ documento }),
  })
  return leer<Ejecucion>(respuesta)
}

/**
 * Lanza la fase 2 (propuesta arquitectónica) con un documento que ya pasó por la fase 1. Gasta
 * llamadas al LLM, así que solo se llama cuando la persona lo pide después de revisar los
 * requisitos.
 */
export async function iniciarFase2(documento: string): Promise<Ejecucion> {
  const respuesta = await fetch('/ejecuciones', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ documento, fase: 2 }),
  })
  return leer<Ejecucion>(respuesta)
}

/**
 * Lanza la fase 3 (un microservicio por servicio de la arquitectura aprobada). Gasta llamadas al
 * LLM, así que solo se llama cuando la persona lo pide después de revisar la arquitectura. Con
 * `reanudar`, el motor continúa en la última carpeta generada: conserva los servicios completos y
 * genera los demás (los que dejó sin hacer, por ejemplo, el límite de uso del LLM).
 */
export async function iniciarFase3(documento: string, reanudar = false): Promise<Ejecucion> {
  const respuesta = await fetch('/ejecuciones', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(reanudar ? { documento, fase: 3, reanudar: true } : { documento, fase: 3 }),
  })
  return leer<Ejecucion>(respuesta)
}

/** Un hallazgo de una herramienta del Gate 1 (HallazgoServicio en orchestrator/gates/revision.py). */
export interface HallazgoGate1 {
  regla: string
  /** critica, alta, media o baja. */
  severidad: string
  archivo: string | null
  linea: number | null
  mensaje: string
  /** Para el refinamiento; un gate1.json anterior al 04/12 no los trae. */
  cwe?: string[]
  huella?: string | null
}

export interface ServicioRevisado {
  servicio: string
  /** null si OPA no dio decisión para el servicio. */
  aprobado: boolean | null
  justificacion: string
  bloqueantes: string[]
  compila: boolean
  /** Los hallazgos de cada herramienta, o el motivo si no dio resultado. */
  herramientas: Record<string, HallazgoGate1[] | string>
  hallazgos: number
}

/** Resultado de la fase 4: el Gate 1 sobre los servicios de la fase 3 (ResultadoGate1). */
export interface ResultadoGate1 {
  documento: string
  carpeta: string
  servicios: ServicioRevisado[]
  segundos: number
  aprobados: number
}

export type EstadoFaseDocumento =
  | 'completada'
  | 'incompleta'
  | 'con_hallazgos'
  | 'en_curso'
  | 'pendiente'

/** Una fase de un documento, según lo que dejó en disco (orchestrator/api.py). */
export interface FaseDelDocumento {
  fase: 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8
  nombre: string
  estado: EstadoFaseDocumento
  /** Qué dejó la fase, p. ej. «4 de 6 servicios». Vacío si no se hizo. */
  detalle: string | null
}

export interface EstadoDocumento {
  documento: string
  fases: FaseDelDocumento[]
  /** Última generación de la fase 3, para verla sin volver a ejecutarla. */
  servicios: ResumenFase3 | null
  /** Último Gate 1 sobre esos servicios, para verlo sin volver a ejecutarlo. */
  gate1: ResultadoGate1 | null
  priorizacion: ResultadoPriorizacion | null
  correcciones: ResultadoCorrecciones | null
  integracion: ResultadoSistemaIntegrado | null
  gate2: ResultadoGate2 | null
}

/**
 * Los requisitos que dejó la fase 1 en disco, con la forma del resultado de la fase 1. Del disco no
 * salen las unidades que se descartaron ni si se registraron en Neo4j (`descartadas` queda en 0 y
 * `ejecucion_neo4j` en null: quien lo muestra debe ocultar ambos).
 */
export async function obtenerRequisitosGuardados(idDocumento: string): Promise<ResumenFase1> {
  const id = encodeURIComponent(idDocumento)
  const modelo = await leer<{ version_esquema?: string; requisitos: Requisito[] }>(
    await fetch(`/documentos/${id}/requisitos`),
  )
  const etiquetas = new Map<string, number>()
  for (const requisito of modelo.requisitos) {
    for (const etiqueta of requisito.etiquetas) etiquetas.set(etiqueta, (etiquetas.get(etiqueta) ?? 0) + 1)
  }
  return {
    archivo: `${idDocumento}.modelo_requisitos.json`,
    funcionales: modelo.requisitos.filter((r) => r.tipo === 'funcional').length,
    no_funcionales: modelo.requisitos.filter((r) => r.tipo === 'no_funcional').length,
    // El esquema 1.0 no separaba los requisitos de seguridad: no hay cifra que mostrar.
    seguridad:
      modelo.version_esquema === '1.0'
        ? undefined
        : modelo.requisitos.filter((r) => r.tipo === 'seguridad').length,
    descartadas: 0,
    etiquetas: Object.fromEntries([...etiquetas].sort((a, b) => b[1] - a[1])),
    requisitos: modelo.requisitos,
    ejecucion_neo4j: null,
  }
}

/** La arquitectura que dejó la fase 2 en disco (intentos con OPA, servicios, decisiones, ADR, diagrama). */
export async function obtenerArquitecturaGuardada(idDocumento: string): Promise<ResumenFase2> {
  return leer<ResumenFase2>(
    await fetch(`/documentos/${encodeURIComponent(idDocumento)}/arquitectura`),
  )
}

/** Qué fases se completaron con el documento y cuáles faltan; sigue valiendo tras reiniciar la API. */
export async function obtenerEstadoDocumento(idDocumento: string): Promise<EstadoDocumento> {
  return leer<EstadoDocumento>(
    await fetch(`/documentos/${encodeURIComponent(idDocumento)}/estado`),
  )
}

/**
 * Lanza la fase 4: el Gate 1 (análisis estático) sobre los servicios de la última generación. No usa
 * el LLM, pero necesita Docker y tarda unos 2 minutos por servicio.
 */
export async function iniciarFase4(documento: string): Promise<Ejecucion> {
  const respuesta = await fetch('/ejecuciones', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ documento, fase: 4 }),
  })
  return leer<Ejecucion>(respuesta)
}

/**
 * Lanza la fase 5 (priorizar), 6 (proponer correcciones), 7 (integración) u 8 (Gate 2) sobre la
 * última generación. Solo la 6 usa el LLM; la 8 necesita Docker, Node y Spectral.
 */
export async function iniciarFasePosterior(
  documento: string,
  fase: 5 | 6 | 7 | 8,
): Promise<Ejecucion> {
  const respuesta = await fetch('/ejecuciones', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ documento, fase }),
  })
  return leer<Ejecucion>(respuesta)
}

export type AccionSobrePropuesta = 'aplicar' | 'descartar'

/** Aplicar escribe el cambio en el servicio; descartar solo lo apunta. Devuelve cómo quedan. */
export async function decidirCorreccion(
  documento: string,
  numero: number,
  accion: AccionSobrePropuesta,
): Promise<ResultadoCorrecciones> {
  const respuesta = await fetch(
    `/documentos/${encodeURIComponent(documento)}/correcciones/${numero}`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ accion }),
    },
  )
  return leer<ResultadoCorrecciones>(respuesta)
}

export async function listarEjecuciones(estado?: EstadoEjecucion): Promise<Ejecucion[]> {
  const consulta = estado ? `?estado=${estado}` : ''
  return leer<Ejecucion[]>(await fetch(`/ejecuciones${consulta}`))
}

/** La ejecución se detiene en su siguiente paso; el evento «fin» llega por `rutaEventos`. */
export async function cancelarEjecucion(idEjecucion: string): Promise<Ejecucion> {
  const respuesta = await fetch(`/ejecuciones/${encodeURIComponent(idEjecucion)}/cancelar`, {
    method: 'POST',
  })
  return leer<Ejecucion>(respuesta)
}

export function rutaEventos(idEjecucion: string): string {
  return `/ejecuciones/${encodeURIComponent(idEjecucion)}/eventos`
}

/** Sube el archivo como cuerpo binario; el nombre original va aparte y solo se muestra. */
export async function cargarDocumento(archivo: File): Promise<DocumentoCargado> {
  const respuesta = await fetch(`/documentos?nombre=${encodeURIComponent(archivo.name)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: archivo,
  })
  return leer<DocumentoCargado>(respuesta)
}

/** Cambia el nombre que se muestra; la extensión tiene que seguir siendo la misma. */
export async function renombrarDocumento(id: string, nombre: string): Promise<DocumentoCargado> {
  return leer<DocumentoCargado>(
    await fetch(`/documentos/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ nombre }),
    }),
  )
}

export type FormatoInforme = 'html' | 'pdf' | 'json'

export interface GateMedido {
  gate: number
  aprobado: boolean
  /** Por severidad; null si no se conocen todos: no es lo mismo que cero. */
  hallazgos: Record<string, number> | null
  exceptuados: number
  justificacion: string
}

export interface FilaMatriz {
  id: string
  texto: string
  decisiones: string[]
  servicios: string[]
  archivos: string[]
  controles: string[]
  cobertura: string
}

/** Un dato que no existe llega como null («sin datos»), nunca como cero. */
export interface InformeEvidencia {
  fecha: string
  metricas: {
    seguridad: { gates: GateMedido[] }
    calidad: {
      entidades: number
      entidades_con_logica: number
      pruebas: number | null
      pruebas_fallidas: number | null
    }
    arquitectura: { requisitos_trazados_pct: number | null }
    eficiencia: { tokens: number | null }
  }
  matriz: {
    filas: FilaMatriz[]
    por_cobertura: Record<string, number>
    explicacion: Record<string, string>
  } | null
  avisos: string[]
  formatos: FormatoInforme[]
  /** false si una fase cambió algo después de generarlo. */
  vigente: boolean
}

/** El último informe del documento; null si todavía no se ha generado. */
export async function obtenerInforme(id: string): Promise<InformeEvidencia | null> {
  const respuesta = await fetch(`/documentos/${encodeURIComponent(id)}/informe`)
  if (respuesta.status === 404) return null
  return leer<InformeEvidencia>(respuesta)
}

export async function generarInforme(id: string): Promise<InformeEvidencia> {
  return leer<InformeEvidencia>(
    await fetch(`/documentos/${encodeURIComponent(id)}/informe`, { method: 'POST' }),
  )
}

export async function descargarInforme(id: string, formato: FormatoInforme): Promise<Blob> {
  const respuesta = await fetch(
    `/documentos/${encodeURIComponent(id)}/informe/descarga?formato=${formato}`,
  )
  await comprobarRespuesta(respuesta)
  return respuesta.blob()
}

export interface EspacioDocumento {
  bytes: number
  generaciones: number
  generaciones_anteriores: number
  bytes_anteriores: number
}

export interface Liberado {
  bytes_liberados: number
  borradas: number
}

export async function obtenerEspacio(id: string): Promise<EspacioDocumento> {
  return leer<EspacioDocumento>(await fetch(`/documentos/${encodeURIComponent(id)}/espacio`))
}

/** Borra el documento y todo lo que generó; la trazabilidad en Neo4j se conserva. */
export async function borrarDocumento(id: string): Promise<Liberado> {
  return leer<Liberado>(
    await fetch(`/documentos/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  )
}

/** Borra las generaciones de la fase 3 que ya no se usan; la última se conserva. */
export async function borrarGeneracionesAnteriores(id: string): Promise<Liberado> {
  return leer<Liberado>(
    await fetch(`/documentos/${encodeURIComponent(id)}/generaciones-anteriores`, {
      method: 'DELETE',
    }),
  )
}

/** El mensaje de un error para mostrarlo, o el que se da por defecto si no es un Error. */
export function mensajeDeError(fallo: unknown, porDefecto: string): string {
  return fallo instanceof Error ? fallo.message : porDefecto
}
