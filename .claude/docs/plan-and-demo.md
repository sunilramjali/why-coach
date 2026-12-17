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

## 2-minute demo script (updated 17:10: buttons, visual cards, Langfuse scores)
Setup: http://localhost:8000 full screen (phone + Demo control). Tabs ready: Temporal UI (localhost:8233), Langfuse → Sessions.

1. **(15 s) Hook.** "Every Fulham fan's asked 'why's he taking him off?' The manager knows, you don't. This coach tells you the second it happens." Point at the phone: Fulham fan, Fulham v Arsenal 2004.
2. **(30 s) 💥 Worker crash button.** At 57' the double-sub card lands: *John & McBride on*, 🧠 Tactical · Likely · going for it, mini-pitch 4-5-1 → 4-3-3 (yellow = new strikers), momentum bar. At 60' the worker is SIGKILLed: red dot, "Coach reconnecting…". "The 10-minute follow-up timer lives in Temporal, not my process." 10 s later the worker's back and the **⏱ 10-minute check** still lands: ⏳ Too early to tell, McBride 20 touches vs John 6.
3. **(20 s) Reading the game.** Scroll to 77'/86': Arsenal add defenders, "protecting the lead / game management", extra defender on the pitch. Point at the **blue note on 70'**: "we read tired legs, StatsBomb says tactical. We agree on 3 of 4 and we show the miss."
4. **(30 s) Langfuse.** Sessions → this match: one trace per sub, `analyse_sub` (which rules fired) → `write_card`. Open the **incidents** trace: kick-off → worker killed → worker back. Show scores: `agrees_with_statsbomb`, `jargon_free`, `needed_retry`.
5. **(15 s) If time / if asked "what if Claude's down?"** 🔌 Claude blip → "recovered on attempt 2" on every card, ERROR → success in Langfuse. ⚠️ Claude down too long → amber basic card, match carries on.
6. **(10 s) Close.** "A companion has to last the whole match. Temporal keeps it alive, ClickHouse does the maths live, Langfuse shows every step, and when something breaks you can see exactly what and when."

Backup: 🗄 ClickHouse outage (for the ClickHouse award): DB down ~6 s, cards arrive late but complete; incidents trace shows "record_events recovered on attempt N".
Pre-flight checklist: `.claude/docs/premortem-postmortem.md`.

## Judge's watch-outs
- No fatigue or injury sub in this match. If asked: show the rule + unit test.
- Fulham bench history is thin by design of the data; the role line covers it.
- Business: StatsBomb open data is non-commercial only. A real product needs a paid live feed (Opta/StatsBomb) — the main cost and barrier.

## Non-goals
Injury diagnosis or prediction, general commentary, stats Q&A, team picker, push notifications, auth, multiple matches, live third-party feed, Vercel deploy.
