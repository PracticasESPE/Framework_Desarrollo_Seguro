import type { ResultadoSistemaIntegrado } from '../api'
import { Omitidos } from './Omitidos'
import { TarjetaResultado } from './TarjetaResultado'

/** El puerto HTTPS del gateway si no se cambia en el .env (orchestrator/integration/compose.py). */
const GATEWAY = 'https://localhost:8443'

/**
 * Resultado de la fase 7: por dónde se entra a cada servicio y cómo levantar el sistema. El panel
 * no lo arranca: se hace desde el equipo, donde está el .env con las contraseñas.
 */
export function SistemaIntegrado({
  resultado,
  incrustado = false,
}: {
  resultado: ResultadoSistemaIntegrado
  incrustado?: boolean
}) {
  const carpeta = `salida/servicios/${resultado.carpeta}`
  const total = resultado.rutas.length

  return (
    <TarjetaResultado
      id="sistema-integrado"
      idTitulo="titulo-sistema-integrado"
      titulo="Sistema integrado"
      incrustado={incrustado}
      insignia={
        <span className="estado estado--ok">
          {total} {total === 1 ? 'servicio' : 'servicios'}
        </span>
      }
    >
      <p className="tarjeta__intro">
        De <strong>{resultado.documento}</strong>, en <code>{carpeta}</code>: el Docker Compose, las
        rutas del gateway y el realm <code>{resultado.realm}</code> de Keycloak.
      </p>

      <Omitidos servicios={resultado.omitidos} />

      <div className="tabla-contenedor">
        <table className="tabla">
          <caption className="oculto">Rutas del gateway</caption>
          <thead>
            <tr>
              <th scope="col">Servicio</th>
              <th scope="col">Se entra por</th>
            </tr>
          </thead>
          <tbody>
            {resultado.rutas.map((ruta) => (
              <tr key={ruta.servicio}>
                <th scope="row" className="tabla__nombre">
                  {ruta.servicio}
                </th>
                <td>
                  <code>
                    {GATEWAY}
                    {ruta.prefijo}
                  </code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <ul className="pasos">
        <li>El gateway pide un token de Keycloak en todas las rutas.</li>
        <li>
          {resultado.con_eventos
            ? 'Los eventos entre servicios viajan por RabbitMQ.'
            : 'Ningún servicio se comunica por eventos, así que no se levanta RabbitMQ.'}
        </li>
        <li>
          {resultado.env_creado
            ? 'Las contraseñas se generaron en el .env de la carpeta'
            : 'Se conservó el .env que ya había en la carpeta'}
          : el panel no lo muestra ni lo deja descargar.
        </li>
      </ul>

      <div className="comandos">
        <p className="comandos__titulo">Para levantarlo, desde la carpeta del framework</p>
        <pre>
          <code>
            {`docker compose -f ${carpeta}/docker-compose.yml up -d --build --wait\nuv run framework integracion tablas ${carpeta}`}
          </code>
        </pre>
      </div>
    </TarjetaResultado>
  )
}
