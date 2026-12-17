# why-coach ⚽

**"What did that sub just do?"** — a coaching companion for Fulham fans. The moment a substitution happens, it explains on your phone, in plain language: why the manager did it (tactical / fatigue / injury), how the shape changes, how the two players were doing, who's on top, and 10 match-minutes later, whether it's working.

Built for kickoff() Hack Night (Craven Cottage) on **Temporal** (durability), **ClickHouse** (live match maths) and **Langfuse** (tracing every card), with Claude writing the words.

Demo match: Fulham 0-1 Arsenal, 9 May 2004 (StatsBomb open data), replayed at 60x.

> No `ANTHROPIC_API_KEY`? Cards fall back to a plain template so the pipeline still runs. No Langfuse keys? Tracing is skipped.

> Status: demo-ready (kickoff() Hack Night, 17 Dec 2026). Build history: `.claude/LOG.md`.

## The demo page
http://localhost:8000: title and the ClickHouse line on the left, a phone showing the fan's feed in the middle, and the **Demo control** panel on the right (scenario buttons, a ⏸ Pause / ▶️ Play toggle, 🔄 Reset (stops running match workflows, restarts ClickHouse + worker if needed, clears the phone), worker status and kill/start buttons, a live "What's happening" log, and links to the Temporal UI and Langfuse). It fits one window.

Each card on the phone is visual:
- a heading strip: type, team and minute;
- the players off and on, with their positions;
- chips for the reason and how sure the coach is;
- a before/after mini-pitch for the shape, with new players in yellow;
- a momentum bar, Fulham blue against Arsenal red;
- on follow-ups, a verdict badge (✅ / ⏳ / ✖) and touches bars for the new players;
- Claude's words under "Coach says".

Open an existing match with `/?coach=<coach id>&replay=<replay id>`, and add `&tall=1` to show the whole feed at once.

## How it works
1. `MatchReplayWorkflow` replays StatsBomb events on durable timers and writes them to ClickHouse.
2. Each sub (double subs grouped) starts a `SubstitutionWorkflow`: deterministic rules in SQL decide the reason, shape, momentum; a durable 10-minute timer triggers the follow-up.
3. `CoachWorkflow` (the Fulham fan) has Claude turn each analysis into a short card, traced in Langfuse.
4. The phone page polls FastAPI, which queries the coach workflow's feed. The API also runs the worker process.

**Claude settings:** `claude-haiku-5-5` with thinking off and `effort: low`, about 1.2 s per card. Claude gets a short list of plain facts (who's leading, positions, momentum in words) and never sees raw rows. An empty reply or a refusal counts as a failure and is retried. If Claude keeps failing, the coach falls back to a rules-only card.

**Where facts come from:** StatsBomb open data only. A substitute's role comes from his usual position in his other 2003/04 matches. McBride and Collins John have no other matches, so their roles come from `data/squad_positions.json`, which holds squad-list positions and no stats.

## Prerequisites
- [uv](https://docs.astral.sh/uv/) (Python 3.12 is installed by uv)
- Temporal CLI (`brew install temporal`)
- ClickHouse: a Cloud service **or** Docker running (this Mac uses `colima start`)
- API keys: Anthropic, Langfuse (public + secret), ClickHouse credentials

## Setup
```bash
cp .env.example .env          # fill in keys
uv sync
temporal server start-dev --db-filename .temporal.db   # terminal 1 — UI at http://localhost:8233
# local ClickHouse fallback (matches .env.example's Docker comment):
docker run -d --name tc-clickhouse -p 8123:8123 -e CLICKHOUSE_PASSWORD=local clickhouse/clickhouse-server
uv run python prep/load_match.py --reset   # create tables + load bench history
```

## Run
```bash
uv run uvicorn api.main:app --port 8000  # also starts + manages the Temporal worker
open http://localhost:8000                # phone + demo control panel
# headless alternative (set MANAGE_WORKER=0 for the API, run the worker yourself):
uv run python -m coach.worker
uv run python -m coach.replay --start 50 --speed 60 --scenario normal
uv run python -m coach.feed               # print the latest coach's cards
```

## Demo scenarios (buttons beside the phone)
| Button | What breaks | What you see |
|---|---|---|
| ✅ Normal match | nothing | 8 cards: 4 subs + 4 "is it working?" follow-ups |
| 🔌 Claude blip | every card's first Claude call fails | "recovered on attempt 2" on each card; ERROR then success in Langfuse |
| 💥 Worker crash | worker SIGKILLed at 60' while the 57' follow-up timer is pending; restarted 10 s later | follow-up still lands; timer visible in Temporal UI |
| 🗄 ClickHouse outage | DB container stopped ~6 s around the 57' sub | data activities retry (patient policy), cards arrive late but complete |
| ⚠️ Claude down too long | first card fails all 5 attempts | coach degrades to a basic rules-only card (amber) and the match carries on |
| 🤔 Coach vs StatsBomb | (always) | blue note on the 70' card: our rules say fatigue, StatsBomb's label says tactical |

Retry policies: Claude = 5 attempts (~15 s) then fallback; ClickHouse = retry every ≤5 s for up to 2 min.

## Langfuse: what's traced
- One **session per match** (the coach workflow id): Sessions → latest.
- One **trace per sub**: `analyse_sub` (fired rules, reason, StatsBomb label) → `write_card` generations (prompt, card, tokens, latency, attempt; failed attempts = ERROR) → `fallback_card` if Claude stayed down.
- **Scores**: `agrees_with_statsbomb`, `jargon_free`, `word_count`, `within_50_words`, `needed_retry`, `fell_back`, `latency_ms`.
- An **`incidents` trace per match**: kick-off, worker killed/back, ClickHouse stopped/back, "X recovered on attempt N".
- Filter by tag `touchline-coach`.

Risks, pre-flight checklist and post-mortem: `.claude/docs/premortem-postmortem.md`.

## Tests
```bash
uv run pytest
```

## Data & licence
Match data: [StatsBomb open data](https://github.com/statsbomb/open-data), non-commercial use only. A real product would need a paid live feed.

## For contributors / Claude
Project instructions: `.claude/CLAUDE.md`. Design docs: `.claude/docs/`. Session log: `.claude/LOG.md`.
