import { Button } from 'primereact/button'
import { InputSwitch } from 'primereact/inputswitch'
import { RadioButton } from 'primereact/radiobutton'
import { Sidebar } from 'primereact/sidebar'

export type Preferencias = { modo: 'static' | 'overlay'; relleno: boolean; ripple: boolean; escala: number }

export function AppConfig({
  visible, preferencias, onCambiar, onCerrar,
}: {
  visible: boolean; preferencias: Preferencias
  onCambiar: (preferencias: Preferencias) => void; onCerrar: () => void
}) {
  return (
    <Sidebar visible={visible} position="right" onHide={onCerrar} closeOnEscape
      className="layout-config-sidebar" aria-labelledby="titulo-configuracion">
      <h2 id="titulo-configuracion">Preferencias del panel</h2>
      <fieldset>
        <legend>Menú lateral</legend>
        <div className="flex align-items-center gap-2">
          <RadioButton inputId="modo-fijo" name="modo-menu" value="static"
            checked={preferencias.modo === 'static'} onChange={() => onCambiar({ ...preferencias, modo: 'static' })} />
          <label htmlFor="modo-fijo">Fijo</label>
          <RadioButton inputId="modo-superpuesto" name="modo-menu" value="overlay"
            checked={preferencias.modo === 'overlay'} onChange={() => onCambiar({ ...preferencias, modo: 'overlay' })} />
          <label htmlFor="modo-superpuesto">Superpuesto</label>
        </div>
      </fieldset>
      <div className="flex align-items-center gap-2 mt-3">
        <InputSwitch inputId="relleno" checked={preferencias.relleno}
          onChange={(e) => onCambiar({ ...preferencias, relleno: e.value })} />
        <label htmlFor="relleno">Campos con fondo</label>
      </div>
      <div className="flex align-items-center gap-2 mt-3">
        <InputSwitch inputId="ripple" checked={preferencias.ripple}
          onChange={(e) => onCambiar({ ...preferencias, ripple: e.value })} />
        <label htmlFor="ripple">Efecto de pulsación</label>
      </div>
      <div className="flex align-items-center gap-2 mt-3">
        <span>Escala</span>
        <Button icon="pi pi-minus" text rounded aria-label="Reducir escala" disabled={preferencias.escala <= 13}
          onClick={() => onCambiar({ ...preferencias, escala: preferencias.escala - 1 })} />
        <output>{preferencias.escala}</output>
        <Button icon="pi pi-plus" text rounded aria-label="Aumentar escala" disabled={preferencias.escala >= 17}
          onClick={() => onCambiar({ ...preferencias, escala: preferencias.escala + 1 })} />
      </div>
    </Sidebar>
  )
}
