import { useId, useState } from 'react'
import type { OpcionMenu } from '../api'

const iconos = new Map([
  ['framework', 'pi-sitemap'],
  ['usar_framework', 'pi-play'],
  ['gestion_documentos', 'pi-folder'],
  ['archivos_generados', 'pi-folder-open'],
])

function destinoLocal(url: string | null) {
  if (url?.startsWith('#/')) return url
  if (url?.startsWith('/') && URL.canParse(url, location.origin) &&
      new URL(url, location.origin).origin === location.origin) return url
  return null
}

export function AppMenuitem({
  opcion, actual, raiz, onNavegar,
}: { opcion: OpcionMenu; actual: string; raiz?: boolean; onNavegar: () => void }) {
  const [abierto, setAbierto] = useState(true)
  const idSubmenu = useId()
  const url = destinoLocal(opcion.url)
  const grupo = opcion.hijos.length > 0
  const desplegado = (raiz && !url) || abierto
  const puedeAlternar = grupo && (!raiz || Boolean(url))
  const titulo = <><i aria-hidden="true" className={`pi layout-menuitem-icon ${iconos.get(opcion.codigo) ?? 'pi-file'}`} />{opcion.titulo}</>
  return (
    <li className={raiz && !url ? 'layout-root-menuitem' : puedeAlternar ? 'layout-grupo' : undefined}>
      {url ? (
        <a href={url} onClick={onNavegar} className={actual === url ? 'active-route' : undefined}
          aria-current={actual === url ? 'page' : undefined}>{titulo}</a>
      ) : raiz ? (
        <div className="layout-menuitem-root-text">{titulo}</div>
      ) : (
        <span className="layout-menuitem-root-text">{titulo}</span>
      )}
      {puedeAlternar && (
        <button type="button" className="layout-grupo-toggle" aria-expanded={desplegado}
          aria-controls={idSubmenu} aria-label={`Submenú de ${opcion.titulo}`}
          onClick={() => setAbierto((actual) => !actual)}>
          <i aria-hidden="true" className={`pi ${desplegado ? 'pi-angle-down' : 'pi-angle-right'}`} />
        </button>
      )}
      {grupo && (
        <ul id={idSubmenu} className="layout-submenu-opciones" hidden={!desplegado}>
          {opcion.hijos.map((hijo) => (
          <AppMenuitem key={hijo.codigo} opcion={hijo} actual={actual} onNavegar={onNavegar} />
          ))}
        </ul>
      )}
    </li>
  )
}
