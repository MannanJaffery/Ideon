FROM python:3.12-slim AS build
WORKDIR /app
COPY services/kb/requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt
COPY schemas/ ./schemas/
RUN pip install --no-cache-dir --prefix=/install ./schemas

FROM python:3.12-slim
RUN useradd -m app
WORKDIR /app
COPY --from=build /install /usr/local
COPY services/kb/src/ ./src/
RUN mkdir -p /data && chown app:app /data
ENV KB_DATA_DIR=/data
USER app
EXPOSE 8003
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8003"]
