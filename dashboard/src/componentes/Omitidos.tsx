/** Los servicios incompletos que el sistema integrado deja fuera; nada si entraron todos. */
export function Omitidos({ servicios }: { servicios: string[] }) {
  if (servicios.length === 0) return null
  return (
    <p className="aviso">
      Quedan fuera por estar incompletos: {servicios.join(', ')}. Reanuda la fase 3 y vuelve a
      integrar para incluirlos.
    </p>
  )
}
