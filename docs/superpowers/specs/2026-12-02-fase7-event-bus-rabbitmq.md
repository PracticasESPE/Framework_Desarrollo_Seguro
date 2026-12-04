# Fase 7: event bus con RabbitMQ y el transporte de NestJS

Fecha: 02/12/2026 (hecho el 03/12) · Responsable: Abner · Issue #84 · Continúa
`2026-11-30-fase7-compose-traefik-design.md` y `2026-12-01-fase7-gateway-auth-ratelimit.md`

## Intención y por qué

La fase 2 ya decide qué servicios se hablan por eventos: una dependencia `asincrona` («notificaciones
depende de pedidos») y el patrón Event-Driven (RabbitMQ) que infiere OPA. Pero los servicios
generados no publican ni escuchan nada, y el Compose no tiene broker. Esta actividad lo conecta:
RabbitMQ en el Compose y el transporte RMQ de `@nestjs/microservices` en la plantilla. La evidencia
es una captura de la consola de RabbitMQ con mensajes.

## Diseño

**Quién publica y quién escucha sale de la arquitectura, no del LLM.** Si `C` depende de `P` de forma
asíncrona, `C` escucha los eventos de `P` y `P` publica. Un servicio del que nadie depende así no
publica ni se conecta al broker (menos superficie). Se calcula en `parametros.py` y viaja a la
plantilla como `eventos: {publica, consume}`, y a `sistema.json`, de donde lo lee el Compose.

**Un exchange `eventos` de tipo topic.** El transporte RMQ de NestJS 11.2 lo admite (`exchange`,
`exchangeType: 'topic'`, `wildcards: true`): el productor publica sin saber quién escucha.

- Clave de enrutamiento: `<productor>.<entidad>.<accion>`, con `accion` = `creado`, `actualizado` o
  `eliminado` (p. ej. `pedidos.pedido.creado`).
- Contenido: `{ id, entidad, accion, ocurrido_en }`. **Sin los datos del registro** (minimización):
  quien necesite más los pide por la API, con su token.
- Cada consumidor tiene su cola durable `<servicio>.eventos`, enlazada con `<productor>.#` por cada
  productor del que depende.

**Publicar sin tocar los servicios de entidad.** Un interceptor global publica después de un
`POST` (creado), `PATCH` (actualizado) o `DELETE` (eliminado) que terminó bien. El `id` sale de la
respuesta o del parámetro de la ruta. Así no cambian los servicios que rellena el LLM ni sus
pruebas. Publicar es «como mucho una vez»: si el broker no responde, la petición HTTP no falla y el
fallo queda en el registro (el patrón outbox queda pendiente).

**Escuchar con desconfianza.** El consumidor valida cada mensaje (class-validator, lista blanca):
si no es un evento válido, lo rechaza sin reencolar. Si es válido, lo registra (sin datos) y lo
confirma (`ack` manual, `prefetch` 10). La reacción de negocio a cada evento queda como punto de
extensión para más adelante.

**Configuración.** `RABBITMQ_URL` (amqp o amqps) solo la exige el servicio que publica o escucha;
en producción no se acepta la contraseña de ejemplo, como con la base.

**Compose.** Si algún servicio usa eventos: `rabbitmq` (imagen de gestión con versión fija),
`healthcheck`, volumen propio, `no-new-privileges`, usuario y contraseña de `${...}` en `.env`, y
la consola en `127.0.0.1` (puerto por variable, 15672 por defecto). Los servicios con eventos
reciben `RABBITMQ_URL` y esperan a que el broker esté sano. El puerto AMQP no se publica.

**Dependencias.** `@nestjs/microservices`, `amqplib` y `amqp-connection-manager` entran en la lista
permitida y en el único `package-lock.json` de la plantilla: todos los servicios las llevan, las
usen o no, para no mantener dos locks. Trivy y el Gate 1 las analizan igual.

## Alternativas consideradas

| Qué | Opciones | Elegida y por qué |
|---|---|---|
| Enrutamiento | **A.** Exchange topic. **B.** El productor manda a la cola de cada consumidor | **A**: el productor no conoce a sus consumidores; **B** acopla y obliga a regenerar al productor cuando aparece un consumidor |
| Dónde publicar | **1.** Interceptor. **2.** En cada servicio de entidad | **1**: no toca el código que rellena el LLM ni sus pruebas |
| Contenido | Solo ids o el registro completo | Solo ids: un evento no debe filtrar datos a quien no tiene permiso de leerlos |

## Fuera de alcance

Usuario y permisos de RabbitMQ por servicio (hoy uno compartido), cola de mensajes muertos, outbox,
TLS (`amqps`) en el broker y la reacción de negocio a cada evento.

## Cómo se comprueba

- Pruebas de Python: quién publica y escucha, la especificación, el Compose y la política del
  Gate 2 (0 `deny`).
- La plantilla genera y valida un servicio con eventos; el ejemplo sin eventos no cambia.
- Pruebas de `entorno.ts` (Jest) para `RABBITMQ_URL`.
- En vivo: un sistema pequeño con un productor y un consumidor, Compose levantado, peticiones al
  productor y la consola de RabbitMQ con el exchange, la cola y los mensajes (la captura).
