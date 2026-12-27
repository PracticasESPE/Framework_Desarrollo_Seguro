'use strict';
// Qué significa la respuesta a una operación con datos genéricos, y qué se puede crear.

// Las excepciones que lanzan las reglas de negocio (ver orchestrator/llm/prompts/logica.py).
const RECHAZOS_DE_REGLA = new Set([400, 404, 409]);
// Mensajes que pone la plantilla (filtro de errores y servicio) con esos mismos estados: sobre un
// registro recién creado y una ruta publicada son fallos, no reglas.
const DE_LA_PLANTILLA = /^(La ruta no existe|No existe ningún registro de |Un identificador de otra entidad )/;

const LARGO_MOTIVO = 200;

// El mensaje lo escribe el servicio y acaba en el resumen del job: en una línea y sin «`».
function motivoDe(status, mensaje) {
  const texto = `${status} ${[mensaje ?? []].flat().join('; ')}`;
  return texto.replace(/[`\r\n]+/g, ' ').trim().slice(0, LARGO_MOTIVO);
}

function clasificar(respuesta, esperado) {
  if (respuesta.status === esperado) return { resultado: 'ok' };
  const mensaje = respuesta.body?.message;
  const motivo = motivoDe(respuesta.status, mensaje);
  // La validación de los DTO responde con una lista; una regla, con un solo texto.
  const regla =
    RECHAZOS_DE_REGLA.has(respuesta.status) &&
    typeof mensaje === 'string' &&
    !DE_LA_PLANTILLA.test(mensaje);
  return { resultado: regla ? 'regla' : 'fallo', motivo };
}

const VALOR_REPETIDO = /^Ya existe un registro/;

/** El 409 de la base es lo esperado; el de una regla, con su propio mensaje, no prueba nada. */
function clasificarRepetido(respuesta) {
  if (respuesta.status === 201) return { resultado: 'ok' };
  if (VALOR_REPETIDO.test(respuesta.body?.message)) return { resultado: 'ok' };
  return clasificar(respuesta, 201);
}

/** Los campos cuyo valor no se puede repetir, incluidas las referencias únicas. */
function camposUnicos(entidad) {
  const referencias = entidad.referencias.filter((referencia) => referencia.unica);
  return [...entidad.unicos, ...referencias].map(({ campo }) => campo);
}

/** Con referencias obligatorias en ciclo no se puede crear el primer registro desde la API. */
function sePuedeCrear(entidad, entidades, vistas = new Set()) {
  if (vistas.has(entidad.nombre)) return false;
  const camino = new Set([...vistas, entidad.nombre]);
  return entidad.referencias.every((referencia) =>
    sePuedeCrear(entidades.find((e) => e.nombre === referencia.entidad), entidades, camino),
  );
}

module.exports = { camposUnicos, clasificar, clasificarRepetido, sePuedeCrear };
