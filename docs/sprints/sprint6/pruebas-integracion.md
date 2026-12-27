# Pruebas de integración con Testcontainers (#98)

14 de diciembre. Cada microservicio que genera el framework trae ahora pruebas de Jest contra un
PostgreSQL y un RabbitMQ reales y desechables. Diseño:
[spec](../../superpowers/specs/2026-12-14-pruebas-integracion-testcontainers-design.md).

## Qué prueban

`test/<servicio>.int-spec.ts` usa el módulo real del servicio, sin dobles de Prisma:

| Contra | Cuándo | Qué comprueba |
|---|---|---|
| PostgreSQL 16 | Siempre | Tablas creadas desde el esquema Prisma; por entidad, crear, leer, listar, actualizar, eliminar, 404 y 409 en valores únicos |
| RabbitMQ 4.3 | El servicio publica eventos | Crear, actualizar y eliminar dejan su evento, solo con identificadores |
| RabbitMQ 4.3 | El servicio los consume | Un evento válido se confirma; uno mal formado se descarta sin reencolar |

Keycloak se simula y las reglas de negocio del LLM se sustituyen. El recorrido por el gateway es la
tarea #100.

## Cómo repetirla

Con Docker en marcha, desde la carpeta de un servicio generado:

```bash
npm ci --ignore-scripts
npm run prisma:generate      # pide DATABASE_URL: sirve cualquiera, no se conecta
npm run test:integracion
```

`npm test` no las incluye y sigue sin necesitar Docker. En CI las ejecuta el job `Plantilla NestJS`,
que guarda los reportes en el artefacto `pruebas-integracion`.

## Resultado

Ejecución local del 14/12 (Windows, Node 24, Docker 29). Los cuatro servicios compilan con
`tsc --noEmit` y sus `npm test` siguen en verde.

| Servicio | Especificación | Pruebas | Reporte |
|---|---|---|---|
| pedidos | ejemplo de la plantilla | 8 de 8 | [reporte](evidencias/jest-pedidos.txt) |
| historia_clinica | todos los tipos de campo | 9 de 9 | [reporte](evidencias/jest-historia-clinica.txt) |
| pedidos (publica) | demostración del sprint 5 | 13 de 13 | [reporte](evidencias/jest-pedidos-con-eventos.txt) |
| avisos (consume) | demostración del sprint 5 | 6 de 6 | [reporte](evidencias/jest-avisos-con-eventos.txt) |

Para comprobar que las pruebas detectan fallos se rompió el código generado a propósito. En cada
caso falló la prueba que correspondía:

- el servicio solo publica las creaciones;
- actualizar responde bien pero no escribe en la base;
- el consumidor reencola un mensaje inválido en lugar de descartarlo.

## Dependencias

Se añaden `@testcontainers/postgresql` y `@testcontainers/rabbitmq` (^12.2.2) como dependencias de
desarrollo, en la lista permitida y en el lock de la plantilla. Trivy no encuentra vulnerabilidades
altas ni críticas en el servicio generado, y los paquetes que entran en la imagen de producción son
los mismos 144 que antes. `testcontainers` pide Node 22.22 o posterior.
