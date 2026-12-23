# Pipeline de las fases 1 a 9 en GitHub Actions (17/12, #104)

El job `pipeline-sistema` («Pipeline de las fases 1–9») recorre con un documento (el de citas
médicas) las fases 1 a 9: extrae los requisitos, valida la arquitectura, genera los 6
microservicios, pasa el Gate 1, prioriza, integra, pasa el Gate 2, **levanta el sistema** y lo
prueba. Esta actividad lo deja medible y más rápido, y completa la fase 9.

## Qué cambió

| Cambio | Para qué |
|---|---|
| Se llama «fases 1–9» y trae el paso **Fase 9: Pruebas de contrato y fuzzing (Schemathesis)** | La fase 9 ya tiene sus tres pruebas del plan: e2e por el gateway, integración (Testcontainers, otro job) y contrato |
| Paso **Duración por fase** | Escribe en el resumen del job cuánto tardó cada fase |
| Caché de npm de los servicios generados y de la base de Trivy | No volver a descargar lo mismo en cada ejecución |
| `probar-aislamiento-bd.mjs` en paralelo | Era el segundo paso más lento |
| Límite del job de 45 a 50 minutos | El contrato añade unos 10 min; sigue habiendo tope |
| El reporte de contrato va a las evidencias y a su resumen | Se ve sin descargar nada |

## Cómo se mide la duración por fase

Los pasos del job ya se llaman «Fase N: …» y la API de GitHub dice cuándo empezó y terminó cada
uno, así que no hace falta cronometrar los comandos. `orchestrator/tiempos_ci.py` suma los pasos
de cada fase (la decisión de OPA de un gate cuenta en la fase de su gate) y escribe la tabla en
el resumen del job (pestaña *Summary* de la ejecución). El job se busca por su ejecutor
(`RUNNER_NAME`), no por su nombre, para que renombrarlo no deje la tabla vacía. Es informativo:
si GitHub no responde, el paso no hace fallar el pipeline.

Con los datos reales de la última ejecución verde del job (16/12, 18 min 45 s):

| Fase | Duración |
|---|---|
| Fase 1 | 11 s |
| Fase 2 | 1 s |
| Fase 3 | 7 s |
| Fase 4 (Gate 1) | 2 min 29 s |
| Fase 5 | 1 s |
| Fase 6 | 0 s (aún es un aviso, no corre) |
| Fase 7 (levantar el sistema) | 1 min 58 s |
| Fase 8 (Gate 2) | 32 s |
| Fase 9 (e2e) | 7 min 34 s |
| Preparación y comprobaciones | 5 min 52 s |

## Lo que se midió para decidir qué ajustar

| Paso | Antes | Después | Cómo |
|---|---|---|---|
| Aislamiento entre bases | 4 min 38 s | **1 min 7 s** | Las 120 comprobaciones esperan varios segundos cada una a que la conexión falle: se lanzan 8 a la vez (`AISLAMIENTO_PARALELO`). El informe sale idéntico, línea por línea. Medido en local con el sistema de farmacia levantado; en GitHub tardó 4 min 13 s en la última ejecución |
| Fase 9, e2e | 7 min 34 s | sin cambio | La mayor parte es esperar al límite del gateway (100 peticiones por minuto): no se acorta sin cambiar el sistema que se prueba |
| Pruebas de contrato (nuevo) | — | ≈ 11 min en local | Con `--ejemplos 5 --paralelo 3`; son 6 servicios y 80 operaciones |

Las pruebas de contrato atacan cada servicio directamente, desde la red del sistema y con un
token de Keycloak. Por el gateway no sirven: su límite contesta 429 a casi todo y el reporte
mediría al gateway.

Además se comprobó que la versión en paralelo **sigue detectando** un fallo: al conectar a mano
`pedidos` a la red de la base de `usuarios`, marcó 3 comprobaciones como fallidas y salió con
código 1.

## Lo que no se pudo comprobar desde aquí

- **La ejecución real en GitHub Actions.** El workflow se validó con `actionlint`, con pruebas
  de su estructura (`tests/test_pipeline_sistema.py`) y con datos reales de la API de GitHub, pero
  ejecutarlo solo se puede en GitHub. Al abrir el PR, mira en la ejecución: que el paso «Fase 9:
  Pruebas de contrato» termine, la tabla de «Duración por fase» y el tiempo total (debería quedar
  por debajo de los 50 min del límite).
- **Cuánto ahorran las cachés.** Se sabrá en la segunda ejecución con el mismo `package-lock`;
  la primera las llena.

## Orden para fusionar

Este PR usa el comando `framework integracion contrato` y su opción `--paralelo`, que llegan en el
PR de las pruebas de contrato (16/12). **Fusiona primero ese**: si no, el paso nuevo falla porque
el comando no existe. Y para que el CI no falle por vulnerabilidades ya publicadas, antes deben
estar el arreglo de las dependencias (`mysql2` y `transformers`) y el de los decimales de la
plantilla (el paso de contrato encuentra errores 500 sin él).

## Pendiente

- La decisión de OPA de la fase 9 (`policies/gates/fase9.rego`) existe, pero el motor aún no la
  consume: no se pide en el pipeline. Es el trabajo de las fases 1–9 del motor (#105).
- Exigir el job como check obligatorio en los rulesets de `test` y `main`. Hoy no hay ninguno
  exigido, así que el cambio de nombre del job no rompe nada; al exigirlo, hay que usar el nombre
  nuevo.
- La fase 6 sigue siendo un aviso en este job.
