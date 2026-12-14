# Sprint 5: pipeline de las fases 1 a 8 (13/12)

El job «Pipeline de las fases 1–8» (`pipeline-sistema`) recorre las fases sobre un sistema
completo, los 6 servicios de citas médicas, lo levanta y prueba la integración. Sustituye al job
`gate2-sistema` y corre en cada pull request.

| Fase | Qué hace el job | Si falla |
|---|---|---|
| 1 | Extrae el documento de requisitos | Se detiene |
| 2 | OPA vuelve a decidir sobre la arquitectura guardada | Se detiene |
| 3 | Genera los 6 servicios desde sus especificaciones | Se detiene |
| 4 | Gate 1 sobre cada servicio y decisión de OPA | No se levanta nada |
| 5 | Ordena los hallazgos para el refinamiento, también si el Gate 1 rechaza | — |
| 6 | **Pendiente**: el ciclo de refinamiento con el LLM | — |
| 7 | Escribe el Compose de integración | Se detiene |
| 8 | Gate 2: OpenAPI, Spectral, Conftest y decisión de OPA | No se levanta nada |
| 7 | Levanta el sistema, crea las tablas y lo prueba | El job falla |

El Gate 2 va antes de levantar: un sistema rechazado no se ejecuta.

## Alcance

- **Sin llamadas al LLM.** Las fases 1 a 3 parten de lo que el LLM produjo en la ejecución de
  `evaluation/resultados/sprint4/fases_1_4/03_citas_medicas/`, así que el job no gasta cuota.
- **Servicios sin lógica de negocio.** Salen solo de la plantilla: el código que escribió el LLM no
  está guardado en el repositorio. `sistema.json` (servicios, lógica aceptada y pendientes) es de
  la ejecución real y no describe lo que se levanta aquí. El resultado prueba la plantilla y la
  integración, no la calidad del código del LLM.
- **Sin RabbitMQ.** La arquitectura de citas declara 10 dependencias asíncronas, pero las
  especificaciones guardadas son anteriores al event bus (#249) y no llevan `eventos`, así que este
  job no levanta RabbitMQ. Está pendiente para el sprint 6; la demostración de RabbitMQ está en
  [sprint5-informe.md](sprint5-informe.md).

## Las tablas

Las imágenes de los servicios no llevan el CLI de Prisma, así que `docker compose up` deja las
bases vacías. `framework integracion tablas <carpeta>` compila la etapa de construcción de cada
servicio, obtiene el SQL de su esquema sin red y lo aplica con `psql` en una transacción. Solo
actúa sobre bases sin tablas: no migra datos existentes.

## Evidencias

La evidencia es la ejecución del job en GitHub Actions. Sube el artefacto `pipeline-fases-1-8`:

| Evidencia | Archivo |
|---|---|
| Requisitos y ADR | `salida/requisitos/`, `salida/arquitectura/` |
| SARIF del Gate 1 por servicio y del Gate 2 | `salida/security/sarif/` |
| Decisiones de OPA | `salida/gates/` |
| Hallazgos priorizados | `salida/sistema/refinamiento.json` |
| Contratos, Conftest y Compose | `salida/openapi/sistema/`, `salida/security/conftest-sistema.txt`, `salida/sistema/docker-compose.yml` |
| Integración en marcha | `salida/integracion/*.txt` (también en el resumen del job) |

Los SARIF del Gate 1 no van a Code scanning: son 36 y GitHub no admite tantos en un envío.

Cómo repetir la integración en un equipo: `policies/gates/README.md`, sección «Levantar el sistema
generado».
