"""Feature queries over match_events, run live at the sub minute. All the maths is in ClickHouse."""
from coach.config import ch

# Minute on a continuous match clock: StatsBomb's 2nd-half minutes already continue from 45.


def score_at(match_id: int, minute: int) -> dict[str, int]:
    q = """
    SELECT team, countIf(type = 'Shot' AND outcome = 'Goal') + countIf(type = 'Own Goal For')
    FROM match_events FINAL WHERE match_id = %(m)s AND minute <= %(min)s GROUP BY team
    """
    return {t: int(n) for t, n in ch().query(q, parameters={"m": match_id, "min": minute}).result_rows}


def teams(match_id: int) -> list[str]:
    q = "SELECT DISTINCT team FROM match_events FINAL WHERE match_id = %(m)s AND type = 'Starting XI'"
    return [r[0] for r in ch().query(q, parameters={"m": match_id}).result_rows]


def player_rates(match_id: int, player: str, minute: int) -> dict:
    """Going-off player today: activity per 10 min, first 30 min vs last 15 min before the sub."""
    q = """
    SELECT
      countIf(minute < 30 AND type NOT IN ('Ball Receipt*', 'Substitution')) AS early_actions,
      countIf(minute < 30 AND type = 'Duel') AS early_duels,
      countIf(minute >= %(from)s AND type NOT IN ('Ball Receipt*', 'Substitution')) AS late_actions,
      countIf(minute >= %(from)s AND type = 'Duel') AS late_duels,
      countIf(minute >= %(from)s AND type = 'Duel' AND outcome IN ('Won','Success In Play','Success Out','Success')) AS late_duels_won,
      countIf(minute >= %(from)s AND type = 'Pass') AS late_passes,
      countIf(minute >= %(from)s AND type = 'Pass' AND outcome = 'Complete') AS late_passes_ok,
      countIf(type = 'Foul Won' AND minute >= %(min)s - 5) + countIf(type = 'Injury Stoppage' AND minute >= %(min)s - 5) AS knocks_5,
      countIf(minute >= %(min)s - 5 AND type NOT IN ('Ball Receipt*', 'Substitution', 'Foul Won', 'Injury Stoppage')) AS actions_5,
      anyIf(role, type != 'Substitution' AND role != '') AS role_today,
      avg(x) AS avg_x
    FROM match_events FINAL
    WHERE match_id = %(m)s AND player = %(p)s AND minute <= %(min)s
    """
    frm = max(minute - 15, 0)
    r = ch().query(q, parameters={"m": match_id, "p": player, "min": minute, "from": frm}).named_results()
    row = next(iter(r))
    late_span = max(minute - frm, 1)
    early_span = min(30, minute) or 1
    row["early_per10"] = round((row["early_actions"] + row["early_duels"]) / early_span * 10, 1)
    row["late_per10"] = round((row["late_actions"] + row["late_duels"]) / late_span * 10, 1)
    return row


def momentum(match_id: int, fan_team: str, minute: int, window: int = 10) -> dict:
    """Rolling window: share of passes, final-third entries (x<=80 -> end_x>80), shots. -100..+100 for fan_team."""
    q = """
    SELECT team,
      countIf(type = 'Pass') AS passes,
      countIf(type IN ('Pass','Carry') AND x <= 80 AND end_x > 80) AS entries,
      countIf(type = 'Shot') AS shots
    FROM match_events FINAL
    WHERE match_id = %(m)s AND minute > %(lo)s AND minute <= %(hi)s
    GROUP BY team
    """
    rows = {r[0]: r[1:] for r in ch().query(q, parameters={"m": match_id, "lo": minute - window, "hi": minute}).result_rows}
    us = rows.get(fan_team, (0, 0, 0))
    them = next((v for k, v in rows.items() if k != fan_team), (0, 0, 0))

    def share(a, b):
        return 0.0 if a + b == 0 else (a - b) / (a + b)

    score = 0.4 * share(us[0], them[0]) + 0.4 * share(us[1], them[1]) + 0.2 * share(us[2], them[2])
    value = int(round(score * 100))
    word = "on top" if value >= 20 else "under pressure" if value <= -20 else "even"
    return {
        "value": value, "word": word, "window_min": window,
        "us": {"passes": us[0], "final_third_entries": us[1], "shots": us[2]},
        "them": {"passes": them[0], "final_third_entries": them[1], "shots": them[2]},
    }


