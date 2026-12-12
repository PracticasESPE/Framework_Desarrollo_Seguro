FROM node:22-bookworm-slim AS dashboard
WORKDIR /dashboard
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY dashboard/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.10.11 AS uv
FROM openpolicyagent/opa:1.23.0-static AS opa

FROM python:3.12-slim-bookworm
COPY --from=uv /uv /usr/local/bin/uv
COPY --from=opa /opa /usr/local/bin/opa
COPY --from=dashboard /usr/local/bin/node /usr/local/bin/node
COPY --from=dashboard /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && apt-get update \
    && apt-get install -y --no-install-recommends git libgomp1 openssl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 framework

WORKDIR /app
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project \
    && install -d -o framework -g framework /app/salida /app/.cache
COPY orchestrator/ ./orchestrator/
COPY graph/ ./graph/
COPY knowledge_base/ ./knowledge_base/
COPY policies/ ./policies/
COPY templates/ ./templates/
COPY --from=dashboard /dashboard/dist ./dashboard/dist
RUN npm install -g opencode-ai@1.19.6 --no-audit --no-fund && npm cache clean --force

USER framework
EXPOSE 8000
CMD ["python", "-m", "orchestrator.cli", "api", "--host", "0.0.0.0", "--puerto", "8000"]
