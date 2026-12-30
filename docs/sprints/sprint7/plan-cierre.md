# Plan de cierre (30/12/2026)

Estado medido sobre `origin/main`, `origin/dev` y los PR, y lo que falta para terminar.

## Dónde está cada cosa

| Trabajo | Quién | Estado |
|---|---|---|
| Fases 1 a 9 y fase 10 (imágenes, SBOM) | Abner y Marcelo | En `main` y en `dev` |
| Fase 11: DAST autenticado (#287) y Gate 3 completo (#288) | Abner | Solo en `dev` |
| Calibración del DAST con VAmPI y crAPI (#289) | Abner | En `dev` |
| Fase 6: aplicar parches con validación (#285) | Marcelo | Solo en `main` |
| Informe de evidencia, plantilla (#286) | Marcelo | Solo en `main` |
| Matriz de trazabilidad (5/1) | Marcelo | En esta rama |
| Métricas y PDF (6/1) | Marcelo | En esta rama |
| Dashboard final: informe, métricas, matriz y descarga (7/1) | Marcelo | En esta rama |
| Ejecución de las fases 1 a 11 con el informe (8/1) | Ambos | Pendiente |
| Experimentos B0, B1 y F, análisis y documentación (11 a 15/1) | Ambos | Pendiente |

`dev` y `main` divergieron: cada una tiene trabajo que la otra no. Se unen sin conflictos de texto.

## Orden

1. Unir `main` en `dev` con esta rama (el PR va a `dev`). Después, `dev` pasa a `main`.
2. PR #289 en `dev`: ya fusionado (30/12).
3. Matriz de trazabilidad en Neo4j, con su sección en el informe.
4. `metricas.json` e `informe_evidencia.pdf`.
5. El pipeline del CI genera el informe al terminar la fase 11.
6. Dashboard: resultados, métricas y descarga del informe.
7. Experimentos. Gastan cuota del LLM: se planifican por día.

## Sistema de referencia

El informe se hace con el sistema de **citas médicas**, el mismo del pipeline: tiene en el
repositorio sus requisitos, su arquitectura aprobada por OPA y el resumen de la fase 3.

## Cómo se genera el informe

```powershell
uv run framework informe registrar <carpeta del sistema> --requisitos <modelo_requisitos.json> --intentos <intentos.json>
uv run framework informe generar <carpeta del sistema>/sistema.json --sarif salida/security/sarif/servicios --evidencias salida --intentos <intentos.json> --ejecucion <id> --pdf
```

El primero registra la cadena en Neo4j y escribe el id de la ejecución. El PDF necesita Pango: la
imagen del motor y el pipeline lo instalan; en Windows sale el HTML y se avisa.

Desde el dashboard, el botón «Generar informe» de cada documento hace lo mismo con su última
generación. Sin Neo4j el informe sale sin la matriz y lo dice.

## Límites que el informe declara

- En el pipeline, los servicios se regeneran sin la lógica del LLM: los gates y las pruebas miden
  ese código, y la lógica y los pendientes son de la ejecución original de citas médicas.
- Las pruebas verifican el servicio completo, no un requisito concreto.
- La cobertura de código no se mide: aparece «sin datos».
