# Políticas de integración (Conftest)

Revisan los archivos Docker Compose antes de levantar nada. Las ejecuta `scripts/gate2.sh`
(fase 8 del workflow, Security Gate 2) sobre `docker-compose.yml` y sobre el Compose del sistema
generado, y publican `conftest.sarif` en la pestaña Security. Paquete Rego: `integracion.compose`.

Cubren lo que Trivy config no analiza en el Gate 1: Trivy solo revisa el Dockerfile.

| Tipo | Regla | Riesgo que evita |
|---|---|---|
| deny | `privileged` distinto de `false` | acceso casi total al host |
| deny | `network_mode: host` | sin aislamiento de red |
| deny | montajes del host (`/`, `/var`, `docker.sock`, o bajo `/etc`, `/run`...; tampoco con `.` o `..`) | escape del contenedor |
| deny | puertos que no escuchan solo en 127.0.0.1 | servicios internos expuestos a la red |
| deny | imágenes sin versión o `:latest` | despliegues no reproducibles |
| deny | secretos escritos en el archivo (deben venir de `${VAR}`) | credenciales en Git |
| deny | `cap_add` peligrosas (con o sin `CAP_`) y `seccomp/apparmor:unconfined` | privilegios del kernel |
| deny | un servicio apunta a la base de otro (`*-db`) | patrón Database per Service |
| deny | una base comparte red con otro servicio que tiene base propia, o con otra base | un servicio comprometido llega a los datos de otro |
| deny | sin `user`, o uno que no sea un UID numérico distinto de 0 | quien escape del contenedor es root en el host |
| deny | sin `read_only: true` (salvo la excepción de abajo) | un atacante deja archivos o cambia binarios dentro del contenedor |
| deny | `post_start`, `pre_stop` o `develop.watch` como root o privilegiados | un comando con más permisos que el propio servicio |
| deny | `${VAR}` en `network_mode`, `cap_add`, `security_opt` o el origen de un volumen | un valor que la política no puede comprobar |
| deny | `include` o `extends` | traer de otro archivo algo que la política no lee |
| warn | sin healthcheck, sin `no-new-privileges`, imagen sin digest, Keycloak en `start-dev`, base de un servicio en una red no interna | endurecimiento pendiente |

`deny` bloquea el pipeline; `warn` solo avisa.

## Sin root y solo lectura (v2)

El Compose no ve el `USER` de la imagen, así que cada servicio declara `user` aunque su imagen ya
corra sin root. Lo que deba escribirse va en un volumen o en `tmpfs`:

| Imagen | `user` | Dónde escribe |
|---|---|---|
| Servicios generados (distroless) | `65532:65532` | `tmpfs` en `/tmp` |
| `postgres:*-alpine` / `pgvector` | `70` / `999` | su volumen y `tmpfs` en `/tmp` y `/var/run/postgresql` |
| `rabbitmq` / `rabbitmq:*-alpine` | `999` / `100` | su volumen y `tmpfs` en `/tmp` |
| `neo4j` | `7474` | volúmenes `/data`, `conf` y `/logs`, y `tmpfs` `/tmp:exec` (Java carga librerías desde ahí) |
| `traefik`, `oauth2-proxy` | `65532:65532` | nada |
| Motor (`api`, `conocimiento`) | `10001:10001` | sus volúmenes (con `HOME` en el de caché) y `tmpfs` en `/tmp` |
| `keycloak` | `1000` | excepción: escribe en la imagen |

`user` tiene que ser un **UID numérico** distinto de 0, también en los ganchos. No valen los nombres
(`postgres`, `neo4j`…): Docker los busca en el `/etc/passwd` de la imagen que arranque, donde podrían
ser UID 0. Tampoco `"+0"` (Docker lo lee como 0), un `user:` vacío ni `${VAR}`. Para saber el UID de
una cuenta: `docker run --rm --entrypoint id <imagen> <cuenta>`.

**Excepción:** Keycloak en `start-dev` reescribe `/opt/keycloak/lib/quarkus` al arrancar y no
levanta en solo lectura. La política la admite solo para `quay.io/keycloak/keycloak` con
`@sha256:` fijado, `start-dev` como primer argumento y sin `entrypoint` ni `build` propios; la deja como aviso y
sigue exigiendo que no sea root. En modo producción (`start --optimized`) vuelve a bloquear. Un
Compose no puede declarar sus propias excepciones.

