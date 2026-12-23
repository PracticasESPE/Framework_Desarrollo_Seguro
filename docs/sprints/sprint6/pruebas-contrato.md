# Pruebas de contrato y fuzzing con Schemathesis (16/12, #102)

Schemathesis lee el contrato OpenAPI de cada servicio y genera cientos de casos, con datos válidos e
inválidos, para comprobar que las respuestas cumplen el contrato y que no hay errores 500. El
criterio de paso del plan técnico es **cero errores 500**. Con token de Keycloak: cada servicio se
prueba autenticado, y además Schemathesis comprueba que lo rechace sin token o con uno inválido.

## Cómo se usa

Con el sistema generado levantado (fase 7) y sus contratos (los deja el Gate 2 en
`salida/openapi/sistema`):

```powershell
python -m uv run python -m orchestrator.cli integracion contrato salida/sistema --contratos salida/openapi/sistema
```

| Opción | Para qué | Por defecto |
|---|---|---|
| `--ejemplos` | Casos por operación y fase | 10 (el CI usa 5) |
| `--paralelo` | Servicios que se prueban a la vez | 1 (el CI usa 3) |
| `--salida` | Dónde dejar el reporte | `<carpeta>/contrato` |

Deja `informe.md` (legible), `resumen.json` (para OPA) y el JUnit de cada servicio. **Sale con
código 1** si algún servicio respondió con un error 500 **o** si quedó alguna operación sin probar;
los demás hallazgos se reportan sin hacer fallar el comando. La semilla es fija (20261216): la misma
corrida da lo mismo.

## Decisión de diseño: directo al servicio, no por el gateway

La primera prueba fue por el gateway (Traefik), como las pruebas e2e. Resultó mala idea:

- Un solo servicio (catálogo) tardó **5 min 58 s** y todavía así tres operaciones recibieron
  mayoritariamente `429` (el gateway limita a 100 peticiones por minuto).
- Esos 429 ensucian el reporte: aparecen como «código de estado sin documentar» y como «petición
  sin autenticación mal contestada». Se estaría midiendo el gateway, no el servicio.

Por eso Schemathesis corre en un contenedor **dentro de la red del sistema** y ataca cada servicio
en su puerto. El token se pide al Keycloak interno (`keycloak:8080`): el realm fija su emisor, así
que sirve igual que uno pedido desde fuera. El mismo servicio, directo: 2 min 28 s.

La imagen (`schemathesis/schemathesis:4.36.5`) va fijada por digest, como el resto de imágenes de
terceros. La contraseña del usuario de pruebas se lee del `.env` del sistema y viaja por el entorno
del contenedor, no por la línea de comandos ni en un archivo.

## Resultados sobre el sistema de farmacia (6 servicios, 80 operaciones)

Los dos reportes completos están en `evidencias/`:
[antes del arreglo](evidencias/schemathesis-antes-del-arreglo.md) y
[después](evidencias/schemathesis-despues-del-arreglo.md).

| | Errores 500 | Sin probar | Criterio |
|---|---|---|---|
| Primera corrida | **2** (`pedidos` y `pagos`) | — | No aprobado |
| Con el arreglo de la plantilla | **0** | 0 | Aprobado |

### Los dos errores 500

Los dos tienen la misma causa. `@IsNumber({ maxDecimalPlaces: 2 })` de class-validator busca el
punto decimal en el texto del número, y con un valor en notación exponencial (`1e-10`, `5e-324`) ese
texto no lo tiene: lanza `TypeError: Cannot read properties of undefined (reading 'length')` y el
servicio responde 500. Reproducido a mano: `PATCH tarifaEnvio = 1e-10` daba 500 y `0.001` daba 400.
Afecta a **todo campo decimal de todo servicio generado**, y lo puede provocar cualquiera que tenga
un token.

El arreglo (PR aparte, `fix/decimales-notacion-exponencial`) cambia la plantilla: un decorador
`MaximoDecimales` basado en `toFixed`, que no se rompe con esa notación, con su prueba de Jest.
Con el arreglo aplicado a los servicios de la copia de prueba, esas peticiones dan 400.

### Los demás hallazgos (no bloquean)

Son de conformidad con el contrato, no errores del servidor. Se reportan para el siguiente sprint:

| Código | Qué es | Cantidad |
|---|---|---|
| ST202 | Petición válida según el contrato que el servicio rechazó | 48 |
| ST108 | La respuesta no cumple el esquema del contrato | 44 |
| ST204 | Respuesta incorrecta a un método que el contrato no declara (p. ej. `TRACE`) | 23 |
| ST103 | Código de estado que el contrato no documenta | 22 |

Un ejemplo de ST108: los mensajes de un 400 repiten el nombre de la propiedad inválida que mandó el
cliente, y el contrato documenta esos mensajes con un patrón que excluye los caracteres de control.
Se resuelven en la plantilla, así que se corrigen una vez para todos los servicios.

## Un error de la propia prueba, y cómo se evitó

En una corrida con 3 servicios a la vez, Keycloak bloqueó un momento al usuario de pruebas
(`user_temporarily_disabled`, su protección contra fuerza bruta) y un servicio se quedó sin token.
El reporte lo contó como un hallazgo más y salió **aprobado**, con una operación sin probar. Se
corrigió en dos sitios:

- El proveedor de token **reintenta** esperando más que el bloqueo (5, 25 y 45 s; el bloqueo dura
  60 s) y, si no lo consigue, falla con el estado que dio Keycloak, sin la contraseña.
- Una operación que no se pudo probar se cuenta aparte (**«Sin probar»**) y **impide el
  «aprobado»**: un hueco de cobertura que no se ve es peor que un fallo.

## Qué no cubre

- Se probó con el sistema de farmacia que generó el dashboard (`mensaje_whatssap.md`), no con el
  de citas médicas que usa el CI: el paso del pipeline lo ejercerá la primera vez que corra en
  GitHub.
- La decisión de OPA de la fase 9 (`policies/gates/fase9.rego`) espera el campo `errores_500`;
  `resumen.json` lo trae como `errores500`. Conectarlo es parte del motor de las fases 1–9 (#105).
- Las pruebas de autorización «desde la base de conocimiento» (#103) son otra actividad. Aquí solo
  se comprueba lo que Schemathesis trae: que un servicio rechace una petición sin token o con uno
  inválido.
