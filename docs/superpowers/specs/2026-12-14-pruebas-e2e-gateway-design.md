# Pruebas end-to-end con Supertest a través del gateway (#100)

## Para qué

La fase 7 levanta el sistema generado detrás de Traefik, con Keycloak y una base por servicio. Hoy
por el gateway solo se comprueba que cada servicio responda 200 con su token y 401 sin él
(`scripts/probar-realm.mjs`). Nadie comprueba que se pueda crear, leer, actualizar y borrar por el
camino real. Estas pruebas cubren ese hueco y son la primera parte de la fase 9.

Entregable: las pruebas e2e. Evidencia: el reporte de Supertest.

## Objetivos

- El framework genera la suite para cualquier sistema, igual que genera su Compose.
- Un comando y un reporte para el sistema completo.
- El reporte sirve de entrada a los criterios de la fase 9: total, fallidas, no verificadas y
  respuestas 500.

## Fuera de alcance

- La política OPA de la fase 9 (#101) y su conexión con el Gate 3.
- Comprobar las reglas de negocio que escribe el LLM.
- El panel web, las pruebas de carga y Schemathesis (#102).
- Cambiar el gateway, el realm o sus límites para que las pruebas pasen.

## Enfoques considerados

| Enfoque | A favor | En contra |
|---|---|---|
| **A. El framework genera la suite** (elegido) | Un reporte por sistema y datos sacados de las especificaciones | Más código nuevo |
| B. Cada servicio trae su prueba en la plantilla | Reutiliza la de integración | Un reporte por servicio; los cruces encajan mal |
| C. Script fijo que deduce datos del OpenAPI | No toca el generador | Adivinar datos válidos es frágil |

## Diseño

### Generación

`framework integracion e2e <carpeta del sistema>` escribe `<sistema>/e2e/` con dos partes:

- `casos.json`: generado por Python desde `sistema.json` y la especificación de cada servicio
  (`.copier-answers.yml`): rutas, un cuerpo válido por entidad, referencias, campos únicos y
  campos sensibles.
- La suite: código JavaScript fijo, copiado de `templates/pruebas_e2e/`, con su `package.json` y
  su lockfile (Jest y Supertest, con las versiones de la lista permitida).

Solo se generan datos. El código de las pruebas vive en el repositorio y se revisa y analiza como
cualquier otro.

### Casos

Por servicio:

- Sin token y con un token mal formado: 401.
- Con el token de otro servicio: 401.

Por entidad:

- Crear (201), leer el registro y listar (200).
- Actualizar (200) y comprobar que el cambio quedó guardado.
- Borrar (204) y después 404.
- Un cuerpo con un campo desconocido: 400.
- Un id inexistente: 404.
- Si tiene campos únicos, repetirlos: 409.
- Los campos sensibles no aparecen en ninguna respuesta.

Las referencias obligatorias se resuelven creando antes el registro padre.

### Cuando una regla de negocio rechaza los datos

Antes de las pruebas se recorre una vez el ciclo de cada entidad (crear, repetir cada valor único,
actualizar y borrar) para saber qué operaciones admite con datos genéricos:

| Respuesta | Significado | En el reporte |
|---|---|---|
| La esperada (201, 200 o 204) | La operación se puede probar | Se ejecutan sus casos |
| 400, 404 o 409 con un solo mensaje | La rechazó una regla del servicio | **No verificada** (omitida, con el motivo) |
| 400 con la lista de errores de validación | El contrato no coincide con la especificación | Falla |
| Cualquier otra, incluido 5xx | Error | Falla |

Los casos sin token, de listado, de campo desconocido y de id inexistente se ejecutan siempre, así
que una ruta mal publicada en el gateway no puede pasar por «no verificada». Una entidad con
referencias obligatorias en ciclo, o que depende de una que no se pudo crear, queda como no
verificada. Si no se pudo crear ninguna entidad, la ejecución falla.

### Ejecución contra el gateway

- Los tokens se piden a Keycloak con el cliente `<servicio>-cli` y el usuario `prueba`. La
  contraseña se lee del `.env` del sistema y nunca se imprime, ni tampoco los tokens. Los tokens
  duran 5 minutos, así que se renuevan antes de vencer.
- La suite solo acepta un gateway en `127.0.0.1` o `localhost`, porque desactiva la comprobación
  del certificado autofirmado.
- El gateway admite 100 peticiones por minuto y servicio. Ante un 429 se espera lo que indica
  `Retry-After` y se reintenta un número acotado de veces. El 429 se rechaza antes de llegar al
  servicio, así que repetir es seguro.
- Cada petición tiene plazo máximo.
- Los valores únicos cambian en cada ejecución y al terminar se borra lo creado, así que la suite
  se puede repetir sobre la misma base. Si una regla impide borrar, el registro queda y el
  reporte lo dice.

### Reporte

En `<sistema>/e2e/reporte/`:

- `supertest.txt`: la salida legible, por servicio y entidad.
- `jest.json`: el formato de Jest que el Gate 3 ya lee.
- `resumen.json`: total, fallidas, no verificadas y respuestas 500.

La suite termina con error si alguna prueba falla o si hubo alguna respuesta 500.

**Aviso para #101:** el total de Jest incluye las omitidas. La política debe mirar las no
verificadas de `resumen.json` para no dar por aprobado lo que no se probó.

### Pipeline y evidencias

- Job «Pipeline de las fases 1–8»: paso nuevo de la fase 9 con el sistema levantado, después de las
  pruebas de aislamiento y antes de la del límite de peticiones, que agota el cupo. El reporte va
  al artefacto.
- `docs/sprints/sprint6/pruebas-e2e.md` con la salida de una ejecución real.

## Limitaciones

- El sistema de citas del pipeline se genera sin la lógica del LLM, así que ahí no habrá entidades
  no verificadas por reglas.
- Ese sistema no usa RabbitMQ: los eventos los cubren las pruebas de integración (#98).

## Lo que queda al implementador

Nombres de funciones y archivos dentro de `templates/pruebas_e2e/` y del módulo Python, y cómo se
calculan los valores de prueba (deben coincidir con los de `_macros/pruebas.jinja`, con una prueba
que lo compruebe).
