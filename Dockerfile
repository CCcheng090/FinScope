FROM node:22-alpine AS frontend-builder

WORKDIR /web

COPY web/package.json web/package-lock.json ./
RUN npm ci

COPY web ./
RUN npm run build

FROM nginx:1.27-alpine AS web-nginx

COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=frontend-builder /web/dist /usr/share/nginx/html

EXPOSE 80

FROM python:3.11-slim AS app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FINSCOPE_STATIC_DIR=/app/web/dist

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml alembic.ini ./
COPY alembic ./alembic
COPY scripts ./scripts
COPY src ./src
COPY --from=frontend-builder /web/dist ./web/dist

RUN pip install . \
    && useradd --create-home --uid 10001 finscope \
    && mkdir -p /app/data \
    && chown -R finscope:finscope /app

USER finscope

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "finscope.api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
