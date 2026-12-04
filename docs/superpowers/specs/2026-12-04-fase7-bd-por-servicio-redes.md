# Fase 7: base PostgreSQL por servicio y redes separadas

Fecha: 04/12/2026 · Responsable: Abner · Issue #88 · Continúa
`2026-12-03-fase7-realm-por-sistema.md`

## Intención y por qué

El Compose de la fase 7 ya daba a cada servicio su PostgreSQL (`<servicio>-db`), con su usuario,
contraseña y volumen, y el Gate 2 bloqueaba que un servicio apuntara en sus variables a la base de
otro. Pero todos los contenedores estaban en una sola red (`red`). Cualquier servicio podía abrir
una conexión con la base de otro, y también Traefik, Keycloak o RabbitMQ: solo los frenaba la
contraseña. Se comprobó en el sistema de demostración antes del cambio:
`usuarios -> avisos-db:5432 CONECTA`.

Database per Service significa que **solo el dueño alcanza su base**. Si un servicio cae en manos
de un atacante (RCE, dependencia comprometida), no debe poder llegar a los datos de los demás.
Esta actividad lleva el patrón también a la red.

## Diseño

**Redes del Compose generado** (`orchestrator/integration/compose.py`):

| Red | Miembros | Interna |
|---|---|---|
| `gateway` | Traefik, `gateway-auth`, Keycloak y todos los servicios | No (Traefik y Keycloak publican puertos en 127.0.0.1) |
| `eventos` | RabbitMQ y los servicios que publican o escuchan | No (la consola se publica en 127.0.0.1) |
| `<servicio>-datos` | El servicio y su base, nadie más | **Sí** (`internal: true`) |

- La base solo está en su red de datos: no publica puertos y, al ser interna, tampoco sale a
  Internet. Ni el gateway, ni Keycloak, ni el broker comparten red con ninguna base.
- El servicio está en `gateway` (Traefik le llega y él descarga las claves de Keycloak), en su red
  de datos y, si usa eventos, en `eventos`. Un servicio sin eventos no ve al broker.
- Los nombres no chocan: un servicio es `[a-z][a-z0-9_]` y no lleva guiones, así que
  `<servicio>-datos` nunca coincide con `gateway` ni con `eventos`.

**Gate 2** (`policies/integracion/compose.rego`), dos reglas nuevas:

- `deny`: una base `X-db` comparte una red con otro servicio que tiene base propia (`Y`, con
  `Y-db` en el Compose) o con otra base. Las redes se leen como lista, como mapa o, si el servicio
  no dice nada, como la red `default` de Compose.
- `warn`: la base de un servicio del Compose está en una red que no es `internal: true`.

Las reglas solo miran servicios con base propia. Por eso no cambian el resultado de
`docker-compose.dev.yml` (la base de desarrollo no tiene su servicio en el Compose) ni bloquean
`docker-compose.dast.yml` (una sola base, que comparte red con Keycloak a propósito: la
infraestructura no es otro servicio con datos).

### Alternativas descartadas

- **Solo credenciales distintas (como antes):** una contraseña filtrada o un fallo de PostgreSQL
  bastan para llegar a la base de otro servicio. La red es la segunda barrera.
- **Una red por par servicio-gateway, sin `gateway` común:** también aislaría los servicios entre
  sí, pero Keycloak y Traefik tendrían que estar en todas esas redes, y eso pertenece al trabajo de
  la comunicación entre servicios, no al de las bases. Queda como pendiente.

## Fuera de alcance

- Aislar los servicios entre sí: hoy comparten `gateway` y uno podría llamar a otro sin pasar por
  Traefik. Cada servicio exige su token y su audiencia, así que la llamada se rechaza igual (401).
- Usuario de PostgreSQL sin privilegios de superusuario: `POSTGRES_USER` es el dueño de la base.
- Migraciones de Prisma: las bases siguen arrancando vacías.

## Verificación

- `tests/test_bd_por_servicio.py`: base, usuario, contraseña y volumen propios; cada red de datos
  interna y solo con su servicio; la infraestructura fuera de las redes de datos; el broker solo
  con los servicios con eventos. Además, el Gate 2 bloquea el Compose de antes (una sola red) y la
  red `default`, avisa si la red de datos no es interna y no bloquea los Compose del repositorio.
- `policies/integracion/compose_test.rego`: 7 pruebas nuevas (35 en total).
- En vivo, `node scripts/probar-aislamiento-bd.mjs <carpeta>` comprueba desde dentro de los
  contenedores:
  - cada servicio llega a su base por nombre y por IP;
  - ningún servicio llega a la base de otro: el nombre no se resuelve y la IP no responde;
  - Traefik, el validador, Keycloak y RabbitMQ no llegan a ninguna base.

  Además, `probar-realm.mjs` sigue en 10 de 10 y los eventos llegan de `usuarios` a `avisos`.
