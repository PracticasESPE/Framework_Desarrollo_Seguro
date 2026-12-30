# Sprint 7: informe de Abner (04 a 08/01/2027)

Estado al 30/12/2026: las cinco actividades de Abner están hechas por adelantado respecto del
cronograma. Lo que solo se puede comprobar en GitHub se marca como pendiente. Lo parcial no se
presenta como terminado.

## Entregables

| Fecha | Entregable (cronograma) | Estado | Dónde |
|---|---|---|---|
| 04/01 | Imágenes finales, Trivy image y Syft en el pipeline (#109) | Hecho | `orchestrator/integration/imagenes.py`, `docs/sprints/sprint7/fase10-imagenes.md`, PR #284 |
| 05/01 | ZAP autenticado y Nuclei sobre el sistema generado (#111) | Hecho | `orchestrator/integration/dast.py`, `docs/sprints/sprint7/dast-sistema-generado.md`, PR #287 |
| 06/01 | Gate 3 completo y refinamiento desde el DAST (#113) | Hecho | `orchestrator/gates/gate3_sistema.py`, `docs/sprints/sprint7/gate3-sistema-generado.md`, PR #288 |
| 07/01 | Calibración del DAST con VAmPI y crAPI (#115) | Hecho, con una tasa de detección baja que se reporta tal cual | `orchestrator/integration/calibrar.py`, `docs/sprints/sprint7/calibracion-dast.md`, PR #289 |
| 08/01 | Ejecución en CI, verificación de SARIF, SBOM y entregable; informe del sprint 7 (#117) | Hecho en código y pruebas. La ejecución en CI de la verificación está pendiente del PR | `orchestrator/integration/entregable.py`, `docs/sprints/sprint7/pipeline-fases-1-11.md`, este documento |

Las tareas #110, #112, #114, #116 y #119 son de cmacuna7 (informe de evidencia, trazabilidad,
métricas y PDF, dashboard y ejecución de las fases 1–11). El hito #118 («framework completo
fases 1–11») es compartido y se cierra cuando esas tareas estén hechas: no está cerrado.

## Qué hace el framework ahora (fases 10 y 11 y sus gates)

- **Fase 10:** construye la imagen de cada servicio tal como la levanta el Compose, la analiza con
  Trivy (SARIF) y deja un SBOM en CycloneDX con Syft. Falla si una imagen corre como root o si el
  SBOM no describe componentes.
- **Fase 11:** ZAP (sobre el contrato de cada servicio) y Nuclei atacan cada servicio con un token
  de Keycloak. Antes de escanear comprueba que el servicio acepta el token: sin eso el reporte
  saldría limpio sin haber probado nada.
- **Gate 3:** una política OPA para todo el sistema con cinco criterios (DAST, imagen, SBOM,
  pruebas y herramienta caída). Un reporte que falta cuenta como herramienta caída, no como hueco.
  Las excepciones tienen caducidad (máximo 90 días) y están en `dast/excepciones.yaml`.
- **Refinamiento desde el DAST:** `framework refinamiento identificar --gate3` prioriza las alertas
  del Gate 3.
- **Verificación del entregable:** `framework integracion entregable` comprueba que los SARIF los
  acepte GitHub, que cada SBOM sea CycloneDX con componentes, que los gates 2 y 3 aprobaran y que
  ni el `.env` ni un token viajen en el artefacto. Deja un manifiesto con el SHA-256 de cada
  archivo.

## Calibración del DAST (7/1): lo que se midió

La calibración ataca VAmPI y crAPI con las mismas herramientas y la misma configuración que la
fase 11, y compara con una lista de vulnerabilidades escrita **antes** de ver los reportes (no se
ajustó a los resultados).

| Objetivo | Resultado |
|---|---|
| VAmPI, ZAP por defecto | 0 de 9 detectadas, 2 señales indirectas |
| VAmPI, con el vector de ruta (`scanner.injectable=51`) | **1 de 9** (inyección SQL), 4 señales indirectas, **3 falsos positivos** en modo seguro |
| crAPI v1.1.6 | **0 de 15** con criterio estricto, 12 señales indirectas |
| Nuclei | 0 coincidencias en VAmPI. En crAPI, `GET /.env` expuesto (3 plantillas): hallazgo real |

Conclusiones que afectan a cómo leer la fase 11:

1. **ZAP no probaba los parámetros de la ruta.** Su configuración por defecto (35) excluye la ruta
   de la URL, así que nunca inyectaba en `/{id}`. Se cambió a 51 en la fase 11. La clave correcta
   es `scanner.injectable`: la que figura en la API de ZAP (`scanner.targetParamsInjectable`) se
   ignora en silencio como `-config`, y dos mediciones iniciales fueron en realidad la línea base.
2. **El «0 alertas» de la fase 11 no demuestra ausencia de fallos.** Las vulnerabilidades de lógica
   de negocio (BOLA, asignación masiva, autorización rota) casi no las ve un escáner genérico: la
   calibración las ve como señales indirectas, no como detecciones. Lo cubren las pruebas e2e y de
   contrato, no el DAST.
3. **El vector de ruta añade un falso positivo** en `gestion` (ZAP-6-5, verificado a mano). Se
   exceptúa con caducidad el 28/01/2027, con la aprobación expresa del usuario. Son cinco
   excepciones en total.

## Evidencia de la ejecución en GitHub Actions

| Ejecución | Qué es | Resultado |
|---|---|---|
| [52656770320](https://github.com/PracticasESPE/Framework_Desarrollo_Seguro/actions/runs/52656770320) | PR de la calibración (#289), con el vector de ruta de ZAP | **Verde.** El job de las fases tardó 33 min 58 s: fase 10, 43 s; fase 11, unos 16 min. Gate 3 aprobado. ZAP y Nuclei: 0 alertas en los seis servicios |
| [52606187538](https://github.com/PracticasESPE/Framework_Desarrollo_Seguro/actions/runs/52606187538) | `dev` tras el PR #288 (Gate 3) | El job de las fases pasó y el Gate 3 aprobó los 5 criterios. La ejecución quedó en rojo por **otro job** («Gate 1 sobre los servicios generados»): falló la descarga de la base de datos de Trivy («failed to download vulnerability DB», reintentos agotados). Es un fallo externo y transitorio |
| [52804042770](https://github.com/PracticasESPE/Framework_Desarrollo_Seguro/actions/runs/52804042770) | `dev` tras el PR #289 | En cola más de una hora y media al cierre de este informe: sin runner. No hay resultado que citar |

El job se llamaba todavía «fases 1–9» en esas ejecuciones. El renombrado a «fases 1–11» y el paso de
verificación del entregable llegan con el PR de #117, así que **su primera ejecución real en
GitHub está pendiente**. Con datos locales se comprobó que acepta los 78 SARIF reales que había
(ZAP, Nuclei y las seis herramientas del Gate 1) y que rechaza una carpeta de una ejecución
anterior sin fases 10 y 11. Al abrir el PR hay que mirar en la ejecución: el paso «Verificación de
las evidencias, SARIF, SBOM y entregable» en verde y su tabla en el resumen del job, y que el
artefacto `pipeline-fases-1-11` traiga `entregable/manifiesto.json`.

## Verificación de las ramas del sprint

| Rama | Pruebas |
|---|---|
| Gate 3 (#113) | 1949 pasaron, 18 omitidas, 0 fallaron; `opa test` 48/48 |
| Calibración (#115) | 2025 pasaron, 18 omitidas, 0 fallaron |
| Pipeline fases 1–11 (#117) | 2053 pasaron, 18 omitidas, 0 fallaron; `ruff` limpio |

## Pendientes

- Ver en GitHub la primera ejecución del paso de verificación (arriba) y, si el SARIF o el
  artefacto no se aceptan, corregirlo.
- Tasa de detección baja del DAST (1/9 y 0/15): reportar en la demostración como límite conocido,
  no como éxito. Ampliar la cobertura de autorización con pruebas propias queda para otro sprint.
- Descargas de la base de Trivy: el fallo transitorio del Gate 1 puede repetirse. Relanzar el job
  si ocurre; si es frecuente, valorar guardarla en caché también en ese job.
- Hito #118 y las tareas de cmacuna7 (#110, #112, #114, #116, #119).
- Antiguos: migrar SonarQube a SonarCloud (pendiente de confirmar organización y proyecto),
  subir la versión de `uv` en el Dockerfile y quitar las excepciones caducadas de libssl en
  `.trivyignore.yaml`.
