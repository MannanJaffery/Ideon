"""M10 Scoring Model service.

Serves (a) a fine-tuned GGUF/transformers model when ``SCORER_MODEL_PATH`` is set, otherwise (b) the honest
``heuristic-baseline@v1``. Every answer is schema-validated, retried once, then falls back to Groq with
the real rubric anchors in the prompt (counted in /metrics). Answers without valid evidence ids abstain.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Any

import httpx
from fastapi import FastAPI, Response
from ideon_schemas import DimensionName, DimensionScore, EvidenceItem
from pydantic import BaseModel, Field

from .backends import ModelBackend, load_model_backend
from .baseline import MODEL_NAME as BASELINE_NAME
from .baseline import score_dimension
from .rubrics import build_messages, rubric_tag

log = logging.getLogger("scorer")

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
# llama-3.3-70b-versatile is no longer served by Groq; GROQ_MODEL overrides this default.
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
FALLBACK_GROQ_MODEL = "openai/gpt-oss-20b"

app = FastAPI(title="Ideon M10 Scoring Model", version="0.2.0")
_metrics = {
    "scores_served": 0,
    "retries": 0,
    "fallbacks": 0,
    "groq_failures": 0,
    "abstentions": 0,
    "baseline_served": 0,
    "model_served": 0,
    "groq_tokens_in": 0,
    "groq_tokens_out": 0,
}
_model: ModelBackend | None = None
_model_error: str | None = None
_model_tried = False


class ScoreRequest(BaseModel):
    dimension: DimensionName
    rubric_version: str = "v3"
    idea_text: str = Field(..., min_length=5)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    features: dict[str, float | int | str | bool] = Field(default_factory=dict)


# ----------------------------------------------------------------------------- model selection
def _get_model() -> ModelBackend | None:
    """Lazy-load the fine-tuned model once; a load failure is remembered and reported (baseline is used)."""
    global _model, _model_error, _model_tried
    path = os.getenv("SCORER_MODEL_PATH", "")
    if not path:
        return None
    if not _model_tried:
        _model_tried = True
        try:
            _model = load_model_backend(path, os.getenv("SCORER_MODEL_NAME") or None)
        except Exception as exc:
            _model_error = f"{type(exc).__name__}: {exc}"
            log.error("SCORER_MODEL_PATH=%s could not be loaded (%s); serving heuristic baseline", path, exc)
    return _model


def active_model_name() -> str:
    model = _get_model()
    return model.name if model is not None else BASELINE_NAME


def _messages_for(req: ScoreRequest) -> list[dict[str, str]]:
    evidence = [(e.evidence_id, e.source, e.quote) for e in req.evidence]
    return build_messages(req.dimension.value, req.idea_text, evidence, req.features, req.rubric_version)


def _abstain(req: ScoreRequest, model: str, reason: str) -> DimensionScore:
    return DimensionScore(
        dimension=req.dimension,
        score=0.0,
        confidence=0.0,
        evidence_ids=[],
        features=dict(req.features),
        reason=reason,
        rubric_version=rubric_tag(req.dimension.value, req.rubric_version),
        model=model,
        abstained=True,
    )


def _baseline_raw(req: ScoreRequest) -> str:
    ev = [e.model_dump(mode="json") for e in req.evidence]
    out = score_dimension(req.dimension.value, req.idea_text, ev, dict(req.features))
    return json.dumps(out)


def _primary_infer(req: ScoreRequest) -> str:
    """Raw JSON from the fine-tuned model if loaded, else from the heuristic baseline."""
    model = _get_model()
    if model is not None:
        _metrics["model_served"] += 1
        return model.generate(_messages_for(req))
    _metrics["baseline_served"] += 1
    return _baseline_raw(req)


def _extract_json(raw: str) -> dict[str, Any]:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    elif not text.startswith("{"):
        brace = re.search(r"\{.*\}", text, re.DOTALL)
        if brace:
            text = brace.group(0)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("model output is not a JSON object")
    return data


def _to_score(raw: str, req: ScoreRequest, model_name: str) -> DimensionScore:
    """Schema-validate raw model output; unknown evidence ids are dropped, none left => invalid."""
    data = _extract_json(raw)
    valid_ids = {e.evidence_id for e in req.evidence}
    cited = [str(i) for i in data.get("evidence_ids", []) if str(i) in valid_ids]
    if not cited:
        raise ValueError("no valid evidence ids cited")
    features = dict(req.features)
    for k, v in (data.get("features") or {}).items():
        if isinstance(v, float | int | str | bool):
            features[k] = v
    return DimensionScore(
        dimension=req.dimension,
        score=float(data["score"]),
        confidence=float(data.get("confidence", 0.5)),
        evidence_ids=list(dict.fromkeys(cited)),
        features=features,
        reason=str(data.get("reason") or "No reason given.")[:500],
        rubric_version=rubric_tag(req.dimension.value, req.rubric_version),
        model=model_name,
    )


async def _groq_post(client: httpx.AsyncClient, api_key: str, body: dict[str, Any]) -> httpx.Response:
    """POST with 429 handling: honour Retry-After (capped) and back off, at most 3 retries."""
    resp = await client.post(GROQ_URL, headers={"Authorization": f"Bearer {api_key}"}, json=body)
    for attempt in range(3):
        if resp.status_code != 429:
            break
        try:
            wait = float(resp.headers.get("retry-after", ""))
        except ValueError:
            wait = 2.0 * (2**attempt)
        await asyncio.sleep(max(0.0, min(wait, 20.0)))
        resp = await client.post(GROQ_URL, headers={"Authorization": f"Bearer {api_key}"}, json=body)
    return resp


async def _groq_score_with(req: ScoreRequest, api_key: str, model: str) -> DimensionScore:
    body: dict[str, Any] = {
        "model": model,
        "messages": _messages_for(req),
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "max_tokens": 1500,  # reasoning models need headroom or return an empty generation
    }
    if model.startswith("openai/gpt-oss"):
        body["reasoning_effort"] = "low"
    async with httpx.AsyncClient(timeout=30.0) as client:
        for _ in range(3):
            resp = await _groq_post(client, api_key, body)
            if resp.status_code == 400 and "reasoning_effort" in resp.text and "reasoning_effort" in body:
                body.pop("reasoning_effort")
            elif (
                resp.status_code == 400 and "json_validate_failed" in resp.text and "response_format" in body
            ):
                body.pop("response_format")  # retry as plain text; _extract_json finds the object
            else:
                break
    resp.raise_for_status()
    data = resp.json()
    usage = data.get("usage") or {}
    _metrics["groq_tokens_in"] += int(usage.get("prompt_tokens", 0))
    _metrics["groq_tokens_out"] += int(usage.get("completion_tokens", 0))
    return _to_score(data["choices"][0]["message"]["content"], req, f"groq/{model}")


async def _groq_score(req: ScoreRequest) -> DimensionScore | None:
    """Hosted fallback with the real rubric anchors in the prompt. None when unavailable/invalid."""
    api_key = os.getenv("GROQ_API_KEY", "")
    if not api_key:
        return None
    primary = os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL)
    for model in dict.fromkeys([primary, FALLBACK_GROQ_MODEL]):
        try:
            return await _groq_score_with(req, api_key, model)
        except Exception as exc:
            _metrics["groq_failures"] += 1
            log.warning("Groq fallback failed on %s: %s", model, exc)
    return None


# ----------------------------------------------------------------------------- endpoints
@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "scorer"}


@app.get("/ready")
def ready() -> dict[str, Any]:
    out: dict[str, Any] = {"status": "ready", "model": active_model_name()}
    if _model_error:
        out["model_load_error"] = _model_error
    return out


@app.get("/metrics")
def metrics() -> Response:
    lines = [
        f"ideon_scorer_requests_total {_metrics['scores_served']}",
        f"ideon_scorer_retries_total {_metrics['retries']}",
        f"ideon_scorer_fallbacks_total {_metrics['fallbacks']}",
        f"ideon_scorer_groq_failures_total {_metrics['groq_failures']}",
        f"ideon_scorer_abstentions_total {_metrics['abstentions']}",
        f"ideon_scorer_baseline_served_total {_metrics['baseline_served']}",
        f"ideon_scorer_model_served_total {_metrics['model_served']}",
        f'ideon_scorer_model_info{{model="{active_model_name()}"}} 1',
    ]
    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@app.post("/score", response_model=DimensionScore)
async def score_dimension_endpoint(req: ScoreRequest) -> DimensionScore:
    _metrics["scores_served"] += 1
    name = active_model_name()
    if not req.evidence:
        _metrics["abstentions"] += 1
        return _abstain(req, name, "No KB evidence provided; abstaining.")

    for attempt in range(2):  # schema-validate, retry once
        try:
            raw = await asyncio.to_thread(_primary_infer, req)
            return _to_score(raw, req, name)
        except Exception as exc:
            log.warning("scorer output invalid (attempt %d): %s", attempt + 1, exc)
            if attempt == 0:
                _metrics["retries"] += 1

    _metrics["fallbacks"] += 1
    hosted = await _groq_score(req)
    if hosted is not None:
        return hosted
    # Hosted fallback unavailable: be honest and answer from the heuristic baseline (never a fake Groq score).
    try:
        result = _to_score(_baseline_raw(req), req, BASELINE_NAME)
        result.reason = f"{result.reason} (model output invalid; hosted fallback unavailable)"
        return result
    except Exception:
        _metrics["abstentions"] += 1
        return _abstain(req, BASELINE_NAME, "Model and fallbacks produced no valid evidence-grounded score.")
