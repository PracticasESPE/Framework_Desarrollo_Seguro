#!/usr/bin/env bash
# Security Gate 2: contrato OpenAPI (Spectral) y Docker Compose (Conftest).
#
# Uso: bash scripts/gate2.sh                      servicio de referencia y docker-compose.yml
#      bash scripts/gate2.sh <carpeta del sistema>  sistema generado: el contrato de cada servicio
#                                                   y el Compose de la fase 7 de esa carpeta
#
#   1. Genera el contrato OpenAPI a partir del código (sin base de datos).
#   2. Autoprueba las reglas propias de Spectral con los ejemplos bueno/malo de spectral/pruebas.
#   3. Analiza el contrato con las reglas OWASP API Top 10 y deja un informe SARIF.
#   4. Conftest: prueba las políticas Rego de policies/integracion y las aplica al Docker Compose.
# Requiere Spectral instalado (npm ci --prefix spectral) y Docker. El servicio de referencia debe
# estar compilado; los del sistema generado se instalan y compilan aquí.
set +e
# La carpeta del sistema se resuelve desde donde se llamó, antes de ir a la raíz del repositorio.
PEDIDO=${1//\\//}
SISTEMA_ABS=""
if [ -n "$PEDIDO" ]; then SISTEMA_ABS=$(cd "$PEDIDO" 2>/dev/null && pwd -P); fi
# En la imagen del motor no hay .git: la raíz es la carpeta que contiene a scripts/.
cd "$(git rev-parse --show-toplevel 2>/dev/null || (cd "$(dirname "$0")/.." && pwd))" || exit 2
RAIZ=$PWD
# Docker necesita la ruta nativa en Git Bash de Windows, y que no convierta las del contenedor.
if command -v cygpath >/dev/null 2>&1; then RAIZ=$(cygpath -m "$RAIZ"); fi
SISTEMA=""

SVC=services/usuarios
SPEC=${SPEC:-salida/openapi/usuarios.json}
INFORME=salida/openapi/spectral.json
SARIF=salida/security/sarif
SPECTRAL=spectral/node_modules/.bin/spectral
REGLAS=spectral/.spectral.yaml
COMPOSE=(docker-compose.yml)
POLITICAS=policies/integracion
TITULO="Security Gate 2 (inicial)"
CONFTEST_TXT=""
if [ -n "$PEDIDO" ]; then
  # El sistema generado deja sus resultados aparte de los del servicio de referencia.
  TITULO="Security Gate 2 sobre el sistema generado"
  CONTRATOS=salida/openapi/sistema
  INFORME=salida/openapi/sistema-spectral.json
  SARIF=salida/security/sarif/sistema
  CONFTEST_TXT=salida/security/conftest-sistema.txt
  # Antes de cualquier salida: un resultado anterior no puede pasar por el de esta ejecución.
  rm -f "$CONTRATOS"/*.json "$INFORME" "$SARIF/spectral.sarif" "$SARIF/conftest.sarif" \
    "$CONFTEST_TXT" salida/gates/sistema/gate2.json
  # Docker solo monta el repositorio: la carpeta tiene que estar dentro.
  case "$SISTEMA_ABS" in
    "$(pwd -P)"/*) SISTEMA=${SISTEMA_ABS#"$(pwd -P)"/} ;;
    *) echo "::error::$PEDIDO no es una carpeta dentro del repositorio"; exit 2 ;;
  esac
  COMPOSE=("$SISTEMA/docker-compose.yml")
  if [ ! -f "${COMPOSE[0]}" ]; then
    echo "::error::No existe ${COMPOSE[0]}: genera antes el sistema y su integración (fases 3 y 7)"
    exit 2
  fi
  # `docker compose up` también cargaría estos archivos, y Conftest no los revisa.
  for extra in compose.yaml compose.yml docker-compose.yaml docker-compose.override.yml \
    docker-compose.override.yaml compose.override.yml compose.override.yaml; do
    if [ -e "$SISTEMA/$extra" ]; then
      echo "::error::Sobra $SISTEMA/$extra: Compose arrancaría algo distinto de lo revisado"
      exit 2
    fi
  done
  # Del .env no se muestra nada: solo se mira si cambia qué archivos carga Compose.
  # Vale cualquier línea que no sea comentario (con «export», BOM o en minúsculas).
  CAMBIA_ARCHIVOS='^[^#]*COMPOSE_(FILE|ENV_FILES)[[:space:]]*[=:]'
  if grep -qsiE "$CAMBIA_ARCHIVOS" "$SISTEMA/.env"; then
    echo "::error::$SISTEMA/.env define COMPOSE_FILE o COMPOSE_ENV_FILES: quítalo para pasar el gate"
    exit 2
  fi
fi
CONFTEST_IMG=openpolicyagent/conftest:v0.70.1
PAUSA=${PAUSA:-15}
FALLOS=0
FILAS=()

mkdir -p "$SARIF" "$(dirname "$SPEC")"

if [ ! -x "$SPECTRAL" ]; then
  echo "::error::Spectral no está instalado. Ejecuta antes: npm ci --ignore-scripts --prefix spectral"
  exit 2
fi

# registrar "Nombre" CODIGO_DE_SALIDA CODIGO_DE_HALLAZGOS
#   0 = OK; CODIGO_DE_HALLAZGOS = la herramienta funcionó y encontró problemas; otro = error.
registrar() {
  local estado
  if [ "$2" -eq 0 ]; then
    estado="OK"
  elif [ "$2" -eq "$3" ]; then
    estado="HALLAZGOS"
    FALLOS=$((FALLOS+1))
  else
    estado="ERROR DE LA HERRAMIENTA (codigo $2)"
    FALLOS=$((FALLOS+1))
  fi
  FILAS+=("| $1 | $estado |")
}

# Códigos de las reglas propias (fw-*) que activa un documento, ordenados y sin repetir.
reglas_propias() {
  "$SPECTRAL" lint "$1" --ruleset "$REGLAS" -f json --quiet 2>/dev/null \
    | node -e "let s='';process.stdin.on('data',d=>s+=d).on('end',()=>{const r=JSON.parse(s||'[]');console.log([...new Set(r.map(x=>String(x.code)).filter(c=>c.startsWith('fw-')))].sort().join(' '))})"
}

# Con GATES_NATIVOS=1 (la imagen del motor) Conftest está instalado; si no, corre con Docker.
conftest() {
  if [ -n "${GATES_NATIVOS:-}" ]; then command conftest "$@"; return; fi
  MSYS_NO_PATHCONV=1 docker run --rm -v "$RAIZ:/project" -w /project "$CONFTEST_IMG" "$@"
}

# El código generado se ejecuta aquí, así que no hereda el entorno de la terminal (claves,
# contraseñas, cadenas de conexión): solo lo que Node necesita. Son las mismas listas que usa la
# fase 3 (orchestrator/generation/logica.py); lo comprueba tests/test_gate2_sistema.py.
VARIABLES_PERMITIDAS="
  PATH PATHEXT SYSTEMROOT WINDIR COMSPEC OS NUMBER_OF_PROCESSORS PROCESSOR_ARCHITECTURE
  PROGRAMFILES PROGRAMFILES(X86) PROGRAMW6432 PROGRAMDATA COMMONPROGRAMFILES ALLUSERSPROFILE
  TEMP TMP TMPDIR HOME USERPROFILE HOMEDRIVE HOMEPATH APPDATA LOCALAPPDATA USER USERNAME
  LANG LANGUAGE TERM CI TZ SSL_CERT_FILE SSL_CERT_DIR NODE_EXTRA_CA_CERTS
  HTTP_PROXY HTTPS_PROXY NO_PROXY ALL_PROXY"
PREFIJOS_PERMITIDOS="LC_ NPM_CONFIG_ PRISMA_"
PARECE_SECRETO="TOKEN SECRET PASSWORD AUTH _KEY CREDENTIAL"

variable_permitida() {
  local nombre=${1^^} marca prefijo
  for marca in $PARECE_SECRETO; do
    [[ $nombre == *"$marca"* ]] && return 1
  done
  for prefijo in $PREFIJOS_PERMITIDOS; do
    [[ $nombre == "$prefijo"* ]] && return 0
  done
  [[ " ${VARIABLES_PERMITIDAS//$'\n'/ } " == *" $nombre "* ]]
}

# sin_secretos COMANDO...: lo ejecuta solo con las variables permitidas y una base ficticia.
sin_secretos() {
  local par limpio=()
  while IFS= read -r -d '' par; do
    variable_permitida "${par%%=*}" && limpio+=("$par")
  done < <(env -0)
  env -i "${limpio[@]}" DATABASE_URL=postgresql://compilar:compilar@localhost:5432/compilar "$@"
}

# Contrato OpenAPI de un servicio generado: dependencias del lock, cliente de Prisma, compilación.
contrato_de_servicio() {
  local dir=$1 destino=$2
  (
    cd "$dir" || exit 1
    if [ ! -f node_modules/.package-lock.json ]; then  # npm lo escribe al terminar
      sin_secretos npm ci --ignore-scripts --no-audit --no-fund >/dev/null || exit 1
    fi
    sin_secretos npm run --silent prisma:generate >/dev/null || exit 1
    sin_secretos npm run --silent build || exit 1
    sin_secretos npm run --silent openapi -- "$destino" >/dev/null
  )
}

# Los servicios que entran en el Compose: los completos de sistema.json, la misma lista que exige
# la decisión de OPA. El nombre forma rutas, así que se valida.
servicios_completos() {
  node -e "
    const resumen = JSON.parse(require('node:fs').readFileSync(process.argv[1], 'utf-8'));
    for (const s of resumen.servicios.filter((s) => s.completo)) {
      if (!/^[a-z][a-z0-9_]*$/.test(s.servicio)) process.exit(1);
      console.log(s.servicio);
    }" "$1"
}

echo "=== 1/4 Generar los contratos OpenAPI ==="
ESPECIFICACIONES=()
if [ -z "$SISTEMA" ]; then
  ( cd "$SVC" && node dist/openapi/generar-openapi.js "$OLDPWD/$SPEC" )
  registrar "Generar el contrato OpenAPI" $? 99
  if [ -s "$SPEC" ]; then ESPECIFICACIONES=("$SPEC"); fi
else
  mkdir -p "$CONTRATOS"
  if ! SERVICIOS=$(servicios_completos "$SISTEMA/sistema.json") || [ -z "$SERVICIOS" ]; then
    echo "::error::No hay servicios completos legibles en $SISTEMA/sistema.json"
    registrar "Leer los servicios de sistema.json" 2 99
  fi
  for servicio in $SERVICIOS; do
    echo "--- $servicio ---"
    contrato_de_servicio "$SISTEMA/$servicio" "$PWD/$CONTRATOS/$servicio.json"
    codigo=$?
    # Si el comando falló, lo que haya escrito no cuenta como contrato.
    if [ "$codigo" -ne 0 ]; then rm -f "$CONTRATOS/$servicio.json"; fi
    registrar "Generar el contrato OpenAPI de $servicio" "$codigo" 99
    if [ -s "$CONTRATOS/$servicio.json" ]; then
      ESPECIFICACIONES+=("$CONTRATOS/$servicio.json")
    fi
  done
fi

echo "=== 2/4 Autoprueba de las reglas propias (spectral/pruebas) ==="
ESPERADO="fw-respuesta-sin-campos-sensibles fw-ruta-con-prefijo-api fw-sin-secretos-en-query fw-version-semantica"
MALO=$(reglas_propias spectral/pruebas/malo.json)
BUENO=$(reglas_propias spectral/pruebas/bueno.json)
echo "malo.json activa : ${MALO:-ninguna}"
echo "bueno.json activa: ${BUENO:-ninguna}"
if [ "$MALO" = "$ESPERADO" ] && [ -z "$BUENO" ]; then
  registrar "Autoprueba de las reglas propias" 0 1
else
  echo "::error::Las reglas propias no detectan lo esperado. Esperado en malo.json: $ESPERADO"
  registrar "Autoprueba de las reglas propias" 1 1
fi

echo "=== 3/4 Spectral: reglas OWASP API Top 10 sobre los contratos ==="
if [ "${#ESPECIFICACIONES[@]}" -gt 0 ]; then
  "$SPECTRAL" lint "${ESPECIFICACIONES[@]}" --ruleset "$REGLAS" -f stylish -f json --output.json "$INFORME"
  registrar "Spectral (OWASP API Top 10 y reglas propias)" $? 1
  if ! node spectral/convertir-a-sarif.mjs "$INFORME" "$SARIF/spectral.sarif"; then
    echo "::error::No se pudo generar spectral.sarif"
    FALLOS=$((FALLOS+1))
  fi
else
  echo "::error::No hay ningún contrato OpenAPI que analizar"
  registrar "Spectral (OWASP API Top 10 y reglas propias)" 2 1
fi

echo "=== 4/4 Conftest: políticas de Docker Compose ($POLITICAS) ==="
for intento in 1 2 3; do
  if [ -n "${GATES_NATIVOS:-}" ]; then break; fi
  docker pull --quiet "$CONFTEST_IMG" >/dev/null && break
  if [ "$intento" -lt 3 ]; then
    echo "::warning::Reintento $intento de 2 al descargar $CONFTEST_IMG"
    sleep "$PAUSA"
  fi
done
echo "--- Pruebas de las políticas (conftest verify) ---"
conftest verify --policy "$POLITICAS"
registrar "Conftest: pruebas de las políticas" $? 1
echo "--- Análisis de ${COMPOSE[*]} (conftest test) ---"
conftest test "${COMPOSE[@]}" --policy "$POLITICAS" --namespace integracion.compose --no-color 2>&1 \
  | tee "${CONFTEST_TXT:-/dev/null}"
registrar "Conftest (Docker Compose)" "${PIPESTATUS[0]}" 1
conftest test "${COMPOSE[@]}" --policy "$POLITICAS" --namespace integracion.compose \
  --output sarif --no-fail > "$SARIF/conftest.sarif" 2>/dev/null \
  || echo "::warning::No se pudo generar conftest.sarif"

# Los SARIF vacíos (herramienta caída) se eliminan: GitHub los rechaza.
find "$SARIF" -type f -empty -delete

{
  echo "## $TITULO"
  echo
  echo "| Comprobación | Resultado |"
  echo "|---|---|"
  printf '%s\n' "${FILAS[@]}"
  echo
  if [ "$FALLOS" -eq 0 ]; then echo "**Gate 2 aprobado**"; else echo "**Gate 2 con $FALLOS fallo(s)**"; fi
} | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"

echo "=== Resultado del Gate 2: $FALLOS comprobación(es) con hallazgos o errores ==="
[ "$FALLOS" -eq 0 ]
