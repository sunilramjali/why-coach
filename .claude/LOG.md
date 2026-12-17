# Project log

Append-only. A SessionStart hook adds a `## Session <timestamp>` header each time Claude Code starts here; Claude logs steps underneath. Newest at the bottom.

## Session 2026-12-17 15:47 (setup)
- 15:50 Environment check: temporal CLI 1.10.2 ✅, uv 0.12.4 ✅, docker installed but **daemon down**, system python 3.9 (use uv + 3.12), no clickhouse CLI, no API keys in env, not a git repo yet. StatsBomb raw GitHub reachable ✅.
- 15:52 Split `touchline-coach-CLAUDE.md` into `.claude/CLAUDE.md` + `.claude/docs/{plan-and-demo,architecture,substitution-logic,data}.md`. Added README.md, LOG.md, SessionStart hook. Deleted the original spec.
- 15:55 Grilling round 1 sent to user (open decisions: repo root/name, ClickHouse cloud vs docker, keys, Langfuse cloud vs self-host, model, fixture/time budget). Awaiting answers.
- 16:00 User added `resource/temporal.md` + kit repo (malgamves/cottage-classico). Summarised into `.claude/docs/resources.md`. Findings: submit = repo OR live URL; "Vercel" in temporal.md is the Vercel AI SDK (TS), not hosting; Temporal Claude Code plugin + docs MCP available; Anthropic $200 credit link. Grilling round 2 sent (Vercel, Temporal plugin/MCP).
- 16:08 User answered Q1–Q16 all "yes" (see CLAUDE.md settled table + architecture.md "Changes from grilling"). Done: `git init`, `.gitignore`, `.env.example`, `.mcp.json` (temporal-docs), `pyproject.toml`, `uv sync` (py3.12; temporalio 1.38, anthropic 2.22, langfuse 5.3), folder skeleton.
- 16:10 User asked for a more recent Fulham match. Checked: StatsBomb open data has no current PL season (only 03/04 + 15/16 for men's PL). FPL API works: last Fulham game GW15 Fulham 0-2 Brentford (12 Dec 2026) — per-player minutes/goals only, no event stream; football-data.co.uk E0.csv = match totals only. Q17 sent (keep 2004 as engine).
- 16:14 Ran user's setup jobs: Temporal Claude Code plugin installed (user scope, needs restart), `.env` created from example (keys still empty — user fills), Docker runtime = **colima** (no Docker Desktop) starting in background, `temporal server start-dev --db-filename .temporal.db` running (UI :8233). Q17/Q18 still awaiting answer.
- 16:16 Docker (colima) up; Temporal dev server up (localhost:7233, UI http://localhost:8233). Starting local ClickHouse fallback container `tc-clickhouse` (8123/9000, user default / pw `local`).
- 16:10 (actual clock; earlier timestamps were estimates) Q17 yes (keep 2004 match), Q18 yes → building. `.env` → local ClickHouse (`tc-clickhouse`) until Cloud creds. Data downloaded to `data/` (3749603, 3749192, matches/2/44.json); 37 Arsenal history matches in scratchpad only.
- 16:12 Wrote `coach/config.py`, `coach/statsbomb.py`, `coach/schema.sql` (added player_id, end_x/end_y, outcome, extra cols), `prep/load_match.py`. Tables created, `data/player_history.json` (27 rows) committed.
- 16:14 FINDING: StatsBomb assigns subs the off-player's slot → role-change rule would never fire. Fix: incoming role = usual position from other matches, fallback avg-x vs replaced player. Documented in substitution-logic.md.
