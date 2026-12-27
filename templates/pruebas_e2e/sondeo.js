'use strict';
// Antes de las pruebas (globalSetup de Jest): recorre una vez el ciclo de cada entidad
// (src/probar.js) y deja el resultado en reporte/sondeo.json.
const fs = require('node:fs');
const path = require('node:path');
const { crearContexto, REPORTE } = require('./src/contexto');
const { probar } = require('./src/probar');

/** Sin gateway o sin Keycloak, un solo mensaje en lugar de cientos de fallos. */
async function comprobarDisponible(contexto) {
  const [servicio] = contexto.casos.servicios;
  const llamar = contexto.conToken(servicio);
  const { status } = await llamar('get', servicio.entidades[0].ruta);
  if ([502, 503, 504].includes(status)) {
    throw new Error(`El gateway respondió ${status}: ¿están levantados los servicios?`);
  }
}

module.exports = async () => {
  fs.rmSync(REPORTE, { recursive: true, force: true });
  fs.mkdirSync(REPORTE, { recursive: true });
  const contexto = crearContexto();
  await comprobarDisponible(contexto);
  const sondeo = {};
  for (const servicio of contexto.casos.servicios) {
    for (const entidad of servicio.entidades) {
      sondeo[`${servicio.servicio}.${entidad.nombre}`] = await probar(contexto, servicio, entidad);
    }
  }
  fs.writeFileSync(path.join(REPORTE, 'sondeo.json'), `${JSON.stringify(sondeo, null, 2)}\n`);
};
