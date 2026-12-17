# Architecture, Temporal & Langfuse

_Split from the original spec. Source of truth for how the pieces connect._

## Architecture

```
replay script ──start──▶ MatchReplayWorkflow (1 per match)
                           │ durable timer per event (60x clock)
                           ├─ activity: record_event ─────────────▶ ClickHouse.match_events
                           └─ on sub group (team+minute) ──start child──▶ SubstitutionWorkflow (1 per sub group)
                                                              ├─ activity: analyse_sub ───▶ ClickHouse (features SQL) → sub_analysis
                                                              ├─ signal fan: sub_now(sub_id)
                                                              ├─ timer: 10 match-minutes (durable)
                                                              ├─ activity: measure_impact ▶ ClickHouse → sub_analysis
                                                              └─ signal fan: sub_followup(sub_id)

CoachWorkflow (Fulham fan)
   ├─ on sub_now / sub_followup ─ activity: write_card ──▶ Claude (traced ▶ Langfuse, session = workflow_id)
   ├─ activity: record_message ──────────────────────────▶ ClickHouse.coach_messages
   └─ query feed() ◀── FastAPI ◀── phone page (polls every 2s)
```

- Analysis runs **once per sub group**; wording runs **once per fan**.
- Grouping: replay workflow buffers Substitution events and groups by `(team, minute)` before starting the child. `sub_id = f"{match_id}-{team}-{minute}"`.
- The 10-minute follow-up is a **durable timer**: kill the worker while it's pending, restart, follow-up still lands.

### Temporal rules
- **All I/O in activities.** Workflows only hold IDs: `match_id`, `sub_id`, fan `team`, sequence counter.
- Workflow time only (`workflow.now()`, `workflow.sleep()`); no `time`, `random`, `datetime.now()` in workflow code.
- Match-minute → real seconds is a workflow input (`speed=60`), so 10 match-minutes = 10s.
- Retry policy: initial 1s, backoff 2.0, max 5 attempts. `start_to_close_timeout` 30s for `write_card`.
- Demo fault injection: env `CHAOS_FAIL_FIRST_ATTEMPT=1` makes `write_card` raise on attempt 1 so the retry shows.


## Langfuse
- Each `write_card` = one generation: input = `sub_analysis` JSON + fan team, output = card, model, tokens, latency.
- `session_id = workflow_id`. Metadata: `kind`, `sub_id`, `minute`, `reason`, `statsbomb_label`, **`attempt`** (`activity.info().attempt`).
- Trace `analyse_sub` as a span with fired signals: rules → reason → card.
- **`flush()` at the end of every activity.**
- Stage line: Langfuse stores its traces in ClickHouse since v3.


## Repo layout
```
<repo root>/
  CLAUDE.md
  .env.example           # ANTHROPIC_API_KEY, CLICKHOUSE_*, LANGFUSE_*, TEMPORAL_ADDRESS
  data/                  # statsbomb: events/lineups 3749603 + 3749192, matches/2/44.json (sliced)
  prep/load_match.py     # StatsBomb -> ClickHouse (events, roles, player_history)
  coach/
    workflows.py         # MatchReplayWorkflow, SubstitutionWorkflow, CoachWorkflow
    sub_rules.py         # pure functions: features -> reason/confidence/evidence
    sql.py               # feature + momentum queries
    activities.py        # record_event, analyse_sub, measure_impact, write_card, record_message
    prompts.py
    worker.py
  api/main.py            # GET /feed/{wf}, POST /replay
  web/index.html         # phone frame, polls /feed every 2s
  tests/test_sub_rules.py  # incl. made-up injury case
```

## Changes from grilling (2026-12-17)
- Replay loop is **per match-minute**: `workflow.sleep(60/speed)` then one `record_events(match_id, minute)` activity (bulk insert that minute's events), then start child workflows for any sub groups in that minute. ~45-95 iterations instead of ~3,500 → small history.
- `MatchReplayWorkflow(match_id, speed=60, start_minute=50)`: minutes < start_minute are loaded in one activity with no timers.
- `SubstitutionWorkflow` follow-up: `sleep(min(10, final_minute - sub_minute) * 60/speed)`; `final_minute` passed in as input.
- Cards for both teams' subs; the Fulham fan's `CoachWorkflow` gets signals for all of them.
