'use strict';
// Pruebas end-to-end del sistema generado, a través de su gateway y con tokens de su Keycloak.
// Los datos salen de casos.json (framework integracion e2e) y lo que no se puede verificar, del
// sondeo previo.
const fs = require('node:fs');
const path = require('node:path');
const { randomUUID } = require('node:crypto');
const { camposUnicos } = require('./src/ciclo');
const { cuerpoUnico } = require('./src/datos');
const { crearContexto, REPORTE } = require('./src/contexto');

const contexto = crearContexto();
const sondeo = JSON.parse(fs.readFileSync(path.join(REPORTE, 'sondeo.json'), 'utf8'));
const CAMPO_DESCONOCIDO = 'campoDesconocido';
const TAMANO = 100;

/** La prueba, u omitida con el motivo si una regla del servicio rechaza los datos genéricos. */
function caso(titulo, estado, prueba) {
  if (estado.resultado === 'regla') it.skip(`${titulo} — no verificada: ${estado.motivo}`, prueba);
  else it(titulo, prueba);
}

function sinSensibles(entidad, registro) {
  for (const campo of entidad.sensibles) expect(Object.keys(registro)).not.toContain(campo);
}

/** Lo enviado, sin lo que la API no devuelve. */
function visibles(entidad, enviado) {
  return Object.fromEntries(
    Object.entries(enviado).filter(([campo]) => !entidad.sensibles.includes(campo)),
  );
}

function pruebasSinDatos(llamar, entidad) {
  it('lista con su token (200)', async () => {
    const respuesta = await llamar('get', entidad.ruta);

    expect(respuesta.status).toBe(200);
    expect(respuesta.body).toHaveProperty('elementos');
    sinSensiblesEn(entidad, respuesta.body);
  });

  it('un id inexistente responde 404', async () => {
    const respuesta = await llamar('get', `${entidad.ruta}/${randomUUID()}`);

    expect(respuesta.status).toBe(404);
  });

  it('un campo desconocido responde 400', async () => {
    const referencias = entidad.referencias.map((r) => [r.campo, randomUUID()]);
    const cuerpo = { ...cuerpoUnico(entidad), ...Object.fromEntries(referencias) };

    const respuesta = await llamar('post', entidad.ruta, { ...cuerpo, [CAMPO_DESCONOCIDO]: 1 });

    expect(respuesta.status).toBe(400);
    expect([respuesta.body.message].flat().join(' ')).toContain(CAMPO_DESCONOCIDO);
  });
}

function sinSensiblesEn(entidad, lista) {
  lista.elementos.forEach((registro) => sinSensibles(entidad, registro));
}

/** La página donde cae lo recién creado: la lista va de lo más antiguo a lo más nuevo. */
async function ultimaPagina(llamar, ruta) {
  const primera = await llamar('get', `${ruta}?pagina=1&tamano=${TAMANO}`);
  const paginas = Math.ceil(primera.body.total / TAMANO);
  if (paginas <= 1) return primera;
  return llamar('get', `${ruta}?pagina=${paginas}&tamano=${TAMANO}`);
}

/** Crea un registro, que las pruebas necesitan, y devuelve su respuesta y su ruta. */
async function crearUno(fabrica, entidad) {
  const creado = await fabrica.crear(entidad);
  expect(creado.status).toBe(201);
  return { creado, ruta: `${entidad.ruta}/${creado.body.id}` };
}

function pruebaDeCreacion(llamar, fabrica, { entidad, estado }) {
  caso('crea (201), lee el registro y lo lista (200)', estado.crear, async () => {
    const { creado, ruta } = await crearUno(fabrica, entidad);

    const leido = await llamar('get', ruta);
    const lista = await ultimaPagina(llamar, entidad.ruta);

    expect(creado.body).toMatchObject(visibles(entidad, creado.enviado));
    expect(leido.body).toEqual(creado.body);
    expect(lista.body.elementos.map((r) => r.id)).toContain(creado.body.id);
    sinSensibles(entidad, leido.body);
    sinSensiblesEn(entidad, lista.body);
  });
}

