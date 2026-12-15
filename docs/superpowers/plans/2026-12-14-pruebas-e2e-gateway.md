# Pruebas e2e por el gateway Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `framework integracion e2e <sistema>` genera una suite de Jest y Supertest que prueba el sistema levantado a través de su gateway.

**Architecture:** Python genera solo los datos (`casos.json`) desde `sistema.json` y las respuestas de Copier de cada servicio. El código de la suite es fijo, vive en `templates/pruebas_e2e/` y se copia al sistema.

**Tech Stack:** Python 3.12, Typer; Node 22, Jest 30, Supertest 7 (CommonJS, sin TypeScript).

**Spec:** `docs/superpowers/specs/2026-12-14-pruebas-e2e-gateway-design.md`

## Global Constraints

- Dependencias npm de la suite: solo `jest` `^30.0.0` y `supertest` `^7.0.0`, con lockfile.
- El gateway solo puede estar en `127.0.0.1` o `localhost`; la TLS sin comprobar solo vale ahí.
- Nunca se imprimen ni se guardan contraseñas, tokens ni cabeceras `Authorization`.
- 429: esperar `Retry-After` y reintentar, con un número acotado de intentos. No se toca el límite.
- Funciones de hasta 30 líneas y 3 parámetros; textos para el usuario en español.
- Los commits los hace el usuario.

## Review Focus

- Un fallo de aserción o de red no puede imprimir el token: el cliente devuelve solo `{status, body}`.
- Gateway o Keycloak apagados: un mensaje claro y salida distinta de cero, no cientos de fallos.
- Repetir la suite sobre la misma base debe pasar (valores únicos nuevos y borrado de lo creado).
- `GATEWAY_URL` apuntando fuera del equipo: se rechaza antes de enviar la contraseña.
- Entidad sin ningún campo que cambiar (solo referencias): la actualización no puede romper la suite.

---

### Task 1: Datos de los casos (Python)

**Files:** Create `orchestrator/integration/e2e.py`; Test `tests/test_e2e_sistema.py`.

**Interfaces:**
- Consumes: `leer_servicios(carpeta)`, `EspecificacionServicio`.
- Produces: `construir_casos(carpeta: Path) -> dict`:
  `{"servicios": [{"servicio", "cliente", "entidades": [{"nombre", "ruta", "cuerpo": {prop: valor}, "unicos": [{"campo", "tipo", "min", "max"}], "referencias": [{"campo", "entidad", "unica"}], "sensibles": [prop], "cambio": {"campo", "valor"} | None}]}]}`

- [ ] **Step 1:** pruebas sobre el ejemplo `pedidos.yml` generado en `tmp_path` con un `sistema.json` de prueba:
  - `test_los_valores_coinciden_con_los_de_la_plantilla`: cada par de `cuerpo` aparece literal en el `int-spec.ts` generado (`      {prop}: {literal},`).
  - `test_rutas_referencias_unicos_y_sensibles`: `ruta` es la de `sistema.json`; las referencias obligatorias están; un campo `contrasena_hash` aparece en `sensibles`.
  - `test_el_cambio_no_toca_unicos_referencias_ni_sensibles`; `test_sin_campos_cambiables_el_cambio_es_nulo`.
  - `test_una_especificacion_alterada_es_un_error_claro`: `ErrorIntegracion` con el nombre del servicio.
- [ ] **Step 2:** `python -m pytest tests/test_e2e_sistema.py -q` → FAIL (`ModuleNotFoundError`).
- [ ] **Step 3:** implementar. Se quitan las claves `_…` de `.copier-answers.yml` y se valida con `EspecificacionServicio`. Los valores por defecto son los de `copier.yml` (texto 1–255, entero 0–2147483647, decimal 0–9999999999.99).
- [ ] **Step 4:** mismas pruebas → PASS.

### Task 2: Escritura y comando

**Files:** Modify `orchestrator/integration/e2e.py`, `orchestrator/cli.py`; Test `tests/test_e2e_sistema.py`.

