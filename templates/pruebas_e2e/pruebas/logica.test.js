'use strict';
// Lógica de la suite e2e que no necesita el sistema levantado: node --test templates/pruebas_e2e/pruebas/
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { clasificar, sePuedeCrear } = require('../src/ciclo');
const { exigirRuta, leerConfiguracion } = require('../src/configuracion');
const { cuerpoUnico } = require('../src/datos');
const { crearFabrica } = require('../src/fabrica');
const { conReintentos } = require('../src/reintentos');

const ENV = 'KEYCLOAK_PRUEBA_PASSWORD=clave-de-prueba\n# comentario\nGATEWAY_HTTPS_PORT=9443\n';

test('la configuración sale del .env del sistema y el entorno manda', () => {
  const config = leerConfiguracion({ KEYCLOAK_PORT: '9180' }, ENV, 'sistema-x');
  assert.equal(config.gateway, 'https://127.0.0.1:9443');
  assert.equal(config.keycloak, 'http://127.0.0.1:9180');
  assert.equal(config.clave, 'clave-de-prueba');
});

test('solo admite destinos de este equipo, antes de enviar la contraseña', () => {
  for (const url of ['https://ejemplo.com', 'https://127.0.0.1@ejemplo.com', 'https://localhost.ejemplo.com']) {
    assert.throws(() => leerConfiguracion({ GATEWAY_URL: url }, ENV, 'x'), /este equipo/);
    assert.throws(() => leerConfiguracion({ KEYCLOAK_URL: url }, ENV, 'x'), /este equipo/);
  }
});

test('del destino solo queda su origen', () => {
  const config = leerConfiguracion({ GATEWAY_URL: 'https://localhost/base/' }, ENV, 'x');
  assert.equal(config.gateway, 'https://localhost');
});

test('una ruta que no empieza por «/» cambiaría de servidor: se rechaza', () => {
  for (const ruta of ['@atacante.example/api', '.atacante.example/api', 'https://atacante.example']) {
    assert.throws(() => exigirRuta(ruta), /ruta/);
  }
  assert.equal(exigirRuta('/api/s/a'), '/api/s/a');
});

