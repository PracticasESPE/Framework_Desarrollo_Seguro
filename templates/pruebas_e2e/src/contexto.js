'use strict';
// Lo que comparten el sondeo y las pruebas: casos, configuración del sistema y gateway.
const fs = require('node:fs');
const path = require('node:path');
const { leerConfiguracion } = require('./configuracion');
const { crearFabrica } = require('./fabrica');
const { crearGateway } = require('./gateway');
const { anotar, ERRORES_500, SIN_BORRAR } = require('./registro');

const SUITE = path.join(__dirname, '..');
const SISTEMA = path.join(SUITE, '..');
const REPORTE = path.join(SUITE, 'reporte');

const leer = (...partes) => fs.readFileSync(path.join(...partes), 'utf8');

function crearContexto() {
  const casos = JSON.parse(leer(SUITE, 'casos.json'));
  const { realm } = JSON.parse(leer(SISTEMA, 'keycloak', 'realm.json'));
  const config = leerConfiguracion(process.env, leer(SISTEMA, '.env'), realm);
  const gateway = crearGateway(config, (linea) => anotar(REPORTE, ERRORES_500, [linea]));

  /** Peticiones a un servicio con su propio token. */
  const conToken = (servicio) => async (metodo, ruta, cuerpo) =>
    gateway.llamar({ metodo, ruta, cuerpo, jwt: await gateway.token(servicio.cliente) });

  function fabricaDe(servicio) {
    const fabrica = crearFabrica(conToken(servicio), servicio.entidades);
    // Lo que una regla impide borrar queda en la base: el reporte lo dice.
    const limpiar = async () => anotar(REPORTE, SIN_BORRAR, await fabrica.limpiar());
    return { ...fabrica, limpiar };
  }

  return { casos, gateway, conToken, fabricaDe };
}

module.exports = { crearContexto, REPORTE };
