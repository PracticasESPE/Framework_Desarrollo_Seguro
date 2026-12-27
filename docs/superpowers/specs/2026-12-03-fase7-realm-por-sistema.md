# Fase 7: realm de Keycloak generado por sistema

Fecha: 03/12/2026 (hecho el 04/12) · Responsable: Abner · Issue #86 · Continúa
`2026-12-01-fase7-gateway-auth-ratelimit.md` y `2026-12-02-fase7-event-bus-rabbitmq.md`

## Intención y por qué

Hasta hoy el Compose de la fase 7 validaba los tokens contra el Keycloak de desarrollo del equipo
(`host.docker.internal`) y su realm `framework`, que solo emite la audiencia `usuarios-api`. Así,
cualquier sistema generado con otros servicios no se podía probar de punta a punta, y todos los
sistemas compartían identidad. Esta actividad da a **cada sistema su propio realm**, generado desde
`sistema.json`, y su propio Keycloak en el Compose. La evidencia es el archivo JSON del realm.

## Diseño

**El realm sale de los servicios, sin LLM.** `orchestrator/integration/realm.py` escribe
`keycloak/realm.json` junto al Compose:

- Nombre `sistema-<carpeta>` (minúsculas, cifras y guiones), el mismo endurecimiento que el realm
  de desarrollo: `sslRequired: external`, sin registro, protección contra fuerza bruta, política de
  contraseñas y tokens de acceso de 5 minutos.
- **Un cliente de pruebas por servicio**, `<servicio>-cli` (público, *direct access grants*, solo
  para pedir tokens en local), con un mapper que pone `<servicio>-api` en la audiencia. Un token
  pedido con `pedidos-cli` sirve en `pedidos` y no en `avisos` (mínimo privilegio): cada servicio
  sigue exigiendo su audiencia. Es el mismo esquema, ya probado, del realm de desarrollo.
- Roles `<servicio>-lectura` y `<servicio>-escritura` por servicio, para los guards por rol.
- Un usuario de prueba `prueba` con todos los roles.
- **Sin secretos en el archivo:** la contraseña del usuario es `${KEYCLOAK_PRUEBA_PASSWORD}`, que
  Keycloak sustituye al importar con la variable del contenedor (viene del `.env`, aleatoria).

**Keycloak en el Compose.** Imagen con versión fija (la del Compose de desarrollo), `start-dev
--import-realm`, el realm montado en solo lectura, consola en `127.0.0.1:8180` (8080 y 8081 los puede
usar el Keycloak de desarrollo), contraseña de administración aleatoria del `.env`,
`no-new-privileges`, `cap_drop: ALL` y `healthcheck` del puerto de gestión.

**Un mismo emisor desde dentro y desde fuera.** `KC_HOSTNAME=http://localhost:<puerto>` fija el
`iss` de los tokens aunque se pidan desde un contenedor. Los servicios y el gateway validan ese
emisor y descargan las claves por la red interna (`KEYCLOAK_JWKS_URI`,
`http://keycloak:8080/...`), así que ya no hace falta `host.docker.internal`.

## Alternativas consideradas

| Qué | Opciones | Elegida y por qué |
|---|---|---|
| Audiencia en el token | **A.** Todas en un solo cliente. **B.** *Client scopes* opcionales. **C.** Un cliente por servicio | **C**: un token robado sirve solo para su servicio; **B** obliga a redefinir los scopes integrados de Keycloak (`basic`, `roles`), y sin `basic` el token pierde `sub` |
| Dónde vive Keycloak | **1.** El de desarrollo del equipo con un realm más. **2.** Uno por sistema en su Compose | **2**: el sistema queda autocontenido y aislado de los demás |
| Secretos del realm | Escritos al generar o `${VAR}` sustituida al importar | `${VAR}`: el archivo se puede revisar y subir sin exponer nada |

## Fuera de alcance

Keycloak en modo producción (`start` con base de datos y TLS; hoy `start-dev`, que el Gate 2 marca
como aviso), clientes con flujo de código y PKCE para un frontend, y los guards por rol en los
servicios (los roles ya están en el realm).

## Cómo se comprueba

- Pruebas de Python: el realm (clientes, audiencias, roles, usuario, sin secretos), el Compose con
  Keycloak y la política del Gate 2 (0 `deny`).
- En vivo: levantar el sistema de demostración, pedir un token con el cliente de cada servicio y
  llamar a cada servicio por el gateway (2xx); un token de un servicio en otro responde 401.
