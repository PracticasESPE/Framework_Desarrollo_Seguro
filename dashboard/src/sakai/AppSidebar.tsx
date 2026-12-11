import type { Sesion } from '../api'
import { AppMenu } from './AppMenu'

export function AppSidebar({
  sesion, actual, onNavegar, visible,
}: { sesion: Sesion; actual: string; onNavegar: () => void; visible: boolean }) {
  return (
    <aside id="sakai-menu" className="layout-sidebar" inert={!visible}>
      <AppMenu modelo={sesion.menu} actual={actual} onNavegar={onNavegar} />
    </aside>
  )
}
