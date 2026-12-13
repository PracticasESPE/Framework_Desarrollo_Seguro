# Políticas de integración (Conftest)

Revisan los archivos Docker Compose antes de levantar nada. Las ejecuta `scripts/gate2.sh`
(fase 8 del workflow, Security Gate 2) sobre `docker-compose.yml` y sobre el Compose del sistema
generado, y publican `conftest.sarif` en la pestaña Security. Paquete Rego: `integracion.compose`.

Cubren lo que Trivy config no analiza en el Gate 1: Trivy solo revisa el Dockerfile.

| Tipo | Regla | Riesgo que evita |
|---|---|---|
| deny | `privileged: true` | acceso casi total al host |
| deny | `network_mode: host` | sin aislamiento de red |
| deny | montajes del host (`/`, `/etc`, `docker.sock`...) | escape del contenedor |
| deny | puertos que no escuchan solo en 127.0.0.1 | servicios internos expuestos a la red |
| deny | imágenes sin versión o `:latest` | despliegues no reproducibles |
| deny | secretos escritos en el archivo (deben venir de `${VAR}`) | credenciales en Git |
| deny | `cap_add` peligrosas y `seccomp/apparmor:unconfined` | privilegios del kernel |
| deny | un servicio apunta a la base de otro (`*-db`) | patrón Database per Service |
| deny | una base comparte red con otro servicio que tiene base propia, o con otra base | un servicio comprometido llega a los datos de otro |
| warn | sin healthcheck, sin `no-new-privileges`, imagen sin digest, Keycloak en `start-dev`, base de un servicio en una red no interna | endurecimiento pendiente |

`deny` bloquea el pipeline; `warn` solo avisa.

## Archivos

| Archivo | Qué contiene |
|---|---|
| `compose.rego` | Las políticas |
| `compose_test.rego` | 35 pruebas: cada regla con un caso que la activa y otro que no |
| `ejemplos/compose-inseguro.yml` | Compose inseguro a propósito, para demostrar que las políticas bloquean |

## Probar en local (con Docker abierto, desde la raíz del repositorio)

```powershell
# Pruebas de las políticas (35 tests, 35 passed)
docker run --rm -v "${PWD}:/project" -w /project openpolicyagent/conftest:v0.70.1 verify --policy policies/integracion

# Compose de desarrollo: 0 failures y avisos de endurecimiento pendiente
docker run --rm -v "${PWD}:/project" -w /project openpolicyagent/conftest:v0.70.1 test docker-compose.yml --policy policies/integracion --namespace integracion.compose

# Compose inseguro de ejemplo: varias reglas deny en FAIL
docker run --rm -v "${PWD}:/project" -w /project openpolicyagent/conftest:v0.70.1 test policies/integracion/ejemplos/compose-inseguro.yml --policy policies/integracion --namespace integracion.compose
```

## Avisos pendientes en docker-compose.yml

El Compose de desarrollo pasa con 0 fallos y 11 avisos (13/12), que no rompen el entorno local:

- sin `no-new-privileges`: `keycloak`, `neo4j`, `rabbitmq` y `usuarios-db`;
- imagen sin digest: `api`, `conocimiento` y `dast-usuarios` (se construyen en el equipo);
- `conocimiento` sin healthcheck;
- Keycloak en `start-dev`: `keycloak` y `dast-keycloak`;
- la red `dast` de `dast-usuarios-db` no es interna.

## Compose generado por la fase 7

`framework integracion compose <carpeta de la fase 3>` escribe un `docker-compose.yml` que ya trae
`no-new-privileges` y `healthcheck` en todos sus servicios, puertos solo en `127.0.0.1`, imágenes con
versión fija y secretos solo como `${VAR}`. Se comprueba con la misma política:

```bash
docker run --rm -v "${PWD}:/project" -w /project openpolicyagent/conftest:v0.70.1 test salida/servicios/<carpeta>/docker-compose.yml --policy policies/integracion --namespace integracion.compose
```

El job `gate2-sistema` del workflow lo hace en cada pull request (ver `policies/gates/README.md`).

Resultado esperado: 0 fallos (incluye el validador de tokens `gateway-auth` y, si algún servicio
publica o escucha eventos, el broker `rabbitmq`: imagen con versión fija, `no-new-privileges`,
`healthcheck`, contraseña de `${RABBITMQ_PASSWORD}` y la consola solo en `127.0.0.1:15673`) y el
Keycloak del sistema (versión fija, `cap_drop: ALL`, contraseñas de `${...}` y la consola en
`127.0.0.1:8180`). Keycloak deja el aviso «modo start-dev», documentado: el modo producción, con
base de datos y TLS, queda fuera de la integración local. Quedan solo los avisos de «imagen sin digest», porque las imágenes de
los servicios se construyen en el equipo y no tienen digest hasta publicarse.

**Database per Service también en la red (#88):** cada base está en una red interna
`<servicio>-datos` que solo comparte con su servicio; Traefik, Keycloak y el validador van en
`gateway` y RabbitMQ en `eventos`. Para comprobar en vivo que un servicio no llega a la base de
otro (ni por nombre ni por IP): `node scripts/probar-aislamiento-bd.mjs <carpeta del sistema>`.
