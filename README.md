# Framework de Desarrollo Seguro guiado por Conocimiento

Framework DevSecOps que automatiza la seguridad y las buenas prácticas de diseño en el ciclo de vida de arquitecturas de microservicios. Recibe un documento de requisitos en lenguaje natural y produce microservicios backend en **NestJS/TypeScript**, contenerizados, probados y validados en seguridad, junto con un **informe de evidencia** que traza cada requisito hasta el código y los controles que lo satisfacen.

> **Estado:** en desarrollo (octubre 2026 – enero 2027).

## Objetivo

Sustituir las revisiones de seguridad manuales y aisladas por **conocimiento formalizado y reglas computacionales**. Los modelos de lenguaje (LLM) proponen y las reglas deciden: toda decisión que afecta la seguridad la toma un motor de reglas determinista (Open Policy Agent) y queda registrada con la regla que la justifica.

## Arquitectura

El framework se organiza en tres capas:

| Capa | Contenido |
|---|---|
| **Núcleo de conocimiento** | Base de conocimiento (YAML + Neo4j), motor de razonamiento (OPA + LLM) y trazabilidad |
| **Pipeline de construcción y validación** | 11 fases, desde los requisitos hasta los contenedores validados, con 3 Security Gates y refinamiento iterativo |
| **Marco metodológico** | Ciclo Design Science Research (DSR) para construir y evaluar el framework |

### Fases del pipeline

1. Adquisición de requisitos
2. Análisis y propuesta arquitectónica
3. Generación de microservicios NestJS
4. **Security Gate 1:** análisis estático (SAST, SCA, secretos)
5. y 6. Refinamiento iterativo guiado por conocimiento
7. Integración (API Gateway, event bus, Identity Provider)
8. **Security Gate 2:** seguridad de integración
9. Pruebas automatizadas
10. Contenerización
11. **Security Gate 3:** DAST

Los tres gates están encadenados en el workflow: cada uno solo se ejecuta si pasó el anterior. Telegram
avisa en qué punto se detuvo la cadena, y el resumen de cada ejecución en GitHub Actions muestra el
resultado de cada gate.

## Stack tecnológico

| Área | Herramientas |
|---|---|
| Motor | Python 3.12, FastAPI, Typer, Pydantic, uv |
| Conocimiento y razonamiento | Neo4j (grafo + índice vectorial), Open Policy Agent (Rego) |
| Microservicios generados | NestJS, TypeScript, Prisma, PostgreSQL |
| Seguridad | Semgrep, ESLint, Gitleaks, Trivy, Hadolint, Spectral, Conftest, OWASP ZAP, Nuclei |
| Integración | Traefik, RabbitMQ, Keycloak |
| Pruebas | Jest, Supertest, Testcontainers, Schemathesis |
| CI/CD | GitHub Actions, Docker Compose, notificaciones en Telegram |
| Interfaz | React + Vite |

## Estructura del repositorio

```
knowledge_base/   Conocimiento en YAML: patrones, controles, CWE/OWASP
graph/            Scripts Cypher de Neo4j
policies/         Políticas Rego (arquitectura, gates, integración)
semgrep_rules/    Reglas SAST propias para TypeScript/NestJS
spectral/         Reglas de seguridad para contratos OpenAPI
templates/        Plantilla Copier del microservicio NestJS
orchestrator/     Motor del framework en Python
tools/            Utilidades auxiliares (ts-integrity con ts-morph)
dashboard/        Interfaz React + Vite
evaluation/       Datasets, líneas base y experimentos
scripts/          Scripts de instalación de herramientas
docs/             Plan técnico y documentación del proyecto
.github/workflows Pipeline de CI
```

El plan técnico completo está en [docs/framework_desarrollo_seguro_v2.pdf](docs/framework_desarrollo_seguro_v2.pdf).

## Flujo de ramas

| Rama | Uso |
|---|---|
| `main` | Versión estable. Solo recibe cambios desde `test`. |
| `test` | Validación de lo integrado antes de pasar a `main`. |
| `dev` | Integración del trabajo diario. |
| `feature/*` | Una rama por tarea, creada desde `dev`. |

Todo cambio entra mediante **pull request revisado por el otro integrante**.

```bash
git checkout dev
git pull origin dev
git checkout -b feature/nombre-de-la-tarea
# ... cambios ...
git push -u origin feature/nombre-de-la-tarea
# Abrir pull request hacia dev en GitHub
```

## Instalación y uso

