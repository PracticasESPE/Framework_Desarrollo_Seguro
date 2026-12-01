# Fase 7: Docker Compose generado con Traefik

Fecha: 30/11/2026 · Responsable: Abner · Tamaño: cambio mediano (un módulo, un comando, pruebas)

## Intención y por qué

La fase 7 («Integración de microservicios») no existe todavía: `orchestrator/integration/` está
vacía. Hoy la fase 3 deja los servicios en `salida/servicios/<carpeta>/`, cada uno con su
`Dockerfile`, pero nada los junta. La actividad del 30/11 es generar un `docker-compose.yml` que
levante todos los servicios detrás de **Traefik** (el API Gateway que decidieron los ADR 0003 y
0008), con una base PostgreSQL por servicio. La evidencia que pide la planificación es una captura
del dashboard de Traefik con los servicios.

## Objetivos

- Un generador **determinista** (sin LLM) que lee el `sistema.json` de la fase 3 y escribe
  `docker-compose.yml` junto a los servicios.
- Traefik como única entrada, con su dashboard solo en el equipo local.
- Un servicio y una base `<servicio>-db` por cada servicio completo de la fase 3.
- El archivo generado **pasa las políticas del Gate 2** (`policies/integracion`) sin `deny`.
- Un comando de CLI para generarlo y pruebas automáticas.

## No objetivos (siguen siendo de otras actividades)

- Separar redes por servicio (4/12, «Database per Service en Compose»): hoy hay una red común.
- JWT validado en el gateway: se añadió el 01/12 (`2026-12-01-fase7-gateway-auth-ratelimit.md`).
- Keycloak propio por sistema (realm por sistema, 3/12): el emisor se configura por variable.
- Migraciones de Prisma: las bases arrancan vacías; los servicios arrancan pero sin tablas.
- Botón en el dashboard y endpoint de la API para la fase 7.
- El refinamiento (identificar y priorizar): es de Marcelo.

## Anti-objetivos (haría fallar la fase aunque «funcione»)

- Montar `docker.sock` en Traefik: el Gate 2 lo bloquea y daría control del host a un contenedor.
- Secretos escritos en el archivo, puertos abiertos a toda la red o imágenes `:latest`.

## Restricciones y hallazgos que dan forma al diseño

- **Traefik sin `docker.sock`.** El modo habitual (etiquetas de Docker) exige montar el socket, que
  la política del Gate 2 prohíbe. Se usa el **proveedor de archivos**: el generador escribe
  `traefik/dynamic.yml` con los routers, servicios y middlewares, y Traefik lo lee.
- Cada servicio hace `$connect()` a PostgreSQL al arrancar: sin su base no levanta. Por eso la base
  va en el Compose de hoy.
- Variables que exige cada servicio: `DATABASE_URL`, `KEYCLOAK_ISSUER`, `KEYCLOAK_AUDIENCE`, `PORT`
  y `NODE_ENV=production` (en producción rechaza la contraseña de ejemplo).
- La política exige que las bases se llamen `<servicio>-db` y que los secretos vengan de `${VAR}`.
- El puerto 80 de este equipo lo usa Windows (`svchost`): los puertos del gateway son variables.

## Alternativas consideradas

| Qué | Opciones | Elegida y por qué |
|---|---|---|
| Cómo se escribe el Compose | **A.** Función de Python que construye el YAML. **B.** Plantilla Jinja o Copier. **C.** Que lo escriba el LLM | **A**: un bucle sobre N servicios es más claro y más fácil de probar en Python; **C** rompe «el motor no se fía del LLM» y no es reproducible |
| Cómo descubre Traefik los servicios | **1.** Etiquetas Docker + `docker.sock`. **2.** Archivo dinámico | **2**: el Gate 2 bloquea el socket |

## Diseño

**Entrada:** `salida/servicios/<carpeta>/sistema.json` (`ResultadoSistema`). Solo entran los
servicios completos (sin `error`).

**Salida**, en la misma carpeta:

