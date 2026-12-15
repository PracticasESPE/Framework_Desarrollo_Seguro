'use strict';
// Las peticiones con Supertest: al gateway, con su certificado autofirmado, y los tokens al
// Keycloak del sistema. Solo devuelve {status, body}: ni cabeceras ni token llegan al reporte.
const request = require('supertest');
const { exigirRuta } = require('./configuracion');
const { conReintentos } = require('./reintentos');

const PLAZO_MS = 30_000;
// El token dura 5 minutos (VIDA_TOKEN_S del realm): se renueva antes de que venza.
const RENOVAR_MS = 240_000;
const USUARIO = 'prueba';

async function sinDetalles(peticion, que) {
  try {
    return await peticion;
  } catch (error) {
    // El error de superagent puede arrastrar la petición entera, con su token.
    throw new Error(`Sin respuesta de ${que}: ${error.code ?? error.message}`);
  }
}

async function pedirToken(config, cliente) {
  const peticion = request(config.keycloak)
    .post(`/realms/${config.realm}/protocol/openid-connect/token`)
    .type('form')
    .send({ grant_type: 'password', client_id: cliente, username: USUARIO, password: config.clave })
    .timeout(PLAZO_MS);
  const respuesta = await sinDetalles(peticion, 'Keycloak');
  if (respuesta.status !== 200) {
    throw new Error(`Keycloak respondió ${respuesta.status} al pedir el token de ${cliente}`);
  }
  return respuesta.body.access_token;
}

/** `al500` recibe cada respuesta 5xx como «método ruta estado». */
function crearGateway(config, al500) {
  const tokens = new Map();

  async function token(cliente) {
    const guardado = tokens.get(cliente);
    if (guardado && Date.now() - guardado.pedido < RENOVAR_MS) return guardado.valor;
    const valor = await pedirToken(config, cliente);
    tokens.set(cliente, { valor, pedido: Date.now() });
    return valor;
  }

  async function enviar({ metodo, ruta, jwt, cuerpo }) {
    let peticion = request(config.gateway)[metodo](exigirRuta(ruta)).disableTLSCerts().timeout(PLAZO_MS);
    if (jwt) peticion = peticion.auth(jwt, { type: 'bearer' });
    if (cuerpo !== undefined) peticion = peticion.send(cuerpo);
    const { status, body, headers } = await sinDetalles(peticion, `${metodo} ${ruta}`);
    if (status >= 500) al500(`${metodo} ${ruta} ${status}`);
    return { status, body, reintentarEn: headers['retry-after'] };
  }

  return { token, llamar: (peticion) => conReintentos(() => enviar(peticion)) };
}

module.exports = { crearGateway };
