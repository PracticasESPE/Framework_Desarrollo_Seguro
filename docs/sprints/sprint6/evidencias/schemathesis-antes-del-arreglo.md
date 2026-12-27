# Pruebas de contrato y fuzzing (Schemathesis)

Imagen: `schemathesis/schemathesis:4.36.5`. Cada servicio se ataca directamente, con un token de su cliente de pruebas en Keycloak.

| Servicio | Operaciones | Con hallazgos | Errores 500 |
|---|---|---|---|
| usuarios | 15 | 13 | 0 |
| catalogo | 20 | 16 | 0 |
| pedidos | 15 | 13 | 1 |
| recetas | 15 | 14 | 0 |
| pagos | 10 | 10 | 1 |
| auditoria | 5 | 4 | 0 |

**Criterio de paso (cero errores 500): NO aprobado.**

## Hallazgos

| Código | Qué es | Cantidad |
|---|---|---|
| ST202 | Petición válida según el contrato, rechazada | 48 |
| ST108 | La respuesta no cumple el esquema del contrato | 47 |
| ST204 | Respuesta incorrecta a un método que el contrato no declara | 23 |
| ST103 | Código de estado que el contrato no documenta | 22 |
| ST101 | Error 500 del servidor | 2 |
