# Todo en Docker: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Ejecución nativa en esta
> sesión. Los commits los hace el usuario al final: ninguna tarea hace `git commit`.

**Goal:** que `docker compose up -d --build --wait api` baste para usar las fases 1 a 8.

**Architecture:** una variable `GATES_NATIVOS=1`, fijada en la imagen, elige entre llamar a las
herramientas instaladas o usar `docker run` como hasta ahora. Los dos scripts y la comprobación de
disponibilidad del motor la leen.

**Tech Stack:** Dockerfile multietapa, Bash, Python 3.12, pytest.

**Spec:** `docs/superpowers/specs/2026-12-16-todo-en-docker-design.md`

## Global Constraints

- Versiones: Semgrep 1.172.0, Gitleaks v8.30.1, Trivy 0.71.1, Hadolint v2.15.1, Conftest v0.70.1.
- Imágenes base fijadas por `@sha256:`.
- Sin `docker.sock` ni privilegios; `read_only: true`; usuario `10001:10001`.
- Sin `GATES_NATIVOS`, ningún comando que se ejecuta hoy cambia.
- Nunca `pytest` completo (escribe en Neo4j): archivos concretos con `-m "not integracion"`.

## Review Focus

- Una herramienta que no está en la imagen debe cortar el Gate 1 con un error claro, no contar
  como «hay hallazgos» (código 1). Prueba en la tarea 2.
- Las claves del LLM no llegan a npm, tsc ni ESLint del Gate 1. Prueba en la tarea 1.
- Las rutas de los SARIF quedan relativas al servicio, como con `docker run`. Verificación real en
  la tarea 4.
- La caché de Trivy se escribe fuera de `/app`, que es de solo lectura. Prueba en la tarea 2.
- Documentos copiados desde Windows se abren en el panel de Docker. Verificación real en la tarea 4.

---

### Task 1: el motor sabe cuándo puede correr los Gates

**Files:** Modify `orchestrator/gates/ejecucion.py`. Test `tests/test_gates_nativos.py`.

**Interfaces:** Produces `GATES_NATIVOS` (nombre de la variable de entorno, valor `"1"`).

- [ ] Pruebas: `gate1_disponible` es `True` con `GATES_NATIVOS=1` y las cuatro herramientas en el
      `PATH` aunque no haya `docker`, y `False` si falta una; `gate2_disponible` igual con
      `conftest`; en modo nativo `correr_gate1_servicios` y `correr_gate2` no pasan `GROQ_API_KEY`
      al script; sin el modo nativo el entorno es el de siempre. Verlas fallar.
- [ ] Implementar con `entorno_de_compilacion` de `orchestrator/generation/logica.py` más las
      variables propias de los scripts (`GATES_NATIVOS`, `DIR_CACHE_TRIVY`, `DB_TRIVY`, `PAUSA`).
- [ ] `pytest tests/test_gates_nativos.py tests/test_gate1_disponible.py` en verde.

### Task 2: los scripts corren sin Docker

**Files:** Modify `scripts/gate1-servicios.sh`, `scripts/gate2.sh`. Test
`tests/test_gates_nativos_scripts.py`.

- [ ] Pruebas con herramientas simuladas en el `PATH` y un `docker` que falla si se le llama:
      el Gate 1 llama a las cuatro, escribe cada SARIF en `salida/security/sarif/servicios/<svc>/` y
      usa `DIR_CACHE_TRIVY`; sin `hadolint` termina con código 2 y lo nombra; el Gate 2 llama a
      `conftest`. Los dos funcionan en una carpeta sin `.git`. Verlas fallar.
- [ ] Implementar: raíz del repositorio con respaldo a la carpeta del script; una función por
      herramienta con las dos ramas; en nativo, `cd` a lo que antes se montaba para conservar las
      rutas relativas (Semgrep, sobre una copia temporal de `src/` y `semgrep_rules/`).
- [ ] `pytest` de los archivos nuevos y de `test_gate1_servicios.py`, `test_gate2_sistema.py`.

### Task 3: la imagen trae las herramientas

**Files:** Modify `Dockerfile`, `Dockerfile.dockerignore`, `docker-compose.yml`,
`.github/workflows/framework.yml`. Test `tests/test_imagen_del_motor.py`.

- [ ] Prueba: cada versión fijada en los scripts es la que copia o instala el `Dockerfile`, y el
      `Dockerfile` define `GATES_NATIVOS=1`. Verla fallar.
- [ ] Binarios con `COPY --from` de las imágenes oficiales por digest, Semgrep en `/opt/semgrep`,
      ESLint y Spectral con `npm ci --ignore-scripts`. `init: true` en el motor. En el job
      `contenedor-del-motor`, un paso que ejecuta `--version` de cada herramienta en la imagen.
- [ ] `docker build` termina y cada herramienta responde dentro con `--read-only`.

### Task 4: correrlo de verdad

- [ ] Proyecto de Compose aparte (otro nombre, otros puertos, otros volúmenes, otra etiqueta).
- [ ] Copiar ahí un documento existente y correr 4, 5, 6, 7 y 8 desde el panel; correr 1, 2 y 3 con
      un documento pequeño.
- [ ] Comparar los hallazgos del Gate 1 con los del host para el mismo servicio.
- [ ] Todo fallo encontrado se reproduce en una prueba antes de arreglarse.

### Task 5: guía y entrega

**Files:** Modify `docs/guia.md`.

- [ ] Sección «Levantar todo con Docker»: levantar, crear cuenta, traer documentos, apagar.
- [ ] Probar cada comando de la guía tal como está escrito.
