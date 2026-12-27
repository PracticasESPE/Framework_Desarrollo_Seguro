'use strict';
// Lo que el reporte debe contar aunque ninguna prueba falle por ello, en archivos: el sondeo, las
// pruebas y el reporte corren por separado.
const fs = require('node:fs');
const path = require('node:path');

const ERRORES_500 = 'errores500.log';
const SIN_BORRAR = 'sin-borrar.log';

function anotar(carpeta, archivo, lineas) {
  if (lineas.length === 0) return;
  fs.mkdirSync(carpeta, { recursive: true });
  fs.appendFileSync(path.join(carpeta, archivo), `${lineas.join('\n')}\n`);
}

function lineasDe(carpeta, archivo) {
  const ruta = path.join(carpeta, archivo);
  if (!fs.existsSync(ruta)) return [];
  return fs.readFileSync(ruta, 'utf8').split('\n').filter(Boolean);
}

module.exports = { anotar, lineasDe, ERRORES_500, SIN_BORRAR };
