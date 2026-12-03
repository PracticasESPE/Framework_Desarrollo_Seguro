const FECHA = new Intl.DateTimeFormat('es-EC', { dateStyle: 'medium', timeStyle: 'short' })

/** Fecha y hora locales de un instante que el motor guarda en UTC (ISO 8601). */
export function formatearFecha(iso: string): string {
  return FECHA.format(new Date(iso))
}
