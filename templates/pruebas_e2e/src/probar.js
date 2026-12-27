'use strict';
// Recorre una vez el ciclo de una entidad para saber qué operaciones admiten datos genéricos. Lo
// que rechaza una regla de negocio queda como «no verificado»; los demás fallos se ven en las
// pruebas.
const { camposUnicos, clasificar, clasificarRepetido, sePuedeCrear } = require('./ciclo');

const OK = { resultado: 'ok' };

const todas = (estado) => ({ crear: estado, actualizar: estado, borrar: estado });

/** Repite cada valor único con el registro `enviado` todavía guardado, como hará la prueba. */
async function probarRepetidos(fabrica, entidad, enviado) {
  const repetidos = {};
  for (const campo of camposUnicos(entidad)) {
    try {
      const cuerpo = await fabrica.cuerpoDe(entidad);
      const respuesta = await fabrica.crear(entidad, { ...cuerpo, [campo]: enviado[campo] });
      repetidos[campo] = clasificarRepetido(respuesta);
    } catch (error) {
      if (!error.resultado) throw error;
      repetidos[campo] = { resultado: error.resultado, motivo: error.message };
    }
  }
  return repetidos;
}

/** Actualiza y borra el registro recién creado, con lo que respondan las reglas. */
async function probarCambios(llamar, entidad, ruta) {
  let actualizar = OK;
  if (entidad.cambio) {
    const cambio = { [entidad.cambio.campo]: entidad.cambio.valor };
    actualizar = clasificar(await llamar('patch', ruta, cambio), 200);
  }
  return { actualizar, borrar: clasificar(await llamar('delete', ruta), 204) };
}

/** `contexto` da la fábrica de registros y las peticiones con el token de cada servicio. */
async function probar(contexto, servicio, entidad) {
  if (!sePuedeCrear(entidad, servicio.entidades)) {
    return todas({ resultado: 'regla', motivo: 'referencias obligatorias en ciclo' });
  }
  const fabrica = contexto.fabricaDe(servicio);
  try {
    const creado = await fabrica.crear(entidad);
    if (creado.status !== 201) return todas(clasificar(creado, 201));
    const repetidos = await probarRepetidos(fabrica, entidad, creado.enviado);
    const ruta = `${entidad.ruta}/${creado.body.id}`;
    const cambios = await probarCambios(contexto.conToken(servicio), entidad, ruta);
    return { crear: OK, repetidos, ...cambios };
  } catch (error) {
    // Solo un padre que no se pudo crear; lo demás (red, Keycloak) detiene la suite.
    if (!error.resultado) throw error;
    return todas({ resultado: error.resultado, motivo: error.message });
  } finally {
    await fabrica.limpiar();
  }
}

module.exports = { probar };
