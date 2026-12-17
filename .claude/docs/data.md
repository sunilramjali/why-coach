# Data: StatsBomb + ClickHouse

## StatsBomb notes (for the loader)
- Substitution event: `player.name` = off, `substitution.replacement.name` = on, `substitution.outcome.name` = Tactical/Injury.
- `Starting XI` and `Tactical Shift` events: `tactics.formation` (e.g. 451) and `tactics.lineup` (player + position).
- Pitch is 120 x 80; `location` is from the acting team's attacking direction. Final third = x > 80.
- Goals: `Shot` with `shot.outcome.name == "Goal"`, plus `Own Goal For`. Score at any minute = count before it.
- Time: `period`, `minute`, `second`. Replay order = `index`.
- Role map from position name: Goalkeeper → GK; contains "Back" → DF; contains "Midfield" → MD; contains "Wing" / "Forward" / "Striker" → FW.
- Shell `curl` from raw.githubusercontent.com works (~3 MB per match). Commit the sliced files to `data/` in case venue wifi dies.

## ClickHouse
```sql
CREATE TABLE match_events (
  match_id UInt32, event_id String, idx UInt32, period UInt8, minute UInt8, second UInt8,
  type String, sub_type String, team String, player String, role String,
  x Float32, y Float32, ts DateTime64(3)
) ENGINE = ReplacingMergeTree ORDER BY (match_id, idx);

CREATE TABLE sub_analysis (
  match_id UInt32, sub_id String, minute UInt8, team String,
  players_out Array(String), players_in Array(String),
  reason String, confidence String, evidence String,          -- JSON list of fired signals
  statsbomb_label String,
  shape_before String, shape_after String,
  out_today String, in_history String,                        -- JSON
  momentum_before Int16, momentum_after Nullable(Int16), verdict Nullable(String),
  ts DateTime64(3)
) ENGINE = ReplacingMergeTree ORDER BY (match_id, sub_id);

CREATE TABLE player_history (            -- from other StatsBomb matches, before match date
  match_id UInt32, player String, team String,
  sub_apps UInt8, sub_goals UInt8, sub_assists UInt8, avg_sub_mins UInt8, position String
) ENGINE = ReplacingMergeTree ORDER BY (match_id, player);

CREATE TABLE coach_messages (
  workflow_id String, seq UInt32, fan_team String, sub_id String, kind String,  -- sub_now | sub_followup
  minute Float32, text String, model String,
  input_tokens UInt32, output_tokens UInt32, latency_ms UInt32, attempt UInt8, ts DateTime64(3)
) ENGINE = ReplacingMergeTree ORDER BY (workflow_id, seq);
```
- **Idempotency**: ReplacingMergeTree keys stop retried activities duplicating rows. Read with `FINAL` where it matters.
- All sub features are **SQL in ClickHouse**, not pandas: real-time window queries at the sub minute.
- Stretch: "subs board" query (our reason vs StatsBomb label, card latency).


## As built (schema: `coach/schema.sql`)
- **`match_events`** adds `player_id`, `end_x`/`end_y` (end of passes and carries, used for final-third entries), `outcome` and `extra` (JSON: the replacement player for subs, formation and lineup for Starting XI and Tactical Shift). Players are stored under StatsBomb's short display name (the nickname where there is one).
- **`sub_analysis`** uses `ReplacingMergeTree(ts)` and adds a `followup` JSON column (shape_change, flavour, score, momentum, scores, and `after` for follow-ups).
- **`player_history`** adds `apps`. Its `position` is the role from the player's most common position in his other matches.
- **Files:**
  - `data/player_history.json` (27 rows) is committed, so the 37 Arsenal match files don't need to be.
  - `data/squad_positions.json` holds squad-list roles for players with no other StatsBomb match.
- **Rebuild:** `uv run python prep/load_match.py --rebuild <dir of StatsBomb event files> --reset`
