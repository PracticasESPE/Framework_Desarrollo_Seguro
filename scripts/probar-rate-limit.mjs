// Prueba del límite de peticiones del gateway Traefik (fase 7):
//   1) una ráfaga de peticiones desde una misma IP -> las primeras pasan (401) y después llega el 429
//   2) tras esperar un momento                      -> el gateway vuelve a atender
// El límite se aplica antes de la autenticación, así que no hace falta token: las peticiones
// que pasan el límite responden 401 (sin token) y las que lo superan, 429.
// Uso (con el Compose de la fase 7 levantado, desde la raíz del repo):
//   node scripts/probar-rate-limit.mjs
// Variables opcionales: GATEWAY_URL, PETICIONES (300), CONCURRENCIA (50), ESPERA_MS (2500; con 100 por minuto se recupera una petición cada 0,6 s).
// Acepta el certificado autofirmado del gateway solo para esta prueba.
import https from 'node:https';

const PUERTO = process.env.GATEWAY_HTTPS_PORT ?? 8443;
const URL_PRUEBA = process.env.GATEWAY_URL ?? `https://127.0.0.1:${PUERTO}/api/usuarios/usuario`;
const PETICIONES = Number(process.env.PETICIONES ?? 300);
const CONCURRENCIA = Number(process.env.CONCURRENCIA ?? 50);
const ESPERA_MS = Number(process.env.ESPERA_MS ?? 2500);

// El gateway local usa un certificado autofirmado: no verificarlo solo es aceptable en loopback.
const EQUIPOS_LOCALES = ['127.0.0.1', 'localhost', '[::1]'];
if (!EQUIPOS_LOCALES.includes(new URL(URL_PRUEBA).hostname)) {
  console.error('Esta prueba no verifica el certificado: solo admite 127.0.0.1, localhost o ::1.');
  process.exit(2);
}
const agente = new https.Agent({ rejectUnauthorized: false, keepAlive: true, maxSockets: CONCURRENCIA });

function pedir() {
  return new Promise((resolver, rechazar) => {
    const peticion = https.get(URL_PRUEBA, { agent: agente, timeout: 10_000 }, (respuesta) => {
      respuesta.resume();
      respuesta.on('end', () => resolver(respuesta.statusCode));
    });
    peticion.on('timeout', () => peticion.destroy(new Error('sin respuesta en 10 s')));
    peticion.on('error', rechazar);
  });
}

async function rafaga() {
  const codigos = [];
  let siguiente = 0;
  async function obrero() {
    while (siguiente < PETICIONES) {
      const numero = siguiente++;
      codigos[numero] = await pedir();
    }
  }
  await Promise.all(Array.from({ length: CONCURRENCIA }, obrero));
  return codigos;
}

function contar(codigos) {
  const total = {};
  for (const codigo of codigos) total[codigo] = (total[codigo] ?? 0) + 1;
  return total;
}

function registrar(nombre, ok, detalle) {
  console.log(`${ok ? 'OK   ' : 'FALLO'}  ${nombre.padEnd(46)} ${detalle}`);
  return ok;
}

console.log(`Gateway: ${URL_PRUEBA}`);
console.log(`Ráfaga de ${PETICIONES} peticiones con ${CONCURRENCIA} en paralelo...\n`);

let codigos;
try {
  codigos = await rafaga();
} catch (error) {
  console.error(`No se pudo llegar al gateway: ${error.message}. ¿Está levantado el Compose?`);
  process.exit(2);
}

const totales = contar(codigos);
for (const [codigo, cantidad] of Object.entries(totales).sort()) {
  console.log(`  HTTP ${codigo}: ${cantidad}`);
}
console.log('');

console.log(`Esperando ${ESPERA_MS} ms para que el límite se recupere...`);
await new Promise((resolver) => setTimeout(resolver, ESPERA_MS));
const despues = await pedir();

// Sin token, lo que pasa el límite debe llegar a la autenticación y recibir 401. Un 500, un 502 o
// un 200 significarían que la autenticación del gateway no está funcionando.
const pasan = codigos.filter((codigo) => codigo !== 429);
const resultados = [
  registrar('lo que pasa el límite lo rechaza la autenticación', pasan.length > 0 && pasan.every((c) => c === 401), `${pasan.length} peticiones, HTTP ${[...new Set(pasan)].join('/')}`),
  registrar('al superar la ráfaga llega el 429', (totales[429] ?? 0) > 0, `${totales[429] ?? 0} respuestas 429`),
  registrar('tras esperar, el gateway vuelve a atender (401)', despues === 401, `HTTP ${despues}`),
];
agente.destroy();
process.exit(resultados.every(Boolean) ? 0 : 1);
