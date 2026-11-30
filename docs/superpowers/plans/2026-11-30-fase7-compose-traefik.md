# Fase 7: Docker Compose generado con Traefik. Plan de implementación

> **Para quien lo ejecute:** usa superpowers:subagent-driven-development (recomendado) o
> superpowers:executing-plans, tarea por tarea. Los pasos llevan casillas (`- [ ]`).

**Objetivo:** generar, a partir del `sistema.json` de la fase 3, un `docker-compose.yml` con Traefik
y una base PostgreSQL por servicio, que pase las políticas del Gate 2.

**Arquitectura:** un módulo de funciones puras (`orchestrator/integration/compose.py`) construye
tres diccionarios (Compose, configuración dinámica de Traefik y variables) y una función los
escribe. Traefik descubre los servicios con el proveedor de archivos, no con `docker.sock`. Un
comando de CLI lo invoca. Sin LLM.

**Tecnologías:** Python 3.12, pydantic, PyYAML (ya es dependencia), typer, pytest, OPA
(`orchestrator/opa.py`), Docker Compose, Traefik 3.x.

**Diseño:** `docs/superpowers/specs/2026-11-30-fase7-compose-traefik-design.md`

## Restricciones globales

- Sin LLM: la salida es determinista salvo las contraseñas aleatorias del `.env`.
- Ningún puerto publicado fuera de `127.0.0.1`; los servicios y las bases no publican ninguno.
- Ninguna imagen sin versión ni `:latest`; secretos solo como `${VAR}` en el Compose.
- Traefik **no** monta `docker.sock` ni usa el proveedor Docker.
- Las bases se llaman `<servicio>-db` (lo exige `policies/integracion/compose.rego`).
- Puertos por defecto del gateway: HTTP 8088, HTTPS 8443, dashboard 8090 (variables
  `GATEWAY_HTTP_PORT`, `GATEWAY_HTTPS_PORT`, `GATEWAY_DASHBOARD_PORT`).
- Texto de usuario y comentarios en español; funciones de hasta 30 líneas y 3 parámetros.
- `ruff check` y `ruff format --check` limpios. **No** correr `pytest` completo (escribe en Neo4j):
  solo los archivos indicados.

## Foco de la revisión

Casos que el diseño implica y que ninguna tarea probaría sin pedirlo; cada uno tiene su prueba en la
tarea que indica.

1. Nombre de servicio con guion (`mi-servicio`): la variable es `MI_SERVICIO_DB_PASSWORD` y el
   volumen `mi_servicio_db_data` (Tarea 1).
2. Ningún servicio completo en `sistema.json`: error claro, no un Compose vacío (Tarea 2).
3. `sistema.json` ausente o ilegible: error claro (Tarea 2).
4. Segunda ejecución con un `.env` existente: no pisa las contraseñas, porque las bases ya creadas
   en sus volúmenes dejarían de aceptarlas (Tarea 2).
5. Las contraseñas aleatorias no rompen la `DATABASE_URL`: solo letras, números, `-` y `_`
   (Tarea 2).

## Estructura de archivos

| Archivo | Qué hace |
|---|---|
| `orchestrator/integration/__init__.py` (nuevo) | Marca el paquete (la carpeta existe vacía) |
| `orchestrator/integration/compose.py` (nuevo) | Constructores del Compose, de Traefik y del `.env`; lectura de `sistema.json`; escritura |
| `orchestrator/cli.py` (modifica) | Grupo `integracion` con el comando `compose` |
| `tests/test_integracion_compose.py` (nuevo) | Pruebas del módulo, del Gate 2 con OPA y de la CLI |
| `policies/integracion/README.md`, `docs/guia.md` (modifican) | Documentación |

---

### Tarea 1: Constructores del Compose y de la configuración de Traefik

**Archivos:**
- Crear: `orchestrator/integration/__init__.py`, `orchestrator/integration/compose.py`
- Probar: `tests/test_integracion_compose.py`

