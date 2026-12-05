"""M10t: 3-way evaluation of Base vs Fine-tuned (LoRA) vs hosted Groq on the HUMAN-CHECKED test rows.

Everything here is measured, never typed. If the test set has no human-checked rows or any of the three
backends is unavailable, the results file is written with ``status: "not_measured"`` (and the reasons)
instead of numbers. ``notebooks/evaluate_models.ipynb`` runs the GPU backends on Colab and calls the same
functions.

    python -m jobs.finetune.evaluate_models                   # strict: all three backends or not_measured
    python -m jobs.finetune.evaluate_models --allow-partial   # only the backends that ran (status=partial)
    python -m jobs.finetune.evaluate_models --allow-draft-labels   # Groq draft labels (flagged as such)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(__file__).resolve().parent / "data"
RESULTS = ROOT / "eval" / "results" / "finetune_comparison.json"
BASE_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
# Hosted price per 1M tokens (USD): only used to ESTIMATE cost from measured token usage (env-overridable).
GROQ_PRICE_IN = float(os.getenv("GROQ_PRICE_IN_PER_M", "0.59"))
GROQ_PRICE_OUT = float(os.getenv("GROQ_PRICE_OUT_PER_M", "0.79"))


class BackendUnavailable(Exception):
    """Raised by a backend factory when its model/runtime/credentials are not available."""


@dataclass
class Generation:
    text: str
    latency_ms: float
    cost_usd: float | None = None


@dataclass
class Backend:
    name: str
    generate: Callable[[list[dict[str, str]]], Generation]


@dataclass
class Prediction:
    row: dict[str, Any]
    text: str
    latency_ms: float
    cost_usd: float | None
    parsed: dict[str, Any] | None = None
    valid_json: bool = False
    real_evidence_ids: bool = False
    score: float | None = None
    abs_error: float | None = None
    problems: list[str] = field(default_factory=list)
    error: str | None = None  # set when the backend call itself raised (not a model quality problem)


# ----------------------------------------------------------------------------- data
def load_test_rows(data_dir: Path = DATA_DIR, allow_draft: bool = False) -> tuple[list[dict[str, Any]], str]:
    """Return (rows, label_quality). Only human-checked rows count unless ``allow_draft``."""
    path = data_dir / "test.jsonl"
    if not path.exists():
        return [], "missing"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    checked = [r for r in rows if r.get("human_checked") and r.get("label")]
    if checked:
        return checked, "human_checked"
    if allow_draft:
        return [r for r in rows if r.get("label")], "groq_draft_NOT_human_checked"
    return [], "no_human_checked_rows"


def prompt_messages(row: dict[str, Any]) -> list[dict[str, str]]:
    return [m for m in row["messages"] if m["role"] != "assistant"]


# ----------------------------------------------------------------------------- metrics
def parse_prediction(text: str, evidence_ids: set[str]) -> dict[str, Any] | None:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    try:
        data = json.loads(cleaned)
    except ValueError:
        return None
    if not isinstance(data, dict) or "score" not in data:
        return None
    try:
        float(data["score"])
    except (TypeError, ValueError):
        return None
    return data


def score_prediction(row: dict[str, Any], gen: Generation) -> Prediction:
    ev_ids = {e["evidence_id"] for e in row["evidence"]}
    pred = Prediction(row=row, text=gen.text, latency_ms=gen.latency_ms, cost_usd=gen.cost_usd)
    data = parse_prediction(gen.text, ev_ids)
    if data is None:
        pred.problems.append("invalid_json")
        return pred
    pred.parsed, pred.valid_json = data, True
    pred.score = float(data["score"])
    cited = [str(i) for i in data.get("evidence_ids", [])]
    pred.real_evidence_ids = bool(cited) and all(i in ev_ids for i in cited)
    if not pred.real_evidence_ids:
        pred.problems.append("invalid_or_missing_evidence_ids")
    pred.abs_error = abs(pred.score - float(row["label"]["score"]))
    return pred


MAX_ERROR_SHARE = 0.2  # more backend errors than this and the run is "failed", not a measurement


def compute_metrics(preds: list[Prediction]) -> dict[str, Any]:
    n = len(preds)
    if n == 0:
        return {"status": "not_measured", "reason": "no predictions"}
    errors = [p.error for p in preds if p.error]
    if len(errors) / n > MAX_ERROR_SHARE:
        return {
            "status": "failed",
            "reason": f"{len(errors)}/{n} calls raised an error, so no quality metric is reported",
            "first_error": errors[0],
            "n": n,
        }
    scored = [p for p in preds if p.abs_error is not None]
    costs = [p.cost_usd for p in preds if p.cost_usd is not None]
    return {
        "status": "measured",
        "n": n,
        "mae": round(sum(p.abs_error or 0.0 for p in scored) / len(scored), 4) if scored else None,
        "within_1_pt": round(sum(1 for p in scored if p.abs_error is not None and p.abs_error <= 1.0) / n, 4),
        "valid_json_rate": round(sum(p.valid_json for p in preds) / n, 4),
        "real_evidence_id_rate": round(sum(p.real_evidence_ids for p in preds) / n, 4),
        "backend_errors": len(errors),
        "avg_latency_ms": round(sum(p.latency_ms for p in preds if not p.error) / max(1, n - len(errors)), 1),
        "cost_per_score_usd": round(sum(costs) / len(costs), 6) if costs else None,
    }


def choose_failure_example(preds: list[Prediction]) -> dict[str, Any] | None:
    """Largest absolute error among the fine-tuned model's parsed predictions (chosen programmatically)."""
    scored = [p for p in preds if p.abs_error is not None]
    if not scored:
        return None
    worst = max(scored, key=lambda p: (p.abs_error or 0.0, p.row["idea_id"]))
    return {
        "idea_id": worst.row["idea_id"],
        "dimension": worst.row["dimension"],
        "idea_text": worst.row["idea_text"],
        "human_score": worst.row["label"]["score"],
        "predicted_score": worst.score,
        "abs_error": worst.abs_error,
        "model_reason": (worst.parsed or {}).get("reason"),
        "human_reason": worst.row["label"].get("reason"),
        "problems": worst.problems,
    }


