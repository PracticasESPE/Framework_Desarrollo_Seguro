# Pruebas de integración con Testcontainers: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** que cada microservicio generado traiga pruebas de Jest contra PostgreSQL y RabbitMQ reales.

**Architecture:** un archivo `.int-spec.ts` de la plantilla Copier, fuera del `testRegex` por
defecto, que levanta los contenedores con Testcontainers y usa el módulo real del servicio.

**Tech Stack:** NestJS 11, Prisma 7, Jest 30, `@testcontainers/postgresql` y `rabbitmq` ^12.2.2.

**Spec:** [diseño](../specs/2026-12-14-pruebas-integracion-testcontainers-design.md)

## Global Constraints

- Imágenes: `postgres:16-alpine` y `rabbitmq:4.3.8-management-alpine` (las de `orchestrator/integration/compose.py`).
- `npm test` no ejecuta las pruebas de integración ni necesita Docker.
- Dependencias nuevas en la lista permitida y en `package-lock.json.jinja`; Trivy sin HIGH ni CRITICAL.
- Sin credenciales en el código. Textos y nombres en español.

## Review Focus

- Entidades con referencias obligatorias en ciclo o a sí mismas: la suite las salta, no recurre sin fin.
- Dos referencias a la misma entidad padre con campos únicos: se reutiliza el padre, sin 409 falso.
- Servicio sin eventos: el archivo no importa RabbitMQ ni levanta su contenedor.
- Nombres con guion bajo (`linea_pedido`): rutas con guion, tabla con guion bajo.
- Sin Docker: falla con un mensaje claro y `npm test` sigue pasando.

---

### Task 1: Dependencias y comando

**Files:** `templates/microservicio_nestjs/plantilla/package.json.jinja`,
`package-lock.json.jinja`, `knowledge_base/dependencias_permitidas.yaml`,
`tests/test_plantilla_nestjs.py`.

**Produces:** script `test:integracion` = `jest --testRegex=int-spec --runInBand`.

- [ ] Prueba en rojo: el paquete generado declara el script y `@testcontainers/postgresql` y
  `@testcontainers/rabbitmq` en `devDependencies`; `jest.testRegex` no casa con `test/pedidos.int-spec.ts`.
- [ ] Añadirlos a `package.json.jinja` y a la lista permitida, con su motivo.
- [ ] Regenerar el lock (`npm install --package-lock-only --ignore-scripts` en un servicio generado y
  `herramientas/actualizar-lock.mjs`).
- [ ] Verificar: `orchestrator/generation/dependencias.py` sobre el servicio y Trivy fs sin hallazgos.

### Task 2: PostgreSQL

**Files:** crear `plantilla/test/{{servicio_archivo}}.int-spec.ts.jinja`; `tests/test_plantilla_nestjs.py`.

- [ ] Prueba en rojo: se genera `test/pedidos.int-spec.ts`, usa `postgres:16-alpine` y no menciona
  `RabbitMQContainer` si el servicio no tiene eventos.
- [ ] Escribir la suite: por entidad, crear, obtener, listar, actualizar, eliminar y 409 en únicos.
  Tablas vacías antes de cada prueba.
- [ ] Verificar con Docker en `ejemplos/pedidos.yml` y `ejemplos/todos-los-tipos.yml`:
  `npm run typecheck` y `npm run test:integracion` en verde.
- [ ] Comprobar que detecta un fallo: romper el servicio generado y ver la prueba en rojo.

### Task 3: RabbitMQ

**Files:** el mismo `.int-spec.ts.jinja`; `tests/test_plantilla_nestjs.py`.

- [ ] Prueba en rojo: con `eventos.publica` o `consume`, el archivo usa
  `rabbitmq:4.3.8-management-alpine`.
- [ ] Publicador: crear, actualizar y eliminar dejan `<servicio>.<entidad>.<accion>` en una cola de prueba.
- [ ] Consumidor: un evento válido se registra y se confirma; uno mal formado se descarta y la cola queda vacía.
- [ ] Verificar con Docker sobre `docs/sprints/sprint5/demo-eventos/{pedidos,avisos}.yml`.

### Task 4: CI, evidencia y documentación

**Files:** `.github/workflows/framework.yml` (job `plantilla`), `README.md.jinja`,
`templates/microservicio_nestjs/README.md`, `docs/sprints/sprint6/pruebas-integracion.md` y
`docs/sprints/sprint6/evidencias/`.

- [ ] Paso de CI que ejecute las pruebas en `pedidos`, `historia_clinica` y el par con eventos, con
  `--json --outputFile`, y suba los reportes como artefacto.
- [ ] Guardar el reporte de Jest de la ejecución local como evidencia y documentar cómo repetirla.