**Interfaces:**
- Consume: `orchestrator.generation.sistema.ServicioGenerado` (campos `servicio`, `carpeta`,
  `puerto`, `base_datos`, `prefijo`, `error`, `completo`).
- Produce, en `compose.py`:
  - `IMAGEN_TRAEFIK: str`, `IMAGEN_POSTGRES = "postgres:16-alpine"`.
  - `variable_clave_bd(servicio: str) -> str` (`"mi-servicio"` → `"MI_SERVICIO_DB_PASSWORD"`).
  - `construir_compose(servicios: Sequence[ServicioGenerado]) -> dict[str, Any]`.
  - `construir_dinamico(servicios: Sequence[ServicioGenerado]) -> dict[str, Any]`.

- [ ] **Paso 1: fijar la versión de Traefik.** Con Docker abierto, `docker run --rm traefik:v3 version`
  muestra la 3.x más reciente; apunta la versión exacta (p. ej. `v3.6.1`) y úsala en
  `IMAGEN_TRAEFIK = "traefik:v3.X.Y"`.
- [ ] **Paso 2: escribir las pruebas que fallan** en `tests/test_integracion_compose.py`. Un ayudante
  `_servicio(nombre, puerto, base, error=None)` crea un `ServicioGenerado` completo
  (`estructura_valida=True`, `carpeta=nombre`, `prefijo=f"/api/{nombre}"`). Pruebas, con estas
  aserciones:
  - `test_solo_los_servicios_completos_entran`: con `usuarios`, `finanzas` y un tercero con
    `error="x"`, las claves de `services` son exactamente `{"traefik", "usuarios", "usuarios-db",
    "finanzas", "finanzas-db"}`.
  - `test_un_servicio_va_con_su_base_y_sin_puertos`: para `usuarios` (3001, `usuarios_db`):
    `build == {"context": "./usuarios"}`, `image == "usuarios:dev"`,
    `environment["DATABASE_URL"] == "postgresql://usuarios:${USUARIOS_DB_PASSWORD}@usuarios-db:5432/usuarios_db"`,
    `environment["KEYCLOAK_AUDIENCE"] == "usuarios-api"`, `environment["PORT"] == "3001"`,
    `environment["NODE_ENV"] == "production"`, no tiene `ports`,
    `depends_on == {"usuarios-db": {"condition": "service_healthy"}}`,
    `security_opt == ["no-new-privileges:true"]`, `cap_drop == ["ALL"]` y un `healthcheck`.
  - `test_la_base_no_publica_puertos`: `usuarios-db` usa `IMAGEN_POSTGRES`, no tiene `ports`,
    `environment["POSTGRES_PASSWORD"] == "${USUARIOS_DB_PASSWORD:?Falta USUARIOS_DB_PASSWORD en .env}"`,
    su `healthcheck.test[1]` empieza por `pg_isready`, y su volumen es `usuarios_db_data`.
  - `test_traefik_solo_escucha_en_local_y_sin_socket`: todos sus `ports` empiezan por
    `127.0.0.1:`, ningún volumen contiene `docker.sock`, la imagen no termina en `:latest`, el
    `command` incluye `--providers.file.filename=/etc/traefik/dynamic.yml` y ningún elemento
    contiene `providers.docker`, y no tiene `depends_on`.
  - `test_nombre_con_guion`: `mi-servicio` da la variable `MI_SERVICIO_DB_PASSWORD` y el volumen
    `mi_servicio_db_data` (foco 1).
  - `test_un_router_por_servicio_con_sus_middlewares`: en `construir_dinamico`,
    `http.routers["usuarios"]["rule"] == "PathPrefix(`/api/usuarios`)"`,
    `entryPoints == ["websecure"]`, `middlewares == ["limite", "cabeceras"]`, `tls == {}`,
    `http.services["usuarios"]["loadBalancer"]["servers"] == [{"url": "http://usuarios:3001"}]`,
    `middlewares["limite"]["rateLimit"] == {"average": 50, "burst": 100}` y
    `middlewares["cabeceras"]["headers"]` con `stsSeconds=31536000`, `contentTypeNosniff=True`,
    `frameDeny=True`.
  - `con_opa` (marca `skipif(shutil.which("opa") is None)`) `test_el_compose_pasa_el_gate_2`:
    `consultar("data.integracion.compose.deny", construir_compose(...), Path("policies/integracion/compose.rego"))`
    es `[]`, y `consultar("data.integracion.compose.warn", ...)` no contiene ningún aviso con
    «sin healthcheck» ni «no-new-privileges».
