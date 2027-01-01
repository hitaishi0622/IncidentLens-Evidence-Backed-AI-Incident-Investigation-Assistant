FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY pyproject.toml .
COPY app ./app
COPY sample_app ./sample_app
COPY evaluation ./evaluation
COPY infra/postgres/init.sql ./infra/postgres/init.sql
RUN pip install --no-cache-dir -e ".[test]"

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

