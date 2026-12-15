'use strict';
// Reporte de la suite: supertest.txt para leer y resumen.json para los criterios de la fase 9.
// jest.json lo escribe el propio Jest (--outputFile).
const fs = require('node:fs');
const path = require('node:path');
const { lineasDe, ERRORES_500, SIN_BORRAR } = require('./src/registro');

const MARCAS = { passed: '✓', failed: '✗', pending: '○' };

/** `anotado` son las líneas de las respuestas 5xx y de los registros sin borrar. */
function resumir(resultados, anotado) {
  return {
    total: resultados.numTotalTests,
    fallidas: resultados.numFailedTests,
    noVerificadas: resultados.numPendingTests,
    errores500: anotado.errores500.length,
    sinBorrar: anotado.sinBorrar.length,
    archivosConError: resultados.numRuntimeErrorTestSuites ?? 0,
  };
}

function textoDe(resultados, anotado) {
  const lineas = [];
  let grupo;
  for (const caso of resultados.testResults.flatMap((archivo) => archivo.testResults)) {
    const nuevo = caso.ancestorTitles.join(' › ');
    if (nuevo !== grupo) lineas.push(nuevo);
    grupo = nuevo;
    lineas.push(`  ${MARCAS[caso.status] ?? '○'} ${caso.title}`);
  }
  const { total, fallidas, noVerificadas, errores500 } = resumir(resultados, anotado);
  lineas.push(
    '',
    `Tests: ${resultados.numPassedTests} passed, ${fallidas} failed, ${noVerificadas} no verificadas, ${total} total   Errores 500: ${errores500}`,
  );
  if (anotado.sinBorrar.length > 0) lineas.push(`Sin borrar: ${anotado.sinBorrar.join(', ')}`);
  return `${lineas.join('\n')}\n`;
}

class Reporte {
  constructor(configuracion) {
    this.carpeta = path.join(configuracion.rootDir, 'reporte');
  }

  onRunComplete(_contextos, resultados) {
    const anotado = {
      errores500: lineasDe(this.carpeta, ERRORES_500),
      sinBorrar: lineasDe(this.carpeta, SIN_BORRAR),
    };
    this.errores500 = anotado.errores500.length;
    fs.mkdirSync(this.carpeta, { recursive: true });
    const resumen = JSON.stringify(resumir(resultados, anotado), null, 2);
    fs.writeFileSync(path.join(this.carpeta, 'resumen.json'), `${resumen}\n`);
    fs.writeFileSync(path.join(this.carpeta, 'supertest.txt'), textoDe(resultados, anotado));
  }

  // Un 500 es un fallo aunque ninguna prueba lo esperara (p. ej. al limpiar).
  getLastError() {
    if (this.errores500 > 0) return new Error(`Hubo ${this.errores500} respuestas 500 o superiores`);
    return undefined;
  }
}

module.exports = Reporte;
module.exports.resumir = resumir;
module.exports.textoDe = textoDe;
