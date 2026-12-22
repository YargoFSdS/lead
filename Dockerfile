# syntax=docker/dockerfile:1
ARG INSTALL_DEV=false

FROM python:3.12-slim AS base

ARG INSTALL_DEV

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /app /data \
    && chown app:app /app /data

COPY --from=ghcr.io/astral-sh/uv:0.11.7 /uv /uvx /bin/

WORKDIR /app
USER app

COPY --chown=app:app pyproject.toml uv.lock ./
RUN if [ "$INSTALL_DEV" = "true" ]; then uv sync --frozen --no-install-project; \
    else uv sync --frozen --no-dev --no-install-project; fi

COPY --chown=app:app app/ ./app/
COPY --chown=app:app migrations/ ./migrations/
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app config/ ./config/
# tests/ só entra com INSTALL_DEV=true: montado só durante o RUN (BuildKit), sem camada própria em produção.
# Também entram só no dev: .env.example e docker/ (lidos por tests/unit/f0/test_settings.py e test_egress_rules.py).
RUN --mount=type=bind,source=tests,target=/mnt/tests \
    --mount=type=bind,source=docker,target=/mnt/docker \
    --mount=type=bind,source=.env.example,target=/mnt/env.example \
    if [ "$INSTALL_DEV" = "true" ]; then \
        cp -r /mnt/tests ./tests && cp -r /mnt/docker ./docker && cp /mnt/env.example ./.env.example; \
    fi

EXPOSE 8000

CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]

# Estágio final escolhido por INSTALL_DEV: a imagem de produção não herda o APP_ENV aberto do Settings.
FROM base AS final-true

FROM base AS final-false
ENV APP_ENV=production

FROM final-${INSTALL_DEV}
