import { useState, type ReactNode } from 'react'
import { Button } from 'primereact/button'
import { cerrarSesion, type Sesion } from '../api'

export function AppTopbar({
  sesion, estado, onSalir, onMenu, menuVisible, onConfig,
}: {
  sesion: Sesion; estado?: ReactNode; onSalir: () => void; onMenu: () => void
  menuVisible: boolean; onConfig: () => void
}) {
  const [saliendo, setSaliendo] = useState(false)
  const [error, setError] = useState('')
  const [cuentaVisible, setCuentaVisible] = useState(false)
  async function salir() {
    setSaliendo(true)
    setError('')
    try {
      await cerrarSesion()
      onSalir()
    } catch {
      setError('No se pudo cerrar la sesión. Intenta de nuevo.')
    } finally {
      setSaliendo(false)
    }
  }
  return (
    <header className="layout-topbar">
      <a href="#/" className="layout-topbar-logo">
        <img src="/escudo.svg" alt="" width="40" height="40" />
        <span>Framework de desarrollo seguro</span>
      </a>
      <button type="button" className="p-link layout-menu-button layout-topbar-button"
        onClick={onMenu} aria-label="Menú principal" aria-controls="sakai-menu" aria-expanded={menuVisible}>
        <i className="pi pi-bars" aria-hidden="true" />
      </button>
      <button type="button" className="p-link layout-topbar-menu-button layout-topbar-button"
        aria-label="Cuenta y preferencias" aria-expanded={cuentaVisible}
        aria-controls="sakai-cuenta" onClick={() => setCuentaVisible(!cuentaVisible)}>
        <i className="pi pi-ellipsis-v" aria-hidden="true" />
      </button>
      <div id="sakai-cuenta" className={`layout-topbar-menu${cuentaVisible ? ' layout-topbar-menu-mobile-active' : ''}`}>
        {estado}
        <div className="sakai-cuenta"><i className="pi pi-user" aria-hidden="true" />
          <span><strong>{sesion.usuario}</strong><small>{sesion.roles.join(', ')}</small></span>
        </div>
        <Button icon="pi pi-cog" text rounded aria-label="Preferencias del panel" onClick={onConfig} />
        <Button icon="pi pi-sign-out" outlined label="Cerrar sesión" disabled={saliendo}
          onClick={() => void salir()} />
        {error && <span role="alert" className="aviso aviso--error">{error}</span>}
      </div>
    </header>
  )
}
