# Screenshot captions

All UI shots: real Kubernetes deployment (docker-desktop, namespace idea-validator), UI via port-forward, 1440x900 viewport, light theme. Throwaway account shot-48213@example.com. Terminal/eval images are HTML renderings of real captured output / file contents; raw text is in `raw/`.

| File | Caption |
|---|---|
| ui-01-signup.png | Sign-up page. |
| ui-02-signin.png | Sign-in page. |
| ui-03-profile.png | Saved profile (skills Python/React/Kubernetes, interests, 10h x 12 weeks, goal weights panel). |
| ui-04-discover.png | Discover run in progress (about 10 s in): live panel with agent stages, decision/tool events, budget bar. The run uses offline heuristic agents (LLM calls 0 at this point). |
| ui-05-discover-results.png | Completed Discover run: 3 ranked ideas (2 NO-GO via duplicate gate, 1 PIVOT) plus niche trends. Full page. |
| ui-06-validate-live.png | Validate run panel with stages, events, LLM/tool call counts and spend. CAVEAT: the validate run finishes in about 2 s, so this was captured just after completion ("Completed"), not mid-run. Spend shows $0.0000. |
| ui-07-verdict-card.png | Verdict card (PIVOT 56.5, Stable) for "Local-first Kubernetes NetworkPolicy visualizer for students": hard gates, six dimension scores with evidence chips, weights, thresholds, sensitivity. Full page. |
| ui-08-challenge.png | Challenge dialog on the Demand Pain claim: result "Claim defended". The "removed" outcome was not captured. |
| ui-09-whatif-v2.png | History: what-if applied to generated idea #3 creating v2, with the "Compare v1 vs v2" diff. The diff shows 0.0 delta on every dimension (apparent bug). The own idea (ui-07) showed no "What would make this a GO" section, so the what-if was applied to a Discover-generated idea. |
| ui-10-insufficient-evidence.png | INSUFFICIENT_EVIDENCE card for "zorblax quantum martian banana mining", with explanation, failed Evidence gate and next steps. Full page. |
| ui-11-history-compare.png | Compare page overlaying two ideas. |
| ui-12-ops-dashboard.png | System & Ops, Health tab: 8 services operational plus LLM cache. |
| ui-12b-ops-knowledge-base.png | System & Ops, Knowledge base tab (cards, sources, niches, scout runner). |
| ui-13-trace.png | System & Ops, Run trace tab for validation run run_3738005376. |
| ui-14-drift.png | System & Ops, AgentOps tab (runs, cost, latency, cache, errors) including the "Drift status" panel; the UI does show a drift report, status "unknown". AgentOps cost/latency/cache are on this same image. |
| k8s-01-pods.png | Real `kubectl -n idea-validator get pods -o wide` output. |
| k8s-02-netpolicy.png | Real output of `bash scripts/k8s_netpolicy_test.sh` (10 PASS, "NetworkPolicy checks passed"). |
| eval-01-retrieval.png | Summary of eval/results/retrieval_baseline.json (recall@5 0.9, MRR@5 0.8111, fastembed not measured). |
| eval-02-finetune-comparison.png | Table from docs/finetune-evaluation.md, rendered from eval/results/finetune_comparison.json; hosted column is "not measured" (Groq 429). |
| eval-03-verdict-tuning.png | Before/after confusion matrices from eval/results/verdict_tuning.json (accuracy 0.694 to 0.778; labels proposed, not human verified). |

## Round 2 updates

