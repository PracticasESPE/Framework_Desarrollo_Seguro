# Sprint 4: prueba de las fases 1 a 4 con el documento 1 (26/11)

Documento: `evaluation/datasets/01_tienda_en_linea/requisitos.pdf` (tienda en línea).

## Fase 1: adquisición de requisitos

Comando: `framework requisitos clasificar evaluation/datasets/01_tienda_en_linea/requisitos.pdf`

- Requisitos: 31 (21 funcionales y 10 no funcionales).
- Unidades descartadas: 8.
- Uso del LLM: 11 llamadas a Groq, 0 desde caché, 35.963 tokens (21.476 de entrada y 14.487 de salida).
- Modelo: `salida/requisitos/requisitos-pdf.modelo_requisitos.json`.

## Fase 2: propuesta arquitectónica

Arquitectura de referencia para la fase 3: `salida/arquitectura/requisitos-pdf.arquitectura.json`, con 6 servicios: usuarios, catalogo, pedidos, pagos, notificaciones y auditoria.

Hay una segunda propuesta en `salida/arquitectura-jueves/`, con 7 servicios (añade `carrito`) y sin `LineaPedido`. No se usa, porque deja sin entidad el detalle de pedidos (RF-14) y la devolución de stock (RF-16).

## Fase 3: generación de los servicios

- Servicios generados en `services/` (versión anterior a la corrección de la plantilla, #223).
- Compilación con `tsc --noEmit`: correcta en los 5 servicios generados (ver `docs/sprints/sprint4-compilacion.md`).
- Trazabilidad requisito → componente → archivo en Neo4j: 6 servicios, 352 archivos y 26 requisitos enlazados (ver `docs/sprints/sprint4-trazabilidad.md`).
- Lógica de negocio con el LLM: pendiente de medir. El intento de medirla sobre una copia falló porque el servicio no tenía el punto de extensión de `Pago`.

## Fase 4: Security Gate 1

Comando local: `bash scripts/gate1-servicios.sh salida/servicios-gate1` y luego `framework gates servicios`.

- Los 5 servicios se regeneraron con la plantilla actual en `salida/servicios-gate1` (sin LLM) y se instalaron sus dependencias.
- Herramientas: sin errores de ejecución y sin hallazgos.
- Decisión de OPA: 5 de 5 servicios aprobados.
- Nota: `services/` (commit `7e43e64`) contiene la versión anterior, con 2 errores de ESLint en `src/seguridad/filtro-errores.ts`. Hay que regenerarlo antes de volver a correr el Gate 1 sobre el repositorio.

## Pendiente

- Documento 2 (gestión académica): no ejecutado.
- Medición de tokens de la fase 3, con una sola entidad.
