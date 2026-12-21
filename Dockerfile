# syntax=docker/dockerfile:1
FROM python:3.12-slim

ARG INSTALL_DEV=false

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
RUN --mount=type=bind,source=tests,target=/mnt/tests \
    if [ "$INSTALL_DEV" = "true" ]; then cp -r /mnt/tests ./tests; fi

EXPOSE 8000

CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
