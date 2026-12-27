// Prueba de punta a punta del event bus del sistema (fase 7, #84): RabbitMQ entre dos servicios.
//
// Uso: node scripts/probar-eventos.mjs <carpeta del sistema> <ruta> <cuerpo en JSON>
//      p. ej. ... salida/demo /api/pedidos/pedido '{"estado":"pendiente","total":25.5,...}'
//      (con el Compose levantado y las tablas creadas)
//
// Con el consumidor detenido crea tres registros a través del gateway y comprueba:
//   - el servicio responde 201 a cada uno;
//   - los tres eventos esperan en la cola del consumidor (la cola es durable);
//   - al volver a arrancar, el consumidor los procesa todos y la cola queda vacía.
// Lee las contraseñas del .env del sistema y nunca imprime tokens ni contraseñas.
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { request } from 'node:https';
import { join } from 'node:path';

const [carpeta, ruta, cuerpo] = process.argv.slice(2);
if (!cuerpo) {
  console.error('Uso: node scripts/probar-eventos.mjs <carpeta del sistema> <ruta> <cuerpo JSON>');
  process.exit(2);
}
const EVENTOS = 3;
const ESPERA_MAXIMA_S = 60;

const env = Object.fromEntries(
  readFileSync(join(carpeta, '.env'), 'utf8')
    .split(/\r?\n/)
    .filter((l) => l && !l.startsWith('#') && l.includes('='))
    .map((l) => [l.slice(0, l.indexOf('=')), l.slice(l.indexOf('=') + 1)]),
);
const realm = JSON.parse(readFileSync(join(carpeta, 'keycloak', 'realm.json'), 'utf8')).realm;
const sistema = JSON.parse(readFileSync(join(carpeta, 'sistema.json'), 'utf8'));
const productor = sistema.servicios.find((s) => ruta.startsWith(`${s.prefijo}/`));
const consumidor = sistema.servicios.find((s) =>
  s.eventos?.consume.includes(productor?.servicio),
);
if (!consumidor) {
  console.error(`Ningún servicio escucha los eventos de la ruta ${ruta}`);
  process.exit(2);
}
const COLA = `${consumidor.servicio}.eventos`;

function compose(...args) {
  const r = spawnSync('docker', ['compose', ...args], { encoding: 'utf8', cwd: carpeta });
  if (r.status !== 0) throw new Error(`docker compose ${args[0]}: ${(r.stderr ?? '').trim()}`);
  return `${r.stdout ?? ''}${r.stderr ?? ''}`;
}

async function token() {
  const puerto = env.KEYCLOAK_PORT || '8180';
  const respuesta = await fetch(
    `http://127.0.0.1:${puerto}/realms/${realm}/protocol/openid-connect/token`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      signal: AbortSignal.timeout(10_000),
      body: new URLSearchParams({
        grant_type: 'password',
        client_id: `${productor.servicio}-cli`,
        username: 'prueba',
        password: env.KEYCLOAK_PRUEBA_PASSWORD ?? '',
      }),
    },
  );
  if (!respuesta.ok) throw new Error(`Keycloak respondió ${respuesta.status}`);
  return (await respuesta.json()).access_token;
}

// Con node:https y no con fetch: así la excepción al certificado vale solo para esta llamada.
// El gateway es el de este equipo (127.0.0.1) y su certificado es autofirmado.
function enviar(jwt) {
  const opciones = {
    host: '127.0.0.1',
    port: env.GATEWAY_HTTPS_PORT || '8443',
    path: ruta,
    method: 'POST',
    headers: { Authorization: `Bearer ${jwt}`, 'Content-Type': 'application/json' },
    rejectUnauthorized: false,
    timeout: 10_000,
  };
  return new Promise((resolver, rechazar) => {
    const peticion = request(opciones, (respuesta) => {
      let texto = '';
      respuesta.on('data', (parte) => (texto += parte));
      respuesta.on('end', () => resolver({ estado: respuesta.statusCode, texto }));
    });
    peticion.on('timeout', () => peticion.destroy(new Error('el gateway no respondió')));
    peticion.on('error', rechazar);
    peticion.end(cuerpo);
  });
}

async function crear(jwt) {
  const { estado, texto } = await enviar(jwt);
  if (estado !== 201) console.log(`    respuesta ${estado}: ${texto.slice(0, 300)}`);
  return { estado, id: estado === 201 ? JSON.parse(texto).id : undefined };
}

function enCola() {
  const salida = compose('exec', '-T', 'rabbitmq', 'rabbitmqctl', '-q', 'list_queues', 'name', 'messages');
  const fila = salida.split('\n').find((l) => l.startsWith(`${COLA}\t`));
  return fila ? Number(fila.split('\t')[1]) : -1;
}

// Vuelve a mirar hasta que la cola tenga los mensajes esperados o se agote la espera.
async function colaCon(esperados) {
  const limite = Date.now() + ESPERA_MAXIMA_S * 1000;
  let actual = enCola();
  while (actual !== esperados && Date.now() < limite) {
    await new Promise((seguir) => setTimeout(seguir, 1000));
    actual = enCola();
  }
  return actual;
}

let fallos = 0;
function comprobar(prueba, obtenido, esperado) {
  const bien = obtenido === esperado;
  if (!bien) fallos++;
  console.log(`  ${bien ? 'OK   ' : 'FALLA'} ${prueba}: ${obtenido} (esperado ${esperado})`);
}

console.log(`Eventos de ${productor.servicio} hacia ${consumidor.servicio} (cola ${COLA})`);
// El token antes de detener nada: si Keycloak no responde, el consumidor sigue en marcha.
const jwt = await token();
const ids = [];
// Con Ctrl+C no se ejecuta el «finally»: se arranca el consumidor antes de salir.
process.once('SIGINT', () => {
  compose('start', consumidor.servicio);
  process.exit(130);
});
try {
  compose('stop', consumidor.servicio);
  for (let i = 1; i <= EVENTOS; i++) {
    const { estado, id } = await crear(jwt);
    comprobar(`creación ${i} en ${ruta}`, estado, 201);
    ids.push(id);
  }
  comprobar(`mensajes en espera con ${consumidor.servicio} detenido`, await colaCon(EVENTOS), EVENTOS);
} finally {
  compose('start', consumidor.servicio);
}
comprobar(`mensajes en espera tras arrancar ${consumidor.servicio}`, await colaCon(0), 0);
const registro = compose('logs', '--no-color', consumidor.servicio);
const lineas = registro.split('\n').filter((l) => l.includes('Evento recibido'));
// Se cuentan los registros creados que llegaron, no las líneas: una reentrega no compensa otro.
const recibidos = ids.map((id) => id && lineas.find((l) => l.includes(id))).filter(Boolean);
comprobar('eventos registrados por el consumidor', recibidos.length, EVENTOS);
// Sin los códigos de color que NestJS pone en el registro.
const sinColor = (texto) => texto.replace(/\u001b\[\d+(;\d+)*m/g, '');
for (const linea of recibidos) console.log(`    ${sinColor(linea.slice(linea.indexOf('Evento recibido')))}`);
console.log(fallos === 0 ? 'Todo correcto.' : `${fallos} comprobaciones fallaron.`);
process.exit(fallos === 0 ? 0 : 1);
