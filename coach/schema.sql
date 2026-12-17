CREATE TABLE IF NOT EXISTS match_events (
  match_id UInt32, event_id String, idx UInt32, period UInt8, minute UInt8, second UInt8,
  type LowCardinality(String), sub_type String, team LowCardinality(String),
  player String, player_id UInt32, role LowCardinality(String),
  x Float32, y Float32, end_x Float32, end_y Float32,
  outcome String, extra String,
  ts DateTime64(3) DEFAULT now64(3)
) ENGINE = ReplacingMergeTree ORDER BY (match_id, idx);

CREATE TABLE IF NOT EXISTS sub_analysis (
  match_id UInt32, sub_id String, minute UInt8, team String,
  players_out Array(String), players_in Array(String),
  reason String, confidence String, evidence String,
  statsbomb_label String,
  shape_before String, shape_after String,
  out_today String, in_history String,
  momentum_before Int16, momentum_after Nullable(Int16), verdict Nullable(String),
  followup String DEFAULT '',
  ts DateTime64(3) DEFAULT now64(3)
) ENGINE = ReplacingMergeTree(ts) ORDER BY (match_id, sub_id);

CREATE TABLE IF NOT EXISTS player_history (
  match_id UInt32, player String, team String,
  sub_apps UInt8, sub_goals UInt8, sub_assists UInt8, avg_sub_mins UInt8, apps UInt8, position String
) ENGINE = ReplacingMergeTree ORDER BY (match_id, player);

CREATE TABLE IF NOT EXISTS coach_messages (
  workflow_id String, seq UInt32, fan_team String, sub_id String, kind String,
  minute Float32, text String, model String,
  input_tokens UInt32, output_tokens UInt32, latency_ms UInt32, attempt UInt8,
  ts DateTime64(3) DEFAULT now64(3)
) ENGINE = ReplacingMergeTree ORDER BY (workflow_id, seq);
