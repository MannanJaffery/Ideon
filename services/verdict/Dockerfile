FROM python:3.12-slim AS build
WORKDIR /app
COPY services/verdict/requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt
COPY schemas/ ./schemas/
RUN pip install --no-cache-dir --prefix=/install ./schemas

FROM python:3.12-slim
RUN useradd -m app
WORKDIR /app
COPY --from=build /install /usr/local
COPY rubrics/ ./rubrics/
COPY services/verdict/src/ ./src/
USER app
EXPOSE 8006
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8006"]
