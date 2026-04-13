FROM python:3.12-slim

WORKDIR /service

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir \
    "fastapi==0.115.12" \
    "uvicorn[standard]==0.34.0" \
    "sqlalchemy==2.0.40" \
    "asyncpg==0.29.0" \
    "psycopg[binary]==3.2.6" \
    "alembic==1.15.2" \
    "pydantic-settings==2.8.1" \
    "faststream[rabbit]==0.6.7" \
    "httpx==0.28.1"

COPY . .

