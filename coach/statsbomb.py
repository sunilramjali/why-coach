"""StatsBomb JSON -> flat rows for ClickHouse. Pure functions, no I/O except file reads."""
import json
from functools import lru_cache

from coach.config import DATA

DUEL_WON = {"Won", "Success In Play", "Success Out", "Success"}


def role_of(position: str | None) -> str:
    if not position:
        return ""
    if position == "Goalkeeper":
        return "GK"
    if "Back" in position:
        return "DF"
    if "Midfield" in position:
        return "MD"
    if any(w in position for w in ("Wing", "Forward", "Striker")):
        return "FW"
    return ""


@lru_cache(maxsize=8)
def load_events(match_id: int, folder: str | None = None) -> list[dict]:
    path = (DATA / "events" / f"{match_id}.json") if folder is None else f"{folder}/{match_id}.json"
    with open(path) as f:
        return json.load(f)


@lru_cache(maxsize=8)
def display_names(match_id: int) -> dict[int, str]:
    """player_id -> short display name (nickname if StatsBomb has one)."""
    path = DATA / "lineups" / f"{match_id}.json"
    if not path.exists():
        return {}
    out = {}
    for team in json.load(open(path)):
        for p in team["lineup"]:
            out[p["player_id"]] = p.get("player_nickname") or p["player_name"]
    return out


@lru_cache(maxsize=8)
def lineup_roles(match_id: int) -> dict[str, str]:
    """display name -> role from the player's first listed position (covers subs coming on)."""
    path = DATA / "lineups" / f"{match_id}.json"
    out = {}
    for team in json.load(open(path)):
        for p in team["lineup"]:
            pos = p.get("positions") or []
            if pos:
                out[p.get("player_nickname") or p["player_name"]] = role_of(pos[0]["position"])
    return out


def _name(e: dict, names: dict[int, str]) -> str:
    p = e.get("player")
    return names.get(p["id"], p["name"]) if p else ""


def to_row(match_id: int, e: dict, names: dict[int, str]) -> dict:
    t = e["type"]["name"]
    body = e.get(t.lower().replace(" ", "_").replace("*", ""), {}) or {}
    loc = e.get("location") or [0.0, 0.0]
    end = body.get("end_location") or [0.0, 0.0]
    outcome = (body.get("outcome") or {}).get("name", "")
    if t == "Pass" and not outcome:
        outcome = "Complete"
    extra = {}
    if t == "Substitution":
        rep = body["replacement"]
        extra = {"on": names.get(rep["id"], rep["name"]), "on_id": rep["id"]}
    elif t in ("Starting XI", "Tactical Shift"):
        tac = e["tactics"]
        extra = {
            "formation": tac["formation"],
            "lineup": [
                {"player": names.get(x["player"]["id"], x["player"]["name"]), "role": role_of(x["position"]["name"])}
                for x in tac["lineup"]
            ],
        }
    return {
        "match_id": match_id,
        "event_id": e["id"],
        "idx": e["index"],
        "period": e["period"],
        "minute": e["minute"],
        "second": e["second"],
        "type": t,
        "sub_type": (body.get("type") or {}).get("name", ""),
        "team": e["team"]["name"],
        "player": _name(e, names),
        "player_id": (e.get("player") or {}).get("id", 0),
        "role": role_of((e.get("position") or {}).get("name")),
        "x": float(loc[0]),
        "y": float(loc[1]),
        "end_x": float(end[0]),
        "end_y": float(end[1]),
        "outcome": outcome,
        "extra": json.dumps(extra) if extra else "",
    }


def rows(match_id: int, min_minute: int = 0, max_minute: int = 999) -> list[dict]:
    names = display_names(match_id)
    return [to_row(match_id, e, names) for e in load_events(match_id) if min_minute <= e["minute"] <= max_minute]


def final_minute(match_id: int) -> int:
    return max(e["minute"] for e in load_events(match_id))
