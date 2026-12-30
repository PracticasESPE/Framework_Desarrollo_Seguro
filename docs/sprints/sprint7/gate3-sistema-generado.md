# Gate 3 del sistema generado y refinamiento desde el DAST (6/1, #113)

El Gate 3 decide si el sistema que genera el framework se puede entregar, con lo que las fases 10 y
11 midieron sobre las imágenes y los servicios en marcha. Las alertas del DAST que lo bloquean
vuelven a la fase 5 (refinamiento), para corregirlas en el código.

```text
framework gates decidir --gate 3 --sistema salida/sistema [--excepciones dast/excepciones.yaml]
framework refinamiento identificar salida/sistema --gate3 salida/gates/sistema/gate3.json
```

## Qué mira el Gate 3

La política es `policies/gates/gate3.rego` (OPA). La entrada se arma con lo que dejaron las fases
anteriores, **por servicio**, bajo `salida/`:

| Criterio | De dónde sale | Rechaza si |
|---|---|---|
| `gate3.dast` | `security/sarif/sistema/dast/<servicio>-zap.sarif` y `-nuclei.sarif` | hay alertas altas o críticas sin exceptuar |
| `gate3.imagen` | `security/sarif/sistema/imagenes/<servicio>.sarif` (Trivy image) | hay CVE altas o críticas en la imagen; el motivo nombra la imagen |
| `gate3.sbom` | `sbom/sistema/<servicio>.cdx.json` | falta un SBOM CycloneDX o no tiene componentes |
| `gate3.pruebas` | `e2e/reporte/resumen.json` y `contrato/resumen.json` del sistema | alguna prueba falla (se suman las operaciones del contrato y los casos e2e) |
| `gate3.herramienta_caida` | todos los SARIF anteriores | falta un SARIF, está vacío o no se puede leer |

Un SARIF ausente no cuenta como «sin hallazgos»: el servicio queda con estado `error` y el Gate 3
lo rechaza. Solo se evalúan los servicios completos de `sistema.json`.

## Excepciones con caducidad

`dast/excepciones.yaml` lista las alertas que se aceptan de forma temporal. Cada entrada nombra la
huella, el servicio, la regla, la ubicación, el motivo y una **fecha de caducidad**:

- vale hasta el final del día de caducidad; después la alerta vuelve a bloquear;
- la caducidad no puede pasar de 90 días desde hoy: una excepción «eterna» es un error;
- un archivo mal formado es un error, no «sin excepciones»;
- solo se aplican a alertas del DAST y del servicio indicado, nunca a imágenes ni a SBOM;
- cada alerta exceptuada sale como **advertencia** (`gate3.excepcion`) y queda en
  `exceptuados` del `gate3.json`, con su motivo y su fecha.

Hoy hay cinco entradas, aprobadas por el responsable del proyecto el 29/12/2026 y válidas hasta el
28/1/2027: cuatro de `citas` (los endpoints `POST /api/citas/especialidad` y `/sede`) y una de
`gestion` (`POST /api/gestion/sede`), que apareció al activar en ZAP el vector de la ruta de la URL
([calibración, #115](calibracion-dast.md)). Son falsos positivos de ZAP:

- `ZAP-40018` (inyección SQL) y `ZAP-6-5` (Path Traversal) salen de que ZAP toma como señal la
  diferencia entre el `201` de la primera petición y el `409` de las siguientes, que es la clave
  única de `nombre`. Con `nombre = "1' OR '1'='1"` el servicio responde `201` y lo guarda como
  texto literal (consulta parametrizada); `/especialidad` y `/sede` no acceden a ningún archivo.
- La comprobación manual está en el encabezado del propio YAML.

La excepción no se renueva sola: al caducar hay que revisar la alerta o justificarla otra vez.

## Datos reales (sistema de citas médicas, ejecución local)

- Contrato: 155 operaciones, 0 errores 500, 0 sin probar. E2E: 218 pruebas pasan y 1 se omite de
  219. Pruebas agregadas: 374, 0 fallidas.
- Imágenes: sin CVE altas ni críticas en los seis servicios (con la excepción de caducidad de
  `libc6` ya vigente en `.trivyignore.yaml`).
- DAST: Nuclei no encontró nada en los seis; ZAP solo encontró las cuatro alertas de `citas` (con
  el vector de la ruta, también una de `gestion`: ver la calibración).
- Sin excepciones: **RECHAZADO**, con `gate3.dast` incumplido (4 bloqueantes). Con las excepciones:
  **APROBADO**, 5 de 5 criterios y 4 advertencias.

ZAP no es determinista: en una ejecución solo aparecieron las dos de `ZAP-6-5` y en otra las
cuatro. Las huellas sí son estables por regla y endpoint, por eso la excepción las lista todas.

## En el pipeline

El job `pipeline-sistema` ejecuta, tras la fase 11, el paso «Decisión OPA: Gate 3 del sistema»
(`if: !cancelled()` y solo si existe `salida/sistema/sistema.json`). La decisión queda en el
artefacto, en `salida/gates/sistema/gate3.json`. **Este paso es nuevo y todavía no se ha ejecutado
en GitHub Actions**: se confirma con la primera ejecución en `dev` tras fusionar.

## Refinamiento desde el DAST

`framework refinamiento identificar <carpeta> --gate3 <gate3.json>` suma un tercer origen
(`gate3`) a los del Gate 1 y los pendientes de la lógica:

- entran las alertas de `entrada.dast` (las bloqueantes). Las exceptuadas no, y las de la imagen
  tampoco: se corrigen en el Dockerfile, no en la lógica del servicio;
- la herramienta pasa de `zap (citas)` a `zap` y el servicio se antepone a la huella
  (`citas:zap:...`), así la misma alerta en dos servicios son dos hallazgos;
- `por_origen` solo lleva `gate3` cuando se da la opción: sin ella todo sigue como antes;
- un `gate3.json` ausente o ilegible es un error (código 1) que nombra el Gate 3.

## Pruebas

`tests/test_gate3_sistema.py` (47: entrada, decisiones OPA, excepciones, CLI y forma del
pipeline), `tests/test_refinamiento_gate3.py` (11) y 2 pruebas nuevas en
`policies/gates/gate3_test.rego` (`opa test policies/gates`: 48 de 48).
