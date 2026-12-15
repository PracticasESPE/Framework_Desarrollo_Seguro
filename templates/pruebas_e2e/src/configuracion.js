'use strict';
// De dónde salen las direcciones y la contraseña de pruebas: el .env del sistema, con el entorno
// por encima. La contraseña no se imprime nunca.
const LOCALES = new Set(['127.0.0.1', 'localhost']);

function variablesDe(texto) {
  const lineas = texto.split(/\r?\n/).filter((l) => l && !l.startsWith('#') && l.includes('='));
  return Object.fromEntries(
    lineas.map((l) => [l.slice(0, l.indexOf('=')), l.slice(l.indexOf('=') + 1)]),
  );
}

// La suite no comprueba el certificado autofirmado del gateway: solo vale en este equipo.
function exigirLocal(url) {
  if (!LOCALES.has(new URL(url).hostname)) {
    throw new Error(`Solo se admiten destinos en este equipo (127.0.0.1 o localhost), no ${new URL(url).host}`);
  }
  // Solo el origen: sin usuario, ruta ni barra final.
  return new URL(url).origin;
}

// La ruta se concatena al destino: sin «/» delante podría cambiar de servidor.
function exigirRuta(ruta) {
  if (!ruta.startsWith('/')) throw new Error(`No es una ruta del sistema: ${ruta.slice(0, 80)}`);
  return ruta;
}

function leerConfiguracion(entorno, textoEnv, realm) {
  const variables = { ...variablesDe(textoEnv), ...entorno };
  const gateway = variables.GATEWAY_URL || `https://127.0.0.1:${variables.GATEWAY_HTTPS_PORT || '8443'}`;
  const keycloak = variables.KEYCLOAK_URL || `http://127.0.0.1:${variables.KEYCLOAK_PORT || '8180'}`;
  const config = { gateway: exigirLocal(gateway), keycloak: exigirLocal(keycloak), realm };
  const clave = variables.KEYCLOAK_PRUEBA_PASSWORD;
  if (!clave) throw new Error('Falta KEYCLOAK_PRUEBA_PASSWORD en el .env del sistema');
  return { ...config, clave };
}

module.exports = { exigirRuta, leerConfiguracion };
