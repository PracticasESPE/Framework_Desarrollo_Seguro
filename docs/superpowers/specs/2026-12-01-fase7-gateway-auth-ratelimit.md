# Fase 7: autenticación y límite de peticiones en el gateway

Fecha: 01/12/2026 · Responsable: Abner · Continúa `2026-11-30-fase7-compose-traefik-design.md`

## Intención y por qué
El ADR 0003 decide «usar JWT en Traefik» y limitar las peticiones por IP. El Compose del 30/11 ya
tenía rutas y un límite de peticiones; la autenticación solo la hacía cada servicio. Esta
actividad (selección de controles y configuración del gateway) cierra ese hueco y deja una prueba
del límite (respuesta 429).

## Decisión (la eligió Abner entre tres opciones)
Traefik de código abierto no valida JWT. Se añade el servicio `gateway-auth` (oauth2-proxy,
versión fija) y Traefik le consulta cada petición con `forwardAuth`. Alternativas descartadas: un
validador propio generado (más código que mantener y pasar por el Gate 1) y un filtro que solo
comprueba que exista la cabecera (no es validar el JWT y rechaza con 404).

## Diseño
- Cadena por router: `cabeceras` → `limite` → `autenticacion`. Las cabeceras van primero para que
  también salgan en los 429 y en los 401; el límite va antes que la autenticación, así un chorro de
  peticiones sin token también se frena.
- Límite: 100 peticiones por minuto por IP y ráfaga de 20 (RNF-06 del ADR 0003). **El contador es
  por servicio, no global:** Traefik instancia cada middleware dentro de cada router, también si se
  declara en la entrada (se midió: agotar `usuarios` no limita a `finanzas`). Con 4 servicios, una
  IP puede llegar a 400 por minuto en total. Un contador global necesitaría otro componente
  (Redis con Traefik Hub, o un limitador propio); queda como pendiente. Detrás del proxy de Docker
  todos los clientes comparten IP, aceptable mientras solo se escucha en 127.0.0.1.
- `gateway-auth` valida firma, emisor, vigencia y audiencia con las claves públicas de Keycloak
  (`--skip-jwt-bearer-tokens`). Sin descubrimiento OIDC al arrancar: levanta aunque Keycloak aún
  no esté y, si no responde, Traefik rechaza las peticiones (falla cerrado). El emisor es
  `KEYCLOAK_ISSUER` del `.env`; debe ser el mismo `iss` de los tokens y el que usan los servicios.
- Audiencias admitidas en el gateway: la de cada servicio (`<servicio>-api`). Cada servicio sigue
  exigiendo la suya: un token de `usuarios` pasa el gateway en `/api/finanzas` pero lo rechaza
  `finanzas` (401).
- Secretos `GATEWAY_COOKIE_SECRET` y `GATEWAY_CLIENT_SECRET` en el `.env` (aleatorios, 32 caracteres).
  oauth2-proxy los exige aunque aquí no use cookies ni inicie sesión. Un `.env` anterior los recibe
  al volver a generar, sin tocar sus otras contraseñas.
- El nombre `gateway-auth` lleva guion: ningún servicio de la fase 2 puede llamarse así.

## Cómo se comprueba
- Pruebas del generador y de OPA (0 `deny`) en `tests/test_integracion_compose.py`.
- En vivo con el Keycloak de desarrollo: sin token, manipulado y basura → 401; OPTIONS sin token →
  401; token válido pasa; con `gateway-auth` detenido → 500 (falla cerrado).
- `node scripts/probar-rate-limit.mjs`: ráfaga de 300 peticiones → 21 llegan a la autenticación
  (401) y 279 reciben 429; tras esperar, el gateway atiende de nuevo. Es la evidencia de la
  actividad.

## Fuera de alcance
Keycloak y realm por sistema (3/12): hoy el realm de desarrollo solo conoce `usuarios-api`, así que
los otros servicios solo se prueban de punta a punta con un realm que emita su audiencia.
