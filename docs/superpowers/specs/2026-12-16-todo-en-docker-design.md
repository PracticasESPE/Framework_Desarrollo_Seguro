# Todo el framework en Docker Compose

## Para qué

Levantar el dashboard y usar las fases 1 a 8 sin instalar Python, Node, OPA ni las herramientas de
los Gates en la máquina: solo Docker Desktop y el `.env`. Los errores que lo motivan fueron de
entorno (OPA fuera del `PATH`, sin `python` en el `PATH`), no del código.

## Hoy

El `docker-compose.yml` ya levanta el dashboard, el motor, OPA, Node y Neo4j. Faltan ESLint (fase
6), las herramientas del Gate 1 (Semgrep, Gitleaks, Trivy, Hadolint, ESLint; fase 4) y las del Gate
2 (Spectral, Conftest; fase 8). Los dos scripts lanzan sus herramientas con `docker run`.

## Alternativas

1. **Herramientas dentro de la imagen del motor.** Los scripts las llaman directamente cuando
   `GATES_NATIVOS=1` y siguen con `docker run` fuera (host y GitHub Actions). Imagen más pesada.
2. **Montar `docker.sock` en el motor.** Menos cambios, pero el motor ejecuta código generado por
   el LLM: ese código podría controlar la máquina. La política del Gate 2 lo prohíbe.
3. **Docker dentro de Docker.** Necesita un contenedor privilegiado, con un riesgo parecido, y es
   frágil en Windows.

**Elegida: la 1** (aprobada el 16/12).

## Objetivos

- `docker compose up -d --build --wait api` deja el panel en http://127.0.0.1:8001.
- Las fases 4, 6 y 8 corren dentro del contenedor, con las mismas versiones de herramientas.
- Forma documentada de copiar a Docker los documentos que ya hay en `salida/`, sin tocarlos.
- Levantar el motor en el host sigue funcionando igual, y el CI sigue usando `docker run`.

## No objetivos

- Levantar desde el contenedor el sistema generado por la fase 7: se sigue corriendo en el host.
- Fases 9 a 11.

## Restricciones

- Sin `docker.sock`, sin privilegios, usuario 10001 y sistema de archivos de solo lectura.
- Imágenes de terceros fijadas por versión y digest.
- En la imagen las claves del LLM son variables de entorno: los scripts de los Gates se lanzan con
  el mismo entorno sin secretos que ya usa la fase 3.

## Terminado cuando

Las fases se han corrido dentro de Docker, en un proyecto de Compose aparte, y no solo cuando la
imagen construye.
