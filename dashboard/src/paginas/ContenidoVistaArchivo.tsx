import { isValidElement, useEffect, useId, useState, type ReactNode } from 'react'
import Markdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { parse } from 'papaparse'
import { applyEdits, format } from 'jsonc-parser'

function DiagramaMermaid({ codigo }: { codigo: string }) {
  const id = `vista-mermaid-${useId().replace(/[^a-z0-9-]/gi, '')}`
  const [imagen, setImagen] = useState('')
  const [error, setError] = useState(false)
  useEffect(() => {
    if (codigo.includes('%%{') || codigo.trimStart().startsWith('---')) return
    let vigente = true
    import('mermaid').then(async ({ default: mermaid }) => {
      mermaid.initialize({
        startOnLoad: false,
        securityLevel: 'strict',
        suppressErrorRendering: true,
        htmlLabels: false,
        maxTextSize: 50_000,
        maxEdges: 500,
      })
      const { svg } = await mermaid.render(id, codigo)
      if (vigente) setImagen(`data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`)
    }).catch(() => { if (vigente) setError(true) })
    return () => { vigente = false }
  }, [codigo, id])

  if (imagen) return <img className="vista-archivo__imagen" src={imagen} alt="Diagrama Mermaid" />
  if (error || codigo.includes('%%{') || codigo.trimStart().startsWith('---')) {
    return <pre className="vista-archivo__texto"><code>{codigo}</code></pre>
  }
  return <p role="status">Renderizando diagrama…</p>
}

const componentesMarkdown: Components = {
  pre: ({ children }) => {
    if (isValidElement<{ className?: string; children?: ReactNode }>(children) &&
      children.props.className === 'language-mermaid' && typeof children.props.children === 'string') {
      return <DiagramaMermaid codigo={children.props.children.trim()} />
    }
    return <pre className="vista-archivo__texto">{children}</pre>
  },
  a: ({ children }) => <span>{children}</span>,
  img: ({ alt }) => alt ? <span>{alt}</span> : null,
}

function TablaCsv({ texto }: { texto: string }) {
  const { data: filas, errors } = parse<string[]>(texto, { skipEmptyLines: true, preview: 202 })
  if (errors.some((error) => error.type === 'Quotes') || filas.length === 0) {
    return <pre className="vista-archivo__texto">{texto}</pre>
  }
  const columnas = Math.min(30, Math.max(...filas.map((fila) => fila.length)))
  const [encabezado, ...registros] = filas
  return (
    <div className="vista-archivo__tabla">
      <table className="tabla">
        <thead><tr>{Array.from({ length: columnas }, (_, i) => (
          <th key={i} scope="col">{encabezado[i]?.trim() || `Columna ${i + 1}`}</th>
        ))}</tr></thead>
        <tbody>{registros.slice(0, 200).map((fila, i) => (
          <tr key={i}>{Array.from({ length: columnas }, (_, j) => <td key={j}>{fila[j] ?? ''}</td>)}</tr>
        ))}</tbody>
      </table>
      {(registros.length > 200 || filas.some((fila) => fila.length > 30)) &&
        <p>La vista muestra hasta 200 filas de datos y 30 columnas.</p>}
    </div>
  )
}

export function ContenidoVistaArchivo({ ruta, texto }: { ruta: string; texto: string }) {
  const extension = ruta.split('.').at(-1)?.toLowerCase()
  if (extension === 'md' || extension === 'markdown') {
    return (
      <div className="vista-archivo__documento">
        <Markdown remarkPlugins={[remarkGfm]} components={componentesMarkdown} skipHtml>{texto}</Markdown>
      </div>
    )
  }
  if (extension === 'csv' || extension === 'tsv') return <TablaCsv texto={texto} />
  const contenido = extension === 'json'
    ? applyEdits(texto, format(texto, undefined, { insertSpaces: true, tabSize: 2 }))
    : texto
  return <pre className="vista-archivo__texto"><code>{contenido}</code></pre>
}
