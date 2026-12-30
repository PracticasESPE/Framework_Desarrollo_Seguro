# Fase 10: imágenes finales, Trivy image y SBOM (04/01, #109)

La fase 10 del plan técnico es la contenerización. Hasta ahora existía solo para el servicio de
referencia (`scripts/gate3.sh`). Este documento describe la fase sobre el **sistema generado**:
construye la imagen de cada servicio tal como la levanta el Compose, la analiza y deja las dos
evidencias del cronograma, un SARIF de Trivy y un SBOM en CycloneDX por servicio.

## Cómo se usa

Con el sistema generado y su Compose escritos (fase 7), y Docker abierto:

```bash
uv run framework integracion imagenes salida/sistema
```

| Opción | Para qué | Por defecto |
|---|---|---|
| `--sarif` | Dónde dejar el SARIF de Trivy de cada imagen | `salida/security/sarif/sistema/imagenes` |
| `--sbom` | Dónde dejar el SBOM en CycloneDX de cada imagen | `salida/sbom/sistema` |
| `--informe` | Dónde dejar `resumen.json` e `informe.md` | `salida/imagenes` |

No hace falta que el sistema esté levantado: la fase solo construye y analiza las imágenes.

## Qué hace

1. **Construye** con `docker compose build <servicios>`, el mismo Compose que levanta el sistema.
   Así la imagen que se analiza es la que se ejecuta (`<servicio>:dev`), y no una construida con
   otras opciones. Una prueba comprueba que el nombre coincide con el que escribe la fase 7.
2. **Exporta** cada imagen a un archivo temporal (`docker save`) y la analiza desde ahí: ninguna
   herramienta recibe el socket de Docker, que daría control de la máquina.
3. **Trivy image** deja `<servicio>.sarif` con las vulnerabilidades altas y críticas del sistema
   operativo y de las librerías. Aplica las excepciones con caducidad de `.trivyignore.yaml`, las
   mismas del Gate 3 inicial.
4. **Syft** deja `<servicio>.cdx.json`, el inventario de componentes en CycloneDX.
5. **Escribe** `resumen.json` (para OPA) e `informe.md` (para leer), y borra los archivos
   temporales.

Trivy y Syft escriben por la salida estándar y es el motor quien guarda los archivos: pertenecen
al usuario que ejecuta el motor, no a `root` (Docker en Linux los crearía como `root`).

## Cuándo sale con error

| Situación | Resultado |
|---|---|
| No se pudo construir una imagen, o una herramienta no pudo correr | Error con el servicio y el motivo; no se escribe nada a medias |
| La salida de Trivy no es un SARIF válido, o la de Syft no es CycloneDX | Error: no se acepta como evidencia |
| Una imagen corre como `root` (usuario vacío, `root` o `0`) | Fase **no aprobada** (código 1) |
| Un SBOM sin componentes | Fase **no aprobada** (código 1) |
| Vulnerabilidades altas o críticas | **No** detienen la fase: las decide el Gate 3 |

Las vulnerabilidades no se bloquean aquí por el principio P1 del plan: las decide OPA, con sus
criterios y una justificación, en el Gate 3 (fase 11). La fase 10 solo se detiene por lo que
vuelve inservible la evidencia.

## Evidencias

| Evidencia | Archivo |
|---|---|
| SARIF de Trivy, uno por servicio | `salida/security/sarif/sistema/imagenes/<servicio>.sarif` |
| SBOM en CycloneDX, uno por servicio | `salida/sbom/sistema/<servicio>.cdx.json` |
| Resumen y tabla | `salida/imagenes/resumen.json` y `informe.md` |

Cada SARIF lleva su propia categoría (`runAutomationDetails.id` = `fase10/<servicio>/trivy-image/`):
desde julio de 2025 GitHub rechaza varios SARIF con la misma herramienta y la misma categoría, y
así los seis se publican en Code scanning en una sola subida.

## En el pipeline

El job `pipeline-sistema` ejecuta la fase después de las pruebas de la fase 9 y del límite de
peticiones del gateway. Sube los SARIF a Code scanning, la tabla al resumen de la ejecución y las
tres carpetas de evidencias al artefacto `pipeline-fases-1-11` (antes `pipeline-fases-1-9`).

## Resultado medido

Ejecución real del 25/12/2026 sobre el sistema de citas médicas (`salida/sistema`, 6 servicios),
con Trivy 0.71.1 y Syft v1.54.1 reales, en Windows con Docker Desktop:

| Servicio | Imagen | Usuario | Críticas | Altas | Componentes del SBOM |
|---|---|---|---|---|---|
| auth | 408,0 MB | `65532:65532` | 0 | 0 | 1623 |
| citas | 408,6 MB | `65532:65532` | 0 | 0 | 1623 |
| historia | 408,7 MB | `65532:65532` | 0 | 0 | 1623 |
| laboratorio | 407,5 MB | `65532:65532` | 0 | 0 | 1623 |
| pagos | 407,7 MB | `65532:65532` | 0 | 0 | 1623 |
| gestion | 408,8 MB | `65532:65532` | 0 | 0 | 1623 |

- **Mismas componentes en los seis:** salen de la misma plantilla, con el mismo `package-lock.json`
  y la misma imagen base, así que sus SBOM son casi idénticos (unos 964 KB cada uno).
- **Cero hallazgos no es «no se miró»:** Trivy sobre la imagen de `auth` **sin** `.trivyignore.yaml`
  da `Total: 1 (HIGH: 1)`: `libc6` CVE-2026-146838, el que acepta la excepción con caducidad del
  23/12. Con el archivo, queda suprimido y el SARIF sale vacío. Las demás excepciones
  (`libssl3t64`) caducaron el 06/12 y Trivy ya no ve esos hallazgos.
- **Duración:** 29 min 30 s en el equipo de desarrollo, con la suite de pruebas corriendo a la vez.
  Casi todo es Trivy sobre una caché montada desde Windows (unos 4 min por imagen).
- **En GitHub Actions (Linux):** el paso «Fase 10» tardó **38 s** (ejecución 51855588934, el merge
  del PR #284 en `dev`). Los 6 SARIF se publicaron en Code scanning sin errores y las imágenes
  pesan 278 MB, no 408 MB como en Windows (no se investigó la diferencia). Resultado idéntico:
  0 críticas, 0 altas y 1623 componentes por servicio.

### Dos problemas que salieron en la primera ejecución real

1. **`context deadline exceeded` en Trivy.** La base de vulnerabilidades pesa unos 2 GB
   descomprimida y se bajaba dentro del análisis de la primera imagen: el límite de 10 minutos la
   cortaba. Ahora se baja una vez, aparte, si la caché no la tiene, y el límite es de 30 minutos,
   como en `scripts/gate1-servicios.sh`.
2. **`npm ci` con `ETIMEDOUT` al construir las seis imágenes a la vez** en Docker Desktop. No es del
   código: la red de la máquina de desarrollo no aguantó seis descargas simultáneas. Construidas de
   una en una pasaron. El CI construye el Compose también en paralelo (`docker compose up --build`)
   y hasta ahora no ha dado este error.
