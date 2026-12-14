const FECHA = new Intl.DateTimeFormat('es-EC', { dateStyle: 'medium', timeStyle: 'short' })

/** Fecha y hora locales de un instante que el motor guarda en UTC (ISO 8601). */
export function formatearFecha(iso: string): string {
  return FECHA.format(new Date(iso))
}

/** Cuánto tardó una fase: en segundos si fue corta, en minutos si no. */
export function formatearDuracion(segundos: number): string {
  if (segundos < 90) return `${Math.round(segundos)} s`
  return `${Math.round(segundos / 60)} min`
}
