# Sprint 6: informe de Marcelo (08 a 18/12)

Estado al 18/12. Los entregables del cronograma (hoja Marcelo) se marcan como hechos, parciales
o pendientes. Lo parcial no se presenta como terminado.

## Entregables

| Fecha | Entregable (cronograma) | Estado | Dónde |
|---|---|---|---|
| 08/12 | Iteraciones registradas en Neo4j y notificadas en Telegram | Hecho | `orchestrator/refinement/iteraciones.py`, PR #264 |
| 09/12 | Nodos DecisionValidada | Hecho (20 nodos en la base de desarrollo) | `orchestrator/knowledge/decisiones_validadas.py`, PR #265 |
| 10/12 | Bucle de refinamiento hasta aprobar el Gate 1 | Parcial: una iteración real (9 hallazgos, 2 parches). No se re-evalúa el Gate 1 sobre el sistema corregido | `orchestrator/refinement/convergencia.py`, PR #267 |
| 11/12 | Métricas de refinamiento y demostración | Parcial: 3 iteraciones registradas (2 de prueba). Convergencia y parches rechazados sin medir. Demostración pendiente | evidencia en Drive |
| 14/12 | Refinamiento disparado desde el Gate 2 | Parcial: una iteración con el hallazgo del Gate 2, sin control, 0 parches. Gate 3 pendiente | evidencia en Drive |
| 15/12 | Política OPA de criterios de paso de la fase 9 | Hecho: `opa test` 10/10. Umbral de cobertura (80 %) propuesto, sin confirmar | `policies/gates/fase9.rego`, PR #269 |
| 16/12 | Pruebas de autorización y de contrato | Pendiente. El motor no tiene autorización implementada, así que no hay contra qué probar | — |
| 17/12 | Pipeline de las fases 1 a 9 con un documento | Pendiente. Requiere ejecutar el LLM y Docker sobre un documento | — |
| 18/12 | Informe del sprint 6 y lista de pendientes | Hecho (este documento) | `docs/sprints/sprint6-informe.md` |

El contenido de los PR #264 a #269 está en `dev` desde el PR #270, ya fusionado. El lint de #271 sigue pendiente de fusionar.

## Pendientes para después del receso (19/12 a 03/01)

- Confirmar el umbral de cobertura de la fase 9.
- Refinamiento: disparar desde el Gate 3 (formato DAST distinto); corregir el texto «Con control seleccionado» del aviso; criterio de control para hallazgos sin CWE; repetir el bucle hasta aprobar el Gate 1 y re-evaluar.
- Autorización: decidir con Abner quién implementa la autorización del motor, para poder hacer las pruebas del 16/12.
- Pipeline de las fases 1 a 9 con un documento (17/12): acordar el documento y el presupuesto de LLM.
- Trabajo sin commitear en `feature/refinamiento-integridad` (`api.py`, `fabrica.py`, `config.py`, `cadena.py` y tests): decidir si entra en un PR.
- Fusionar #271 (lint).

## Receso

Según la hoja Actividades, el receso es del 19/12/2026 al 03/01/2027, sin actividades.
