# Fase 11: DAST autenticado sobre el sistema generado (5/1, #111)

Ataca en marcha cada servicio del sistema que genera el framework, con **OWASP ZAP** (autenticado,
a partir del contrato OpenAPI de cada servicio) y **Nuclei** (plantillas de CVE, configuraciones
erróneas, exposiciones y paneles). Los reportes quedan como SARIF, uno por servicio y herramienta.

```text
framework integracion dast salida/sistema [--paralelo N] [--servicio <nombre>]...
```

Necesita el sistema levantado (fase 7) y los contratos del Gate 2 (`salida/openapi/sistema/`).
Las alertas **no** hacen fallar el comando: las decide el Gate 3 (6/1). Sale con código 1 si un
servicio rechaza el token, si una herramienta no deja su reporte, si Nuclei abandona el objetivo o
si no se pudo renovar el token durante el escaneo.

## Cómo funciona

1. **Un token por servicio.** Se pide a Keycloak con el cliente `<servicio>-cli` del usuario de
   pruebas del sistema. Antes de escanear se comprueba que el servicio lo acepta (`200`): con
   `401` o `403` un escaneo solo vería rechazos y saldría «limpio» sin haber probado nada.
2. **ZAP** (`zap-api-scan.py`) corre en la red del sistema y ataca `http://<servicio>:<puerto>`
   directamente, sin pasar por el gateway: así el límite de peticiones del gateway no recorta el
   escaneo. El contrato original no se modifica; ZAP usa una copia con el `servers` corregido.
3. **Nuclei** corre después, con un token nuevo, con las plantillas fijadas (`v10.5.2`) y sin
   comprobar actualizaciones.
4. Cada servicio deja `salida/dast/<servicio>/` (reportes, `zap.log`, `nuclei.log`) y dos SARIF en
   `salida/security/sarif/sistema/dast/`, con categoría propia (`fase11/<servicio>/zap/` y
   `.../nuclei/`) para que GitHub Code scanning acepte varios en un mismo envío.
5. `salida/dast/resumen.json` e `informe.md` resumen los seis servicios.

Las imágenes de ZAP y Nuclei van fijadas por digest, y son las mismas versiones que usa el Gate 3
inicial (`scripts/gate3.sh`); un test lo comprueba.

## Problemas que aparecieron al medir y cómo se resolvieron

Los cuatro salieron de ejecuciones reales contra el sistema de citas médicas (6 servicios), no de
la lectura del código.

| Problema | Evidencia | Solución |
|---|---|---|
| **El token caducaba a mitad del escaneo.** El token de Keycloak vive 5 min y ZAP tarda de 7 a 15. | Los servicios registraron miles de `ERR_JWT_EXPIRED` durante la ejecución (auth 802, citas 5 479 e historia 5 644 en una misma ejecución): gran parte del DAST no estaba autenticado. | `dast/zap-hook.py`, un hook de ZAP que renueva la cabecera `Authorization` cada 2 min con el refresh token. No se alargó la vida del token. Si la renovación falla, la fase falla. Con el hook, los 6 servicios registraron **0** rechazos de token. |
| **Keycloak rechazaba tokens pedidos a la vez.** `invalid_grant: Invalid user credentials`. | Con 6 peticiones simultáneas del mismo usuario, solo una tenía éxito, y cada rechazo cuenta para el bloqueo por fuerza bruta del realm (`failureFactor` 5). Quedó `user_temporarily_disabled`. | `pedir_sesion` pide los tokens de uno en uno (cerrojo); los servicios sí se prueban a la vez. El error ahora incluye lo que respondió Keycloak. |
| **ZAP se actualizaba al arrancar.** | Dos ejecuciones terminaron con `Failed to connect to ZAP after 180 seconds` mientras el registro mostraba `Installing new addon network v0.34.0`. En las ejecuciones buenas no hay ninguna instalación. | `-silent`: ZAP no hace peticiones no solicitadas ni busca actualizaciones. Además deja de cambiar de versión de add-ons entre ejecuciones. |
| **Puerto ocupado al arrancar ZAP.** | `Failed to start the main proxy: Address already in use` (exit 3). El script elige un puerto al azar comprobando solo `127.0.0.1`. | Un único reintento, solo para ese fallo. Cualquier otro error de ZAP no se reintenta. |

## Resultado medido (sistema «citas médicas», 6 servicios)

Ejecución en Windows con Docker Desktop (4 CPU, 14,5 GB), dos servicios a la vez. Los números de
`pagos` son de una repetición del servicio solo (`--servicio pagos`) porque su base de datos local
estaba incompleta en la primera pasada y todas sus respuestas eran 500.

