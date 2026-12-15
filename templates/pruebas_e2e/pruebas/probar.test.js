'use strict';
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { crearFabrica } = require('../src/fabrica');
const { probar } = require('../src/probar');

const ENTIDAD = {
  nombre: 'cuenta',
  ruta: '/api/s/cuenta',
  cuerpo: { correo: 'ana@ejemplo.com', nombre: 'Ana' },
  unicos: [{ campo: 'correo', tipo: 'correo' }],
  referencias: [],
  sensibles: [],
  cambio: { campo: 'nombre', valor: 'Eva' },
};
const servicio = { servicio: 's', entidades: [ENTIDAD] };

/** Un servicio que responde `alRepetir` al segundo registro que se le pide crear. */
function contextoCon(alRepetir, alCrear = { status: 201 }) {
  let altas = 0;
  const llamar = async (metodo, ruta, cuerpo) => {
    if (metodo === 'delete') return { status: 204, body: {} };
    if (metodo === 'patch') return { status: 200, body: {} };
    altas += 1;
    if (altas > 1) return alRepetir;
    return alCrear.status === 201 ? { status: 201, body: { id: '1', ...cuerpo } } : alCrear;
  };
  return { conToken: () => llamar, fabricaDe: () => crearFabrica(llamar, servicio.entidades) };
}

const repetidoCon = async (status, message) => {
  const estado = await probar(contextoCon({ status, body: { message } }), servicio, ENTIDAD);
  return estado.repetidos.correo.resultado;
};

test('el 409 de la base deja el caso de repetido para las pruebas', async () => {
  assert.equal(await repetidoCon(409, 'Ya existe un registro de Cuenta con ese valor único'), 'ok');
});

test('si el duplicado lo rechaza una regla con su mensaje, queda como no verificado', async () => {
  assert.equal(await repetidoCon(409, 'El correo ya está registrado'), 'regla');
});

test('si el duplicado se guarda, el caso se ejecuta para que falle', async () => {
  const contexto = contextoCon({ status: 201, body: { id: '2' } });
  const estado = await probar(contexto, servicio, ENTIDAD);
  assert.equal(estado.repetidos.correo.resultado, 'ok');
  assert.equal(estado.actualizar.resultado, 'ok');
  assert.equal(estado.borrar.resultado, 'ok');
});

test('lo que una regla no deja crear queda entero como no verificado', async () => {
  const rechazo = { status: 409, body: { message: 'No permitido' } };
  const estado = await probar(contextoCon(rechazo, rechazo), servicio, ENTIDAD);
  assert.equal(estado.crear.resultado, 'regla');
  assert.equal(estado.repetidos, undefined);
});
