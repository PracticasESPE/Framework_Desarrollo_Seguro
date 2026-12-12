import { useEffect, useState } from 'react'

// Las páginas del dashboard viven en el fragmento de la URL (#/documentos/<id>/fase/2): la API del
// motor sirve un único index.html, así que no hace falta que conozca las rutas del dashboard, y
// recargar o compartir el enlace abre la misma página.

export type Ruta =
  | { pagina: 'inicio' }
  | { pagina: 'documentos' }
  | { pagina: 'archivos-generados' }
  /** `fase` null: la página elige la fase que le toca al documento. */
  | { pagina: 'documento'; id: string; fase: number | null }

/** El mismo formato que el motor da a los documentos (ID_DOCUMENTO en orchestrator/documentos.py). */
const ID_DOCUMENTO = /^[0-9a-f]{32}$/
const FASE = /^[1-9]\d?$/

export function leerRuta(hash: string): Ruta {
  const partes = hash.replace(/^#\/?/, '').split('/')
  if (partes[0] !== 'documentos') return { pagina: 'inicio' }
  const [, id, seccion, fase] = partes
  if (id === undefined || id === '') return { pagina: 'documentos' }
  if (id === 'archivos' && !seccion) return { pagina: 'archivos-generados' }
  if (!ID_DOCUMENTO.test(id)) return { pagina: 'inicio' }
  const conFase = seccion === 'fase' && fase !== undefined && FASE.test(fase)
  return { pagina: 'documento', id, fase: conFase ? Number(fase) : null }
}

export function enlace(ruta: Ruta): string {
  switch (ruta.pagina) {
    case 'inicio':
      return '#/'
    case 'documentos':
      return '#/documentos'
    case 'archivos-generados':
      return '#/documentos/archivos'
    case 'documento':
      return ruta.fase === null
        ? `#/documentos/${ruta.id}`
        : `#/documentos/${ruta.id}/fase/${ruta.fase}`
  }
}

export function navegar(ruta: Ruta) {
  window.location.hash = enlace(ruta)
}

/** La página que pide la URL; cambia con los enlaces y con los botones atrás y adelante. */
export function useRuta(): Ruta {
  const [ruta, setRuta] = useState(() => leerRuta(window.location.hash))
  useEffect(() => {
    const alCambiar = () => setRuta(leerRuta(window.location.hash))
    window.addEventListener('hashchange', alCambiar)
    return () => window.removeEventListener('hashchange', alCambiar)
  }, [])
  return ruta
}
