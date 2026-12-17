# touchline-coach — Claude instructions

Hackathon build (kickoff() Hack Night, Craven Cottage). Challenge: **"Build a coach" (Temporal)**. Also targeting **best use of ClickHouse** and **best traced agent (Langfuse)**. Solo. Hard stop **17:45**. Submit ONE repo link. No LangChain.

**The one use case:** when a substitution happens, tell a **Fulham fan** in plain words: why (tactical / fatigue / injury, hedged), what changes (shape), the two players, momentum, then a "is it working?" follow-up 10 match-minutes later. Everything else is out of scope.

## Session protocol (do this every session)
1. Read `.claude/LOG.md` (a SessionStart hook stamps a new session header automatically).
2. Under that header, log what you do as you go: one line per meaningful step (`- HH:MM did X / decided Y / blocked on Z`).
3. Before ending, log the current state + next step.
4. Decisions that change the spec → update the relevant `.claude/docs/*.md` file AND log it.

## Docs (read the one you need, not all)
| File | Read when |
|---|---|
| `.claude/docs/plan-and-demo.md` | Brief, judging, build order / cut list, demo script, non-goals |
| `.claude/docs/architecture.md` | Workflows, activities, Temporal rules, Langfuse tracing |
| `.claude/docs/substitution-logic.md` | The match's subs, reason rules, shape, players, momentum, follow-up, card rules |
| `.claude/docs/data.md` | StatsBomb loader notes, ClickHouse schema, idempotency |
| `.claude/docs/premortem-postmortem.md` | Demo risks + pre-flight checklist, build post-mortem, edge cases, where to trace failures |
| `.claude/docs/resources.md` | Hackathon kit: rules, credit links, Temporal-for-Claude-Code setup, data sources |

## Settled decisions (do not re-litigate)
| Area | Decision |
|---|---|
| User | Fan in the stand, on their phone, live |
| Fan team | **Hard-coded Fulham**. "we"/"our". One `CoachWorkflow` per replay; no team picker |
| Match | StatsBomb open data: Fulham 0-1 Arsenal, 9 May 2004, `match_id 3749603` (comp 2 / season 44), replayed at ~60x |
| Bench history | StatsBomb only (`3749192` + Arsenal's other 2003/04 matches). No history → describe the player's job from position. **Never invent stats** |
| Double subs | Same team + same minute = one `SubstitutionWorkflow`, one card |
| Reason | **Deterministic rules in an activity, not the LLM.** Claude only writes words |
| Injury | Always hedged. Never fires in this match → unit test with a made-up case |
| Ground truth | StatsBomb `substitution.outcome` stored next to our verdict (ClickHouse + Langfuse) |
| Orchestration | Temporal Python SDK, `temporal server start-dev` |
| LLM | Anthropic SDK, `max_retries=0` — Temporal owns retries |
| Data | ClickHouse (Cloud via clickhou.se/london-hack, local Docker fallback) |
| Tracing | Langfuse SDK directly. Keys in `.env`, never committed |
| Front end | FastAPI + one HTML page: title (left), phone with visual cards (middle), Demo control panel (right). API manages the worker subprocess. Local only |
| Submission | Public GitHub repo **https://github.com/sunilramjali/why-coach**. **No Vercel** |
| Infra | ClickHouse Cloud primary, Docker fallback. Langfuse Cloud. Anthropic key from hackathon credits. Keys only in `.env` (user fills it) |
| Model | `COACH_MODEL` default `claude-haiku-5-5`, **thinking disabled + effort low** (`COACH_THINKING`, `COACH_EFFORT`); empty/refusal → retry; Claude gets curated `_card_facts`, never raw rows |
| Retries | Claude (`write_card`): 5 attempts (~15 s) then `fallback_card`. ClickHouse activities: ≤5 s interval, unlimited attempts, 2 min schedule-to-close |
| Demo scenarios | normal, claude_blip, worker_crash, clickhouse_outage, claude_down (+ 70' coach-vs-StatsBomb note). One match at a time |
| Langfuse | Session per match, trace per sub, scores (agrees_with_statsbomb, jargon_free, word_count, within_50_words, needed_retry, fell_back, latency_ms), `incidents` trace per match. Claude Code plugin installed but **disabled** |
| Player roles | Incoming role = usual position in other StatsBomb matches; else `data/squad_positions.json` (McBride, John). Never stats |
| Replay | **One durable timer + one batched `record_events` activity per match-minute** (not per event — history size). `start_minute` input (default 50): earlier events bulk-loaded, no timers |
| Sub grouping | A sub group closes when its match-minute batch is processed (falls out of per-minute batching) |
| Follow-up | Fires at min(sub minute + 10, final whistle). After full time the card says "At full time: …" |
| Cards for | All subs, both teams. Arsenal subs written as "they" |
| Process | Claude builds in build order and logs each step; user handles keys/signups and tests each piece. Record a backup demo video ~17:35 |

## Hard rules
- Temporal: **all I/O in activities**; workflows hold only IDs; only `workflow.now()` / `workflow.sleep()` — no `time`, `random`, `datetime.now()` in workflow code.
- Retry: see Retries row. Faults per run via `CoachInput.scenario` (`CHAOS_FAIL_FIRST_ATTEMPT=1` still works globally).
- All sub features are **SQL in ClickHouse**, not pandas. ReplacingMergeTree for idempotency; read with `FINAL`.
- Langfuse (SDK v5: `get_client()`, `LANGFUSE_BASE_URL`): `flush()` at the end of every activity. `session_id` = coach workflow id, metadata includes `attempt`.
- Cards: ≤ ~50 words, no jargon (no xG, PPDA, low block…), hedged reasons, human numbers, prompt forbids facts not in the `sub_analysis` JSON.
- Never commit `.env`. Commit `data/` slices (venue wifi may die).
- When short on time, cut in this order: phone page polish → bench history → `measure_impact` detail.

## Commands
Run: `uv run uvicorn api.main:app --port 8000` (starts the worker too). Never `pkill -f` a pattern that appears in your own command line (use `[u]vicorn`). See `README.md` for the rest. Use `uv` (system Python is 3.9 — too old); Python 3.12.
Installed: temporalio 1.38, anthropic 2.22, **langfuse 5.3** (check the current SDK API via docs, don't assume v2/v3 decorators).
Workflow files import activities/clients inside `with workflow.unsafe.imports_passed_through():`.
