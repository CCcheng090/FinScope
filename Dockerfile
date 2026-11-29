FROM node:22-alpine AS frontend-builder

WORKDIR /web

COPY web/package.json web/package-lock.json ./
RUN npm ci

COPY web ./
RUN npm run build

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FINSCOPE_STATIC_DIR=/app/web/dist

WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
COPY --from=frontend-builder /web/dist ./web/dist

RUN pip install . \
    && useradd --create-home --uid 10001 finscope \
    && mkdir -p /app/data \
    && chown -R finscope:finscope /app

USER finscope

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "finscope.api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
