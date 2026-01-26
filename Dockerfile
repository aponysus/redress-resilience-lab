FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock README.md alembic.ini /app/
COPY migrations /app/migrations
COPY src /app/src

RUN uv sync --frozen

CMD ["python", "-m", "rrlab.worker.main"]