Requisitos: [uv](https://docs.astral.sh/uv/) (instala Python 3.12 por su cuenta) y Docker.

```bash
cp .env.example .env        # completar los valores
uv sync                     # crea el entorno e instala las dependencias
uv run framework --help     # comandos disponibles
uv run framework fases      # fases del pipeline
uv run framework api        # API del motor en http://127.0.0.1:8000/docs
docker compose up -d neo4j
uv run framework grafo esquema   # restricciones e índices de graph/ en Neo4j
uv run pytest               # pruebas del motor
```

### Arranque con Docker Compose

Copia `.env.example` a `.env` si aún no tienes uno y configura las credenciales de
Neo4j, RabbitMQ, Keycloak y PostgreSQL. **Todas son obligatorias:** si falta alguna,
`docker compose` se detiene y nombra la variable, en lugar de arrancar con una
contraseña conocida. Desde la raíz del proyecto ejecuta:

```powershell
docker compose up -d --build --wait api
```

El [dashboard](http://127.0.0.1:8001/) y la API comparten el puerto `FRAMEWORK_PORT`.
Ese comando inicia también Neo4j y carga la base de conocimiento antes de arrancar la API. Sin
`api` al final se inician además RabbitMQ, Keycloak y el PostgreSQL de usuarios, que el panel no
necesita. Los puertos se publican en `127.0.0.1`. Las salidas generadas y las cuentas del panel se
conservan en el volumen de Docker.

No hace falta instalar nada más: la imagen del motor trae Node, OPA y las herramientas de los
Gates 1 y 2 (Semgrep, Gitleaks, Trivy, Hadolint, ESLint, Spectral y Conftest), y no monta el socket
de Docker. El paso a paso está en [docs/guia.md](docs/guia.md).

El contenedor del motor solo recibe del `.env` lo que usa (claves de LLM, Neo4j y Telegram), no
las contraseñas de RabbitMQ, Keycloak ni las bases, y arranca sin capacidades añadidas. Las
imágenes de terceros van fijadas por digest.

La base de evaluación se inicia solo cuando la necesitas con `docker compose up -d benchmark-db`.
El entorno temporal de DAST se encuentra en el perfil `dast`, que usa su propio proyecto y su
propia red cuando lo invoca el flujo de evaluación.

### API del motor

`uv run framework api` levanta la API en `127.0.0.1:8000` y sirve el dashboard compilado.
La documentación interactiva está en `/docs` (tras iniciar sesión). El acceso a documentos, fases y ejecuciones
requiere una sesión con el rol `operador`. La ruta `/salud` sigue disponible para Docker.

Para crear una cuenta de operador en la instalación personal con Docker:

```powershell
docker compose exec api python -m orchestrator.cli acceso crear-operador mi_usuario
```

El comando solicita y confirma la contraseña sin mostrarla. Luego inicia sesión en
[el dashboard local](http://127.0.0.1:8001/). Para una instalación directa, usa
`uv run python -m orchestrator.cli acceso crear-operador mi_usuario`.
Las cuentas, los roles, el menú y las sesiones se almacenan en `datos/acceso.sqlite3` (volumen
`datos` en Docker), **fuera de `salida/`**: el código que genera el LLM en la fase 3 corre dentro de
`salida/` y no debe poder leer las cuentas. Si una versión anterior la dejó en `salida/`, se mueve
sola la primera vez. Una sesión vence a las 12 horas o tras una hora sin usarse; el inicio de
sesión admite 20 intentos por minuto desde un mismo cliente y 10 por cuenta. Cada inicio de
sesión, bloqueo y borrado deja una línea JSON en el registro `framework.auditoria` (sin
contraseñas ni tokens).

Solo son públicas `GET /salud`, `/acceso/*` y el dashboard. Todo lo demás, incluida la
documentación interactiva (`/docs`, con Swagger en una versión fija y con huella de integridad),
exige la cookie de sesión del operador, y las peticiones que cambian algo
solo se aceptan desde el mismo origen del dashboard.

| Método y ruta | Qué hace |
|---|---|
| `GET /salud` | Estado del motor (pública, la usa Docker) |
| `GET /acceso/sesion`, `POST /acceso/login`, `POST /acceso/logout` | Sesión del operador (pública; el inicio de sesión se limita a 20 intentos por minuto) |
| `GET /fases`, `GET /configuracion` | Las 11 fases (con `disponible_aqui`: false si esta instalación no puede ejecutarla) y la configuración sin secretos |
| `POST /documentos?nombre=` | Carga el documento de requisitos (PDF, DOCX, TXT o MD, hasta 10 MB) como cuerpo binario |
| `GET /documentos` | Documentos cargados |
| `PATCH /documentos/{id}`, `DELETE /documentos/{id}` | Cambia el nombre o borra el documento (pasa por `salida/.papelera`). Responde 409 si el documento está procesándose |
| `GET /documentos/{id}/archivos` | Inventario de lo generado, sin dependencias, datos de Git ni credenciales |
| `GET /documentos/{id}/archivos/vista`, `…/descarga` | Ver o descargar un archivo o una carpeta en ZIP. **Solo leen**: funcionan aunque el motor esté procesando ese documento |
| `DELETE /documentos/{id}/archivos` | Borra un archivo o una carpeta generada. No deja borrar `sistema.json` suelto: borra la generación entera |
| `GET /documentos/{id}/requisitos` | `modelo_requisitos.json` del documento, si ya se procesó |
| `POST /ejecuciones` | Lanza la fase 1 con un documento cargado (`{"documento": "<id>"}`); una a la vez |
| `GET /ejecuciones?estado=` | Ejecuciones recientes, con filtro opcional por estado |
| `GET /ejecuciones/{id}` | Estado de la ejecución y de cada fase, y el resultado al terminar |
| `GET /ejecuciones/{id}/eventos` | Progreso en tiempo real con Server-Sent Events |
| `POST /ejecuciones/{id}/cancelar` | Detiene la ejecución en su siguiente paso |

En Windows, si la ruta del proyecto tiene tildes, `uv run framework` no arranca. Usa
`uv run python -m orchestrator.cli api`.

*El resto se completará a medida que avance el desarrollo.*

## Equipo

| Integrante | Responsabilidad |
|---|---|
| Marcelo Acuña  | Motor e IA: motor en Python, adaptador de LLM, base de conocimiento y Neo4j, políticas OPA, refinamiento, trazabilidad e informe de evidencia |
| Abner Arboleda | Plataforma y seguridad: microservicio NestJS de referencia y plantilla, CI/CD y Telegram, Security Gates, integración, pruebas, contenedores, DAST y dashboard |

Universidad de las Fuerzas Armadas – ESPE · Ingeniería de Software