**Lo que la política no ve.** Revisa el texto de un archivo. Por eso `gate2.sh`, sobre el sistema
generado, se detiene si la carpeta tiene otro archivo Compose (`compose.yaml`, un `override`…) o un
`.env` con `COMPOSE_FILE` o `COMPOSE_ENV_FILES`, que `docker compose up` sí cargaría. Sigue sin
revisar el `USER` real de cada imagen, las etiquetas YAML de Compose (`!reset`, `!override`) ni los
volúmenes o `tmpfs` que se monten encima del código. Con la excepción de Keycloak, quien cambie sus
variables o monte un `providers` puede ejecutar código en ese contenedor, como usuario 1000.

## Archivos

| Archivo | Qué contiene |
|---|---|
| `compose.rego` | Las políticas |
| `compose_test.rego` | 82 pruebas: cada regla con un caso que la activa y otro que no |
| `ejemplos/compose-inseguro.yml` | Compose inseguro a propósito, para demostrar que las políticas bloquean |

## Probar en local (con Docker abierto, desde la raíz del repositorio)

```powershell
# Pruebas de las políticas (82 tests, 82 passed)
docker run --rm -v "${PWD}:/project" -w /project openpolicyagent/conftest:v0.70.1 verify --policy policies/integracion

# Compose de desarrollo: 0 failures y avisos de endurecimiento pendiente
docker run --rm -v "${PWD}:/project" -w /project openpolicyagent/conftest:v0.70.1 test docker-compose.yml --policy policies/integracion --namespace integracion.compose

# Compose inseguro de ejemplo: varias reglas deny en FAIL
docker run --rm -v "${PWD}:/project" -w /project openpolicyagent/conftest:v0.70.1 test policies/integracion/ejemplos/compose-inseguro.yml --policy policies/integracion --namespace integracion.compose
```

## Avisos pendientes en docker-compose.yml

El Compose de desarrollo pasa con 0 fallos y 13 avisos (13/12), que no rompen el entorno local:

- sin `no-new-privileges`: `keycloak`, `neo4j`, `rabbitmq` y `usuarios-db`;
- imagen sin digest: `api`, `conocimiento` y `dast-usuarios` (se construyen en el equipo);
- `conocimiento` sin healthcheck;
- Keycloak en `start-dev` y, por eso, sin solo lectura: `keycloak` y `dast-keycloak`;
- la red `dast` de `dast-usuarios-db` no es interna.

## Compose generado por la fase 7

`framework integracion compose <carpeta de la fase 3>` escribe un `docker-compose.yml` que ya trae
`no-new-privileges`, `healthcheck`, un `user` sin root y `cap_drop: ALL` en todos sus servicios,
`read_only: true` en todos menos Keycloak, puertos solo en `127.0.0.1`, imágenes con versión fija y
secretos solo como `${VAR}`. Se comprueba con la misma política:

```bash
docker run --rm -v "${PWD}:/project" -w /project openpolicyagent/conftest:v0.70.1 test salida/servicios/<carpeta>/docker-compose.yml --policy policies/integracion --namespace integracion.compose
```

El job «Pipeline de las fases 1–8» del workflow lo hace en cada pull request (ver
`policies/gates/README.md`).

Resultado esperado: 0 fallos (incluye el validador de tokens `gateway-auth` y, si algún servicio
publica o escucha eventos, el broker `rabbitmq`: imagen con versión fija, `no-new-privileges`,
`healthcheck`, contraseña de `${RABBITMQ_PASSWORD}` y la consola solo en `127.0.0.1:15673`) y el
Keycloak del sistema (versión y digest fijos, `cap_drop: ALL`, contraseñas de `${...}` y la consola en
`127.0.0.1:8180`). Keycloak deja el aviso «modo start-dev», documentado: el modo producción, con
base de datos y TLS, queda fuera de la integración local, y por lo mismo deja el aviso de que
escribe en su sistema de archivos. Los demás avisos son de «imagen sin digest», porque las imágenes de
los servicios se construyen en el equipo y no tienen digest hasta publicarse.

**Database per Service también en la red (#88):** cada base está en una red interna
`<servicio>-datos` que solo comparte con su servicio; Traefik, Keycloak y el validador van en
`gateway` y RabbitMQ en `eventos`. Para comprobar en vivo que un servicio no llega a la base de
otro (ni por nombre ni por IP): `node scripts/probar-aislamiento-bd.mjs <carpeta del sistema>`.
