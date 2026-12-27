# Fase 5: entrada del refinamiento (Gate 1 y lo pendiente de la fase 3)

Fecha: 04/12/2026 · Responsable: Abner · Prepara el refinamiento de Marcelo
(`orchestrator/refinement`: identificar, priorizar y la máquina de estados)

## Intención y por qué

El refinamiento ya sabía identificar y priorizar una lista de `Hallazgo`, pero nadie se la
daba: no leía el resultado del Gate 1 de los servicios generados (fase 4) y no tenía comando ni
lugar en la API. Además, lo que el LLM no pudo implementar en la fase 3 (`pendientes`, también
como `// Pendiente:` en el código) solo se mostraba y se perdía: son reglas del documento que el
servicio todavía no cumple, y es justo lo que el refinamiento tiene que completar.

Esta actividad conecta la entrada para que, cuando se añadan las fases 5 y 6 al dashboard, solo
falte el trabajo de la ejecución y su panel.

## Diseño

**Dos orígenes, un modelo** (`orchestrator/refinement/entrada.py`), sobre la carpeta de la
fase 3 que ya pasó el Gate 1:

| Origen | De dónde | Cómo entra |
|---|---|---|
| `gate1` | `<carpeta>/gate1.json` (fase 4) | Cada hallazgo de cada herramienta de cada servicio, con su severidad, su CWE y su huella |
| `pendientes` | `<carpeta>/sistema.json` (fase 3) | Un hallazgo por pendiente: herramienta `generador`, regla `logica-pendiente`, severidad media, sin CWE, en `<servicio>/src/<entidad>.service.ts` |

- `gate1.json` guardaba los hallazgos sin CWE ni huella. `HallazgoServicio`
  (`orchestrator/gates/revision.py`) los guarda ahora; los campos son opcionales, así que un
  `gate1.json` anterior se sigue leyendo (sin CWE, y la huella se calcula).
- Las rutas quedan relativas a la carpeta de los servicios (`citas/src/...`) en los dos orígenes.
- La huella lleva el servicio: la misma regla con el mismo código en dos servicios son dos
  hallazgos, que se corrigen por separado.
- Los pendientes van como severidad media: no se puede saber su gravedad sin leerlos, y quedan
  por debajo de lo que el Gate 1 marcó como crítico o alto. «sin-cwe» deja la debilidad para una
  persona o para la fase 6.

**Resultado:** `refinar_carpeta` pasa la entrada por la máquina de estados (identificar →
priorizar → listo) y guarda `<carpeta>/refinamiento.json` con el estado, el resumen de la entrada
(servicios y cuántos hallazgos de cada origen) y la lista priorizada. Es el mismo patrón que
`gate1.json`, para que la API y el dashboard lo lean igual.

**CLI:** `framework refinamiento identificar <carpeta>` (con el entorno virtual:
`.venv\Scripts\python.exe -m orchestrator.cli refinamiento identificar <carpeta>`).

## Fuera de alcance

- La fase 6 (elegir el control y refinar el código con el LLM).
- La ejecución en la API y el panel del dashboard.
- Cambiar el orden de `priorizar`: hoy «sin-cwe» cuenta como una debilidad, igual que un CWE real,
  así que a igual severidad un hallazgo con CWE no queda por delante de uno sin CWE.

## Verificación

- `tests/test_refinamiento_entrada.py`:
  - los dos orígenes, con rutas, huellas estables y una huella distinta por servicio;
  - un `gate1.json` antiguo se sigue leyendo, y `revisar_servicios` guarda el CWE;
  - los errores cuando falta la fase 3 o la 4;
  - el archivo guardado y el CLI.
- Con datos reales (los SARIF del Gate 1 de `eval-03_citas_medicas`, en una copia), salieron
  56 hallazgos en 6 servicios: 8 del Gate 1 y 48 pendientes, priorizados y guardados.
