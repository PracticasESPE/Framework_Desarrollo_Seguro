# Calibración del DAST con VAmPI y crAPI (7/1, #115)

La fase 11 ataca cada servicio generado con OWASP ZAP y Nuclei y el Gate 3 rechaza si encuentran
algo grave. Que no encuentren nada no prueba que el servicio esté limpio: puede que no sepan
encontrarlo. Para saber **cuánto vale un «0 alertas»** se ataca, con las mismas imágenes, plantillas
y configuración, a dos APIs vulnerables a propósito que documentan sus fallos, y se cuenta cuántos
de esos fallos aparecen.

```text
framework integracion calibrar vampi   # unos 25 min (dos modos)
framework integracion calibrar crapi   # unos 20 min
framework integracion calibrar vampi --solo-evaluar   # vuelve a evaluar lo ya guardado
```

No es una puerta del pipeline: mide el DAST, y tarda y descarga imágenes. Se ejecuta a mano cuando
cambia la configuración de ZAP o de Nuclei. Deja en `salida/calibracion/<objetivo>/` los reportes
crudos de cada herramienta, `evaluacion.json` por modo y `tasa-de-deteccion.md`.

## Cómo se mide

- **La verdad** (`dast/calibracion/vampi.yaml` y `crapi.yaml`) lista cada vulnerabilidad que el
  proyecto documenta, la operación donde está y los CWE de su clase. Se escribió antes de mirar el
  reporte de ninguna herramienta y no se ha ajustado a lo que devolvieron.
- **Detectada:** hay una alerta sobre esa operación con uno de esos CWE.
- **Señal indirecta:** hay una alerta de otro tipo sobre la operación (por ejemplo un error 500).
  No sube la tasa: la herramienta vio que algo pasaba, no qué era.
- **Sin explicación:** alerta media o alta que ninguna vulnerabilidad documentada explica. Puede ser
  un falso positivo o algo real que el proyecto no documenta.
- **Falso positivo:** solo en VAmPI, que tiene un modo seguro (`vulnerable=0`): una alerta media o
  alta con el CWE de una clase que ese modo corrige.
- Un escaneo incompleto nunca cuenta: si ZAP o Nuclei no dejan su reporte, o Nuclei abandona el
  objetivo, el comando falla.

Los objetivos corren en Docker, solo accesibles desde `127.0.0.1`, con un usuario de usar y tirar, y
se bajan al terminar. Las imágenes están fijadas por digest (VAmPI, y de crAPI las cinco propias,
`postgres:14` y `mongo:4.4`: el compose de crAPI usa `latest`).

## VAmPI (9 vulnerabilidades documentadas, 29/12/2026)

Versión: `erev0s/vampi@sha256:d3d562f8…`. ZAP tardó unos 6,5 min y Nuclei unos 4 por modo. Nuclei no
encontró nada en ningún modo.

| Vulnerabilidad documentada | Operación | ZAP por defecto | ZAP con la ruta |
|---|---|---|---|
| Inyección SQL | `GET /users/v1/{username}` | no detectada | **detectada** |
| Cambio de contraseña de otro usuario | `PUT /users/v1/{username}/password` | no detectada | señal indirecta |
| Acceso al secreto de un libro ajeno (BOLA) | `GET /books/v1/{book_title}` | señal indirecta | señal indirecta |
| Asignación masiva (admin en el registro) | `POST /users/v1/register` | señal indirecta | señal indirecta |
| Exposición excesiva en el endpoint de depuración | `GET /users/v1/_debug` | no detectada | no detectada |
| Enumeración de usuarios y contraseñas | `POST /users/v1/login` | no detectada | no detectada |
| Denegación de servicio por regex (ReDoS) | `PUT /users/v1/{username}/email` | no detectada | señal indirecta |
| Sin límite de peticiones | `POST /users/v1/login` | no detectada | no detectada |
| JWT firmado con una clave débil | `POST /users/v1/login` | no detectada | no detectada |
| **Tasa de detección** | | **0 de 9 (0 %)** | **1 de 9 (11 %)** |

«ZAP por defecto» es la configuración que tenía la fase 11 (dos ejecuciones, mismo resultado).
«Con la ruta» es la actual, que suma el vector de la ruta de la URL (ver el primer hallazgo).

