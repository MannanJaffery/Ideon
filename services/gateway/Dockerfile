# syntax=docker/dockerfile:1
FROM python:3.12.8-slim-bookworm AS build
WORKDIR /build
COPY services/gateway/requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt
COPY schemas/ ./schemas/
RUN pip install --no-cache-dir --prefix=/install ./schemas

FROM python:3.12.8-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
RUN useradd --system --uid 10001 --create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build /install /usr/local
COPY services/gateway/src/ ./src/
COPY services/gateway/migrations/ ./migrations/
COPY services/gateway/alembic.ini ./alembic.ini
COPY prompts/ ./prompts/
COPY rubrics/ ./rubrics/
ENV IDEON_ASSETS_DIR=/app
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
