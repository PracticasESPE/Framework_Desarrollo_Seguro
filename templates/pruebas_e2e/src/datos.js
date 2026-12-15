'use strict';
// Valores nuevos para los campos únicos: la suite se puede repetir sobre la misma base.
const { randomBytes, randomInt, randomUUID } = require('node:crypto');

const DIA_MS = 86_400_000;
const sufijo = () => randomBytes(8).toString('hex');

function texto({ min, max }) {
  const largo = Math.max(min, Math.min(16, max));
  return sufijo().repeat(Math.ceil(largo / 16)).slice(0, largo);
}

function numero({ min, max }) {
  const desde = Math.ceil(min);
  const hasta = Math.min(Math.floor(max), desde + 1_000_000);
  return hasta > desde ? randomInt(desde, hasta + 1) : min;
}

// Siempre futuras: una regla que no admita fechas pasadas no puede fallar solo a veces.
const fecha = () => new Date(Date.now() + (1 + randomInt(3650)) * DIA_MS + randomInt(DIA_MS));

// Un booleano o una enumeración únicos no se pueden variar: se libran borrando lo creado.
const NUEVOS = {
  texto,
  correo: () => `e2e-${sufijo()}@ejemplo.com`,
  entero: numero,
  decimal: numero,
  uuid: () => randomUUID(),
  fecha: () => fecha().toISOString().slice(0, 10),
  fecha_hora: () => fecha().toISOString(),
};

function cuerpoUnico(entidad) {
  const nuevos = entidad.unicos
    .filter((unico) => NUEVOS[unico.tipo])
    .map((unico) => [unico.campo, NUEVOS[unico.tipo](unico)]);
  return { ...entidad.cuerpo, ...Object.fromEntries(nuevos) };
}

module.exports = { cuerpoUnico };