```
docker-compose.yml        servicios, bases, Traefik
traefik/dynamic.yml       un router y un servicio por microservicio, más los middlewares
.env.example              variables con valores de ejemplo
.env                      solo si no existe: contraseñas aleatorias (la carpeta salida/ no se sube a Git)
```

**`docker-compose.yml`**

- `traefik`: imagen con versión fija. Entradas `web` (redirige a HTTPS) y `websecure` (certificado
  autofirmado por defecto), más el dashboard. Escucha dentro del contenedor en puertos altos
  (8000, 8443 y 8080), así que no necesita ninguna capacidad del kernel. Los tres puertos se
  publican solo en `127.0.0.1`, con número configurable por variable (por defecto 8088, 8443 y
  8090, porque el 8080 lo usa Keycloak de desarrollo). Lee `traefik/dynamic.yml` en solo lectura y
  **no espera a los servicios**: así el dashboard se abre aunque uno falle.
- Por servicio `<s>`: `build: ./<carpeta del servicio>`, `image` con etiqueta fija (no `latest`),
  `environment` con `NODE_ENV`, `PORT`, `DATABASE_URL` (con `${<S>_DB_PASSWORD}`),
  `KEYCLOAK_ISSUER` y `KEYCLOAK_AUDIENCE=<s>-api`. `depends_on: <s>-db` con `service_healthy`.
  `security_opt: no-new-privileges`, `cap_drop: ALL`, `restart: unless-stopped`. Sin puertos
  publicados: solo se entra por Traefik.
- Por servicio `<s>-db`: `postgres:16-alpine` (la misma versión que `docker-compose.dev.yml`),
  `pg_isready` como `healthcheck`, un volumen propio y sin puertos publicados.
- Una red común (`red`).
- Cada servicio lleva además su `healthcheck` en el Compose (el mismo del `Dockerfile`), para que la
  política del Gate 2 no avise de que falta.

**`traefik/dynamic.yml`**

- Un router por servicio: `PathPrefix(/api/<s>)` por HTTPS, hacia `http://<s>:<puerto>`. Sin quitar
  el prefijo, porque los servicios ya publican sus rutas con él.
- Middlewares: límite de peticiones por IP (`rateLimit`, el «límite» del ADR 0003) y cabeceras de
  seguridad (HSTS, `nosniff`, sin iframes).

**Código:** `orchestrator/integration/compose.py` (funciones puras que devuelven diccionarios y una
que escribe los archivos) y el comando `framework integracion compose <carpeta>` en
`orchestrator/cli.py`.

## Cómo se comprueba

- Pruebas unitarias del generador (nombres, puertos, rutas, variables, servicios incompletos fuera).
- Una prueba pasa el Compose generado por las políticas del Gate 2 con OPA y exige 0 `deny`.
- `docker compose config -q` sobre el resultado real (4 servicios de «requisitos-escritos»). Con
  `-q` solo valida: sin él, el comando imprime las contraseñas ya interpoladas.
- Antes de generar, `leer_servicios` revalida cada servicio de `sistema.json` (nombre, base,
  carpeta, prefijo y puerto), porque esos datos acaban en un shell, en una regla de Traefik y en
  rutas del Compose, y el archivo puede haberse editado después de la fase 3.
- Evidencia: levantar el Compose, abrir el dashboard de Traefik y capturar los routers y servicios
  (la captura la hace Abner).

## Decisiones mías (Abner puede cambiarlas)

- `.env` con contraseñas aleatorias solo si no existe; el `.env.example` lleva marcadores.
- Cabeceras HSTS y límite de peticiones con valores prudentes (p. ej. 50 por segundo y ráfaga de
  100 por IP).
- Emisor de Keycloak por defecto: el Keycloak de desarrollo en el equipo (`host.docker.internal`).
- Etiqueta de imagen de los servicios: `<servicio>:dev`.

## Pendiente para quien construya

- Versión exacta de Traefik: la más reciente 3.x que se pueda descargar, comprobándolo con
  `docker pull`.
- Si `docker compose up --build` es práctico aquí: construye 4 imágenes con `npm ci` dentro de
  Docker, y puede tardar varios minutos según la red.