- [ ] **Paso 3: ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests/test_integracion_compose.py -q`
  → falla con `ModuleNotFoundError: orchestrator.integration.compose`.
- [ ] **Paso 4: implementar** las tres funciones y las constantes. Detalles que fija el diseño:
  - Traefik: `command` con `--api.dashboard=true`, `--api.insecure=true` (solo es alcanzable por el
    puerto publicado en `127.0.0.1`), `--ping=true`, `--providers.file.filename=...`,
    `--entrypoints.web.address=:8000`, `--entrypoints.websecure.address=:8443`,
    `--entrypoints.web.http.redirections.entrypoint.to=:${GATEWAY_HTTPS_PORT:-8443}` y
    `...scheme=https`. Puertos: `127.0.0.1:${GATEWAY_HTTP_PORT:-8088}:8000`,
    `127.0.0.1:${GATEWAY_HTTPS_PORT:-8443}:8443`, `127.0.0.1:${GATEWAY_DASHBOARD_PORT:-8090}:8080`.
    Volumen `./traefik/dynamic.yml:/etc/traefik/dynamic.yml:ro`. `healthcheck` con
    `["CMD", "traefik", "healthcheck", "--ping"]`, `security_opt`, `cap_drop: [ALL]`, red `red`.
  - Servicio: además de lo de la prueba, `restart: unless-stopped`, red `red`,
    `KEYCLOAK_ISSUER: ${KEYCLOAK_ISSUER:-http://host.docker.internal:8080/realms/framework}` y
    `extra_hosts: ["host.docker.internal:host-gateway"]`. `healthcheck.test` =
    `["CMD", "/nodejs/bin/node", "-e", "require('net').connect(<puerto>,'127.0.0.1').on('connect',()=>process.exit(0)).on('error',()=>process.exit(1))"]`
    con `interval: 30s`, `timeout: 5s`, `retries: 3`, `start_period: 30s`.
  - Base: `no-new-privileges` pero **sin** `cap_drop` (el entrypoint de PostgreSQL necesita
    cambiar de usuario), `restart: unless-stopped`, red `red`.
  - Nivel superior: `networks: {red: {}}` y un volumen por base.
  - `construir_dinamico`: routers, servicios y middlewares `limite` y `cabeceras` como indica la
    prueba; el prefijo sale de `ServicioGenerado.prefijo`.
- [ ] **Paso 5: ver que pasan.** El mismo comando → todas en verde (la de OPA se omite si falta
  `opa`; en este equipo existe). Más `ruff check` y `ruff format --check` sobre ambos archivos.
- [ ] **Paso 6: commit** `Abner semana 8 feat: constructores del Compose y de Traefik para la fase 7`.

---

### Tarea 2: Lectura de `sistema.json`, variables de entorno y escritura de los archivos

**Archivos:**
- Modificar: `orchestrator/integration/compose.py`
- Probar: `tests/test_integracion_compose.py`

**Interfaces:**
- Consume: `ARCHIVO_RESUMEN` y `ResultadoSistema` de `orchestrator.generation.sistema`; las
  funciones de la Tarea 1.
- Produce:
  - `class ErrorIntegracion(Exception)`.
  - `class ResultadoIntegracion(BaseModel)` con `carpeta: str`, `servicios: list[str]`,
    `archivos: list[str]` (rutas relativas a la carpeta del sistema) y `env_creado: bool`.
  - `leer_servicios(carpeta: Path) -> list[ServicioGenerado]`: los completos, en el orden del resumen.
  - `construir_env(servicios: Sequence[ServicioGenerado], con_secretos: bool) -> str`.
  - `escribir_integracion(carpeta: Path) -> ResultadoIntegracion`.

- [ ] **Paso 1: escribir las pruebas que fallan** (con `tmp_path` y un `sistema.json` escrito con
  `ResultadoSistema(...).model_dump_json()`):
  - `test_leer_servicios_devuelve_solo_los_completos`.
  - `test_sin_sistema_json_explica_que_falta_la_fase_3` (foco 3): `ErrorIntegracion` con «Falta la
    fase 3» en el mensaje; un `sistema.json` con texto no JSON da «no se puede leer».
  - `test_sin_servicios_completos_falla_con_claro` (foco 2): `ErrorIntegracion` que menciona
    «ningún servicio completo».
  - `test_el_env_de_ejemplo_lleva_marcadores`: `construir_env(..., con_secretos=False)` contiene
    `USUARIOS_DB_PASSWORD=CAMBIAR`, `KEYCLOAK_ISSUER=`, `GATEWAY_HTTP_PORT=8088`,
    `GATEWAY_HTTPS_PORT=8443` y `GATEWAY_DASHBOARD_PORT=8090`.
  - `test_el_env_real_lleva_contrasenas_aleatorias_y_seguras_en_url` (foco 5): con
    `con_secretos=True`, cada contraseña tiene al menos 32 caracteres, todos de `[A-Za-z0-9_-]`, no
    es `CAMBIAR`, y las de dos servicios son distintas.
  - `test_escribir_crea_los_cuatro_archivos`: existen `docker-compose.yml`, `traefik/dynamic.yml`,
    `.env.example` y `.env`; ambos YAML se leen con `yaml.safe_load` y `services` coincide con
    `construir_compose`; `ResultadoIntegracion.archivos` los lista y `env_creado` es `True`.
  - `test_una_segunda_ejecucion_no_pisa_el_env` (foco 4): se escribe, se cambia el contenido de
    `.env`, se vuelve a escribir y el contenido sigue igual; `env_creado` es `False`.
- [ ] **Paso 2: ver que fallan** (`ImportError` de los nombres nuevos).
- [ ] **Paso 3: implementar.** `leer_servicios` usa `ResultadoSistema.model_validate_json` y
  convierte `OSError`/`ValueError` en `ErrorIntegracion`. `construir_env` genera una línea por
  servicio con `variable_clave_bd`, usando `secrets.token_urlsafe(24)` con secretos y `CAMBIAR`
  sin ellos, y las cuatro variables fijas del gateway y del emisor (con comentarios en español).
  `escribir_integracion` crea `traefik/`, escribe con `yaml.safe_dump(..., sort_keys=False,
  allow_unicode=True)` y con `encoding="utf-8"`, y crea el `.env` solo si no existe.
- [ ] **Paso 4: ver que pasan** y `ruff check` / `ruff format --check`.
- [ ] **Paso 5: commit** `Abner semana 8 feat: escritura del Compose, la configuración de Traefik y el .env`.

---

### Tarea 3: Comando `framework integracion compose`

**Archivos:**
- Modificar: `orchestrator/cli.py` (grupo nuevo al final del archivo, antes de cualquier bloque
  `if __name__`)
- Probar: `tests/test_integracion_compose.py`

**Interfaces:**
- Consume: `escribir_integracion`, `ErrorIntegracion`, `ResultadoIntegracion`.
- Produce: `integracion_app = typer.Typer(help="Fase 7: integración de los servicios.", no_args_is_help=True)`
  registrado con `app.add_typer(integracion_app, name="integracion")` y el comando
  `compose(carpeta: Path)`.

- [ ] **Paso 1: escribir las pruebas que fallan** con `CliRunner` (como `tests/test_cli.py`):
  `test_la_cli_genera_el_compose` (código 0; la salida menciona `docker-compose.yml`, los nombres de
  los servicios y la orden `docker compose up --build -d`) y `test_la_cli_explica_el_error`
  (carpeta sin `sistema.json` → código 1 y «Falta la fase 3» en la salida).
- [ ] **Paso 2: ver que fallan** (`No such command 'integracion'`).
- [ ] **Paso 3: implementar** el comando: importa el módulo dentro de la función (como el resto de
  la CLI), llama a `escribir_integracion`, imprime los archivos y los servicios, indica cómo
  levantarlo (`cd <carpeta>; docker compose up --build -d`) y dónde está el dashboard
  (`http://127.0.0.1:8090`), y sale con código 1 si hay `ErrorIntegracion`.
- [ ] **Paso 4: ver que pasan**, más `ruff` y `pytest tests/test_cli.py -q` (sigue en verde).
- [ ] **Paso 5: commit** `Abner semana 8 feat: comando framework integracion compose`.

---

### Tarea 4: Verificación real, documentación y evidencia

**Archivos:**
- Modificar: `policies/integracion/README.md`, `docs/guia.md`
- Sin pruebas nuevas: es verificación con los servicios reales de `salida/`.

**Interfaces:**
- Consume: el comando de la Tarea 3.

- [ ] **Paso 1: generar sobre los servicios reales.**
  `python -m uv run python -m orchestrator.cli integracion compose salida\servicios\33e2f52c8eb84e868e880f0708a71c46-20261129-230218`
  → crea los cuatro archivos y lista los servicios completos.
- [ ] **Paso 2: validar con las herramientas externas.** En esa carpeta, `docker compose config -q`
  debe terminar sin error. Desde la raíz, `conftest test <ese docker-compose.yml> --policy
  policies/integracion --namespace integracion.compose` (imagen
  `openpolicyagent/conftest:v0.70.1`, como en el README de la política) → 0 fallos.
- [ ] **Paso 3: levantarlo, si la red lo permite.** `docker compose up --build -d` en esa
  carpeta; puede tardar varios minutos por los `npm ci` de las imágenes. Comprobar con
  `docker compose ps` que los servicios y las bases están `healthy`, y que
  `curl -k https://127.0.0.1:8443/api/finanzas/` responde **401** (el router funciona y el servicio
  pide token). Abrir `http://127.0.0.1:8090` y comprobar que el dashboard lista un router por
  servicio. La captura de pantalla la hace Abner. Después `docker compose down` (sin `-v` si se
  quieren conservar las bases).
- [ ] **Paso 4: documentar.** En `policies/integracion/README.md`, cambiar la sección «Avisos
  pendientes» para decir que el Compose generado por la fase 7 ya resuelve `no-new-privileges` y
  `healthcheck`, y cómo se verifica. En `docs/guia.md`, añadir una fila al anexo (30/11, fase 7 por
  CLI) y una nota en el «Pendiente» (falta el botón del dashboard y el endpoint).
- [ ] **Paso 5: revisión.** `ruff check orchestrator tests`, `ruff format --check orchestrator tests`
  y los archivos de prueba de la lista de abajo, todos en verde.
- [ ] **Paso 6: commit** `Abner semana 8 docs: verificación real de la fase 7 y documentación`.

**Pruebas a correr al final (no el `pytest` completo):**
`tests/test_integracion_compose.py tests/test_cli.py tests/test_llm_gestion.py`

---

## Revisión del plan frente al diseño

- **Cobertura:** generador sin LLM (T1-T2), Traefik con proveedor de archivos y sin socket (T1), una
  base por servicio (T1), pasa el Gate 2 (T1 con OPA y T4 con Conftest), `.env` con aleatorias y
  `.env.example` (T2), comando de CLI (T3), comprobación real y evidencia (T4).
- **Fuera del plan, como dice el diseño:** redes separadas, JWT en el gateway, Keycloak por
  sistema, migraciones, botón del dashboard, refinamiento.
- **Consistencia de nombres:** `variable_clave_bd`, `construir_compose`, `construir_dinamico`,
  `construir_env`, `leer_servicios`, `escribir_integracion`, `ErrorIntegracion` y
  `ResultadoIntegracion` se usan igual en todas las tareas.
