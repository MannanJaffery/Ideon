# Screenshot checklist (one-line caption each)

Captured images are in `docs/screenshots/` (captions in `CAPTIONS.md`). Still to do by the author: the green and failing GitHub Actions runs.

## GitHub
- [x] Protected `main` (Settings -> Branches) and a pull request showing the required checks
- [x] The deliberate merge-conflict pull request, resolved
- [ ] A green and a failing GitHub Actions run (`pr-checks`; break a test on a throwaway branch for the red one)

## Jenkins (see README "Jenkins")
- [x] A green Jenkins run (all stages)
- [x] A failing Jenkins run (e.g. broken image tag -> automatic `rollout undo` in the post stage)

## Kubernetes (`kubectl -n idea-validator ...`)
- [x] `kubectl get pods` all Running/Ready
- [x] A rollout and a rollback: `scripts/k8s_rollout_demo.sh`
- [x] The NetworkPolicy test: `scripts/k8s_netpolicy_test.sh`
- [x] `kubectl top pods` next to the requests/limits table (`k8s/RESOURCES.md`)

## Interface (http://localhost:3000)
- [x] Profile, Discover results, verdict card (GO / PIVOT / NO-GO)
- [x] Challenge dialog result
- [x] What-if producing version 2 (versions diff)
- [x] An INSUFFICIENT EVIDENCE verdict
- [x] A run trace, the System & Ops dashboard, a drift report

## Evaluation
- [x] Retrieval result (`python -m eval.retrieval.snapshot_eval`, or `eval/results/retrieval_baseline.json`)
- [x] Fine-tuning comparison (`docs/screenshots/eval-02-finetune-comparison.png`; hosted column failed on Groq 429)
- [x] Verdict tuning before/after confusion matrix (`eval/results/verdict_tuning.json`)
