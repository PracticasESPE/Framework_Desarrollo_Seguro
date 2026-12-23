// Prueba de que un servicio no accede a la base de otro (fase 7, #88: Database per Service).
//
// Uso: node scripts/probar-aislamiento-bd.mjs <carpeta del sistema>
//      (con el Compose del sistema levantado: docker compose up -d)
//
// Desde dentro de los contenedores en marcha comprueba:
//   - cada base está en una red interna (internal: true) que solo comparte con su servicio;
//   - cada servicio llega a su base (puerto 5432), por nombre y por IP;
//   - ningún servicio llega a la base de otro: ni por nombre (no lo resuelve) ni por su IP;
//   - ni el gateway (Traefik y su validador), ni Keycloak, ni RabbitMQ llegan a ninguna base.
// Solo abre y cierra conexiones TCP: no usa contraseñas ni toca los datos.
//
// Las comprobaciones de conexión son independientes y las negativas esperan varios segundos a que
// la conexión falle: se lanzan en grupos (AISLAMIENTO_PARALELO, 8 por defecto) y el informe sale
// en el mismo orden de siempre. Una a una, con 6 servicios, tardaban más de 4 minutos en CI.
import { execFile, spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { promisify } from 'node:util';

const carpeta = process.argv[2];
if (!carpeta) {
  console.error('Uso: node scripts/probar-aislamiento-bd.mjs <carpeta del sistema>');
  process.exit(2);
}
const PUERTO_BD = 5432;
const ESPERA_S = 3;
// Lo que se pasa a un shell dentro del contenedor: solo nombres de servicio o direcciones IP.
const DESTINO_SEGURO = /^[a-z0-9][a-z0-9.-]*$/;

const PARALELO = Math.max(1, Number(process.env.AISLAMIENTO_PARALELO) || 8);
const ejecutarArchivo = promisify(execFile);

function docker(args, opciones = {}) {
  const r = spawnSync('docker', args, { encoding: 'utf8', cwd: carpeta, ...opciones });
  return { codigo: r.status, salida: (r.stdout ?? '').trim(), error: (r.stderr ?? '').trim() };
}

// Lo mismo que docker(), sin bloquear: varias comprobaciones pueden esperar a la vez.
async function dockerAsync(args) {
  try {
    const { stdout, stderr } = await ejecutarArchivo('docker', args, { encoding: 'utf8', cwd: carpeta });
    return { codigo: 0, salida: stdout.trim(), error: stderr.trim() };
  } catch (fallo) {
    const codigo = typeof fallo.code === 'number' ? fallo.code : null;
    return { codigo, salida: (fallo.stdout ?? '').trim(), error: (fallo.stderr ?? '').trim() };
  }
}

// Ejecuta las tareas de a `limite` a la vez; los resultados quedan en el orden de las tareas.
async function enParalelo(tareas, limite) {
  const resultados = new Array(tareas.length);
  let siguiente = 0;
  async function trabajador() {
    while (siguiente < tareas.length) {
      const i = siguiente++;
      resultados[i] = await tareas[i]();
    }
  }
  await Promise.all(Array.from({ length: Math.min(limite, tareas.length) }, trabajador));
  return resultados;
}

function contenedor(servicio) {
  const { salida } = docker(['compose', 'ps', '-q', servicio]);
  if (!salida) throw new Error(`El servicio ${servicio} no está en marcha: docker compose up -d`);
  return salida.split('\n')[0];
}

function redes(id) {
  return JSON.parse(docker(['inspect', '-f', '{{json .NetworkSettings.Networks}}', id]).salida);
}

// Resolver un nombre que el contenedor no ve tarda unos 4 s (lo pregunta fuera antes de fallar).
const ESPERA_TOTAL_S = 10;
const SIN_RESPUESTA = 124; // código de salida de `timeout`

// Intenta abrir una conexión TCP desde dentro de un contenedor. Cada imagen trae su herramienta.
// Con Node primero resuelve el nombre, para distinguir «no existe para mí» de «no me deja pasar».
const CONECTAR_CON_NODE =
  'const [h,p]=process.argv.slice(1);' +
  "require('dns').lookup(h,(e,a)=>{" +
  "if(e){console.log('nombre no resuelto, '+e.code);process.exit(1)}" +
  "const s=require('net').connect(+p,a);" +
  `s.setTimeout(${ESPERA_S * 1000});` +
  "s.on('connect',()=>process.exit(0))" +
  ".on('error',x=>{console.log(x.code);process.exit(1)})" +
  ".on('timeout',()=>{console.log('sin respuesta');process.exit(1)})})";

async function conecta(id, herramienta, destino) {
  if (!DESTINO_SEGURO.test(destino)) throw new Error(`destino no válido: ${destino}`);
  const ordenes = {
    node: ['/nodejs/bin/node', '-e', CONECTAR_CON_NODE, destino, String(PUERTO_BD)],
    nc: ['sh', '-c', `timeout ${ESPERA_TOTAL_S} nc -z -w ${ESPERA_S} ${destino} ${PUERTO_BD}`],
    bash: [
      'bash',
      '-c',
      `timeout ${ESPERA_TOTAL_S} bash -c '</dev/tcp/${destino}/${PUERTO_BD}'`,
    ],
  };
  const r = await dockerAsync(['exec', id, ...ordenes[herramienta]]);
  if (r.codigo === 0) return 'conecta';
  let motivo = r.salida;
  if (!motivo && /bad address|resolve|Name or service|not known/i.test(r.error)) {
    motivo = 'nombre no resuelto';
  } else if (!motivo && r.codigo === SIN_RESPUESTA) {
    motivo = 'sin respuesta';
  }
  return `no conecta${motivo ? ` (${motivo})` : ''}`;
}

const sistema = JSON.parse(readFileSync(join(carpeta, 'sistema.json'), 'utf8'));
const servicios = sistema.servicios.filter((s) => s.estructura_valida && !s.error).map((s) => s.servicio);
const ids = Object.fromEntries(servicios.map((s) => [s, contenedor(s)]));
const bases = Object.fromEntries(
  servicios.map((s) => {
    const id = contenedor(`${s}-db`);
    const [[red, datos]] = Object.entries(redes(id));
    return [s, { id, red, ip: datos.IPAddress }];
  }),
);

const filas = [];
let fallos = 0;
function comprobar(prueba, obtenido, esperado) {
  const bien = esperado instanceof RegExp ? esperado.test(obtenido) : obtenido === esperado;
  if (!bien) fallos++;
  filas.push(`${bien ? 'OK   ' : 'FALLA'} ${prueba}: ${obtenido}`);
}
const NO = /^no conecta/;

// Las comprobaciones de conexión se juntan y se lanzan después, todas en grupos.
const conexiones = [];
function comprobarConexion(prueba, conectar, esperado) {
  conexiones.push({ prueba, conectar, esperado });
}

console.log(`Sistema ${carpeta}`);

// 1. Las redes de datos: internas y solo con el servicio y su base.
for (const s of servicios) {
  const red = JSON.parse(docker(['network', 'inspect', bases[s].red, '-f', '{{json .}}']).salida);
  const contenedores = Object.keys(red.Containers ?? {});
  const miembros = contenedores.length
    ? docker([
        'inspect',
        '-f',
        '{{index .Config.Labels "com.docker.compose.service"}}',
        ...contenedores,
      ])
        .salida.split('\n')
        .sort()
    : [];
  comprobar(`red ${bases[s].red} es interna`, String(red.Internal), 'true');
  comprobar(`miembros de ${bases[s].red}`, miembros.join(', '), [s, `${s}-db`].sort().join(', '));
}

// 2 y 3. Cada servicio, con su base y con las de los demás.
for (const s of servicios) {
  for (const otro of servicios) {
    const esperado = otro === s ? 'conecta' : NO;
    comprobarConexion(`${s} -> ${otro}-db (por nombre)`, () => conecta(ids[s], 'node', `${otro}-db`), esperado);
    comprobarConexion(
      `${s} -> ${otro}-db (IP ${bases[otro].ip})`,
      () => conecta(ids[s], 'node', bases[otro].ip),
      esperado,
    );
  }
}

// 4. La infraestructura no llega a ninguna base.
const infraestructura = [
  ['traefik', 'nc'],
  ['gateway-auth', 'nc'],
  ['keycloak', 'bash'],
  ['rabbitmq', 'nc'],
];
for (const [nombre, herramienta] of infraestructura) {
  if (!docker(['compose', 'ps', '-q', nombre]).salida) continue; // RabbitMQ solo si hay eventos
  const id = contenedor(nombre);
  for (const s of servicios) {
    comprobarConexion(`${nombre} -> ${s}-db (por nombre)`, () => conecta(id, herramienta, `${s}-db`), NO);
    comprobarConexion(
      `${nombre} -> ${s}-db (IP ${bases[s].ip})`,
      () => conecta(id, herramienta, bases[s].ip),
      NO,
    );
  }
}

const obtenidos = await enParalelo(
  conexiones.map((c) => c.conectar),
  PARALELO,
);
conexiones.forEach((c, i) => comprobar(c.prueba, obtenidos[i], c.esperado));

for (const fila of filas) console.log(`  ${fila}`);
console.log(fallos === 0 ? 'Todo correcto: cada base solo la alcanza su servicio.' : `${fallos} comprobaciones fallaron.`);
process.exit(fallos === 0 ? 0 : 1);