def run_backend(
    backend: Backend, rows: list[dict[str, Any]], log: Callable[[str], None] = print
) -> list[Prediction]:
    preds: list[Prediction] = []
    for i, row in enumerate(rows, start=1):
        try:
            gen = backend.generate(prompt_messages(row))
        except Exception as exc:  # recorded with its message: infrastructure errors are not model quality
            gen = Generation(text="", latency_ms=0.0)
            pred = score_prediction(row, gen)
            pred.error = f"{type(exc).__name__}: {str(exc)[:300]}"
            pred.problems.append("backend_error")
            preds.append(pred)
            continue
        preds.append(score_prediction(row, gen))
        if i % 20 == 0:
            log(f"  [{backend.name}] {i}/{len(rows)}")
    return preds


# ----------------------------------------------------------------------------- backends
def groq_backend() -> Backend:
    key = os.getenv("GROQ_API_KEY", "")
    if not key:
        raise BackendUnavailable("GROQ_API_KEY not set")
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

    def gen(messages: list[dict[str, str]]) -> Generation:
        t0 = time.perf_counter()
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "max_completion_tokens": 2000,  # reasoning models spend tokens thinking before the JSON
        }
        if model.startswith("openai/gpt-oss"):
            body["reasoning_effort"] = "low"
        resp = None
        for attempt in range(6):  # the free tier is ~8000 tokens/minute: wait out 429s instead of failing
            resp = httpx.post(GROQ_URL, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=90.0)
            if resp.status_code == 400 and "response_format" in body:  # JSON mode can yield empty output
                body.pop("response_format")
                continue
            if resp.status_code != 429:
                break
            time.sleep(min(60.0, float(resp.headers.get("retry-after", 8 * (attempt + 1)))))
        assert resp is not None
        resp.raise_for_status()
        body = resp.json()
        usage = body.get("usage", {})
        cost = (
            usage.get("prompt_tokens", 0) * GROQ_PRICE_IN + usage.get("completion_tokens", 0) * GROQ_PRICE_OUT
        ) / 1e6
        return Generation(
            body["choices"][0]["message"]["content"], (time.perf_counter() - t0) * 1000, cost_usd=cost
        )

    return Backend(f"hosted (groq/{model})", gen)


