import { useState, type SubmitEvent } from 'react'
import { Button } from 'primereact/button'
import { InputText } from 'primereact/inputtext'
import { Message } from 'primereact/message'
import { Password } from 'primereact/password'
import type { Sesion } from './api'
import { proveedorAcceso } from './proveedorAcceso'

export function Login({ error, onSesion }: { error: string; onSesion: (sesion: Sesion) => void }) {
  const [fallo, setFallo] = useState<string | null>(null)
  const [enviando, setEnviando] = useState(false)

  async function ingresar(evento: SubmitEvent<HTMLFormElement>) {
    evento.preventDefault()
    const datos = new FormData(evento.currentTarget)
    const usuario = datos.get('usuario')
    const clave = datos.get('clave')
    if (typeof usuario !== 'string' || typeof clave !== 'string') return
    setFallo('')
    setEnviando(true)
    try {
      onSesion(await proveedorAcceso.login({ usuario: usuario.trim().toLowerCase(), clave }))
    } catch (error) {
      setFallo(error instanceof Error ? error.message : 'No se pudo iniciar sesión.')
    } finally {
      setEnviando(false)
    }
  }

  return (
    <main className="pantalla-acceso">
      <div className="sakai-login-marco">
        <section className="surface-card acceso">
          <img src="/escudo.svg" width="52" height="52" alt="" />
          <p className="text-color-secondary">Framework de desarrollo seguro</p>
          <h1>Iniciar sesión</h1>
          <form onSubmit={(evento) => void ingresar(evento)}>
            <label htmlFor="usuario">Usuario</label>
            <InputText id="usuario" name="usuario" autoComplete="username" maxLength={64} required />
            <label htmlFor="clave">Contraseña</label>
            <Password inputId="clave" name="clave" autoComplete="current-password"
              feedback={false} toggleMask maxLength={256} required />
            {(fallo ?? error) && <Message severity="error" text={fallo ?? error} />}
            <Button type="submit" loading={enviando} icon="pi pi-sign-in"
              label={enviando ? 'Ingresando…' : 'Ingresar'} />
          </form>
        </section>
      </div>
    </main>
  )
}
