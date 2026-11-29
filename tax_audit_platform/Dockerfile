FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv

COPY pyproject.toml ./
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
RUN pip install --no-cache-dir .

EXPOSE 8000

# API:    uvicorn app.main:app --host 0.0.0.0 --port 8000
# Worker: dramatiq app.worker.tasks
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
