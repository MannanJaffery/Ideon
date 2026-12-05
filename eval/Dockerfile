# syntax=docker/dockerfile:1
# Evaluation image: runs the regression gate (scripts/eval_gate.py) and the retrieval + behaviour suites.
# Exits non-zero when retrieval Recall@5 or verdict accuracy / false-GO regress against eval/results.
FROM python:3.12.8-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
RUN useradd --system --uid 10001 --create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY requirements-dev.txt .
RUN pip install -r requirements-dev.txt
COPY pyproject.toml ./
COPY schemas/ ./schemas/
RUN pip install ./schemas
COPY services/ ./services/
COPY rubrics/ ./rubrics/
COPY prompts/ ./prompts/
COPY jobs/ ./jobs/
COPY eval/ ./eval/
COPY data/snapshots/ ./data/snapshots/
COPY scripts/eval_gate.py scripts/run_eval.sh ./scripts/
RUN chmod +x scripts/run_eval.sh && chown -R app:app /app
USER 10001
ENV IDEON_ASSETS_DIR=/app
CMD ["scripts/run_eval.sh"]