| File | Caption |
|---|---|
| ui-05-discover-results.png | RETAKEN (new run, orchestrator image `rankfix`). The ranking fix is NOT visible: the two NO-GO ideas (70.5, 69.5) are still listed before the PIVOT idea (63.5). Cause: the UI image (`ideon-ui:05b165518774`) still re-sorts by score only in `services/ui/src/features/discover/DiscoverPage.tsx` line 154 (`.sort((a, b) => b.verdict.score - a.verdict.score)`), overriding server order. The UI needs the same fix and a rebuild. |
| ui-06-validate-live.png | RETAKEN but still a completed run panel: the run panel only renders once the run is already "Completed" (about 1 s); a screenshot taken right after clicking shows only the "Validating..." button. A true mid-run Validate panel could not be captured. Mid-run panel exists only for Discover (ui-04). |
| ui-08-challenge-defended.png | Challenge dialog, "Claim defended" (overlap 1.00; verified cards) on the NetworkPolicy idea. Same image as ui-08-challenge.png (kept for compatibility). |
| ui-08-challenge-removed.png | Challenge dialog, "Claim removed": "The evidence cited for this score shares no key terms with the idea." Penalty applied, new version v2. Genuine result on the default claim of the RBAC-explainer idea. |
| ui-08-challenge-removed-custom-claim.png | Second removed case, with an edited (unsupported) claim: "Cited evidence does not support the claim (overlap 0.17 < 0.50; shared terms: student, tool)", new version v3. The claim text is editable in the UI. |
| ui-09-whatif-v2.png | NOT improved. The what-if list only ever offers Demand Pain proposals (no feasibility/non-evidence what-if exists for any of the 10 ideas checked). Three attempts (stackryze idea, RBAC idea twice including challenge versions) never moved the score: RBAC what-if "Raise demand_pain from 0.0 to 2.5" promised 74.0 GO but v4 stayed PIVOT 66.5. The kept shot shows all-zero deltas. |
| jenkins-01-green-build.png | Build #5 (SUCCESS, 1 min 12 s) "Pipeline Steps" view, all steps green: Checkout, Build & tag by commit SHA, Push, Deploy, Smoke test, Full evaluation, Post Actions. The Stage View plugin is not installed (the job page shows only the build list), so this is the built-in Pipeline Steps page. Not a stage graph. |
| jenkins-02-green-console-smoke.png | Build #5 console around the Smoke test stage: gateway /ready, all services ok, "Smoke test passed", then Full evaluation starting. |
| jenkins-03-failed-build.png | Build #3 console at the genuine failure: `./scripts/build_images.sh: Permission denied` in the "Build & tag by commit SHA" stage. Cause: the scripts were not executable in the git copy. Later stages (Push, Deploy, Smoke test, Full evaluation) are skipped. |
| jenkins-03-failed-build-steps.png | Build #3 Pipeline Steps page (failed step marked red, later stages skipped). |
| jenkins-03-failed-rollback.png | Build #3 post-failure rollback: `kubectl rollout undo deploy/<svc>` for each service, each answering "error: no rollout history found" and the pipeline echoing "no previous revision for <svc>". Nothing had been deployed yet, so there was nothing to roll back; this is the rollback path running, not a successful rollback. |
| k8s-03-rollout.png | Real output of scripts/k8s_rollout_demo.sh (raw/k8s-03-rollout.txt): bad image `localhost:does-not-exist` leaves old pods serving (ImagePullBackOff on the new one), `rollout undo` restores image `localhost:5000/ideon-gateway:05b165518774`, "rollback demo OK". Wide image because of one long kubectl warning line. |

Jenkins notes: the job builds a scratch git copy of the repo (git://127.0.0.1/ideon.git, branch feature/ui-update) with one extra Jenkinsfile-fix commit. Builds #1 and #2 also failed and #4 and #5 succeeded; #5 also ran the Full evaluation stage and archived a nightly eval JSON. Admin password was typed into the login form only; it is not in any file or screenshot.

## Round 3 updates (UI image ideon-ui:uifix3, new throwaway account)

| File | Caption |
|---|---|
| ui-05-discover-results.png | RETAKEN. Ranking fix confirmed: the PIVOT idea (63.5) is now listed first, followed by the two NO-GO ideas. |
| ui-09-whatif-v2.png | RETAKEN. A what-if applied on a Discover-generated idea, with the new warning toast visible: "Created v6, but the score did not move. The score did not move: this dimension is driven by evidence, and the change text added none. Describe a concrete change (a narrower audience, a distinct feature) to retrieve new evidence. (PIVOT, score 62.0)". Several what-ifs were applied to the same idea while testing, so it is at v6. |
| ui-09b-whatif-compare.png | Compare v5 vs v6 table after that what-if: every dimension has delta 0.0 (Demand Pain 0.5 to 0.5). Honest reading: a what-if on an evidence-driven dimension (Demand Pain, Learning) does not move the score; the toast now says so. No what-if that changes a score was captured. |

Capture note: the toast fades and slides in over about 2 s after clicking Apply, so the screenshot was taken once it was fully visible.

Still not captured: a true mid-run Validate panel; a what-if that changes a score.
