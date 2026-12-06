# Fine-tuning evaluation (measured)

Source of truth: `eval/results/finetune_comparison.json`. Test set: 33 rows from 9 ideas. **Labels are Groq drafts and were
not human-checked** (`label_quality: groq_draft_NOT_human_checked`). Local models ran on a Kaggle T4 (fp16); the LoRA
adapter was trained on a Colab T4 (`jobs/finetune/train_run.json`: 124 rows, 3 epochs, rank 16, lr 2e-4, 141.5 s,
logged loss 0.98 at step 5 to 0.45 at step 20, mean training loss 0.65).

| | Base (Qwen2.5-1.5B-Instruct) | Fine-tuned (+ LoRA) | Hosted (Groq gpt-oss-120b) |
|---|---|---|---|
| Rows scored | 33 | 33 | not measured |
| Score error, MAE (lower is better) | 1.86 | 1.80 | not measured |
| Scores within 1 point | 33% | 39% | not measured |
| Valid JSON | 97% | 100% | not measured |
| Cites real evidence ids | 30% | 100% | not measured |
| Average latency | 4.5 s | 5.5 s | not measured |

## Reading
- The clear gain is **format and grounding**: the fine-tuned model always returns valid JSON and cites only evidence ids
  that exist; the base model invents ids on about 70% of rows.
- The **score error barely moved** (1.86 -> 1.80). At 33 rows against draft labels that difference is within noise, and
  both models miss by close to 2 points on the scale. The fine-tune did not make the model a better judge of ideas.
- **Failure case** (`failure_example` in the JSON): `idea_042`, risk dimension, predicted 1 against a label of 5. The model
  assumed macOS app monitoring carries privacy risk; the label notes it uses native APIs only.
- No fine-tuned model is deployed. The scorer runs `heuristic-baseline@v1` with a Groq fallback.

## The hosted column failed (Groq HTTP 429)
- **Attempt 1, 33 rows:** one call succeeded, then every call returned HTTP 429 (rate limit). The harness waited out
  `Retry-After` up to 60 s per retry and the run stalled for an hour without finishing.
- **Attempt 2, first 10 test rows:** 15 s between calls, up to 4 retries per call. All 10 rows were attempted, but 5 of
  the 10 calls still returned 429 (`eval/results/groq_evaluation_result.json`, `rows_done: 10`).
- A second API key behaved the same, which points to a per-account or per-day limit on the free tier. `gpt-oss-120b` is a
  reasoning model, so each call spends many tokens before answering, and each request reserves its maximum output size
  against the limit. Earlier stalled runs and smoke tests also spent allowance. This cause is likely, not confirmed:
  the Groq console was not inspected.
- The harness reports **no quality metric when more than 20% of calls fail** (`MAX_ERROR_SHARE = 0.2`), so no hosted
  score is given. The 5 successful rows were not scored separately: per-row answers were not saved, and a score on half
  a 10-row sample would look more reliable than it is.
- To fill the column: rerun on a day with free quota, a paid tier, or another provider; the evaluation cell takes about
  5 minutes for 10 rows.

## Still open
- At least 60 rows hand-checked (`jobs/finetune/data/review_checklist.csv`); until then these numbers are against draft labels.
- Train and test sets are small (124 rows used for training; 33 test rows); a larger labelled set would tighten the estimate.
