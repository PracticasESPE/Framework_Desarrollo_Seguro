# Sprint 5: Políticas de integración v2 (13/12)

Dos reglas nuevas de Conftest que **bloquean** el Gate 2: ningún contenedor corre como root y el
sistema de archivos va en solo lectura. Se adaptaron los dos Compose a las reglas: el de desarrollo
(`docker-compose.yml`) y el que genera la fase 7. La tabla completa de reglas está en
`policies/integracion/README.md`.

| Comprobación | Resultado |
|---|---|
| `conftest verify` (pruebas de las políticas) | **82 de 82** |
| `conftest test` sobre `docker-compose.yml` | **0 fallos**, 13 avisos |
| `conftest test` sobre el Compose generado (6 servicios de citas médicas) | **0 fallos**, 16 avisos |
| `conftest test` sobre el ejemplo inseguro | **17 fallos** (esperado) |

## Qué exige la v2

- `user` con un **UID numérico** distinto de 0, en cada servicio y en sus ganchos (`post_start`,
  `pre_stop`). No valen nombres como `postgres`: los resuelve la imagen, donde podrían ser UID 0.
- `read_only: true`. Lo que se escribe va en un volumen o en `tmpfs`.
- **Única excepción:** Keycloak en `start-dev` reescribe sus librerías al arrancar. Queda como aviso
  y sigue sin poder ser root. Está escrita en la política; un Compose no puede declarar excepciones.

La revisión de seguridad encontró formas de saltarse las reglas, y se corrigieron con su prueba:
`user: "+0"` (Docker lo arranca como root), ganchos como root, `privileged: "true"`, valores con
`${VAR}`, montar `/run` o `/etc/`, e `include`/`extends`. Además, `gate2.sh` se detiene si la
carpeta del sistema tiene otro archivo Compose o un `.env` con `COMPOSE_FILE`.

## Verificación con los contenedores levantados

| Qué se levantó | Resultado |
|---|---|
| Sistema generado (15 contenedores) | Todos sanos; 14 en solo lectura y Keycloak como excepción, todos sin root y con `cap_drop: ALL` |
| Aislamiento entre bases (`probar-aislamiento-bd.mjs`) | Cada base solo la alcanza su servicio |
| Gateway sin token, en las 6 rutas | 401 |
| RabbitMQ del sistema (cuando hay eventos) | Sano, UID 100 |
| Compose de desarrollo, con los perfiles `dast` y `benchmark` | Todos sanos; `conocimiento` termina con código 0 |
| Actualizar un entorno ya creado (mismos volúmenes) | Arranca sin migrar nada |
| Motor en solo lectura: generar un servicio, `npm ci`, Prisma, `tsc`, Jest y `opencode` | Jest 73 de 73 |

## Salida de `conftest test`

`docker-compose.yml`:

```text
WARN - docker-compose.yml - integracion.compose - [api] imagen sin digest sha256: la etiqueta puede cambiar de contenido
WARN - docker-compose.yml - integracion.compose - [conocimiento] imagen sin digest sha256: la etiqueta puede cambiar de contenido
WARN - docker-compose.yml - integracion.compose - [conocimiento] sin healthcheck: Compose no sabe cuándo el servicio está listo
WARN - docker-compose.yml - integracion.compose - [dast-keycloak] Keycloak en modo start-dev: solo para desarrollo local
WARN - docker-compose.yml - integracion.compose - [dast-keycloak] escribe en su sistema de archivos (excepción: start-dev reconstruye Quarkus al arrancar)
WARN - docker-compose.yml - integracion.compose - [dast-usuarios-db] la red 'dast' no es interna (internal: true): la base podría salir a Internet
WARN - docker-compose.yml - integracion.compose - [dast-usuarios] imagen sin digest sha256: la etiqueta puede cambiar de contenido
WARN - docker-compose.yml - integracion.compose - [keycloak] Keycloak en modo start-dev: solo para desarrollo local
WARN - docker-compose.yml - integracion.compose - [keycloak] escribe en su sistema de archivos (excepción: start-dev reconstruye Quarkus al arrancar)
WARN - docker-compose.yml - integracion.compose - [keycloak] sin 'no-new-privileges:true' en security_opt
WARN - docker-compose.yml - integracion.compose - [neo4j] sin 'no-new-privileges:true' en security_opt
WARN - docker-compose.yml - integracion.compose - [rabbitmq] sin 'no-new-privileges:true' en security_opt
WARN - docker-compose.yml - integracion.compose - [usuarios-db] sin 'no-new-privileges:true' en security_opt

26 tests, 13 passed, 13 warnings, 0 failures, 0 exceptions
```

Compose del sistema generado (se omiten 14 avisos de «imagen sin digest»):

```text
WARN - salida/sistema/docker-compose.yml - integracion.compose - [keycloak] Keycloak en modo start-dev: solo para desarrollo local
WARN - salida/sistema/docker-compose.yml - integracion.compose - [keycloak] escribe en su sistema de archivos (excepción: start-dev reconstruye Quarkus al arrancar)

26 tests, 10 passed, 16 warnings, 0 failures, 0 exceptions
```

Ejemplo inseguro (`policies/integracion/ejemplos/compose-inseguro.yml`), fallos de las reglas nuevas:

```text
FAIL - ... [api] user 'root' es root o no se puede comprobar
FAIL - ... [api] sin 'read_only: true': un atacante podría escribir en el contenedor; usa tmpfs o volúmenes para lo que deba cambiar
FAIL - ... [api-db] sin 'user': no consta que corra sin root; declara un usuario sin privilegios
FAIL - ... [api-db] sin 'read_only: true': un atacante podría escribir en el contenedor; usa tmpfs o volúmenes para lo que deba cambiar
FAIL - ... [pagos-db] sin 'user': no consta que corra sin root; declara un usuario sin privilegios
FAIL - ... [pagos-db] sin 'read_only: true': un atacante podría escribir en el contenedor; usa tmpfs o volúmenes para lo que deba cambiar

27 tests, 0 passed, 10 warnings, 17 failures, 0 exceptions
```

Cómo repetirlo: `policies/integracion/README.md`, sección «Probar en local». En cada pull request lo
hacen los jobs del workflow, y `gate2-sistema` (hoy
`pipeline-sistema`) publica la salida como artefacto.

## Pendiente

Riesgos medios o bajos que la revisión señaló y no se tocaron:

- La política lee el texto de un solo archivo: no ve el `USER` de la imagen, las etiquetas `!reset`
  u `!override`, ni `pid`, `ipc` o `userns_mode: host`.
- Un volumen o `tmpfs` montado sobre el código deja binarios modificables y no se bloquea.
- Los archivos Compose sobrantes solo se buscan en la carpeta del sistema, no en la raíz.
- El `HOME` del motor queda en el volumen de caché, así que lo que escriban ahí las pruebas
  generadas persiste.
- Los `tmpfs` no tienen límite de tamaño, y el grupo 0 y `group_add` no se revisan.
- `keycloak`, `neo4j`, `rabbitmq` y `usuarios-db` del Compose de desarrollo siguen sin
  `no-new-privileges`.