| Servicio | ZAP altas | ZAP medias | ZAP bajas | Tipos de alerta informativa | Instancias de ZAP | Duración de ZAP | Nuclei |
|---|---|---|---|---|---|---|---|
| auth | 0 | 0 | 0 | 2 | 75 | 7,3 min | 0 coincidencias |
| citas | **2** | 0 | 0 | 2 | 123 | 8,3 min | 0 |
| gestion | 0 | 0 | 0 | 2 | 146 | 9,2 min | 0 |
| historia | 0 | 0 | 0 | 2 | 131 | 7,7 min | 0 |
| laboratorio | 0 | 0 | 0 | 2 | 33 | 7,3 min | 0 |
| pagos | 0 | 0 | 0 | 1 | 42 | 9,3 min | 0 |

- Nuclei carga 5 922 plantillas y lanza unas 15 000 peticiones por servicio, con unos 70 errores de
  conexión de las plantillas (ninguna coincidencia). Terminó en todos sin abandonar el objetivo.
- Duración total de la fase: **37 min** con los 6 servicios y `--paralelo 2` (el de `pagos`, con su
  base incompleta), más 16 min para repetir `pagos` solo. **Aún no está medida en GitHub Actions**: se medirá en el PR de esta rama.
- Tras la ejecución con el hook, ningún servicio registró `Token rechazado` y `pagos` no registró
  errores 500.

### Las 2 altas de `citas` son falsos positivos

ZAP informa `SQL Injection` y `Path Traversal` en `POST /api/citas/especialidad` y `.../sede`,
parámetro `nombre`. Se reprodujeron a mano con el token del usuario de pruebas:

- `nombre = "1' OR '1'='1"` devuelve `201` y se guarda como **texto literal**: la consulta está
  parametrizada.
- `nombre = "John Doe AND 1=1 -- "` y `"/especialidad"` devuelven `409 Conflict`, porque `nombre` es
  único y ZAP ya los había creado en su primera pasada.

ZAP interpreta la diferencia entre el `201` de la primera petición y el `409` de la repetida como
una respuesta distinta por el payload. Es la señal clásica de falso positivo en endpoints de
creación con un campo único. **No se suprimen en esta rama:** el Gate 3 las contará como altas, y
cómo tratarlas (exención con motivo y caducidad, o ajuste de la regla de ZAP) se decide en el 6/1,
con aprobación explícita, porque es relajar un control.

## Límites

- Se prueba con **un solo usuario** de pruebas: la cobertura es la de lo que ese usuario puede
  hacer. Las pruebas de autorización por rol quedan fuera de esta fase.
- El escaneo activo de ZAP está acotado a 4 minutos por servicio (`scanner.maxScanDurationInMins`)
  para que las seis cosas quepan en el job de CI. Un escaneo sin límite puede encontrar más.
- ZAP inyecta también en los parámetros de la ruta (`/{id}`), con `scanner.injectable=51`. Con su
  valor por defecto (35) no lo hacía, y así no habría visto la inyección SQL de VAmPI: lo mostró la
  [calibración](calibracion-dast.md) (#115).
- Los tiempos son de un portátil con Windows; en CI serán otros. Con 3 ZAP a la vez este equipo se
  quedó sin memoria (cada ZAP reserva el 25 % de la memoria visible), por eso el uso local es
  `--paralelo 2`. El workflow usa `--paralelo 3`: el runner de un repositorio público tiene 16 GB.
  No está verificado hasta que corra en GitHub Actions.
- El DAST deja registros de prueba en las bases de datos de los servicios (los crea ZAP).
- `--servicio` sobrescribe `resumen.json` con solo los servicios pedidos: sirve para repetir uno,
  no para el Gate 3.

## En el pipeline

El job `pipeline-sistema` ejecuta la fase 11 después de la 10 (`Fase 11: DAST autenticado, ZAP y
Nuclei`), publica los SARIF del DAST en Code scanning, guarda `salida/dast/` en el artefacto y
añade `informe.md` al resumen del job. El límite del job pasa de 50 a 60 minutos.

## Evidencia

- Reportes de ZAP (`zap.json`, `zap.html`, `zap.log`) y de Nuclei (`nuclei.log`, SARIF) por servicio.
- SARIF de ZAP y de Nuclei en Code scanning, categoría `fase11/<servicio>/<herramienta>/`.
- Tests: `tests/test_dast_sistema.py`, `tests/test_dast_zap_hook.py`, `tests/test_pipeline_sistema.py`.
