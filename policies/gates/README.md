# Políticas de los Security Gates (OPA)

Deciden si cada Security Gate se aprueba o se rechaza. Son reglas deterministas en Rego, el
lenguaje de Open Policy Agent (OPA): el LLM nunca aprueba un gate (principio P1 del plan técnico).
Cada decisión lleva la regla que la justifica, para que sea reproducible y auditable.

| Archivo | Paquete | Qué decide |
|---|---|---|
| `gate1.rego` | `gates.gate1` | Análisis estático (fase 4): tsc, ESLint, Semgrep, Gitleaks, Trivy, Hadolint |
| `gate2.rego` | `gates.gate2` | Seguridad de integración (fase 8): contrato OpenAPI (Spectral) y Docker Compose (Conftest) |
| `gate3.rego` | `gates.gate3` | Sistema en marcha (fase 11): DAST con ZAP y Nuclei, Trivy image, SBOM de Syft y pruebas de la fase 9 |
| `comun.rego` | `gates.comun` | Utilidades compartidas: severidades, ubicación de un hallazgo, conteo |
| `*_test.rego` | | Pruebas con `opa test`: cada regla con un caso que bloquea y otro que no |

## Entrada y salida

La entrada la arma el motor con los hallazgos ya normalizados por el lector SARIF
(`orchestrator/gates/sarif.py`). La salida es `data.gates.gateN.decision`:

```json
{
  "gate": 1,
  "aprobado": false,
  "bloqueantes": [{"regla": "gate1.severidad", "motivo": "Hallazgo alta de semgrep oss: ... en archivo:42", "huella": "..."}],
  "advertencias": [{"regla": "gate1.aviso", "motivo": "...", "huella": "..."}],
  "conteo": {"critica": 0, "alta": 1, "media": 0, "baja": 0, "info": 0},
  "criterios": [{"regla": "gate1.severidad", "cumple": false, "detalle": "Sin hallazgos críticos o altos"}],
  "justificacion": "Gate 1 rechazado: incumple 1 de 4 criterios (gate1.severidad)"
}
```

## Reglas

| Regla | Gate | Bloquea cuando |
|---|---|---|
| `gate1.severidad` | 1 | hay un hallazgo crítico o alto |
| `gate1.secreto` | 1 | Gitleaks encuentra un secreto, sea cual sea su severidad |
| `gate1.compilacion` | 1 | el código no compila, o no consta que compile |
| `gate1.herramienta_caida` | 1 | una herramienta no terminó |
| `gate2.contrato_api` | 2 | Spectral marca un error en el contrato OpenAPI |
| `gate2.politica_compose` | 2 | Conftest marca un `deny` en el Docker Compose |
| `gate2.severidad` | 2 | otra herramienta de integración da un hallazgo crítico o alto |
| `gate2.contrato` | 2 | no se pudo generar el contrato OpenAPI, o no consta |
| `gate2.herramienta_caida` | 2 | una herramienta no terminó |
| `gate3.dast` | 3 | ZAP o Nuclei encuentran una vulnerabilidad crítica o alta en el sistema en marcha |
| `gate3.imagen` | 3 | Trivy image encuentra una vulnerabilidad crítica o alta en la imagen |
| `gate3.sbom` | 3 | no se generó el SBOM (inventario de componentes), o no consta |
| `gate3.pruebas` | 3 | falla alguna prueba de la fase 9, no se ejecutó ninguna o no hay resultado |
| `gate3.herramienta_caida` | 3 | una herramienta no terminó |

## Justificación de cada decisión

Los tres gates devuelven además `criterios`: la lista de todas sus reglas con `cumple`
(verdadero o falso) y una descripción. Así no solo un rechazo, también una aprobación queda
justificada regla por regla, y la `justificacion` nombra los criterios incumplidos, por ejemplo
"Gate 3 rechazado: incumple 2 de 5 criterios (gate3.dast, gate3.sbom)". Las funciones
`comun.cumple` y `comun.criterios_incumplidos` arman esa lista igual en los tres gates.

Los hallazgos medios y bajos no bloquean: quedan en `advertencias`. Ante un dato que falta, las
políticas fallan de forma segura (directriz `sbd.fallo.001`): sin dato no hay aprobación.

## Uso

```bash
opa test policies/ -v                                   # pruebas de todas las políticas
opa eval -d policies/gates -i entrada.json "data.gates.gate3.decision"
```

El paso "Políticas OPA (opa test)" del workflow ejecuta las pruebas en cada pull request.

## Decisiones desde el motor y registro en Neo4j

