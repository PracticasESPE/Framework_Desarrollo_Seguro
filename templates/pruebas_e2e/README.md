# Pruebas end-to-end del sistema generado (fase 9)

Entran por el gateway del sistema (Traefik), con tokens de su Keycloak, y recorren cada entidad de
cada servicio con Jest y Supertest.

## Uso

Con el sistema levantado y sus tablas creadas (fase 7):

```powershell
uv run framework integracion e2e salida/sistema
npm ci --ignore-scripts --prefix salida/sistema/e2e
npm test --prefix salida/sistema/e2e
```

El primer comando escribe `salida/sistema/e2e/`: esta carpeta más `casos.json`, con los datos de
cada entidad. Conviene regenerarla cuando cambien los servicios.

## Qué se prueba

- Por servicio: sin token, con un token mal formado y con el de otro servicio, 401.
- Por entidad: listar, id inexistente (404), campo desconocido (400), crear, leer y aparecer en la
  lista, actualizar, borrar y repetir cada valor único (409). Los campos sensibles no salen en las
  respuestas.

La actualización necesita un campo que se pueda cambiar (ni único, ni sensible, ni referencia, ni
`uuid`); si no lo hay, sale como no verificada.

## No verificado

Los datos son genéricos. Si una regla de negocio los rechaza (400, 404 o 409 con un solo mensaje
que no sea de la plantilla), esa operación sale como **no verificada**: omitida, con el motivo. No
cuenta como aprobada. Vale también para repetir un valor único cuando lo rechaza una regla con su
propio mensaje.

## Reporte

En `e2e/reporte/`: `supertest.txt` (legible), `jest.json` (formato de Jest, el que lee el Gate 3)
y `resumen.json` (total, fallidas, no verificadas, respuestas 500, registros sin borrar y archivos
de pruebas que no cargaron). El total incluye las no verificadas: quien decida con este reporte debe
mirarlas.

## Configuración

Se lee del `.env` del sistema, y las variables de entorno mandan: `GATEWAY_HTTPS_PORT`,
`KEYCLOAK_PORT`, `GATEWAY_URL` y `KEYCLOAK_URL`. Solo se admiten destinos en `127.0.0.1` o
`localhost`, porque no se comprueba el certificado autofirmado del gateway.

El gateway admite 100 peticiones por minuto y servicio: ante un 429 la suite espera y reintenta.

## Cambiar la suite

El código es fijo; el generador (`orchestrator/integration/e2e.py`) solo escribe los datos. La
lógica que no necesita el sistema levantado se prueba con:

```powershell
node --test "templates/pruebas_e2e/pruebas/*.test.js"
```
