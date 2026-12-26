FROM ghcr.io/astral-sh/uv:0.10.3 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY apps/backend/pyproject.toml apps/backend/pyproject.toml
RUN uv sync --frozen --no-dev --package twiggy-genie-backend
COPY apps/backend/app apps/backend/app
RUN useradd --create-home --uid 10001 appuser
USER appuser
WORKDIR /app/apps/backend
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