El motor arma la entrada a partir de los artefactos del pipeline (`salida/security/sarif/`,
`salida/openapi/usuarios.json`, `salida/sbom/sbom.json` y `salida/pruebas/jest.json`), pide la
decisión a OPA (`orchestrator/gates/decision.py`) y la guarda en `salida/gates/gateN.json`:

```bash
uv run framework gates decidir --gate 1 --compilacion-ok   # termina con código 1 si se rechaza
uv run framework gates listar                               # decisiones de la última ejecución
```

Con Neo4j configurado, cada decisión queda en el grafo como un nodo `ResultadoGate` enlazado a
su ejecución y a las reglas que la justifican. Los tres gates de un mismo pipeline comparten
ejecución (la de la fase 4 o la que crea el primer gate):

```
(:Ejecucion)-[:TIENE_RESULTADO]->(:ResultadoGate)-[:BASADA_EN {cumple, detalle}]->(:Regla)
(:ResultadoGate)-[:BLOQUEADO_POR {regla}]->(:Hallazgo)
```

Consulta para ver las decisiones con sus criterios en Neo4j Browser:

```cypher
MATCH p = (e:Ejecucion)-[:TIENE_RESULTADO]->(r:ResultadoGate)-[:BASADA_EN]->(g:Regla)
WHERE e.id = $ejecucion
RETURN p
```

`tests/datos/gates/` tiene un pipeline de ejemplo completo: el Gate 1 se rechaza por un secreto
y hallazgos altos, el Gate 2 se aprueba con una advertencia y el Gate 3 se rechaza por una
inyección SQL que encuentra ZAP.

## Gate 2 sobre el sistema generado

```bash
bash scripts/gate2.sh salida/sistema                                # Spectral y Conftest
uv run framework gates decidir --gate 2 --sistema salida/sistema    # una decisión para el sistema
```

La política es la misma (`gate2.rego`). `contrato_ok` exige el contrato OpenAPI de **cada** servicio
completo de `sistema.json`, y la decisión queda en `salida/gates/sistema/gate2.json`, sin tocar la
del servicio de referencia. El job «Pipeline de las fases 1–8» (`pipeline-sistema`) regenera en
cada pull request los 6 servicios de citas médicas desde las especificaciones guardadas en
`evaluation/` (sin llamar al LLM), pasa sobre ellos el Gate 1 y el Gate 2 y, solo si los dos
aprueban, levanta el sistema y prueba la integración (ver «Levantar el sistema generado»). No sube
la carpeta del sistema entera: su `.env` tiene las contraseñas generadas.

- La carpeta del sistema tiene que estar dentro del repositorio (Docker solo monta esa carpeta).
- Los resultados son los de la **última** ejecución: el script borra los anteriores al empezar, así
  que `decidir --sistema` se ejecuta después de `gate2.sh` sobre ese mismo sistema.
- Para generar los contratos se ejecuta el código generado. Solo recibe las variables de entorno
  que Node necesita (la misma lista que en la fase 3) y una `DATABASE_URL` ficticia. Se ejecuta en
  el equipo, sin contenedor: puede leer los archivos del disco.
- Con Neo4j, la decisión del sistema va en una ejecución propia («Gate 2 del sistema generado») y no
  reemplaza la del servicio de referencia.

### Levantar el sistema generado

Con los dos gates aprobados, y con Docker abierto:

```bash
cd salida/sistema && docker compose up -d --build --wait && cd ../..
uv run framework integracion tablas salida/sistema          # tablas de cada base vacía
node scripts/probar-realm.mjs salida/sistema                # un token de Keycloak por servicio
node scripts/probar-aislamiento-bd.mjs salida/sistema       # cada base, solo su servicio
GATEWAY_URL=https://127.0.0.1:8443/api/auth/cuenta node scripts/probar-rate-limit.mjs   # 429
```

`integracion tablas` hace falta porque la imagen de cada servicio no lleva el CLI de Prisma: genera
el SQL desde el esquema, sin red, y lo aplica dentro del contenedor de su PostgreSQL. No cambia una
base que ya tenga tablas; para eso están las migraciones.

## Gate 1 sobre los servicios generados

El código que generan la plantilla y el LLM pasa por el mismo análisis estático que el servicio
de referencia, servicio por servicio, y por la misma política (`gate1.rego`):

```bash
bash scripts/gate1-servicios.sh salida/servicios   # herramientas y SARIF de cada servicio
uv run framework gates servicios                    # decisión de OPA de cada servicio
```