**Falsos positivos en modo seguro:** 0 por defecto y **3 con la ruta**: ZAP da tres alertas de
inyección SQL (altas) en operaciones donde el modo seguro usa el ORM
(`PUT /users/v1/{username}/password`, `GET /books/v1/{book_title}` y `PUT /users/v1/{username}/email`).
En modo vulnerable hay otras dos que ninguna vulnerabilidad documentada explica, en
`GET /books/v1/…;` y `PUT /users/v1/…/email`, del mismo tipo: la herramienta toma como señal de
inyección que la respuesta cambie al alterar un parámetro que el servidor ni usa.

## crAPI v1.1.6 (15 retos documentados, 29/12/2026)

Los retos 16 a 18 (chatbot, necesita la clave de un LLM) y los dos secretos quedan fuera. ZAP
importó 73 URLs del contrato y Nuclei hizo unas 15 000 peticiones sin quedarse sin objetivo.

| Reto | Operación | Resultado |
|---|---|---|
| 1 BOLA: ubicación del vehículo de otro | `GET /identity/api/v2/vehicle/{vehicleId}/location` | señal indirecta |
| 2 BOLA: informe de otro mecánico | `GET /workshop/api/mechanic/mechanic_report` | señal indirecta |
| 3 OTP sin límite (restablecer contraseña) | `POST /identity/api/auth/v3/check-otp` | señal indirecta |
| 4 Datos de otros en el foro | `GET /community/api/v2/community/posts/recent` | señal indirecta |
| 5 Propiedad interna del vídeo | `GET /identity/api/v2/user/videos/{video_id}` | señal indirecta |
| 6 DoS con «contactar al mecánico» | `POST /workshop/api/merchant/contact_mechanic` | señal indirecta |
| 7 BFLA: borrar el vídeo de otro | `DELETE /identity/api/v2/admin/videos/{video_id}` | señal indirecta |
| 8 Pedido gratis (cantidad negativa) | `POST /workshop/api/shop/orders` | no detectada |
| 9 Aumentar el saldo | `POST /workshop/api/shop/orders` | no detectada |
| 10 Propiedades internas del vídeo | `PUT /identity/api/v2/user/videos/{video_id}` | señal indirecta |
| 11 SSRF | `POST /workshop/api/merchant/contact_mechanic` | señal indirecta |
| 12 Inyección NoSQL en cupones | `POST /community/api/v2/coupon/validate-coupon` | señal indirecta |
| 13 Inyección SQL al canjear un cupón | `POST /workshop/api/shop/apply_coupon` | señal indirecta |
| 14 Endpoint sin autenticación | `GET /workshop/api/shop/return_qr_code` | señal indirecta |
| 15 Falsificar un JWT | `GET /identity/api/v2/user/dashboard` | no detectada |
| **Tasa de detección** | | **0 de 15 (0 %)** |

Las «señales indirectas» son débiles: casi todas son la regla 100001 de ZAP (tipo de contenido
inesperado, severidad baja) o un 4xx/5xx, y no bloquean el Gate 3.

Tres cosas que la tabla no enseña:

- **El reto 11 casi cuenta.** En `contact_mechanic`, ZAP envió `http://www.google.com/` como destino
  y el servidor devolvió la página de Google: es exactamente el reto 11. ZAP lo llamó *Remote File
  Inclusion* (CWE-98) y no SSRF (CWE-918), y por eso, según la regla fijada de antemano, no cuenta.
  Aceptando CWE-98 sería 1 de 15; no se ha cambiado la regla.
- **Nuclei encontró algo real que el proyecto no documenta:** `GET /.env` en `crapi-web` devuelve
  las variables de conexión a la base de datos, con tres plantillas de severidad alta
  (`codeigniter-env`, `laravel-env`, `generic-env`). No es falso positivo.
- **Las 12 alertas sin explicación** son esos tres `.env` de Nuclei y nueve de ZAP: el *Remote File
  Inclusion* del reto 11, *Cross-Domain Misconfiguration* en cinco rutas de la comunidad (CORS
  abierto, media), falta de CSP en dos y un *Path Traversal* en
  `PUT /identity/api/v2/user/videos/{video_id}` que parece un falso positivo (sin evidencia).

## Qué se aprende

1. **ZAP no probaba los parámetros de la ruta.** El valor por defecto de `scanner.injectable` es 35
   (consulta, cuerpo y un vector más) y no incluye la ruta de la URL (16). `GET /users/v1/{username}`
   nunca se atacaba, y por eso VAmPI daba 0 de 9. Con 51 la inyección SQL aparece. Todos los
   servicios generados tienen rutas `/{id}`: **hasta ahora el DAST no inyectaba en ellas**. La
   fase 11 ya usa 51. Ojo con el nombre de la opción: como `-config` es `scanner.injectable`;
   `scanner.targetParamsInjectable` es el de la API y ZAP lo ignora sin avisar (se comprobó
   leyendo el valor por API).