def transformers_backend(label: str, model_path: str, adapter: str | None = None) -> Backend:
    """Local HF model (optionally with a LoRA adapter). Raises BackendUnavailable without GPU libs/weights."""
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
    except ImportError as exc:
        raise BackendUnavailable(f"transformers/torch not installed ({exc})") from exc
    try:
        device = "cuda" if torch.cuda.is_available() else "cpu"
        tok = AutoTokenizer.from_pretrained(model_path)
        dtype = torch.float16 if device == "cuda" else torch.float32
        model: Any
        try:  # transformers >= 4.56 / 5.x call it `dtype`; older releases only know `torch_dtype`
            model = AutoModelForCausalLM.from_pretrained(model_path, dtype=dtype).to(device)  # type: ignore[arg-type]
        except TypeError:
            model = AutoModelForCausalLM.from_pretrained(model_path, torch_dtype=dtype).to(device)  # type: ignore[arg-type]
        if adapter:
            from peft import PeftModel

            model = PeftModel.from_pretrained(model, adapter).to(device)
        model.eval()
    except Exception as exc:
        raise BackendUnavailable(f"could not load {adapter or model_path}: {exc}") from exc

    def gen(messages: list[dict[str, str]]) -> Generation:
        t0 = time.perf_counter()
        prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = tok(prompt, return_tensors="pt").to(device)
        with torch.no_grad():
            out = model.generate(**inputs, max_new_tokens=220, do_sample=False)
        text = tok.decode(out[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True)
        return Generation(str(text), (time.perf_counter() - t0) * 1000, cost_usd=None)

    return Backend(label, gen)


def default_backends() -> dict[str, Callable[[], Backend]]:
    adapter = os.getenv("FINETUNED_ADAPTER_PATH", "")
    return {
        "base": lambda: transformers_backend(f"base ({BASE_MODEL})", BASE_MODEL),
        "fine_tuned": lambda: (
            transformers_backend("fine_tuned (qwen2.5-1.5b + lora)", BASE_MODEL, adapter)
            if adapter
            else (_ for _ in ()).throw(BackendUnavailable("FINETUNED_ADAPTER_PATH not set"))
        ),
        "hosted": groq_backend,
    }


# ----------------------------------------------------------------------------- orchestration
def not_measured(reason: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "status": "not_measured",
        "reason": reason,
        "generated_at": datetime.now(UTC).isoformat(),
        "how_to_measure": "Run notebooks/evaluate_models.ipynb on Colab (T4) after checking labels.",
        "models": {},
        **(extra or {}),
    }


def evaluate(
    factories: dict[str, Callable[[], Backend]],
    data_dir: Path = DATA_DIR,
    allow_partial: bool = False,
    allow_draft: bool = False,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    rows, label_quality = load_test_rows(data_dir, allow_draft)
    if not rows:
        return not_measured(f"test set unusable: {label_quality}", {"label_quality": label_quality})

    backends: dict[str, Backend] = {}
    unavailable: dict[str, str] = {}
    for key, factory in factories.items():
        try:
            backends[key] = factory()
        except BackendUnavailable as exc:
            unavailable[key] = str(exc)
    if unavailable and not (allow_partial and backends):
        return not_measured(
            "backend(s) unavailable: " + ", ".join(sorted(unavailable)),
            {"unavailable": unavailable, "label_quality": label_quality, "test_rows": len(rows)},
        )

    models: dict[str, Any] = {}
    failure: dict[str, Any] | None = None
    for key, backend in backends.items():
        log(f"evaluating {backend.name} on {len(rows)} rows")
        preds = run_backend(backend, rows, log)
        models[key] = {"name": backend.name, **compute_metrics(preds)}
        if key == "fine_tuned":
            failure = choose_failure_example(preds)
    for key, reason in unavailable.items():
        models[key] = {"status": "not_measured", "reason": reason}
    all_ok = all(m.get("status") == "measured" for m in models.values())
    return {
        "status": ("measured" if all_ok else "partial") if not unavailable else "partial",
        "generated_at": datetime.now(UTC).isoformat(),
        "label_quality": label_quality,
        "test_rows": len(rows),
        "test_ideas": len({r["idea_id"] for r in rows}),
        "models": models,
        "failure_example": failure,
    }


def write_results(result: dict[str, Any], path: Path = RESULTS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data-dir", type=Path, default=DATA_DIR)
    p.add_argument("--out", type=Path, default=RESULTS)
    p.add_argument("--allow-partial", action="store_true")
    p.add_argument("--allow-draft-labels", action="store_true")
    args = p.parse_args(argv)
    result = evaluate(default_backends(), args.data_dir, args.allow_partial, args.allow_draft_labels)
    write_results(result, args.out)
    print(json.dumps({k: v for k, v in result.items() if k != "failure_example"}, indent=2))
    return 0 if result["status"] in {"measured", "partial"} else 3


if __name__ == "__main__":
    sys.exit(main())