| Herramienta | Qué revisa en cada servicio | Diferencia con el servicio de referencia |
|---|---|---|
| `tsc --noEmit` | Compilación y tipos | Ninguna (alimenta `gate1.compilacion`) |
| ESLint + eslint-plugin-security | Reglas de seguridad y de tipos | La configuración es del framework (`eslint/`), no del servicio: el código generado no puede relajarla. Sus resultados son hallazgos de la decisión (un error es severidad alta) |
| Semgrep | Reglas públicas de TypeScript y Node.js y las propias | `--no-git-ignore`: el código generado no está en Git |
| Gitleaks | Secretos en la carpeta del servicio | `dir` en lugar del historial, con `scripts/gitleaks-servicios.toml` (excluye `node_modules` y el cliente de Prisma) |
| Trivy fs | Vulnerabilidades del `package-lock.json` | Ninguna |
| Trivy config y Hadolint | El Dockerfile generado | Ninguna |

Los SARIF de cada servicio quedan en `salida/security/sarif/servicios/<servicio>/`, con los
nombres que lee el motor, y la decisión en `salida/gates/servicios/<servicio>/gate1.json` (la del
servicio de referencia no se toca). Sin el resultado de tsc o sin el SARIF de una herramienta, el
servicio se rechaza (fallo seguro).

**En GitHub code scanning**, cada SARIF lleva la categoría `gate1/<servicio>/<herramienta>` en
`runAutomationDetails.id`, y sus rutas son relativas a la raíz del repositorio
(`orchestrator/gates/sarif_servicio.py`). Así se publican todos en una sola subida: GitHub rechaza
desde julio de 2025 dos SARIF con la misma herramienta y la misma categoría. El job
`gate1-servicios` del workflow lo hace en cada pull request con los ejemplos de la plantilla; en
Security > Code scanning se filtra por herramienta o por la categoría de cada servicio.

### Ajustes de la plantilla según los hallazgos del Gate 1 (#73)

Como el código determinista lo genera la plantilla, un hallazgo en un servicio generado se repite
en todos: se corrige una vez, en la plantilla. Hallazgos del Gate 1 sobre los dos ejemplos
(`pedidos` y `todos-los-tipos`):

| Momento | Errores (bloquean) | Avisos | Total |
|---|---|---|---|
| Primera ejecución (#71, antes de corregir) | 4 | 8 | 12 |
| Tras #71 (publicados en GitHub code scanning) | 0 | 8 | 8 |
| Tras #73 | 0 | 0 | **0** |

| Hallazgo (por servicio) | Archivo de la plantilla | Decisión |
|---|---|---|
| `@typescript-eslint/no-unnecessary-type-assertion` | `src/seguridad/filtro-errores.ts` | Corregido en #71: predicado de tipo en lugar de `as string[]` |
| `@typescript-eslint/no-unsafe-enum-comparison` | `src/seguridad/filtro-errores.ts` | Corregido en #71: se compara con `401`, no con el enum |
| `security/detect-object-injection` | `src/configuracion/entorno.ts` | Corregido: `switch` exhaustivo en lugar de `objeto[variable]` |
| `security/detect-object-injection` | `src/seguridad/filtro-errores.ts` | Corregido: `Map` con los nombres de los códigos HTTP |
| `security/detect-non-literal-fs-filename` (×2) | `src/openapi/generar-openapi.ts` | Falso positivo con control: la ruta la pasa el pipeline (no una petición) y no puede ser un literal porque el Gate 2 escribe fuera del servicio. Se valida (solo `.json`, sin caracteres de control) y la regla se desactiva solo en esas dos líneas, con el motivo |

Con todas las severidades (Semgrep con INFO, Trivy config y Trivy fs sin filtro y Hadolint en
todos los niveles) tampoco queda ningún hallazgo.

**Las reglas también se ajustaron.** Un control negativo (un token falso, `USER root` y un `eval`
con entrada externa en `pedidos`) mostró que el Gate rechazaba el secreto y el usuario root, pero
el `eval` solo era un aviso de ESLint que no bloqueaba, y Semgrep no lo veía. Ahora bloquea:

- regla propia `ejecucion-de-codigo-dinamico` de Semgrep (`semgrep_rules/`), con severidad ERROR;
- en `eslint/eslint.config.mjs`, `no-eval`, `no-new-func`, `security/detect-eval-with-expression`,
  `security/detect-child-process` y `security/detect-non-literal-require` como error.

Son las mismas construcciones que el generador de lógica de negocio prohíbe en el código del LLM.
Con el control negativo repetido, el `eval` da tres hallazgos altos y OPA rechaza el servicio.

**El script es más rápido.** Cada contenedor monta solo la carpeta del servicio (de solo lectura),
sus reglas y la carpeta de su SARIF, no el repositorio entero: en Windows el Gate 1 de los dos
servicios pasó de unos 16 minutos a menos de 3.
