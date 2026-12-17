# Pre-mortem, post-mortem, edge cases (2026-12-17)

## Pre-mortem: "it's 17:50 and the demo failed. Why?"
| # | Failure | Likelihood | Mitigation in place | If it happens on stage |
|---|---|---|---|---|
| 1 | Venue wifi dies → Claude unreachable | Med | Claude retries 5× (~15 s) then **fallback card** (rules-only words); match carries on | Say "this is the degrade path"; or blank `ANTHROPIC_API_KEY` in `.env` → instant template cards |
| 2 | Langfuse unreachable | Med | Tracing is fire-and-forget (OTel export); app never waits on it | Show traces from an earlier run (they're already in the project) |
| 3 | Laptop asleep / Temporal dev server or ClickHouse container died | Med | — | Pre-flight checklist below, 5 min before judging |
| 4 | Two scenarios overlap (crash/outage hits both) | Med → Low | Page locks scenario buttons until 8 cards | Wait for the match to end |
| 5 | Orphan worker from an earlier run → "kill worker" doesn't really crash | Low | API kills stale `coach.worker` processes on startup | Kill button + check the red dot |
| 6 | ClickHouse restarts slowly → outage exhausts retries | Low | ClickHouse activities: retry every ≤5 s for 2 min | Wait; cards arrive late |
| 7 | Claude writes a wrong fact (e.g. who's winning) | Low | Curated facts (`leading_team`, positions), "only these facts" prompt, jargon/length scores | Point at the facts JSON in the Langfuse trace |
| 8 | Judge asks "how often is it right?" | High | `agrees_with_statsbomb` score: 3/4; 70' disagreement shown on the card | "We show our misses, with the reasoning" |
| 9 | Judge asks "is this live data?" | High | — | StatsBomb open data replay; live needs a paid feed (Opta/StatsBomb), the main cost |
| 10 | Screen too small for phone + panel | Low | Panel sits beside the phone (needs ~900 px width) | Zoom out (Cmd -) |

### Pre-flight (5 min before judging)
1. `docker ps` shows `tc-clickhouse` Up (else `colima start && docker start tc-clickhouse`).
2. Temporal UI http://localhost:8233 loads (else `temporal server start-dev --db-filename .temporal.db`).
3. http://localhost:8000 shows a green worker dot (else restart `uv run uvicorn api.main:app --port 8000`).
4. Run ✅ Normal match once; 8 cards.
5. Langfuse tab open on Sessions; Temporal UI tab open.
6. Backup video ready.

## Post-mortem: what went wrong during the build (and the fix)
| What happened | Root cause | Fix | Lesson |
|---|---|---|---|
| Every sub looked like-for-like | StatsBomb gives subs the off player's slot | Incoming role from player's other matches; squad positions file for McBride/John (Q19) | Check data semantics before writing rules |
| 57' card said "a knock looks likely" | Unknown roles → only the "before 60'" injury rule fired; Claude ignored the hedge | Squad positions; pre-hedged `reason` phrase passed to Claude | Give the LLM the exact words for uncertainty |
| Empty cards | Haiku 5.5 thinks by default; thinking used all 300 `max_tokens` | `thinking: disabled` + `effort: low` (~1.2 s vs 4.7 s); empty/refusal → retry | Read the model's docs, not memory |
| "Arsenal chasing a deficit", "0-1 down", "momentum 46 to 31" | Raw rows + fan-side numbers confused Claude | Curated `_card_facts` (who leads, positions, words not numbers) | Feed facts, not data dumps |
| Concurrent-query error | One ClickHouse client shared across activity threads | Client per thread | Thread pool ⇒ per-thread clients |
| Follow-up before the next sub | Replay clock drifted (activity time added to timers) | Fixed schedule from `workflow.now()`; coach pops earliest minute; page inserts by minute | Schedule from a fixed origin |
| ClickHouse outage killed the match | One retry policy for all activities; CH restart > 15 s | Per-dependency policies (DB patient, Claude strict + fallback) | Retry policy is per dependency |
| One failed card would kill the coach | No handling of exhausted retries | `ActivityError` → `fallback_card` | Degrade, don't die |
| `pkill -f` killed my own shell | Pattern matched the command line running it | Use `[x]` bracket trick | — |
| `temporal` CLI TLS handshake error | Local CLI env/config | Use Python client (`coach.feed`) | — |

## Edge cases
| Case | Behaviour |
|---|---|
| Double sub (same team + minute) | One workflow, one card (57') |
| Follow-up after full time | Fires at the final whistle, "At full time" headline (86' → 93') |
| Player with no history and no squad entry | Role unknown → no like-for-like rule; card says "fresh pair of legs" |
| Injury | Rule exists, always hedged ("could be a knock"); never fires in this match → unit test |
| Half-time sub | Tactical +2 unless injury signals (not in this match) |
| Claude refusal / empty text | Treated as failure → retry → fallback |
| Worker dies mid-timer | Timer is server-side; fires when a worker returns |
| ClickHouse down | DB activities retry ≤2 min; `measure_impact` also waits until the replay has written its minute |
| Langfuse keys missing | Tracing skipped, app works |
| Anthropic key missing | Template cards, app works |
| ClickHouse Cloud instead of Docker | Outage button logs "could not stop container" and does nothing |
| Re-running a match | New run id → new workflow ids; ClickHouse rows replaced (ReplacingMergeTree) |

## Traceability: where to look when something broke
| Question | Where |
|---|---|
| Did the worker crash / when did it come back? | Page "What's happening" log; Langfuse session → `incidents` trace |
| Which step retried, how many times? | Langfuse `incidents`: "… recovered on attempt N"; Temporal UI → workflow → event history (ActivityTaskFailed/Started) |
| Did Claude fail? | Langfuse `write_card` generations with level ERROR + status message; score `needed_retry` |
| Was a card a fallback? | Amber card on the phone; Langfuse score `fell_back` = 1 + `fallback_card` span + ERROR incident |
| Was the reasoning right? | Langfuse `analyse_sub` output: fired signals, scores, `agrees_with_statsbomb` |
