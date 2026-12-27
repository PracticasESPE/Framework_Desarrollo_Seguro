'use strict';
// El gateway admite 100 peticiones por minuto y servicio: ante un 429 se espera. Lo rechaza antes
// de llegar al servicio, así que repetir cualquier método es seguro.
const INTENTOS = 5;
const ESPERA_MAXIMA_S = 60;

const dormir = (ms) => new Promise((listo) => setTimeout(listo, ms));

async function conReintentos(enviar, esperar = dormir) {
  let respuesta = await enviar();
  for (let intento = 1; respuesta.status === 429 && intento < INTENTOS; intento += 1) {
    const pedidos = Number(respuesta.reintentarEn) || 1;
    await esperar(Math.min(Math.max(pedidos, 1), ESPERA_MAXIMA_S) * 1000);
    respuesta = await enviar();
  }
  return { status: respuesta.status, body: respuesta.body };
}

module.exports = { conReintentos };
