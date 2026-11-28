interface Props {
  nombreDocumento: string
  /** Servicios que dejó la fase 3, para que la persona sepa cuánto va a tardar. */
  servicios: number
  /** Hay una ejecución en curso: el motor procesa una a la vez. */
  ocupado?: boolean
  /** El Gate 1 ya se lanzó y no terminó bien: el botón pasa a ser un reintento. */
  reintento?: boolean
  /** Motivo por el que no se pudo lanzar la fase 4. */
  error?: string
  onContinuar: () => void
}

/**
 * Punto de control entre las fases 3 y 4. El Gate 1 no usa el LLM, pero necesita Docker y tarda
 * unos 2 minutos por servicio, así que no arranca solo: la persona decide cuándo pasarlo.
 */
export function ContinuarFase4({
  nombreDocumento,
  servicios,
  ocupado = false,
  reintento = false,
  error,
  onContinuar,
}: Props) {
  const minutos = servicios * 2
  return (
    <section className="tarjeta tarjeta--paso" aria-labelledby="titulo-continuar-fase4">
      <h2 id="titulo-continuar-fase4">Siguiente paso: fase 4</h2>
      <p className="tarjeta__intro">
        Revisa con el Gate 1 el código que generó la fase 3 para <strong>{nombreDocumento}</strong>:{' '}
        {servicios === 1 ? 'su servicio' : `sus ${servicios} servicios`}, uno por uno. OPA decide si
        cada servicio pasa o se rechaza.
      </p>
      <ul className="pasos">
        <li>
          Se analiza cada servicio con tsc, ESLint con reglas de seguridad, Semgrep, Gitleaks
          (secretos), Trivy (dependencias y Dockerfile) y Hadolint.
        </li>
        <li>No usa el LLM, así que no gasta cuota.</li>
        <li>
          Necesita Docker en marcha y tarda unos 2 minutos por servicio: calcula {minutos} minutos
          para este documento.
        </li>
      </ul>
      {error && (
        <p className="aviso aviso--error" role="alert">
          {error}
        </p>
      )}
      <button type="button" className="boton" disabled={ocupado} onClick={onContinuar}>
        {reintento ? 'Volver a intentar el Gate 1' : 'Pasar el Gate 1'}
      </button>
    </section>
  )
}
