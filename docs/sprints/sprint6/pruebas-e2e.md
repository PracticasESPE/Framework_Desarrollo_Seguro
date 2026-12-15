# Pruebas end-to-end con Supertest a través del gateway (#100)

14 de diciembre. El framework genera ahora, para cualquier sistema, una suite de Jest y Supertest
que lo prueba levantado, entrando por su gateway y con tokens de su Keycloak. Es la primera parte de
la fase 9. Diseño: [spec](../../superpowers/specs/2026-12-14-pruebas-e2e-gateway-design.md).

## Cómo repetirla

Con el sistema levantado y sus tablas creadas (fase 7):

```bash
uv run framework integracion e2e salida/sistema
npm ci --ignore-scripts --prefix salida/sistema/e2e
npm test --prefix salida/sistema/e2e
```

En CI corre en el job «Pipeline de las fases 1–8», paso «Fase 9», y el reporte va al artefacto
`pipeline-fases-1-8`. Qué prueba y cómo leer el reporte: [README](../../../templates/pruebas_e2e/README.md).

## Resultado

Ejecución local del 14/12 (Windows, Node 24, Docker 29) sobre el sistema de citas: 6 servicios sin
la lógica del LLM, generados con la plantilla actual.

| Total | Pasan | Fallidas | No verificadas | Errores 500 | Sin borrar |
|---|---|---|---|---|---|
| 219 | 218 | 0 | 1 | 0 | 0 |

- La no verificada es la actualización de una entidad sin ningún campo que se pueda cambiar.
- Se ejecutó dos veces seguidas sobre la misma base, con el mismo resultado.
- Tarda unos 5 minutos, sobre todo por las esperas del límite de 100 peticiones por minuto.
- Con el gateway inaccesible o con un destino fuera del equipo, termina con un solo mensaje.

Reporte: [salida de Supertest](evidencias/supertest-sistema-citas.txt) y
[resumen](evidencias/supertest-resumen.json).

## Que también detecta fallos

Con la ruta de un servicio cambiada en el gateway y un índice único borrado, fallan 42 casos: los de
ese servicio y «repetir email» en el otro. Detalle:
[fallos provocados](evidencias/supertest-fallos-provocados.txt).

## Límites

- Los datos son genéricos: con la lógica del LLM, una regla puede rechazarlos, también al repetir un
  valor único. Esa operación sale como no verificada si el rechazo llega en el sondeo previo; si
  llega después, la prueba falla. El sistema de citas no tiene lógica del LLM, así que este camino
  solo está probado con pruebas unitarias (`templates/pruebas_e2e/pruebas/`).
- Los eventos de RabbitMQ los cubren las [pruebas de integración](pruebas-integracion.md); el
  sistema de citas no los usa.
- El total de Jest incluye las no verificadas. Los criterios de la fase 9 (#101) deben mirar
  `noVerificadas` en `resumen.json`.
- `npm audit` de la suite: 18 avisos moderados en dependencias internas de Jest 30 (`glob`,
  `minimatch`), solo de desarrollo; ninguno alto ni crítico.

## Visto al hacerla, sin corregir

La fase 3 escribe el prefijo de un servicio con guion (`/api/historia-clinica`) y la fase 7 lo exige
con guion bajo (`orchestrator/integration/compose.py`, `_motivo_invalido`): un sistema con un
servicio de nombre compuesto no se puede integrar.
