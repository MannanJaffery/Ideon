# Screenshot checklist (one-line caption each)

Tick when captured and stored (e.g. in `docs/screenshots/`, not committed if large).

## GitHub
- [ ] Protected `main` (Settings -> Branches) and a pull request showing the required checks
- [ ] The deliberate merge-conflict pull request, resolved
- [ ] A green and a failing GitHub Actions run (`pr-checks`; break a test on a throwaway branch for the red one)

## Jenkins (see README "Jenkins")
- [ ] A green Jenkins run (all stages)
- [ ] A failing Jenkins run (e.g. broken image tag -> automatic `rollout undo` in the post stage)

## Kubernetes (`kubectl -n idea-validator ...`)
- [ ] `kubectl get pods` all Running/Ready
- [ ] A rollout and a rollback: `scripts/k8s_rollout_demo.sh`
- [ ] The NetworkPolicy test: `scripts/k8s_netpolicy_test.sh`
- [ ] `kubectl top pods` next to the requests/limits table (`k8s/RESOURCES.md`)

## Interface (http://localhost:3000)
- [ ] Profile, Discover results, verdict card (GO / PIVOT / NO-GO)
- [ ] Challenge dialog result
- [ ] What-if producing version 2 (versions diff)
- [ ] An INSUFFICIENT EVIDENCE verdict
- [ ] A run trace, the System & Ops dashboard, a drift report

## Evaluation
- [ ] Retrieval result (`python -m eval.retrieval.snapshot_eval`, or `eval/results/retrieval_baseline.json`)
- [ ] Fine-tuning comparison (after the Colab run; currently `not_measured`)
- [ ] Verdict tuning before/after confusion matrix (`eval/results/verdict_tuning.json`)
