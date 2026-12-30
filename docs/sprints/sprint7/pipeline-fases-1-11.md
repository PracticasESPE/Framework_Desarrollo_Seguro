# Pipeline de las fases 1 a 11 en CI y verificación del entregable (08/01, #117)

El job `pipeline-sistema` («Pipeline de las fases 1–11») recorre con el documento de citas médicas
las once fases del framework: extrae los requisitos, valida la arquitectura, genera los 6
microservicios, pasa el Gate 1, prioriza, integra, pasa el Gate 2, **levanta el sistema**, lo
prueba (e2e y contrato), construye las imágenes finales (fase 10) y lo ataca con ZAP y Nuclei
(fase 11), y termina con el Gate 3. Esta actividad lo deja con nombre y evidencias de once fases y
añade la comprobación de que lo que sube como entregable **sirve**.

## Qué cambió

| Cambio | Para qué |
|---|---|
| El job y su artefacto se llaman «fases 1–11» y `pipeline-fases-1-11` | Dejan de decir «1–9» desde que corren las fases 10 y 11 |
| Paso **Verificación de las evidencias, SARIF, SBOM y entregable** | Comprueba las evidencias antes de subirlas |
| `framework integracion entregable [SALIDA]` | La misma verificación desde la línea de comandos |
| `salida/entregable/` en el artefacto | El manifiesto con el SHA-256 de cada archivo y el informe de la verificación |

## Qué verifica

Un pipeline en verde no dice que sus evidencias valgan: un SARIF vacío, un SBOM sin componentes
o una contraseña dentro del artefacto pasarían sin que nadie lo notara. La verificación
(`orchestrator/integration/entregable.py`) revisa, para los servicios de `sistema.json`:

| Área | Qué se exige | Si falta o está mal |
|---|---|---|
| SARIF de las fases 8, 10 y 11 | JSON, versión 2.1.0, con corridas y nombre de herramienta, hasta 25 000 resultados por corrida y 10 MB comprimido (lo que GitHub code scanning acepta) | Falla |
| SARIF del Gate 1 (6 herramientas por servicio) | Lo mismo | Roto: falla. Ausente: advertencia, porque la herramienta caída ya la cuenta OPA |
| SBOM | CycloneDX con `specVersion` y al menos un componente, uno por servicio | Falla |
| Decisiones de OPA | `gate2.json` y `gate3.json` con la decisión «aprobado» | Falla |
| Informes y pruebas | `resumen.json` e `informe.md` de las fases 10 y 11, el informe de evidencia (HTML y un PDF de verdad), `gate1.json`, `docker-compose.yml`, resúmenes e2e y de contrato | Falla |
| Secretos | Ningún valor del `.env` del sistema, ningún token JWT y ningún `.env` en lo que se sube | Falla |

La lista de servicios sale de `sistema.json`, no de los archivos que hay: lo que falta es una
falla, no un hueco. El informe nombra el archivo y la variable donde encontró un secreto, nunca
el valor. Una prueba comprueba que las carpetas que verifica coincidan con las que sube el
workflow: si una dejara de subirse, la verificación revisaría algo que no llega.

El **manifiesto** (`manifiesto.json`) lista cada archivo del artefacto con su tamaño y su SHA-256:
sirve para comprobar después que lo descargado es lo que produjo el pipeline.

El paso va **después** del informe de evidencia, para que el manifiesto lo cubra.

La verificación corre aunque una fase haya fallado (`!cancelled()`), y su resultado no se ignora:
si el entregable no sirve, el job falla.

## Datos reales con los que se probó

- Los **78 SARIF reales** que había en el equipo (los de ZAP y Nuclei de la fase 11 y los de las
  seis herramientas del Gate 1) pasan la comprobación sin ningún problema.
- Contra una carpeta `salida/` de una ejecución anterior (sin fases 10 y 11) la verificación
  **rechaza** el entregable y lo explica: 6 SARIF de imágenes, 12 de DAST y 6 SBOM ausentes, y
  los informes y las decisiones de los gates 2 y 3 que no existen.
- En los reportes de la fase 11 de un sistema real no hay ningún token JWT ni cabecera
  `Authorization`: ZAP y Nuclei no dejan el token en sus reportes.

## Un fallo de CI que apareció al abrir el PR

El primer PR falló en dos jobs, por causas distintas:

- **«Pipeline por fases»:** una prueba mía exigía que el artefacto subiera exactamente mis
  carpetas, y `dev` ya traía `salida/informe/` (el informe de evidencia de cmacuna7). El CI prueba
  la fusión con `dev`, no la rama sola. Se fusionó `dev`, `informe/` entró en la verificación
  (HTML y PDF) y el paso se movió después del informe.
- **«Gate 1 sobre los servicios generados»:** `public.ecr.aws` contestó
  `TOOMANYREQUESTS: Data limit exceeded` a la descarga de la base de Trivy (límite de descargas
  anónimas del runner compartido) y los tres reintentos fallaron. Es el mismo fallo transitorio de
  la ejecución de `dev` del 29/12. cmacuna7 lo arregló a la vez en `dev` (PR #292): la base se baja
  de una lista de orígenes (ECR, ghcr.io y mirror.gcr.io) y Trivy pasa al siguiente cuando recibe
  un 429 o un 5xx. Esta rama tomó esa versión. Antes se comprobó en local con un registro falso que
  contesta 429: Trivy pasó a ghcr.io y empezó a bajar la base (la descarga completa no se esperó).

## Lo que no hace

- No sustituye a los gates: no decide si hay vulnerabilidades, solo si las evidencias sirven.
- No firma el artefacto: el SHA-256 detecta cambios, no demuestra quién los hizo.
- El Gate 1 no se rechaza por un SARIF ausente: avisa. Esa decisión es de OPA.

## Pruebas

`tests/test_entregable.py` (25) y `tests/test_pipeline_sistema.py`: cada falla tiene su prueba
(SARIF vacío, con otra versión, sin corridas, demasiado grande o con demasiados resultados; SBOM de
otro formato o vacío; decisión rechazada; secreto, JWT y `.env` en el artefacto), más la
consistencia con el workflow y el orden de los pasos.
