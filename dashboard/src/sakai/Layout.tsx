import { useEffect, useState, type ReactNode } from 'react'
import { PrimeReactProvider } from 'primereact/api'
import type { Sesion } from '../api'
import { AppConfig, type Preferencias } from './AppConfig'
import { AppFooter } from './AppFooter'
import { AppSidebar } from './AppSidebar'
import { AppTopbar } from './AppTopbar'

const ESCRITORIO = '(min-width: 992px)'
const inicial: Preferencias = { modo: 'static', relleno: false, ripple: false, escala: 15 }

export function Layout({
  sesion, actual, estado, onSalir, children,
}: { sesion: Sesion; actual: string; estado?: ReactNode; onSalir: () => void; children: ReactNode }) {
  const [preferencias, setPreferencias] = useState(inicial)
  const [escritorio, setEscritorio] = useState(() => window.matchMedia(ESCRITORIO).matches)
  const [alternado, setAlternado] = useState(false)
  const [configuracion, setConfiguracion] = useState(false)
  const fijo = escritorio && preferencias.modo === 'static'
  const abierto = fijo ? !alternado : alternado
  const flotante = abierto && !fijo
  const nonce = document.querySelector<HTMLMetaElement>('meta[name="estilos-nonce"]')?.content

  useEffect(() => {
    const consulta = window.matchMedia(ESCRITORIO)
    const cambiar = (evento: MediaQueryListEvent) => {
      setEscritorio(evento.matches)
      setAlternado(false)
    }
    consulta.addEventListener('change', cambiar)
    return () => consulta.removeEventListener('change', cambiar)
  }, [])

  useEffect(() => {
    if (!flotante) return
    document.body.classList.add('sakai-sin-desplazamiento')
    const cerrar = (evento: KeyboardEvent) => {
      if (evento.key === 'Escape') setAlternado(false)
    }
    document.addEventListener('keydown', cerrar)
    return () => {
      document.body.classList.remove('sakai-sin-desplazamiento')
      document.removeEventListener('keydown', cerrar)
    }
  }, [flotante])

  useEffect(() => {
    const clase = `sakai-escala-${preferencias.escala}`
    document.documentElement.classList.add(clase)
    return () => document.documentElement.classList.remove(clase)
  }, [preferencias.escala])

  const clases = [
    'layout-wrapper', `layout-${preferencias.modo}`,
    fijo && !abierto && 'layout-static-inactive',
    flotante && (escritorio ? 'layout-overlay-active' : 'layout-mobile-active'),
  ].filter(Boolean).join(' ')

  return (
    <PrimeReactProvider value={{ nonce, ripple: preferencias.ripple, inputStyle: preferencias.relleno ? 'filled' : 'outlined' }}>
      <div className={clases}>
        <AppTopbar sesion={sesion} estado={estado} onSalir={onSalir} menuVisible={abierto}
          onMenu={() => setAlternado(!alternado)} onConfig={() => setConfiguracion(true)} />
        <AppSidebar sesion={sesion} actual={actual} visible={abierto}
          onNavegar={() => { if (flotante) setAlternado(false) }} />
        <div className="layout-main-container">
          <main className="layout-main">{children}</main>
          <AppFooter />
        </div>
        {flotante && <div className="layout-mask sakai-mask" onClick={() => setAlternado(false)} aria-hidden="true" />}
        <AppConfig visible={configuracion} preferencias={preferencias} onCerrar={() => setConfiguracion(false)}
          onCambiar={(siguiente) => {
            if (siguiente.modo !== preferencias.modo) setAlternado(false)
            setPreferencias(siguiente)
          }} />
      </div>
    </PrimeReactProvider>
  )
}