2. **Esa cobertura trae falsos positivos de inyección SQL** (3 en el modo seguro de VAmPI). Son
   alertas altas: en la fase 11 bloquean el Gate 3 y se tratan con las excepciones con caducidad.
3. **Los fallos de lógica y de autorización son invisibles para un DAST genérico.** De las 24
   vulnerabilidades documentadas, solo cuatro son del tipo que ZAP o Nuclei saben provocar
   (inyección SQL en VAmPI; SSRF, NoSQL y SQL en crAPI) y ZAP acertó una y vio otra con otro nombre.
   Las otras 20 (BOLA, BFLA, asignación masiva, enumeración, límite de peticiones, JWT débil,
   exposición de datos propios de la API) dependen de cómo debería comportarse *esa* API. Un «0
   alertas» del DAST no dice nada de eso, y el Gate 3 no debe leerse como «la autorización es
   correcta».
4. **ReDoS cuelga el objetivo.** Una sola expresión regular maliciosa dejó a VAmPI sin responder
   (un solo proceso); sin vigilante, el resto del escaneo se pierde en esperas y el reporte sale
   «limpio». El comando reinicia el objetivo si deja de responder y lo cuenta (una vez en modo
   vulnerable). ZAP y Nuclei no detectaron la denegación de servicio.
5. **Nuclei aporta poco sobre APIs propias** (0 coincidencias en VAmPI, salvo lo que ya estaba
   expuesto en crAPI): sus plantillas buscan CVE conocidas, configuraciones y exposiciones, no
   fallos de la lógica de una API a medida.

## Efecto en la fase 11 (sistema de citas médicas, 6 servicios)

Con el vector de la ruta, en local y con `--paralelo 2`, el DAST de los seis servicios tardó 37
minutos, lo mismo que sin él. Nuclei no encontró nada. ZAP dio las cuatro alertas de `citas` que ya
estaban exceptuadas y **una nueva en `gestion`**: `ZAP-6-5` (Path Traversal) en `POST
/api/gestion/sede`. No apareció ninguna inyección SQL en las rutas `/{id}` de los servicios.

La de `gestion` es el mismo falso positivo que las de `citas`: se reprodujo a mano (`201` la primera
vez, `409` por la clave única de `nombre`, y el valor con barra invertida se guarda como texto). El
responsable del proyecto aprobó el 29/12/2026 exceptuarla con caducidad, igual que las otras
(`dast/excepciones.yaml`, hasta el 28/1/2027). Que esté o no depende de ZAP, que no es
determinista.

## Qué cubre cada cosa hoy

Lo que el DAST no ve, hay que cubrirlo con pruebas propias del sistema generado. El pipeline ya
tiene algunas: el contrato de cada operación (fase 9, Schemathesis), el aislamiento de las bases
(`scripts/probar-aislamiento-bd.mjs`) y el límite de peticiones del gateway
(`scripts/probar-rate-limit.mjs`). En lo que se revisó para esta calibración no hay pruebas
automáticas de autorización por objeto (un usuario accediendo al recurso de otro) ni de asignación
masiva sobre los servicios generados: es el hueco que esta calibración deja a la vista.

## Límites de la medida

- Es una sola ejecución por configuración en una fecha; ZAP no es determinista (las alertas
  cambian entre ejecuciones, como pasó con las excepciones de `citas`).
- ZAP tiene un tope de 4 minutos de escaneo activo por servicio (el de la fase 11): una
  configuración más profunda encontraría más y tardaría más.
- La verdad de crAPI se apoya en el documento oficial de retos; en los retos 3, 5, 6, 7, 10, 11, 12
  y 13 la operación es una deducción del contrato (está anotado en el YAML).
- Los CWE que cuentan se fijaron antes de mirar. Cambiarlos cambia la tasa: por eso están en un
  archivo versionado y se pueden volver a aplicar con `--solo-evaluar`.

## Pruebas

`tests/test_calibracion.py` (la verdad, las alertas de cada herramienta, la evaluación y la tabla),
`tests/test_calibrar.py` (qué se le pide a ZAP y Nuclei, que el token no viaje en la línea de
comandos, que el objetivo siempre se baje, el vigilante, el reintento de arranque de ZAP y
`--solo-evaluar`) y `tests/test_calibracion_objetivos.py` (cómo se levantan VAmPI y crAPI). En
`tests/test_dast_sistema.py`, la prueba de que la fase 11 incluye el vector de la ruta.
