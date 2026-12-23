# Respaldo del proyecto

Un solo comando copia lo que no se puede volver a generar: el repositorio, la base Neo4j y los
volúmenes de Docker (documentos, resultados y cuentas del panel). Se hizo para el receso de fin de
año (actividad del 18/12, #106), pero sirve antes de cualquier cambio grande.

## Crearlo

Desde la raíz del proyecto, con Docker Desktop abierto:

```powershell
python -m uv run python -m orchestrator.cli respaldo crear
```

Deja una carpeta `respaldo\respaldo-AAAAMMDD-HHMM-<commit>\` (fuera de git) con:

| Archivo | Qué es |
|---|---|
| `repositorio.bundle` | Todo el historial de git. `git clone repositorio.bundle` lo restaura |
| `neo4j.dump` | La base de conocimiento y la trazabilidad |
| `salida.tar.gz` | Documentos, resultados y sistemas generados (sin `node_modules`: `npm ci` los reconstruye) |
| `datos.tar.gz` | Las cuentas del panel |
| `MANIFIESTO.json` | Commit, rama, fecha y SHA-256 de cada archivo |
| `LEEME.md` | Cómo restaurar cada parte |

Al terminar comprueba solo que cada archivo coincide con su SHA-256. Para volver a comprobarlo
más tarde, por ejemplo después de copiar la carpeta a un disco externo:

```powershell
python -m uv run python -m orchestrator.cli respaldo verificar respaldo\respaldo-...
```

Con `--con-imagenes` guarda también las imágenes de Docker del Compose que haya en el equipo
(`imagenes.tar`, varios GB). No hace falta para restaurar: las imágenes se reconstruyen desde el
repositorio con `docker compose up -d --build`, con las versiones fijadas por digest.

**Neo4j se apaga unos segundos.** Neo4j Community solo puede volcar su base con la base detenida,
así que el comando lo detiene, vuelca y lo vuelve a encender, también si el volcado falla. Si no
consigue volver a encenderlo, termina con un error que lo dice. Mientras tanto el dashboard no
puede registrar nada en el grafo: no lo lances en medio de una ejecución de las fases.

## Qué no se copia, y qué cuidar

- **El `.env` del proyecto no se copia**, a propósito: lleva las claves de los proveedores de LLM
  y las contraseñas. Guárdalo en un gestor de contraseñas. Sin él no se puede levantar el Compose.
- `salida.tar.gz` **sí lleva el `.env` de cada sistema generado** (las contraseñas de sus bases y de
  Keycloak, necesarias para restaurar un sistema que funcione) y los documentos de los clientes, y
  `datos.tar.gz` lleva las cuentas del panel. **No los subas a GitHub ni los compartas.**
- `repositorio.bundle` solo lleva lo que esté en commits. Si había cambios sin commit, el
  manifiesto lo dice (`cambios_sin_commit`).

## Restaurar

Está explicado, con los comandos, en el `LEEME.md` de cada respaldo. En resumen: el repositorio con
`git clone`, Neo4j con `neo4j-admin database load` (con Neo4j detenido) y los volúmenes con `tar`
dentro del servicio `api`.

## Se probó restaurar

Un respaldo vale lo que vale su restauración. El 23/12 se probó con el Neo4j de un Compose de
prueba (no el de trabajo):

1. Se volcó la base: 196 nodos de conocimiento, `neo4j.dump` de 626 KB.
2. Se cargó el volcado en un volumen vacío con `neo4j-admin database load`.
3. Se arrancó un Neo4j nuevo con ese volumen y se contaron los nodos: **196, los mismos**
   (98 fragmentos, 49 CWE, 27 controles y 10 riesgos de API).
4. El `repositorio.bundle` se clonó en una carpeta nueva y trajo el mismo commit del manifiesto.
5. Se alteró un byte de `neo4j.dump` en una copia: `respaldo verificar` lo detectó y salió con
   código 1.

## Estado del proyecto al hacer el respaldo (23/12)

Lo que hay en `dev` más los PR de esta semana (Docker Compose, Schemathesis, pipeline 1–9, respaldo), para saber desde dónde se retoma tras el receso:

| Parte | Estado |
|---|---|
| Fases 1 a 8 | Hechas y ejecutables desde el dashboard (la 6, con aprobación humana de cada cambio) |
| Todo en Docker Compose | `docker compose up -d --build --wait api` levanta dashboard, motor, Neo4j y las herramientas de los Gates; las fases 1 a 8 se ejecutaron dentro del contenedor (PR aparte) |
| Fase 9 | Pruebas unitarias (Jest), de integración (Testcontainers), e2e por el gateway (Supertest) y de contrato (Schemathesis); política de OPA hecha, **sin conectar** al motor todavía |
| Fases 10 y 11 | Solo la versión inicial (imagen y escaneo, DAST con ZAP y Nuclei) |
| Pruebas | Última ejecución del CI de `dev`: 1636 de pytest, 135 de Vitest y las de Jest de los servicios |
| Base de conocimiento | 196 nodos en Neo4j (98 fragmentos, 49 CWE, 27 controles, 10 riesgos de API) |

Pendiente para después del receso, del plan de trabajo:

- Refinamiento disparado desde los Gates 2 y 3 (14/12, motor).
- Pruebas de autorización derivadas de la base de conocimiento (16/12, motor).
- Conectar la decisión de OPA de la fase 9 al motor y correr las fases 1–9 con un documento
  (17/12, motor).
- Fases 10 y 11 completas, métricas, informe de evidencia y la evaluación de enero.
- Las vulnerabilidades de dependencias se repiten cada semana (el escáner se actualiza): revisar
  el CI al volver, antes de empezar a trabajar.

## Etiquetar la versión en GitHub

El respaldo local no sustituye a una versión en GitHub. Con la rama ya integrada en `dev`:

```powershell
git switch dev
git pull
git tag -a v0.6.0-sprint6 -m "Sprint 6: fases 1 a 9, respaldo antes del receso"
git push origin v0.6.0-sprint6
gh release create v0.6.0-sprint6 --title "Sprint 6" --notes "Fases 1 a 8 en el dashboard y en Docker Compose, pruebas de integración, e2e y de contrato (fase 9), pipeline de las fases 1 a 9 y respaldo del proyecto."
```

El volcado de Neo4j y los volúmenes se quedan en el disco: no se adjuntan a la versión.