function pruebaDeActualizacion(llamar, fabrica, { entidad, estado }) {
  const titulo = 'actualiza y guarda el cambio (200)';
  if (!entidad.cambio) {
    it.skip(`${titulo} — no verificada: no hay ningún campo que se pueda cambiar`, () => {});
    return;
  }
  caso(titulo, estado.actualizar, async () => {
    const { ruta } = await crearUno(fabrica, entidad);
    const { campo, valor } = entidad.cambio;

    const cambiado = await llamar('patch', ruta, { [campo]: valor });
    const leido = await llamar('get', ruta);

    expect(cambiado.status).toBe(200);
    expect(leido.body).toEqual(cambiado.body);
    expect(leido.body[campo]).toEqual(valor);
    sinSensibles(entidad, cambiado.body);
  });
}

function pruebaDeBorrado(llamar, fabrica, { entidad, estado }) {
  caso('borra (204) y después responde 404', estado.borrar, async () => {
    const { ruta } = await crearUno(fabrica, entidad);

    const borrado = await llamar('delete', ruta);
    const leido = await llamar('get', ruta);

    expect(borrado.status).toBe(204);
    expect(leido.status).toBe(404);
  });
}

/** Un caso por campo único: repetir solo ese, para que uno no tape la falta de otro. */
function pruebasDeRepetidos(fabrica, { entidad, estado }) {
  for (const campo of camposUnicos(entidad)) {
    caso(`repetir ${campo} responde 409`, estado.repetidos?.[campo] ?? estado.crear, async () => {
      const { creado } = await crearUno(fabrica, entidad);
      const cuerpo = await fabrica.cuerpoDe(entidad);

      const repetido = await fabrica.crear(entidad, { ...cuerpo, [campo]: creado.enviado[campo] });

      expect(repetido.status).toBe(409);
      expect(repetido.body.message).toMatch(/^Ya existe un registro/);
    });
  }
}

function pruebasConDatos(llamar, fabrica, datos) {
  pruebaDeCreacion(llamar, fabrica, datos);
  pruebaDeActualizacion(llamar, fabrica, datos);
  pruebaDeBorrado(llamar, fabrica, datos);
  pruebasDeRepetidos(fabrica, datos);
}

function pruebasDeAcceso(servicio) {
  const { ruta } = servicio.entidades[0];
  const sinToken = (jwt) => contexto.gateway.llamar({ metodo: 'get', ruta, jwt });
  const otro = contexto.casos.servicios.find((s) => s.servicio !== servicio.servicio);

  it('sin token responde 401', async () => {
    expect((await sinToken()).status).toBe(401);
  });

  it('con un token mal formado responde 401', async () => {
    expect((await sinToken('no-es-un-token')).status).toBe(401);
  });

  if (!otro) return;
  it(`con el token de ${otro.servicio} responde 401`, async () => {
    expect((await sinToken(await contexto.gateway.token(otro.cliente))).status).toBe(401);
  });
}

for (const servicio of contexto.casos.servicios) {
  describe(servicio.servicio, () => {
    pruebasDeAcceso(servicio);

    for (const entidad of servicio.entidades) {
      describe(entidad.nombre, () => {
        const llamar = contexto.conToken(servicio);
        const fabrica = contexto.fabricaDe(servicio);
        const estado = sondeo[`${servicio.servicio}.${entidad.nombre}`];

        afterEach(() => fabrica.limpiar());

        pruebasSinDatos(llamar, entidad);
        pruebasConDatos(llamar, fabrica, { entidad, estado });
      });
    }
  });
}

// Con todo «no verificado» la suite no habría probado nada: no puede terminar en verde.
it('se pudo crear al menos una entidad', () => {
  expect(Object.values(sondeo).some((estado) => estado.crear.resultado === 'ok')).toBe(true);
});
