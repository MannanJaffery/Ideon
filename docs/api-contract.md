# Ideon public API contract (gateway, port 8000). Backend implements, UI consumes.

Auth: `Authorization: Bearer <jwt>`. EventSource cannot set headers, so SSE also accepts `?token=<jwt>`.
Errors: JSON `{ "detail": string | [...] }` with proper 4xx/5xx.

## Auth / profile
- POST /auth/register {email,password(min 8)} -> {user_id, access_token, token_type}
- POST /auth/login    {email,password}        -> same; 401 on bad creds; 409 on duplicate register
- GET  /auth/me -> {user_id, email}
- GET/PUT /profile  StudentProfile {skills[], hours_per_week, weeks_available, team_size, compute(laptop|free_gpu|paid), goal(startup|portfolio|course_project), interests[], profile_version}
  PUT bumps profile_version. GET /profile/weights -> {goal, weights:{dimension:number}} (effect of goal)

## Runs (async; work happens in background, UI follows SSE)
- POST /discover {niche_wish?} -> {run_id, status:"running"}
- POST /validate {title, idea_text, idea_id?} -> {run_id, status, cache_hit:boolean, result?:Verdict}  (cache hit returns status "completed" + result immediately)
- GET  /runs/{id} -> Run
- GET  /runs/{id}/events (text/event-stream) replays past events then streams live; heartbeat comment every 15s; ends after event type "done".
- POST /runs/{id}/answer {answer} ; POST /runs/{id}/approve {approved:boolean} ; POST /runs/{id}/cancel

Run = {run_id, workflow:"discover"|"validate", status: running|waiting_clarification|waiting_approval|completed|failed|declined|cancelled,
  cost_usd, budget_usd, started_at, finished_at?, events:Event[], pending_approval?:{action,estimated_cost_usd,reason},
  clarifying_question?:{question_id,question,why,options?:string[]}, result?: ValidateResult|DiscoverResult, error?:string}

Event = {seq:int, ts:iso, type: stage|tool_call|llm_call|decision|clarify|approval|result|error|done,
  stage?: intake|niche_analysis|scouting|ideator|gap_analyst|skeptic|critic|evidence|estimate|scorers|verdict|stability|persist,
  agent?:string, message:string, tool?:string, model?:string, tokens_in?:int, tokens_out?:int,
  latency_ms?:int, cost_usd?:number, total_cost_usd:number, budget_usd:number, cache_hit?:boolean, payload?:object}

ValidateResult = Verdict + {title, idea_text, evidence: EvidenceItem[], estimated_hours:number, risk_blocker?:string, duplicate_product?:string}
DiscoverResult = {niches: Niche[], ideas: [{idea_id,title,text,evidence_ids[],estimated_hours,debate_log[],verdict:Verdict}]}  (ranked by score; each persisted to history)
Verdict = VerdictResult from schemas/ideon_schemas/models.py (gates{evidence,feasibility,risk,duplicate,failure_reasons}, weights, thresholds, scores[6], stability, sensitivity{runs,flipped,flip_details}, what_would_make_go[], weakest_dimension, reason, versions{engine,rubrics,profile_weights,prompts?}, version)
EvidenceItem = {evidence_id, card_id, quote, source, url, retrieved_at, score?}
Niche = {name,size,trend_slope,trend_status(rising|flat|saturated),monthly_series[{month,mentions}],gaps[{card_id,evidence_id,problem}]}

## Ideas
- GET /ideas -> [{id,title,source(own|generated),created_at,latest_version,latest_verdict?:Verdict}]
- GET /ideas/{id}/versions -> [{version,text,created_at,verdict:Verdict|null,change?:string}]
- GET /compare?a=&b= -> {idea_a:{id,title,version,verdict}, idea_b:{...}, dimensions:[{dimension,a,b,delta}]}  (delta = b - a; a/b/delta null when a side has no score)
- POST /ideas/{id}/challenge {claim_text,dimension} -> {outcome:"defended"|"removed", supported:boolean, reason, verified_evidence_ids[], verdict:Verdict}  (removed => new version with penalty)
- POST /ideas/{id}/whatif {change,dimension,delta} -> {verdict:Verdict}  (new version N+1, persisted)

## System / ops (auth required except health/status)
- GET /health /ready /metrics
- GET /system/status -> {services:[{name,status:ok|degraded|down,latency_ms,url?,error?}], cache_hits, cache_misses}
- GET /system/kb -> {stats:{total_cards,total_chunks,by_source,ingestion_runs,freshness_ratio,niches_covered,last_ingest_at}, niches:Niche[]}
- GET /system/agentops -> {total_runs,total_steps,cost_per_verdict_usd,avg_latency_ms,cache_hit_rate,errors,fallbacks,approvals,blocked_injections,agent_avg_latency_ms:{},latest_drift?}
- POST /system/scout {sources[],limit} -> {fetched,ingested,errors:{}}  (auth required)
- GET /system/runs/{run_id}/trace -> TraceRecord[]
- GET /system/prompts -> {prompts:[{name,version,sha}],rubrics:[{name,version,sha}]}
