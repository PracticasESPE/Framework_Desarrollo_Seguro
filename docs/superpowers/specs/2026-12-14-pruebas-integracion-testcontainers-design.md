# Pruebas de integración con Testcontainers (#98)

## Para qué

Demostrar que los servicios que genera el framework funcionan contra un PostgreSQL y un RabbitMQ
reales, no solo contra dobles. Entregable: las pruebas de integración. Evidencia: el reporte de Jest.

## Alternativas

| Alternativa | Ventaja | Coste | Decisión |
|---|---|---|---|
| Pruebas en la plantilla, con Testcontainers | Las trae todo servicio generado | Dos dependencias de desarrollo más en cada servicio | **Elegida** |
| Pruebas solo sobre la demo de pedidos y avisos | No toca la plantilla | Los demás servicios siguen sin probarse contra una base real | Descartada |
| `services:` de GitHub Actions | Sin dependencias nuevas | No es Testcontainers y no sirve en un equipo local | Descartada |

## Diseño

Cada servicio generado trae `test/<servicio>.int-spec.ts`:

- **PostgreSQL real** (`postgres:16-alpine`, la del Compose de integración): aplica el esquema con
  `prisma db push` y recorre la API de cada entidad: crear, leer, listar, actualizar, eliminar y el
  409 de un valor único repetido. Las entidades con referencias crean antes sus padres.
- **RabbitMQ real** (`rabbitmq:4.3.8-management-alpine`), solo si el servicio tiene eventos:
  - si publica, crear, actualizar y eliminar dejan su evento en el exchange `eventos`;
  - si consume, confirma un evento válido y descarta sin reencolar uno mal formado.
- **Keycloak simulado**, como en las pruebas de la API. El gateway real es la tarea #100.
- **Reglas de negocio del LLM sustituidas**, como en las pruebas de la API: aquí se prueba la
  integración, no las reglas.

`npm run test:integracion` las ejecuta y necesita Docker. `npm test` no las incluye, así que las
fases 3 y 4 no cambian.

## Fuera de alcance

Pruebas e2e por el gateway (#100), Schemathesis (#102), la fase 9 en el motor y en el dashboard.

## Restricciones

- Toda dependencia nueva entra en `knowledge_base/dependencias_permitidas.yaml` (la revisa el otro
  integrante) y en el lock de la plantilla, con su integridad.
- Trivy sobre el servicio generado sigue sin vulnerabilidades altas ni críticas.
- Ninguna credencial escrita en el código: las generan los contenedores desechables.
