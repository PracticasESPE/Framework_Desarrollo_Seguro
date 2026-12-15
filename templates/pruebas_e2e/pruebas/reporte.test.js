'use strict';
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { resumir, textoDe } = require('../reporter');

const RESULTADOS = {
  numTotalTests: 3,
  numPassedTests: 1,
  numFailedTests: 1,
  numPendingTests: 1,
  testResults: [
    {
      testResults: [
        { ancestorTitles: ['citas', 'cita'], title: 'crea', status: 'passed' },
        { ancestorTitles: ['citas', 'cita'], title: 'borra', status: 'failed' },
        { ancestorTitles: ['citas', 'sede'], title: 'crea — no verificada: 409 x', status: 'pending' },
      ],
    },
  ],
};

test('el resumen separa las fallidas, las no verificadas y los 500', () => {
  assert.deepEqual(resumir(RESULTADOS, { errores500: ['x', 'y'], sinBorrar: [] }), {
    total: 3,
    fallidas: 1,
    noVerificadas: 1,
    errores500: 2,
    sinBorrar: 0,
    archivosConError: 0,
  });
});

test('un archivo de pruebas que no carga no parece una ejecución limpia', () => {
  const roto = { ...RESULTADOS, numRuntimeErrorTestSuites: 1 };
  assert.equal(resumir(roto, { errores500: [], sinBorrar: [] }).archivosConError, 1);
});

test('el texto agrupa por servicio y entidad', () => {
  const texto = textoDe(RESULTADOS, { errores500: [], sinBorrar: [] });
  assert.doesNotMatch(texto, /Sin borrar/);
  assert.equal(texto.match(/^citas › cita$/gm).length, 1);
  assert.match(texto, /✓ crea\n {2}✗ borra/);
  assert.match(texto, /○ crea — no verificada: 409 x/);
  assert.match(texto, /Tests: 1 passed, 1 failed, 1 no verificadas, 3 total {3}Errores 500: 0/);
});

test('el texto dice qué registros quedaron sin borrar', () => {
  const texto = textoDe(RESULTADOS, { errores500: [], sinBorrar: ['/api/citas/cita/1'] });
  assert.match(texto, /Sin borrar: \/api\/citas\/cita\/1/);
});