**Interfaces:**
- Produces: `escribir_e2e(carpeta: Path) -> Path` (devuelve `<carpeta>/e2e`), `RUTA_SUITE`; comando `framework integracion e2e <carpeta>`.

- [ ] **Step 1:** `test_escribe_la_suite_y_los_casos` (`package.json`, `package-lock.json`, `casos.json`, sin la carpeta `pruebas/` ni `node_modules/`), `test_regenerar_conserva_node_modules`, `test_comando_sin_sistema_sale_con_1`.
- [ ] **Step 2:** → FAIL. **Step 3:** implementar. **Step 4:** → PASS.

### Task 3: Lógica pura de la suite

**Files:** Create `templates/pruebas_e2e/src/{configuracion,datos,ciclo,cliente}.js`, `templates/pruebas_e2e/pruebas/*.test.js` (con `node:test`, sin dependencias).

**Interfaces:**
- `leerConfiguracion(entorno, textoEnv, realm) -> {gateway, keycloak, realm, clave}`; el entorno gana al `.env`; lanza si el gateway o Keycloak no son locales.
- `cuerpoUnico(entidad) -> object`: copia de `cuerpo` con los únicos nuevos y dentro de sus límites.
- `clasificar(respuesta, esperado) -> {resultado: 'ok' | 'regla' | 'fallo', motivo}`: `regla` = 400/404/409 con `message` de tipo texto.
- `conReintentos(enviar, esperar) -> Promise<{status, body}>`: hasta 5 intentos ante 429.

- [ ] **Step 1:** pruebas: rechazo de `https://ejemplo.com`; `clasificar` con 201/201 → `ok`, 409 texto → `regla`, 400 lista → `fallo`, 500 → `fallo`; `cuerpoUnico` dos veces da valores distintos que respetan `max`; `conReintentos` reintenta el 429 esperando `Retry-After`, se rinde en el quinto y no devuelve cabeceras.
- [ ] **Step 2:** `node --test templates/pruebas_e2e/pruebas/` → FAIL. **Step 3:** implementar. **Step 4:** → PASS.

### Task 4: Suite, sondeo y reporte

**Files:** Create `templates/pruebas_e2e/{package.json,package-lock.json,sondeo.js,sistema.e2e.test.js,reporter.js,README.md}`; Test `pruebas/reporte.test.js`, `tests/test_e2e_sistema.py`.

**Interfaces:**
- `sondeo.js` (globalSetup) escribe `reporte/sondeo.json`: `{"<servicio>.<entidad>": {crear, actualizar, borrar}}`, cada uno `{resultado, motivo}`.
- `resumir(resultados, errores500) -> {total, fallidas, noVerificadas, errores500}` en `reporter.js`, que escribe `resumen.json` y `supertest.txt`, y devuelve error a Jest si hubo algún 500.

- [ ] **Step 1:** `test_el_lock_de_la_suite_solo_trae_lo_permitido` (`verificar_package_json` y `verificar_lock` sin problemas) y prueba de `resumir`. → FAIL.
- [ ] **Step 2:** escribir los archivos y `npm install --package-lock-only --ignore-scripts`. → PASS.
- [ ] **Step 3:** generar el sistema de citas en una carpeta temporal, levantarlo, crear tablas, generar la suite y ejecutarla **dos veces**. Esperado: 0 fallidas y 0 errores 500.
- [ ] **Step 4:** mutaciones sobre la copia temporal (quitar la autenticación del gateway; romper una ruta): la suite debe fallar.

### Task 5: Pipeline, evidencias y revisión

**Files:** Modify `.github/workflows/framework.yml`, `orchestrator/integration/README.md` si existe; Create `docs/sprints/sprint6/pruebas-e2e.md` y sus evidencias.

- [ ] Paso «Fase 9: Pruebas e2e por el gateway» tras «Una base por servicio», más `node --test`, copia de `supertest.txt` al resumen y `reporte/` al artefacto.
- [ ] `ruff`, `pytest` de los archivos afectados con `-m "not integracion"`, Semgrep y Gitleaks sobre lo nuevo.
- [ ] Revisión de código y de seguridad; corregir lo Crítico y lo Alto.