test('el motivo de un rechazo no rompe el resumen del job', () => {
  const body = { message: `fin\n\`\`\`\n## otro ${'x'.repeat(500)}` };
  const { motivo } = clasificar({ status: 409, body }, 201);
  assert.ok(!/[\n\r`]/.test(motivo));
  assert.ok(motivo.length <= 200);
});

test('sin contraseña de pruebas lo dice sin más detalles', () => {
  assert.throws(() => leerConfiguracion({}, '', 'x'), /KEYCLOAK_PRUEBA_PASSWORD/);
});

test('clasifica la respuesta esperada, el rechazo de una regla y el fallo', () => {
  const texto = { message: 'Máximo 2 pendientes' };
  assert.equal(clasificar({ status: 201, body: {} }, 201).resultado, 'ok');
  for (const status of [400, 404, 409]) {
    assert.equal(clasificar({ status, body: texto }, 201).resultado, 'regla');
  }
  const validacion = { message: ['total debe ser un número'] };
  assert.equal(clasificar({ status: 400, body: validacion }, 201).resultado, 'fallo');
  assert.equal(clasificar({ status: 500, body: texto }, 201).resultado, 'fallo');
  // El 404 de Traefik es texto plano: la ruta no está publicada.
  assert.equal(clasificar({ status: 404, body: {} }, 201).resultado, 'fallo');
});

test('los rechazos propios de la plantilla son fallos, no reglas de negocio', () => {
  for (const [status, message] of [
    [404, 'La ruta no existe'],
    [404, 'No existe ningún registro de Pedido con ese id'],
    [400, 'Un identificador de otra entidad no corresponde a ningún registro'],
  ]) {
    assert.equal(clasificar({ status, body: { message } }, 200).resultado, 'fallo', message);
  }
});

test('una fecha única es siempre futura y un texto corto también varía', () => {
  const entidad = {
    cuerpo: {},
    unicos: [
      { campo: 'dia', tipo: 'fecha' },
      { campo: 'hora', tipo: 'fecha_hora' },
      { campo: 'letra', tipo: 'texto', min: 1, max: 2 },
    ],
  };
  const muestras = Array.from({ length: 40 }, () => cuerpoUnico(entidad));
  assert.ok(muestras.every((m) => Date.parse(m.hora) > Date.now() && m.dia > '2026-01-01'));
  assert.ok(muestras.every((m) => m.letra.length >= 1 && m.letra.length <= 2));
  assert.ok(new Set(muestras.map((m) => m.letra)).size > 10);
});

test('los valores únicos cambian en cada llamada y respetan sus límites', () => {
  const entidad = {
    cuerpo: { codigo: 'x', correo: 'ana@ejemplo.com', numero: 1, fijo: 'igual' },
    unicos: [
      { campo: 'codigo', tipo: 'texto', min: 3, max: 8 },
      { campo: 'correo', tipo: 'correo' },
      { campo: 'numero', tipo: 'entero', min: 5, max: 2147483647 },
    ],
  };
  const [uno, dos] = [cuerpoUnico(entidad), cuerpoUnico(entidad)];
  assert.notEqual(uno.codigo, dos.codigo);
  assert.ok(uno.codigo.length >= 3 && uno.codigo.length <= 8);
  assert.notEqual(uno.correo, dos.correo);
  assert.match(uno.correo, /^[a-z0-9-]+@ejemplo\.com$/);
  assert.ok(Number.isInteger(uno.numero) && uno.numero >= 5);
  assert.equal(uno.fijo, 'igual');
});

const referencia = (entidad, unica = false) => ({ campo: `${entidad}Id`, entidad, unica });
const entidadDe = (nombre, referencias = []) => ({
  nombre, ruta: `/api/s/${nombre}`, cuerpo: {}, unicos: [], referencias, sensibles: [],
});

test('una referencia obligatoria en ciclo no se puede crear', () => {
  const entidades = [entidadDe('a', [referencia('b')]), entidadDe('b', [referencia('a')])];
  assert.equal(sePuedeCrear(entidades[0], entidades), false);
  assert.equal(sePuedeCrear(entidadDe('c'), entidades), true);
});

function gatewayFalso() {
  const llamadas = [];
  let creados = 0;
  const llamar = async (metodo, ruta, cuerpo) => {
    llamadas.push(`${metodo} ${ruta}`);
    if (metodo === 'delete') return { status: 204, body: {} };
    creados += 1;
    return { status: 201, body: { id: String(creados), ...cuerpo } };
  };
  return { llamar, llamadas };
}

test('crea antes los padres, reutiliza los no únicos y borra en orden inverso', async () => {
  const entidades = [
    entidadDe('padre'),
    entidadDe('unico'),
    entidadDe('hija', [referencia('padre'), referencia('unico', true)]),
  ];
  const { llamar, llamadas } = gatewayFalso();
  const fabrica = crearFabrica(llamar, entidades);
  await fabrica.crear(entidades[2]);
  await fabrica.crear(entidades[2]);
  assert.equal(llamadas.filter((l) => l === 'post /api/s/padre').length, 1);
  assert.equal(llamadas.filter((l) => l === 'post /api/s/unico').length, 2);
  llamadas.length = 0;
  assert.deepEqual(await fabrica.limpiar(), []);
  assert.equal(llamadas[0], 'delete /api/s/hija/5');
  assert.equal(llamadas.at(-1), 'delete /api/s/padre/1');
});

test('si un padre no se puede crear, el error dice cuál y por qué', async () => {
  const entidades = [entidadDe('padre'), entidadDe('hija', [referencia('padre')])];
  const llamar = async () => ({ status: 409, body: { message: 'No permitido' } });
  const fabrica = crearFabrica(llamar, entidades);
  await assert.rejects(fabrica.crear(entidades[1]), (error) => {
    assert.equal(error.resultado, 'regla');
    assert.match(error.message, /padre.*409 No permitido/);
    return true;
  });
});

test('ante un 429 espera lo que pide Retry-After y no devuelve cabeceras', async () => {
  const esperas = [];
  const respuestas = [{ status: 429, reintentarEn: '2' }, { status: 200, body: { id: 1 }, reintentarEn: '9' }];
  const respuesta = await conReintentos(async () => respuestas.shift(), async (ms) => esperas.push(ms));
  assert.deepEqual(esperas, [2000]);
  assert.deepEqual(respuesta, { status: 200, body: { id: 1 } });
});

test('deja de insistir en el quinto 429 y acota la espera', async () => {
  const esperas = [];
  let intentos = 0;
  const enviar = async () => {
    intentos += 1;
    return { status: 429, body: {}, reintentarEn: '3600' };
  };
  const respuesta = await conReintentos(enviar, async (ms) => esperas.push(ms));
  assert.equal(intentos, 5);
  assert.equal(respuesta.status, 429);
  assert.deepEqual(esperas, [60000, 60000, 60000, 60000]);
});
