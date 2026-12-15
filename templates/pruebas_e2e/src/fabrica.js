'use strict';
// Crea registros (y antes sus padres) y borra después todo lo creado.
const { clasificar } = require('./ciclo');
const { cuerpoUnico } = require('./datos');

function errorDeCreacion(entidad, respuesta) {
  const { resultado, motivo } = clasificar(respuesta, 201);
  const error = new Error(`no se pudo crear ${entidad.nombre}: ${motivo}`);
  error.resultado = resultado;
  return error;
}

/** `llamar(metodo, ruta, cuerpo)` devuelve `{status, body}`. */
function crearFabrica(llamar, entidades) {
  const creados = [];
  const padres = new Map();

  async function crear(entidad, cuerpo) {
    const enviado = cuerpo ?? (await cuerpoDe(entidad));
    const respuesta = await llamar('post', entidad.ruta, enviado);
    if (respuesta.status === 201) creados.push(`${entidad.ruta}/${respuesta.body.id}`);
    return { ...respuesta, enviado };
  }

  async function idDelPadre({ entidad: nombre, unica }) {
    if (!unica && padres.has(nombre)) return padres.get(nombre);
    const padre = entidades.find((e) => e.nombre === nombre);
    const respuesta = await crear(padre);
    if (respuesta.status !== 201) throw errorDeCreacion(padre, respuesta);
    padres.set(nombre, respuesta.body.id);
    return respuesta.body.id;
  }

  async function cuerpoDe(entidad) {
    const cuerpo = cuerpoUnico(entidad);
    for (const referencia of entidad.referencias) {
      cuerpo[referencia.campo] = await idDelPadre(referencia);
    }
    return cuerpo;
  }

  /** Borra en orden inverso. Devuelve lo que no se pudo borrar. */
  async function limpiar() {
    const pendientes = [];
    for (const ruta of creados.splice(0).reverse()) {
      const { status } = await llamar('delete', ruta);
      if (status !== 204 && status !== 404) pendientes.push(ruta);
    }
    padres.clear();
    return pendientes;
  }

  return { crear, cuerpoDe, limpiar };
}

module.exports = { crearFabrica };
