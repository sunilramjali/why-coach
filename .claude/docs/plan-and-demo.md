# Build plan, demo & judging

Hackathon: **kickoff() Hack Night, Craven Cottage**. Challenge: **"Build a coach" (Temporal)**, *a coaching companion for fans, made durable with Temporal*.
Also targeting the two open awards: **best use of ClickHouse** and **best traced agent (Langfuse)**. No LangChain.

- Solo build. Hack is live; hard stop **5:45pm**. Submit ONE link (repo).
- Judges give each builder **2 minutes**. Scored on: does it work (live demo > slides), is it matchday, is the tech used well, is it creative. **Temporal's wish breaks a tie.**
- Brief: "Player fatigue, injuries and tactics are hard to model and even harder to explain. Build a coaching companion that gives fans professional-level insight into the game, and make it durable with Temporal."

## Build order (~2h left; cut from the bottom)
| Time | Step |
|---|---|
| now → 16:10 | Temporal dev server, ClickHouse tables, StatsBomb loader |
| 16:10 → 16:40 | Replay workflow + sub grouping (team+minute) → child workflows |
| 16:40 → 17:05 | `analyse_sub`: rules, shape, momentum, bench line. Print all 4 sub groups and eyeball |
| 17:05 → 17:25 | `CoachWorkflow` + `write_card` (Claude + Langfuse) + follow-up timer |
| 17:25 → 17:35 | Phone page + FastAPI |
| 17:35 → 17:45 | Rehearse kill-the-worker once, push, submit |

Cut first if late: phone page polish → bench history (use role line only) → `measure_impact` detail.

## 2-minute demo script
1. (15s) "Every Fulham fan's asked 'why's he taking him off?' The manager knows. You don't. This coach tells you, the second it happens, right here at the Cottage." Phone frame, Fulham fan, Fulham v Arsenal 2004.
2. (35s) Replay at 60x. 57' double sub → card lands in seconds: going for it, two strikers, McBride's a target man, momentum.
3. (25s) 86' Ljungberg → Keown → different read: Arsenal shutting up shop. Shows it's reading the game. "Our rules agree with StatsBomb's own label on 3 of 4 subs. At 70' we say tired legs, StatsBomb says tactical: here's the trace showing exactly which signals fired." (Verified 16:12: 70' Reyes → fatigue/likely.)
4. (30s) **Kill the worker** while the 57' follow-up timer is pending. Restart. "10 minutes on: is it working? Not yet." Show the pending timer in Temporal UI and the failed + retried call in Langfuse.
5. (15s) "A companion has to last the whole match. Temporal keeps it alive, ClickHouse does the maths live, Langfuse shows every step."

## Judge's watch-outs
- No fatigue or injury sub in this match. If asked: show the rule + unit test.
- Fulham bench history is thin by design of the data; the role line covers it.
- Business: StatsBomb open data is non-commercial only. A real product needs a paid live feed (Opta/StatsBomb) — the main cost and barrier.

## Non-goals
Injury diagnosis or prediction, general commentary, stats Q&A, team picker, push notifications, auth, multiple matches, live third-party feed, Vercel deploy.
