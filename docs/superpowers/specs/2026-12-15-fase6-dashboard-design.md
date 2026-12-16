# Fase 6 en el dashboard: la IA propone y una persona aprueba

## Para qué

Después de priorizar los hallazgos (fase 5), el dashboard se quedaba sin paso siguiente. La fase 6
propone cómo corregirlos y deja que una persona decida qué se aplica.

## Alternativas

- **A. Conectar la máquina que ya existe.** Elige el control por el CWE; en los dos documentos
  generados hasta hoy, ningún hallazgo tiene CWE (0 de 33 y 0 de 18), así que no corregiría nada.
- **B. Proponer, comprobar en una copia y aplicar solo con aprobación.** Es la elegida.
- **C. Aplicar sola y repetir el Gate 1 hasta aprobar.** Gasta más cuota, tarda más y cambia el
  código sin que nadie lo lea.

## Cómo funciona

1. Parte de `refinamiento.json` (fase 5). Agrupa los hallazgos por entidad: una propuesta por
   archivo `<servicio>/src/<entidad>.service.ts`, hasta 10 por ejecución.
2. Por cada entidad, el LLM recibe el archivo, el esquema de Prisma y sus hallazgos, y devuelve el
   cuerpo de los tres métodos del punto de extensión, el único sitio que escribe la IA.
3. La respuesta pasa el mismo análisis de código que en la fase 3 y se inserta en una copia
   temporal del servicio. Solo se ofrece si allí compila, pasan las pruebas de `src/`, desaparecen
   los avisos de ESLint que se querían corregir y no aparecen errores nuevos. Dos intentos.
4. Lo que no pasa, y lo que está fuera del punto de extensión, queda para revisión manual con su
   motivo.
5. El resultado se guarda en `correcciones.json`, junto a los servicios.
6. En el dashboard, cada propuesta se ve con su diff y los botones **Aplicar** y **Descartar**.

## Reglas

- Nada cambia el código sin un clic.
- Se aplica solo si el archivo sigue igual que cuando se comprobó (huella SHA-256), y nunca
  mientras el motor procesa ese documento.
- Aplicar invalida el Gate 1 (y con él la fase 5) y el Gate 2, antes de escribir el código. La
  integración no cambia.
- La fase 7 no depende de la 6: se puede seguir sin corregir nada.

## Fuera de alcance

- Repetir el Gate 1 automáticamente, registrar iteraciones en Neo4j y avisar por Telegram.
- Corregir hallazgos fuera del punto de extensión (plantilla, Dockerfile, dependencias).
- Deshacer una corrección aplicada desde el dashboard.
