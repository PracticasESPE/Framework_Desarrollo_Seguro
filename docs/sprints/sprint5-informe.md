# Informe del sprint 5 (30 de noviembre al 11 de diciembre de 2026)

Objetivo del sprint: fases 5 a 8, es decir, refinamiento a partir de los hallazgos, integración de
los microservicios y Security Gate 2 sobre el sistema generado. Estado al 13 de diciembre.

## Resumen

| Parte | Estado |
|---|---|
| Fase 7: integración (Traefik, RabbitMQ, Keycloak, una base por servicio) | Hecha y demostrada |
| Fase 8: Security Gate 2 sobre el sistema generado | Hecha, en CI |
| Pipeline de las fases 1–8 en GitHub Actions | Hecho el 13/12, dos días después del cierre; sin la fase 6 y sin RabbitMQ |
| Fases 5 y 6: refinamiento iterativo | **Incompleto en `dev`**: solo identificar y priorizar |

## Entregables de Abner (plataforma y seguridad)

| Fecha | Entrega | Estado | Referencia |
|---|---|---|---|
| 30/11 | Compose de integración con Traefik | Hecho | #241 |
| 01/12 | Rutas, límite de peticiones y autenticación en el gateway | Hecho | #244 |
| 02/12 | RabbitMQ con el transporte de NestJS | Hecho | #249 |
| 03/12 | Realm de Keycloak por sistema | Hecho | #250 |
| 04/12 | Base PostgreSQL por servicio y redes separadas | Hecho | #251 |
| 08/12 | Gate 2 sobre el sistema generado | Hecho | #259 |
| 09/12 | Políticas de integración v2 (sin root, solo lectura) | Hecho | #260 |
| 10/12 | Sistema levantado e integrado, con el pipeline de las fases 1–8 | Hecho | #261 |
| 11/12 | Demostración, este informe y planificación del sprint 6 | Hecho | este documento |

