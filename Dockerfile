FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS dashboard
WORKDIR /dashboard
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY dashboard/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.10.11@sha256:3472e43b4e738cf911c99d41bb34331280efad54c73b1def654a6227bb59b2b4 AS uv
FROM openpolicyagent/opa:1.23.0-static@sha256:5eda3af02ff7b2c5f12bbf893a5bdebfde3adb8d6338e7fcf1f37d90b819e88d AS opa

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
COPY --from=uv /uv /usr/local/bin/uv
COPY --from=opa /opa /usr/local/bin/opa
COPY --from=dashboard /usr/local/bin/node /usr/local/bin/node
COPY --from=dashboard /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
# DL3008: los paquetes de Debian se renuevan con la base (fijada por digest); fijar su versión
# rompería la compilación en cuanto Debian publique una corrección de seguridad.
# hadolint ignore=DL3008
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && apt-get update \
    && apt-get install -y --no-install-recommends git libgomp1 openssl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 framework

WORKDIR /app
ENV PATH="/app/.venv/bin:${PATH}" \
    DIRECTORIO_DATOS=/app/datos \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project \
    && install -d -o framework -g framework /app/salida /app/datos /app/.cache
COPY orchestrator/ ./orchestrator/
COPY graph/ ./graph/
COPY knowledge_base/ ./knowledge_base/
COPY policies/ ./policies/
COPY templates/ ./templates/
COPY --from=dashboard /dashboard/dist ./dashboard/dist
RUN npm install -g opencode-ai@1.19.6 --no-audit --no-fund && npm cache clean --force

USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "orchestrator.cli", "api", "--host", "0.0.0.0", "--puerto", "8000"]
