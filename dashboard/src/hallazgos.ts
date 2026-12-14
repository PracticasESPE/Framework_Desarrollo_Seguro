/** Cómo se nombran y se colorean los hallazgos en las fases que los muestran. */

export const NOMBRE_HERRAMIENTA = new Map([
  ['eslint', 'ESLint'],
  ['semgrep', 'Semgrep'],
  ['gitleaks', 'Gitleaks'],
  ['trivy-fs', 'Trivy (dependencias)'],
  ['trivy-config', 'Trivy (Dockerfile)'],
  ['hadolint', 'Hadolint'],
  ['generador', 'Pendiente de la fase 3'],
])

/** Las críticas y altas bloquean; las medias avisan; las bajas no destacan. */
export function claseSeveridad(severidad: string): string {
  if (severidad === 'critica' || severidad === 'alta') return 'estado--error'
  if (severidad === 'media') return 'estado--aviso'
  return ''
}
