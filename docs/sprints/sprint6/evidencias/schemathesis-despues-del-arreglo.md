# Pruebas de contrato y fuzzing (Schemathesis)

Imagen: `schemathesis/schemathesis:4.36.5`. Cada servicio se ataca directamente, con un token de su cliente de pruebas en Keycloak.

| Servicio | Operaciones | Con hallazgos | Errores 500 | Sin probar |
|---|---|---|---|---|
| usuarios | 15 | 12 | 0 | 0 |
| catalogo | 20 | 16 | 0 | 0 |
| pedidos | 15 | 12 | 0 | 0 |
| recetas | 15 | 14 | 0 | 0 |
| pagos | 10 | 10 | 0 | 0 |
| auditoria | 5 | 4 | 0 | 0 |

**Criterio de paso (cero errores 500 y ninguna operación sin probar): aprobado.**

## Hallazgos

| Código | Qué es | Cantidad |
|---|---|---|
| ST202 | Petición válida según el contrato, rechazada | 48 |
| ST108 | La respuesta no cumple el esquema del contrato | 44 |
| ST204 | Respuesta incorrecta a un método que el contrato no declara | 23 |
| ST103 | Código de estado que el contrato no documenta | 22 |
