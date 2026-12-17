# Substitution logic (the core)

## The one use case: "What did that sub just do?"

The moment a substitution happens, the coach tells a **Fulham fan**, in plain friendly language:
1. **Why**: **tactical**, **fatigue** or **injury**? (Best read + how sure: `likely` / `possibly`.)
2. **What changes**: shape before vs after.
3. **The two players**: how the player going off was doing today vs earlier in the match; the player coming on's bench record (or his job, if no history).
4. **Momentum**: who's on top right now.
5. **Follow-up, 10 match-minutes later**: "Is it working?"

Everything else (general commentary, stats Q&A) is **out of scope**. The coach **explains** the manager's decision; it doesn't take questions (ask box = stretch only).


## The match: every sub (verified from StatsBomb events)

| Min | Team | Off → On | StatsBomb label | Our expected read |
|---|---|---|---|---|
| 57' | Fulham | Djetou → Collins John | Tactical | **Double sub, one card.** Tactical: 1-0 down, two midfielders off, two strikers on, "going for it" |
| 57' | Fulham | Inamoto → McBride | Tactical | (same card) |
| 70' | Arsenal | Reyes → Aliadière | Tactical | Like-for-like attacker after 60' → fatigue *possibly*, or tactical |
| 77' | Arsenal | Pirès → Clichy | Tactical | Attacker off, defender on while leading → tactical, protecting the lead |
| 86' | Arsenal | Ljungberg → Keown | Tactical | 85'+ while leading, winger → defender → tactical, "game management" |

Formations: Fulham 4-5-1, Arsenal 4-4-2 (Starting XI). Injury stoppages at 29' (Boa Morte, Campbell), no injury subs.
Other Fulham match `3749192`: Saha → Hayles 75' (Fulham), Gilberto → Kanu 66', Ljungberg → Aliadière 79' (Arsenal), Arsenal Tactical Shift to 4-1-2-1-2 at 68'.

## Substitution logic (the core: build first, check on all 4 sub groups)

All features are SQL over `match_events` at the sub minute.

### 1. Reason: tactical / fatigue / injury
Score each, pick highest, confidence `likely` / `possibly`. **Never state injury as fact.**

| Signal | Points to |
|---|---|
| Sub before 60' that isn't at half-time | injury |
| Player going off was fouled / in an Injury Stoppage in the 5 min before, then few or no actions | injury |
| Like-for-like role swap before 60' | injury |
| Minute ≥ 60 AND player's actions + duels per 10 min in last 15 min ≥ 30% below his first 30 min | fatigue |
| Like-for-like role swap after 60' | fatigue |
| Role changes (e.g. MD off, FW on) | tactical |
| Team behind and sub is more attacking / team ahead and sub is more defensive | tactical |
| Half-time sub | tactical (unless injury signals fire) |
| 85'+ while leading | tactical: "game management" |

For a double sub, score the group: roles off vs roles on combined.
Store `statsbomb_label` alongside `reason`; show agreement in the Langfuse trace.

### 2. Shape change
Count roles on the pitch (DF/MD/FW) just before vs just after → "back four → back three", "extra striker", "like-for-like". If a `Tactical Shift` follows within 2 min, use its formation.

### 3. The two players
- **Going off, today:** actions, duels won, passes completed per 10 min, first 30 min vs last 15 min → plain words ("he'd gone quiet").
- **Coming on:** sub appearances, goals + assists off the bench, average minutes, from the other StatsBomb matches before this date. If none → his job from his position.

### 4. Momentum
Per team, rolling 10-min window: share of passes, entries into the final third (x > 80), shots. Collapse to `momentum` −100..+100 for Fulham + a word: `on top` / `even` / `under pressure`.

### 5. Follow-up (+10 match-minutes)
Momentum after vs before, new players' involvement (touches, duels, shots/key passes), shape held or changed → `it's working` / `too early to tell` / `not yet`. (For 57': Fulham didn't score. "Not yet" is fine and honest.)

## Card rules (what the fan sees)
- Plain English, a mate who coaches. **No jargon**: no xG, PPDA, low block, half-spaces, "transitions".
- From Fulham's side: "we", "our".
- Max ~50 words. One headline + up to 3 short lines.
- Hedge the reason: "looks like", "probably", "could be a knock". Never diagnose.
- Human numbers only: "he'd won 1 of his last 6 battles", not "duel success 16.7%".
- Prompt must forbid any fact not in the `sub_analysis` JSON.

```
🔁 Double change (57'): John and McBride on, Djetou and Inamoto off
Looks like we're going for it: 1-0 down, two midfielders off, two strikers on.
What changes: we've gone to two up top.
McBride's a big target man, so expect us to go longer.
Right now: Arsenal have had most of the ball for 10 minutes.
```
```
⏱ 10 minutes on: is it working?
Not yet. We've got further up the pitch, but no clear chance so far.
```
```
🔁 Ljungberg off, Keown on (86')
Arsenal are shutting up shop: a winger off, a defender on to protect their lead.
Expect them to sit deep. Time for us to throw everything forward.
```


## Build-time finding: roles of players coming on (2026-12-17)
StatsBomb gives every sub the **exact position slot of the player he replaced** (McBride = "Left Center Midfield", Keown = "Right Midfield"), so the raw role map makes every sub look like-for-like. Fix, StatsBomb-only:
- **Player going off**: role of the slot he played today.
- **Player coming on**: `player_history.position` = role of his most common position in his *other* 2003/04 StatsBomb matches (Keown DF, Clichy DF, Aliadière FW).
- **No other matches** (McBride, Collins John): compare average x of his actions after coming on with the player he replaced; ≥ 8 units higher → FW / "more attacking", ≥ 8 lower → DF / "more defensive", else same role. (John 83.5 vs Djetou 62; McBride 79.6 vs Inamoto 72.)