Además: entrada del refinamiento con los hallazgos del Gate 1 (#252), mejoras del dashboard (#246,
#247), segundas claves y DeepSeek (#239), correcciones del Gate 1 (#237, #240, #245), corrección de
la API (#243) y correcciones tras integrar el panel (#258). El panel con inicio de sesión es de
Angel Cudco (#257).

## Entregables de Marcelo (motor e IA)

| Fecha | Entrega | Dónde está el código |
|---|---|---|
| 30/11 | Identificar, priorizar y máquina de estados (#81) | `dev` (#242) |
| 01/12 | Selección del control (#83) | `main` (#253), no en `dev` |
| 02/12 | Parches del LLM y bus de eventos (#85) | `main` (#254), no en `dev` |
| 03/12 | Salvaguardas: tsc, Jest y huellas SARIF (#87) | Rama `feature/refinamiento-refinar-bus` (#255) |
| 04/12 | Integridad y escalado a revisión humana (#89) | Rama `feature/refinamiento-salvaguardas` (#256) |
| 08/12 a 11/12 | Iteraciones, retroalimentación, conexión al Gate 1 y métricas (#91, #93, #95, #97) | Sin PR en el repositorio |

Las salvaguardas y la integridad se fusionaron en ramas intermedias que ya se habían fusionado hacia
arriba, así que no llegaron a `main` ni a `dev`. Por eso **no hay métricas de
refinamiento** (iteraciones, convergencia, parches rechazados) en este informe.

## Demostración de la integración

Dos sistemas, porque ninguno cubre todo a la vez:

- **Citas médicas, 6 servicios**, en GitHub Actions
  ([ejecución](https://github.com/PracticasESPE/Framework_Desarrollo_Seguro/actions/runs/49178593724)):
  Traefik, Keycloak y bases.
- **Pedidos y avisos, 2 servicios** con eventos, en un equipo local el 13/12: además, RabbitMQ.

Los servicios de ambos salen de la plantilla, sin la lógica de negocio del LLM.

| Componente | Qué se comprobó | Resultado | Evidencia |
|---|---|---|---|
| Traefik | Una ruta por servicio con cabeceras, límite y autenticación | Activas | [rutas](sprint5/evidencias/rutas-traefik.txt) |
| Traefik | Ráfaga de 300 peticiones | 279 respuestas 429 y luego se recupera (citas en CI: 280) | [límite](sprint5/evidencias/limite.txt) |
| Keycloak | Un token por servicio; sin token o con el de otro | 200 con el propio, 401 en el resto | [realm](sprint5/evidencias/realm.txt) |
| PostgreSQL | Cada base solo la alcanza su servicio | Todo correcto | [aislamiento](sprint5/evidencias/aislamiento.txt) |
| RabbitMQ | Cola de `avisos` enlazada a `pedidos.#` | Correcto | [enlaces](sprint5/evidencias/enlaces.txt) |
| RabbitMQ | 3 pedidos creados con `avisos` detenido | 3 mensajes en espera; al arrancar, procesados los 3 | [eventos](sprint5/evidencias/eventos.txt) |

```text
Eventos de pedidos hacia avisos (cola avisos.eventos)
  OK    mensajes en espera con avisos detenido: 3 (esperado 3)
  OK    mensajes en espera tras arrancar avisos: 0 (esperado 0)
  OK    eventos registrados por el consumidor: 3 (esperado 3)
```

### Cómo repetirla

Desde la raíz del repositorio, con Docker en marcha. No llama al LLM: las especificaciones ya están
en `docs/sprints/sprint5/demo-eventos/` (generarlas la primera vez costó 2 llamadas a Groq).

```bash
for e in docs/sprints/sprint5/demo-eventos/*.yml; do
  uv run framework servicio generar "$e" --destino salida/demo-sprint5
done
cp docs/sprints/sprint5/demo-eventos/sistema.json salida/demo-sprint5/
uv run framework integracion compose salida/demo-sprint5
(cd salida/demo-sprint5 && docker compose up -d --build --wait)
uv run framework integracion tablas salida/demo-sprint5
node scripts/probar-realm.mjs salida/demo-sprint5
node scripts/probar-aislamiento-bd.mjs salida/demo-sprint5
node scripts/probar-eventos.mjs salida/demo-sprint5 /api/pedidos/pedido \
  '{"clienteId":"3f2b8a10-6c1e-4d52-9a7b-1f0e2d3c4b5a","estado":"pendiente","total":25.5}'
GATEWAY_URL=https://127.0.0.1:8443/api/pedidos/pedido node scripts/probar-rate-limit.mjs
```

Consolas: Traefik en `http://127.0.0.1:8090`, Keycloak en `http://127.0.0.1:8180/admin` y RabbitMQ
en `http://127.0.0.1:15673` (contraseñas en el `.env` de la carpeta generada).

## Resultados de los gates (citas, en CI)

| Gate | Resultado |
|---|---|
| Gate 1, por servicio | 6 de 6 aprobados |
| Gate 2: Spectral | Aprobado; 0 errores y 1037 avisos, sobre todo de límite de peticiones no declarado en el contrato |
| Gate 2: Conftest | 26 pruebas, 0 fallos y 16 avisos |
| Fase 5 | 45 hallazgos priorizados, de la lógica que quedó pendiente en la fase 3 |

El job de las fases 1–8 tarda unos 11 minutos; 4 son la prueba de aislamiento de bases.

## Problemas encontrados

- **La fase 6 está repartida entre `main` y dos ramas.** `dev` no la tiene y el pipeline la marca
  como pendiente.
- **`dev` no tiene protección:** su ruleset está desactivado, y el de `test` y `main` no exige
  comprobaciones. El #261 se fusionó antes de que corriera el CI (que después pasó). Exigir el
  check ya estaba pendiente desde el sprint 3.
- **El pipeline de citas no levanta RabbitMQ:** sus especificaciones son anteriores al event bus.
- **En el job `Pipeline por fases`, pytest corre antes de instalar OPA**, así que las pruebas que lo
  necesitan se saltan en CI.
- Siguen abiertas en GitHub issues ya entregadas (#90, #92, #94) y 7 del sprint 4.

## Pendientes técnicos de la integración

- RabbitMQ: usuario por servicio, cola de mensajes muertos, outbox y TLS.
- Aislar los servicios entre sí (comparten la red del gateway) y usuario de PostgreSQL sin
  superusuario.

## Planificación del sprint 6 (14 al 18 de diciembre)

Objetivo: fase 9 y el hito del 18/12, **pipeline de las fases 1–9 antes del receso** (#107).

| Fecha | Marcelo | Abner |
|---|---|---|
| 14/12 | Llevar la fase 6 a `dev` (nuevo); refinamiento desde los Gates 2 y 3 (#99) | Testcontainers con PostgreSQL y RabbitMQ (#98); exigir el check en los rulesets (nuevo) |
| 15/12 | Criterios de paso de la fase 9 en OPA (#101) | Pruebas e2e con Supertest por el gateway (#100) |
| 16/12 | Pruebas de autorización desde la base de conocimiento (#103) | Schemathesis con token de Keycloak (#102) |
| 17/12 | Fases 1–9 con el documento 1 (#105) | Pipeline en Actions, tiempos y caché (#104): eventos en el sistema de citas y aislamiento en paralelo (nuevo) |
| 18/12 | Informe del sprint 6 (#108) | Respaldo del repositorio, imágenes y Neo4j (#106) |

Lo marcado como «(nuevo)» es una propuesta de este informe; lo demás sale del plan técnico.

**Riesgo principal:** el sprint tiene cinco días y arrastra la fase 6, que el plan considera
imprescindible. Si no alcanza, se recorta en el orden del plan de contingencia: primero lo deseable
(Testcontainers) y después lo importante (Schemathesis).
