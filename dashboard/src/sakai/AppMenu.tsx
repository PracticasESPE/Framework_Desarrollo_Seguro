import type { OpcionMenu } from '../api'
import { AppMenuitem } from './AppMenuitem'

export function AppMenu({
  modelo, actual, onNavegar,
}: { modelo: OpcionMenu[]; actual: string; onNavegar: () => void }) {
  return (
    <nav aria-label="Menú principal">
      <ul className="layout-menu">
        {modelo.map((opcion) => (
          <AppMenuitem key={opcion.codigo} opcion={opcion} actual={actual} raiz onNavegar={onNavegar} />
        ))}
      </ul>
    </nav>
  )
}
