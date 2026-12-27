// Prueba de punta a punta del realm generado por sistema (fase 7, #86).
//
// Uso: node scripts/probar-realm.mjs <carpeta del sistema>
//      (con el Compose del sistema levantado: docker compose up -d)
//
// Para cada servicio pide un token a su Keycloak con el cliente <servicio>-cli y el usuario
// «prueba», y llama a la primera entidad del servicio a través del gateway (Traefik). Comprueba:
//   - con su token, el servicio responde 200;
//   - el emisor (iss) es el del realm del sistema y la audiencia, la del servicio;
//   - el token de un servicio no sirve en otro (401): cada servicio exige su audiencia;
//   - sin token, 401.
// Lee las contraseñas del .env del sistema y nunca imprime tokens ni contraseñas.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const carpeta = process.argv[2];
if (!carpeta) {
  console.error('Uso: node scripts/probar-realm.mjs <carpeta del sistema>');
  process.exit(2);
}
const env = Object.fromEntries(
  readFileSync(join(carpeta, '.env'), 'utf8')
    .split(/\r?\n/)
    .filter((l) => l && !l.startsWith('#') && l.includes('='))
    .map((l) => [l.slice(0, l.indexOf('=')), l.slice(l.indexOf('=') + 1)]),
);
const realm = JSON.parse(readFileSync(join(carpeta, 'keycloak', 'realm.json'), 'utf8')).realm;
const sistema = JSON.parse(readFileSync(join(carpeta, 'sistema.json'), 'utf8'));
const puertoKeycloak = env.KEYCLOAK_PORT || '8180';
const gateway = `https://127.0.0.1:${env.GATEWAY_HTTPS_PORT || '8443'}`;
const emisorEsperado = `http://localhost:${puertoKeycloak}/realms/${realm}`;
// Solo en este equipo: el gateway usa un certificado autofirmado.
process.env.NODE_TLS_REJECT_UNAUTHORIZED = '0';

async function token(servicio) {
  const respuesta = await fetch(
    `http://127.0.0.1:${puertoKeycloak}/realms/${realm}/protocol/openid-connect/token`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({
        grant_type: 'password',
        client_id: `${servicio}-cli`,
        username: 'prueba',
        password: env.KEYCLOAK_PRUEBA_PASSWORD ?? '',
      }),
    },
  );
  if (!respuesta.ok) throw new Error(`Keycloak respondió ${respuesta.status} para ${servicio}-cli`);
  return (await respuesta.json()).access_token;
}

// Solo las afirmaciones públicas del token (la parte central), sin verificar la firma: eso lo
// hacen el gateway y el servicio.
function afirmaciones(jwt) {
  return JSON.parse(Buffer.from(jwt.split('.')[1], 'base64url').toString('utf8'));
}

async function llamar(servicio, jwt) {
  const entidad = servicio.entidades[0]?.ruta ?? `${servicio.prefijo}`;
  const respuesta = await fetch(`${gateway}${entidad}`, {
    headers: jwt ? { Authorization: `Bearer ${jwt}` } : {},
  });
  return respuesta.status;
}

const servicios = sistema.servicios.filter((s) => s.estructura_valida && !s.error);
const tokens = {};
const filas = [];
let fallos = 0;
function comprobar(prueba, obtenido, esperado) {
  const bien = obtenido === esperado;
  if (!bien) fallos++;
  filas.push(`${bien ? 'OK   ' : 'FALLA'} ${prueba}: ${obtenido} (esperado ${esperado})`);
}

for (const s of servicios) {
  tokens[s.servicio] = await token(s.servicio);
  const { iss, aud } = afirmaciones(tokens[s.servicio]);
  const audiencias = Array.isArray(aud) ? aud : [aud];
  comprobar(`emisor del token de ${s.servicio}`, iss, emisorEsperado);
  comprobar(`audiencia del token de ${s.servicio}`, audiencias.includes(`${s.servicio}-api`), true);
  comprobar(`${s.servicio} con su token`, await llamar(s, tokens[s.servicio]), 200);
}
for (const s of servicios) comprobar(`${s.servicio} sin token`, await llamar(s), 401);
for (const s of servicios) {
  for (const otro of servicios.filter((o) => o.servicio !== s.servicio)) {
    comprobar(`${s.servicio} con el token de ${otro.servicio}`, await llamar(s, tokens[otro.servicio]), 401);
  }
}

console.log(`Realm ${realm} (emisor ${emisorEsperado})`);
for (const fila of filas) console.log(`  ${fila}`);
console.log(fallos === 0 ? 'Todo correcto.' : `${fallos} comprobaciones fallaron.`);
process.exit(fallos === 0 ? 0 : 1);
