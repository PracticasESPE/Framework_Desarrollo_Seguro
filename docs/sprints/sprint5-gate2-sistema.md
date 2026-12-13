# Sprint 5: Gate 2 sobre el sistema generado (13/12)

Security Gate 2 (fase 8) sobre un sistema completo: los 6 servicios de citas médicas, generados
desde las especificaciones de `evaluation/resultados/sprint4/fases_1_4/03_citas_medicas/` (sin
llamar al LLM, así que sin lógica de negocio), con el Compose de la fase 7.

| Paso | Resultado |
|---|---|
| Contrato OpenAPI de auth, citas, gestion, historia, laboratorio y pagos | 6 de 6 |
| Spectral (OWASP API Top 10 y reglas propias) | **0 errores**, 1037 avisos |
| Conftest sobre el `docker-compose.yml` del sistema | **0 fallos**, 16 avisos |
| Decisión de OPA (`gate2.rego`) | **Aprobado** |

## Qué encontró el gate

La primera ejecución **rechazó** el sistema con 3 errores de la regla
`fw-respuesta-sin-campos-sensibles` (OWASP API3): las respuestas devolvían `tokenId` (auth),
`firmaHash` y `hash` (historia).

Se corrigió en la plantilla, no en la regla: un campo cuyo nombre lleva `password`, `passwd`,
`contrasena`, `clave`, `hash`, `secret` o `token` se guarda, pero la API no lo devuelve. La segunda
ejecución quedó en 0 errores; `auth` (121 pruebas) e `historia` (217) pasan Jest, `tsc` y el ESLint
del Gate 1.

Consecuencia a tener en cuenta: el hash de un PDF y la firma de una nota ya no salen en la API. Si
alguno debe poder leerse para verificar la integridad, hay que declararlo como excepción en la
plantilla y en la regla.

## Avisos que quedan (no bloquean)

| Aviso | Cantidad | Motivo |
|---|---|---|
| `owasp:api4:2023-rate-limit` | 727 | El contrato no declara las cabeceras de límite de peticiones; el límite lo pone Traefik |
| `owasp:api4:2023-rate-limit-responses-429` | 310 | El contrato no declara la respuesta 429 |
| Imagen sin digest | 15 | Las imágenes de los servicios se construyen en el equipo |
| Keycloak en `start-dev` | 1 | Solo para la integración local |

## Evidencias

El job `gate2-sistema` del workflow (hoy `pipeline-sistema`) las genera en cada pull request y las sube como artefacto
`gate2-sistema`; los dos SARIF también van a Security > Code scanning (categorías
`spectral-sistema` y `conftest-sistema`).

| Evidencia | Archivo |
|---|---|
| SARIF de Spectral | `salida/security/sarif/sistema/spectral.sarif` |
| Salida de Conftest | `salida/security/conftest-sistema.txt` y `salida/security/sarif/sistema/conftest.sarif` |
| Contratos OpenAPI | `salida/openapi/sistema/<servicio>.json` |
| Decisión de OPA | `salida/gates/sistema/gate2.json` |

Cómo repetirlo: `spectral/README.md`, sección «Sobre el sistema generado».
