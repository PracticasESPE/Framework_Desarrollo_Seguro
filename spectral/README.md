# Gate 2: contrato OpenAPI con Spectral

El Security Gate 2 revisa el **contrato OpenAPI** del servicio, que se genera desde el código
(`services/usuarios/src/openapi/`), con reglas alineadas con el OWASP API Security Top 10 (2023).
Lo ejecuta `scripts/gate2.sh` en la fase 8 del workflow y publica `spectral.sarif` en la
pestaña Security. Hace lo mismo con el contrato de cada servicio del sistema generado
(`bash scripts/gate2.sh <carpeta del sistema>`).

| Archivo | Qué contiene |
|---|---|
| `.spectral.yaml` | Conjuntos `spectral:oas` y `@stoplight/spectral-owasp-ruleset`, más las reglas propias |
| `reglas-propias.yaml` | 4 reglas del framework (ver abajo) |
| `pruebas/malo.json`, `pruebas/bueno.json` | Ejemplos que el Gate usa en cada ejecución para comprobar que las reglas propias siguen detectando lo que deben |
| `convertir-a-sarif.mjs` | Convierte la salida JSON de Spectral a SARIF 2.1.0 |
| `package.json`, `package-lock.json` | Versiones fijadas de Spectral (solo se usan en CI) |

## Reglas propias

| Regla | Severidad | Qué exige |
|---|---|---|
| `fw-ruta-con-prefijo-api` | error | Todas las rutas empiezan por `/api/` (OWASP API9) |
| `fw-sin-secretos-en-query` | error | Ningún parámetro de consulta se llama `password`, `token`, `api_key`… (ASVS V13.1.3) |
| `fw-respuesta-sin-campos-sensibles` | error | Los esquemas de respuesta no exponen contraseñas, hashes ni secretos (OWASP API3) |
| `fw-version-semantica` | warn | `info.version` con formato `1.0.0` (OWASP API9) |

## Severidades ajustadas

Todas las reglas OWASP conservan su severidad original salvo estas:

| Regla | Severidad | Motivo |
|---|---|---|
| `owasp:api2:2023-read-restricted` | warn → **error** | Desde el 23/10 todas las operaciones exigen el token de Keycloak (guard JWT) |
| `owasp:api8:2023-define-error-responses-401` | warn → **error** | El contrato documenta el 401 de todas las operaciones |
| `owasp:api4:2023-rate-limit` | error → warn | Volverá a "error" cuando Traefik limite la tasa de peticiones (sprint 5, 01/12) |

`owasp:api2:2023-write-restricted` volvió a su valor original ("error") con el guard JWT.
Siguen como avisos `rate-limit-responses-429` y `define-error-responses-500`, que se resolverán
con la limitación de tasa y el filtro global de errores.

## Probar en local

```powershell
npm ci --ignore-scripts --prefix spectral
cd services\usuarios; npm run build; cd ..\..
node services\usuarios\dist\openapi\generar-openapi.js "$PWD\salida\openapi\usuarios.json"
spectral\node_modules\.bin\spectral lint salida\openapi\usuarios.json --ruleset spectral\.spectral.yaml
```

O el Gate completo, en Git Bash o en Linux: `bash scripts/gate2.sh`.

## Sobre el sistema generado

Con la carpeta de un sistema (la que tiene `sistema.json` y el `docker-compose.yml` de la fase 7)
como argumento, `gate2.sh` instala y compila cada servicio, genera su contrato y aplica las mismas
reglas a todos a la vez, más Conftest sobre su Compose:

```bash
uv run framework integracion compose salida/sistema   # fase 7
bash scripts/gate2.sh salida/sistema
uv run framework gates decidir --gate 2 --sistema salida/sistema
```

| Evidencia | Archivo |
|---|---|
| SARIF de Spectral | `salida/security/sarif/sistema/spectral.sarif` |
| Salida de Conftest | `salida/security/conftest-sistema.txt` y `salida/security/sarif/sistema/conftest.sarif` |
| Contratos OpenAPI | `salida/openapi/sistema/<servicio>.json` |
| Decisión de OPA | `salida/gates/sistema/gate2.json` |

El contrato se exige por cada servicio completo de `sistema.json`: si uno no lo produce, el gate se
rechaza aunque los demás pasen.
