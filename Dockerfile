FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS dashboard
WORKDIR /dashboard
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY dashboard/ ./
RUN npm run build

# ESLint y Spectral del framework, con las versiones de sus lockfiles (fases 4, 6 y 8).
# Con reintentos: con una red lenta npm termina a veces con «Exit handler never called». Lo ya
# descargado queda en la caché, así que el reintento sigue desde ahí.
FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS herramientas-node
WORKDIR /herramientas/eslint
COPY eslint/package.json eslint/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    for _ in 1 2 3 4; do \
      npm ci --ignore-scripts --no-audit --no-fund && exit 0; \
    done; exit 1
WORKDIR /herramientas/spectral
COPY spectral/package.json spectral/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    for _ in 1 2 3 4; do \
      npm ci --ignore-scripts --no-audit --no-fund && exit 0; \
    done; exit 1

# Herramientas de los Gates 1 y 2: el binario de la misma imagen que usan los scripts con Docker.
FROM ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f AS gitleaks
FROM aquasec/trivy:0.71.1@sha256:53570e6911c2361ebe7995228088cf83a6b9b73e7f3cdca44bd8f8f425e80fa7 AS trivy
FROM hadolint/hadolint:v2.15.1@sha256:32dac94127fd60b7b7e3fbfc65e1383b9b5e25c9bfd7b8536de7a539fe68a12d AS hadolint
FROM openpolicyagent/conftest:v0.70.1@sha256:82f23e0e1f3faf2f3798f4b1974676c1aed96b05c6656ec6820435c31867c532 AS conftest

FROM ghcr.io/astral-sh/uv:0.10.11@sha256:3472e43b4e738cf911c99d41bb34331280efad54c73b1def654a6227bb59b2b4 AS uv
FROM openpolicyagent/opa:1.23.0-static@sha256:5eda3af02ff7b2c5f12bbf893a5bdebfde3adb8d6338e7fcf1f37d90b819e88d AS opa

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
COPY --from=uv /uv /usr/local/bin/uv
COPY --from=opa /opa /usr/local/bin/opa
COPY --from=gitleaks /usr/bin/gitleaks /usr/local/bin/gitleaks
COPY --from=trivy /usr/local/bin/trivy /usr/local/bin/trivy
COPY --from=hadolint /bin/hadolint /usr/local/bin/hadolint
COPY --from=conftest /conftest /usr/local/bin/conftest
COPY --from=dashboard /usr/local/bin/node /usr/local/bin/node
COPY --from=dashboard /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
# DL3008: los paquetes de Debian se renuevan con la base (fijada por digest); fijar su versión
# rompería la compilación en cuanto Debian publique una corrección de seguridad.
# hadolint ignore=DL3008
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && apt-get update \
    && apt-get install -y --no-install-recommends git libgomp1 openssl \
         libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 framework

WORKDIR /app
# GATES_NATIVOS: los scripts de los Gates llaman a las herramientas de la imagen, sin Docker.
ENV PATH="/app/.venv/bin:${PATH}" \
    DIRECTORIO_DATOS=/app/datos \
    GATES_NATIVOS=1 \
    DIR_CACHE_TRIVY=/app/.cache/trivy \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy
# Semgrep va en su propio entorno: sus dependencias no se mezclan con las del motor.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv venv /opt/semgrep \
    && for intento in 1 2 3 4; do \
         UV_HTTP_TIMEOUT=300 uv pip install --python /opt/semgrep/bin/python --link-mode=copy \
           semgrep==1.172.0 && break; \
         [ "$intento" -lt 4 ] || exit 1; \
       done \
    && ln -s /opt/semgrep/bin/semgrep /usr/local/bin/semgrep
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project \
    && install -d -o framework -g framework /app/salida /app/datos /app/.cache
COPY orchestrator/ ./orchestrator/
COPY graph/ ./graph/
COPY knowledge_base/ ./knowledge_base/
COPY policies/ ./policies/
COPY templates/ ./templates/
COPY scripts/ ./scripts/
COPY semgrep_rules/ ./semgrep_rules/
COPY eslint/ ./eslint/
COPY spectral/ ./spectral/
COPY --from=herramientas-node /herramientas/eslint/node_modules ./eslint/node_modules
COPY --from=herramientas-node /herramientas/spectral/node_modules ./spectral/node_modules
COPY --from=dashboard /dashboard/dist ./dashboard/dist
RUN npm install -g opencode-ai@1.19.6 --no-audit --no-fund && npm cache clean --force

USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "orchestrator.cli", "api", "--host", "0.0.0.0", "--puerto", "8000"]
