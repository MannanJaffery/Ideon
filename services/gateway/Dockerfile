FROM python:3.12-slim AS build
WORKDIR /app
COPY services/gateway/requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt
COPY schemas/ ./schemas/
RUN pip install --no-cache-dir --prefix=/install ./schemas

FROM python:3.12-slim
RUN useradd -m app
WORKDIR /app
COPY --from=build /install /usr/local
COPY services/gateway/src/ ./src/
COPY services/gateway/migrations/ ./migrations/
COPY prompts/ ./prompts/
COPY rubrics/ ./rubrics/
ENV IDEON_ASSETS_DIR=/app
USER app
EXPOSE 8000
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
