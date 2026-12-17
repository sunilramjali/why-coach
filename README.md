# touchline-coach ⚽

**"What did that sub just do?"** — a coaching companion for Fulham fans. The moment a substitution happens, it explains on your phone, in plain language: why the manager did it (tactical / fatigue / injury), how the shape changes, how the two players were doing, who's on top, and 10 match-minutes later, whether it's working.

Built for kickoff() Hack Night (Craven Cottage) on **Temporal** (durability), **ClickHouse** (live match maths) and **Langfuse** (tracing every card), with Claude writing the words.

Demo match: Fulham 0-1 Arsenal, 9 May 2004 (StatsBomb open data), replayed at 60x.

> No `ANTHROPIC_API_KEY`? Cards fall back to a plain template so the pipeline still runs. No Langfuse keys? Tracing is skipped.

> Status: in progress. Commands below are the target; check `.claude/LOG.md` for what works right now.

## How it works
1. `MatchReplayWorkflow` replays StatsBomb events on durable timers and writes them to ClickHouse.
2. Each sub (double subs grouped) starts a `SubstitutionWorkflow`: deterministic rules in SQL decide the reason, shape, momentum; a durable 10-minute timer triggers the follow-up.
3. `CoachWorkflow` (the Fulham fan) has Claude turn each analysis into a short card, traced in Langfuse.
4. The phone page polls FastAPI, which queries the coach workflow's feed.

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
uv run python -m coach.worker           # terminal 2
uv run uvicorn api.main:app --port 8000 # terminal 3
open http://localhost:8000               # phone page → press "Kick off"
# or headless:
uv run python -m coach.replay --start 50 --speed 60
uv run python -m coach.feed              # print the latest coach's cards
```

## The durability demo
1. Start a replay. Wait for the 57' double-sub card.
2. Kill the worker (Ctrl-C) while the follow-up timer is pending (visible in Temporal UI).
3. Restart the worker. The "10 minutes on: is it working?" card still arrives.
4. Run with `CHAOS_FAIL_FIRST_ATTEMPT=1` to see a failed + retried Claude call in Langfuse.

## Tests
```bash
uv run pytest
```

## Data & licence
Match data: [StatsBomb open data](https://github.com/statsbomb/open-data), non-commercial use only. A real product would need a paid live feed.

## For contributors / Claude
Project instructions: `.claude/CLAUDE.md`. Design docs: `.claude/docs/`. Session log: `.claude/LOG.md`.
