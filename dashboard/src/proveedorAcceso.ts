import { cerrarSesion, iniciarSesion, obtenerSesion } from './api'

export const proveedorAcceso = {
  login: ({ usuario, clave }: { usuario: string; clave: string }) => iniciarSesion(usuario, clave),
  logout: cerrarSesion,
  sesionActual: obtenerSesion,
}