def on_pitch_roles(match_id: int, team: str, minute: int, exclude: list[str], include: dict[str, str]) -> dict[str, int]:
    """Role counts from the starting XI lineup, minus earlier subs' off players, plus their incoming roles."""
    q = """
    SELECT extra FROM match_events FINAL
    WHERE match_id = %(m)s AND team = %(t)s AND type = 'Starting XI' LIMIT 1
    """
    import json

    lineup = json.loads(ch().query(q, parameters={"m": match_id, "t": team}).result_rows[0][0])["lineup"]
    counts = {"DF": 0, "MD": 0, "FW": 0}
    for p in lineup:
        if p["player"] not in exclude and p["role"] in counts:
            counts[p["role"]] += 1
    for role in include.values():
        if role in counts:
            counts[role] += 1
    return counts


def earlier_subs(match_id: int, team: str, minute: int) -> list[tuple[str, str]]:
    q = """
    SELECT player, JSONExtractString(extra, 'on') FROM match_events FINAL
    WHERE match_id = %(m)s AND team = %(t)s AND type = 'Substitution' AND minute < %(min)s
    """
    return [tuple(r) for r in ch().query(q, parameters={"m": match_id, "t": team, "min": minute}).result_rows]


def sub_events(match_id: int, team: str, minute: int) -> list[dict]:
    q = """
    SELECT player, role, JSONExtractString(extra, 'on') AS on, outcome
    FROM match_events FINAL
    WHERE match_id = %(m)s AND team = %(t)s AND type = 'Substitution' AND minute = %(min)s ORDER BY idx
    """
    return list(ch().query(q, parameters={"m": match_id, "t": team, "min": minute}).named_results())


def history(match_id: int, player: str) -> dict | None:
    q = "SELECT * FROM player_history FINAL WHERE match_id = %(m)s AND player = %(p)s"
    r = list(ch().query(q, parameters={"m": match_id, "p": player}).named_results())
    return r[0] if r else None


def involvement(match_id: int, players: list[str], lo: int, hi: int) -> dict:
    """New players' involvement in (lo, hi]: touches, duels, shots, key passes, avg x."""
    q = """
    SELECT player,
      countIf(type NOT IN ('Ball Receipt*','Substitution')) AS touches,
      countIf(type = 'Duel') AS duels,
      countIf(type = 'Duel' AND outcome IN ('Won','Success In Play','Success Out','Success')) AS duels_won,
      countIf(type = 'Shot') AS shots,
      countIf(type = 'Pass' AND end_x > 102) AS box_passes,
      round(avg(x), 1) AS avg_x
    FROM match_events FINAL
    WHERE match_id = %(m)s AND player IN %(ps)s AND minute > %(lo)s AND minute <= %(hi)s
    GROUP BY player
    """
    rows = ch().query(q, parameters={"m": match_id, "ps": players, "lo": lo, "hi": hi}).named_results()
    return {r.pop("player"): r for r in rows}


def tactical_shift(match_id: int, team: str, lo: int, hi: int) -> str | None:
    q = """
    SELECT JSONExtractString(extra, 'formation') FROM match_events FINAL
    WHERE match_id = %(m)s AND team = %(t)s AND type = 'Tactical Shift' AND minute >= %(lo)s AND minute <= %(hi)s
    ORDER BY idx DESC LIMIT 1
    """
    r = ch().query(q, parameters={"m": match_id, "t": team, "lo": lo, "hi": hi}).result_rows
    return r[0][0] if r else None
