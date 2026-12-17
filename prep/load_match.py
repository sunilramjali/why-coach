"""Create ClickHouse tables and load player_history (bench record before the match date).

Usage:
  uv run python prep/load_match.py                 # tables + history from data/player_history.json
  uv run python prep/load_match.py --rebuild DIR   # recompute history from StatsBomb event files in DIR
  uv run python prep/load_match.py --reset         # also wipe match_events/sub_analysis/coach_messages
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from coach.config import DATA, MATCH_ID, ROOT, ch  # noqa: E402
from coach.statsbomb import display_names, role_of  # noqa: E402

HISTORY_FILE = DATA / "player_history.json"


def create_tables(reset: bool) -> None:
    c = ch()
    for stmt in (ROOT / "coach" / "schema.sql").read_text().split(";"):
        if stmt.strip():
            c.command(stmt)
    if reset:
        for t in ("match_events", "sub_analysis", "coach_messages"):
            c.command(f"TRUNCATE TABLE {t}")


def rebuild_history(folder: Path) -> list[dict]:
    """Bench record per player of our match, from every earlier match file in folder (+ data/events)."""
    target = json.load(open(DATA / "lineups" / f"{MATCH_ID}.json"))
    ids = {p["player_id"]: (p.get("player_nickname") or p["player_name"], t["team_name"]) for t in target for p in t["lineup"]}
    matches = {m["match_id"]: m for m in json.load(open(DATA / "matches" / "2" / "44.json"))}
    files = {int(p.stem): p for p in list(folder.glob("*.json")) + list((DATA / "events").glob("*.json"))}
    stats = defaultdict(lambda: {"sub_apps": 0, "sub_goals": 0, "sub_assists": 0, "mins": [], "apps": 0})
    usual = defaultdict(Counter)  # player_id -> position counts in OTHER matches (StatsBomb gives subs the off player's slot)
    for mid, path in files.items():
        if mid == MATCH_ID or mid not in matches or matches[mid]["match_date"] >= "2004-05-09":
            continue
        ev = json.load(open(path))
        end = max(e["minute"] for e in ev)
        on_at = {}
        for e in ev:
            t = e["type"]["name"]
            if t == "Starting XI":
                for x in e["tactics"]["lineup"]:
                    if x["player"]["id"] in ids:
                        stats[x["player"]["id"]]["apps"] += 1
            if t == "Substitution":
                pid = e["substitution"]["replacement"]["id"]
                on_at[pid] = e["minute"]
                if pid in ids:
                    s = stats[pid]
                    s["apps"] += 1
                    s["sub_apps"] += 1
                    s["mins"].append(end - e["minute"])
            pid = (e.get("player") or {}).get("id")
            if pid in ids and e.get("position"):
                usual[pid][e["position"]["name"]] += 1
            if pid in on_at and pid in ids:
                if t == "Shot" and e["shot"]["outcome"]["name"] == "Goal":
                    stats[pid]["sub_goals"] += 1
                if t == "Pass" and e["pass"].get("goal_assist"):
                    stats[pid]["sub_assists"] += 1
    out = []
    for pid, (name, team) in ids.items():
        s = stats.get(pid, {"sub_apps": 0, "sub_goals": 0, "sub_assists": 0, "mins": [], "apps": 0})
        out.append({
            "match_id": MATCH_ID, "player": name, "team": team,
            "sub_apps": s["sub_apps"], "sub_goals": s["sub_goals"], "sub_assists": s["sub_assists"],
            "avg_sub_mins": round(sum(s["mins"]) / len(s["mins"])) if s["mins"] else 0,
            "apps": s["apps"],
            "position": role_of(usual[pid].most_common(1)[0][0]) if usual[pid] else "",
        })
    HISTORY_FILE.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", type=Path)
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()
    create_tables(a.reset)
    hist = rebuild_history(a.rebuild) if a.rebuild else json.loads(HISTORY_FILE.read_text())
    cols = list(hist[0].keys())
    ch().insert("player_history", [[h[c] for c in cols] for h in hist], column_names=cols)
    display_names(MATCH_ID)
    print(f"tables ready; player_history rows: {len(hist)}")


if __name__ == "__main__":
    main()
