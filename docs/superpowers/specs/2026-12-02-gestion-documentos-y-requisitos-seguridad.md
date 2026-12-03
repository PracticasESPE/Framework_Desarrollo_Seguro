# Gestión de documentos, recuperación al recargar y requisitos de seguridad

Fecha: 02/12/2026 · Responsable: Abner · Continúa el rediseño del dashboard del mismo día (#246)

## Intención y por qué
- **Cambiar el nombre** de un documento: el nombre original suele ser poco claro («requisitos-escritos.md» se repite).
- **Borrar** un documento con todo lo que generó: cada fase 3 deja una carpeta nueva (unos 6–7 MB) y
  las anteriores se acumulan sin uso.
- **Recargar sin perder el proceso.** Una ejecución recién lanzada no decía qué fase era hasta su primer evento, y al recargar justo entonces el dashboard la seguía como fase 1.
- **Separar los requisitos de seguridad** de los no funcionales en la fase 1. Antes, el prompt metía la «seguridad transversal» entre los no funcionales.

## Decisiones

### 1. Cambiar el nombre: solo la ficha
`PATCH /documentos/{id}` reescribe el nombre en `documentos/<id>.json` de forma atómica (archivo
temporal y `os.replace`). Los archivos conservan el nombre que generó el servidor (CWE-22).

- El nombre nuevo se limpia igual que al cargar (`nombre_visible`).
- La extensión no puede cambiar, porque de ella sale el formato.
- Los resultados ya guardados conservan el nombre con el que se generaron.

### 2. Borrar: mover a una papelera y después vaciarla
`DELETE /documentos/{id}` y `DELETE /documentos/{id}/generaciones-anteriores` (`orchestrator/limpieza.py`).

**Qué se borra y qué se conserva:**
- Lo del documento se localiza por su id: `documentos/<id>.*`, `requisitos/<id>.*`, `arquitectura/<id>.*` y `servicios/<id>-<fecha>/`.
- Lo compartido no se toca: `servicios/.dependencias/` y los resultados globales del último Gate 1.
- **La trazabilidad en Neo4j se conserva**, por decisión de Abner. Es la evidencia de seguridad del proyecto, y sus nodos van por el SHA-256 del contenido, que puede compartir otro documento con el mismo archivo.

**Cómo se borra:**
- Todo se mueve primero a `salida/.papelera/<uuid>.pendiente/`. Mover es atómico en el mismo disco.
- Cuando todo se movió, la carpeta pasa a llamarse `<uuid>` y se vacía la papelera. El vaciado nunca toca las carpetas `.pendiente`: un borrado en curso, o uno que el proceso dejó a medias al morir.
- Si algo no se puede mover (un archivo abierto en otro programa), se devuelve lo ya movido y la API responde 409. Así no queda un documento a medias.
- Si además algo no puede volver a su sitio, no se borra: queda en `.papelera/<uuid>.pendiente` y el 409 lo dice. Antes se borraba igual (lo vieron las revisiones de seguridad y de concurrencia).
- El 409 solo dice «ciérralo si está abierto» cuando es un permiso denegado. Cualquier otro error se registra en el log y el mensaje no da una causa falsa.
- Lo que no se pudo vaciar de la papelera se reintenta en el siguiente borrado.
- El borrado no sigue enlaces: del `node_modules` de cada servicio (junction en Windows, symlink en Linux) se quita el enlace, nunca lo que hay detrás. Lo comprueba `tests/test_gestion_documentos.py` con una junction real.

**Cuándo se rechaza:**
- `RegistroEjecuciones.sin_ejecutar` rechaza el borrado si el motor está procesando ese documento.
- Mientras se mueven los archivos, el documento queda reservado: `POST /ejecuciones` responde 409 («Se está borrando este documento»). El candado del registro solo se toma para reservar y liberar, así que el resto del motor (listar, consultar o cancelar otras ejecuciones) no espera a que termine el borrado.
- Los dos borrados toman `candado_documentos` y comprueban dentro que el documento existe: un segundo DELETE simultáneo da 404, no «0 B liberados».
- Al borrar el documento, el motor olvida sus ejecuciones terminadas.
- Mientras tanto, la lista de documentos y el cálculo del espacio toleran que algo desaparezca.

**Generaciones anteriores** son todas las carpetas de la fase 3 menos la última que terminó, que es la que usan el estado, el Gate 1 y la reanudación. Si ninguna terminó, no hay una última que conservar y no se ofrece borrar ninguna.

**Peticiones desde otra web (DNS rebinding).** La API no tiene autenticación y borrar es irreversible. Una web ajena cuyo dominio pasa a resolver a 127.0.0.1 es, para el navegador, el mismo origen. Por eso POST, PUT, PATCH y DELETE con cabecera `Origin` solo se aceptan si viene de:
- `localhost`, `*.localhost`, `127.0.0.1` o `::1`;
- la misma IP literal con la que se llamó, para quien use `--host 0.0.0.0`.

Sin `Origin` (la CLI, curl) se aceptan. Los GET siguen igual que antes: una lista de hosts permitidos los cubriría también, pero rompería `--host` y todos los clientes de prueba. Queda pendiente.

**Alternativas descartadas:**
- **Borrar directamente con `shutil.rmtree`:** si falla a medias deja el documento roto, y en versiones antiguas de Python podía entrar en las junction.
- **Borrado lógico (marcar como borrado):** no libera espacio, que es lo que se pedía.

### 3. Recuperar al recargar: la ejecución sabe qué fase se pidió
`Ejecucion.fase` se fija al crearla y se devuelve en `GET /ejecuciones`.

- El estado del documento usa `fase_actual or fase` para marcar la fase en curso.
- El dashboard (`ejecucionARecuperar`) sigue la fase pedida.
- Lo que no se puede recuperar es una ejecución interrumpida por reiniciar la API: el hilo muere con el proceso. Lo ya hecho sigue en disco y la página del documento lo muestra.

### 4. Requisitos de seguridad: un tercer tipo, `seguridad` (RS-NN)

**El modelo:**
- `TipoRequisito` pasa a ser `funcional | no_funcional | seguridad` y el esquema sube a la versión 1.1.
- Los modelos 1.0 se siguen leyendo sin reprocesar. El dashboard avisa de que, en esos, la seguridad está entre los no funcionales.
- El patrón de id (`RF|RNF|RS`) queda en un solo sitio, `IdRequisito` de `orchestrator/ingest/requisito.py`, que usan la arquitectura y los prompts de la fase 3. Antes había cuatro copias, y olvidar una habría roto las fases 2 o 3.

**El prompt de clasificación:**
- `seguridad` es una cualidad o restricción de seguridad que no es una función: cómo se guardan las contraseñas, el cifrado, la caducidad de las sesiones, el límite de peticiones, la auditoría o la protección de datos personales.
- Lo que hace un usuario sigue siendo funcional aunque tenga que ver con la seguridad: iniciar sesión, o lo que puede hacer cada perfil.

**La evaluación:**
- Las referencias del dataset se escribieron con dos tipos y no se tocan.
- `evaluation/fase1/evaluar.py` cuenta `seguridad` como acierto donde la referencia dice `no_funcional`.
- Un funcional clasificado como de seguridad sigue contando como error.

**Alternativa descartada:** deducir los requisitos de seguridad de las etiquetas, sin cambiar el modelo. Un requisito funcional como «el cliente inicia sesión» lleva la etiqueta `autenticacion` y se contaría dos veces. Además, no es lo que se pidió: un tipo más junto a los otros dos.

## Consecuencias
- Hay que volver a procesar un documento (fase 1) para ver sus requisitos de seguridad aparte. La caché del LLM no sirve, porque el prompt cambió: gasta llamadas.
- **Pendiente de medir con el LLM real:** si clasifica como de seguridad algún requisito funcional de los datasets, el acierto de tipo de la fase 1 bajaría.
- Borrar no se puede deshacer. El dashboard lo confirma en su sitio y dice qué se borra.
- En Neo4j quedan el nombre del documento y el texto de sus requisitos. Si un cliente pide borrar sus datos, hace falta una purga aparte (pendiente; no se pidió).
