"""All I/O lives here: ClickHouse, Claude, Langfuse. Workflows only pass IDs."""
import contextlib
import json
import time

from temporalio import activity

from coach import sql
from coach.config import DATA, MODEL, chaos, ch
from coach.prompts import FOLLOWUP, NOW, SYSTEM
from coach.statsbomb import final_minute, rows
from coach.sub_rules import OffPlayer, OnPlayer, SubFeatures, classify, fmt_shape, shape_words

# ---------- Langfuse (optional: no keys -> no tracing, app still works) ----------
_lf = None


def lf():
    global _lf
    if _lf is None:
        import os

        if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
            from langfuse import Langfuse

            _lf = Langfuse()
        else:
            _lf = False
    return _lf or None


def _observe(sub_id: str, session_id: str, **kw):
    """Context manager for a Langfuse observation inside the per-sub trace (deterministic trace id)."""
    client = lf()
    if not client:
        return contextlib.nullcontext(None)
    from langfuse import propagate_attributes

    stack = contextlib.ExitStack()
    stack.enter_context(propagate_attributes(session_id=session_id, trace_name=f"sub {sub_id}", tags=["touchline-coach"]))
    obs = stack.enter_context(
        client.start_as_current_observation(trace_context={"trace_id": client.create_trace_id(seed=f"{session_id}:{sub_id}")}, **kw)
    )

    @contextlib.contextmanager
    def _cm():
        with stack:
            yield obs

    return _cm()


def _flush():
    if lf():
        lf().flush()


# ---------- replay ----------
@activity.defn
def match_info(match_id: int) -> dict:
    """Minutes that contain at least one event + the sub groups (team, minute). Read once by the replay workflow."""
    from coach.statsbomb import load_events

    ev = load_events(match_id)
    minutes = sorted({e["minute"] for e in ev})
    groups = sorted({(e["minute"], e["team"]["name"]) for e in ev if e["type"]["name"] == "Substitution"})
    return {"minutes": minutes, "sub_groups": [{"minute": m, "team": t} for m, t in groups], "final_minute": final_minute(match_id)}


@activity.defn
def record_events(match_id: int, lo: int, hi: int) -> int:
    """Insert all events with lo <= minute <= hi. Idempotent (ReplacingMergeTree on (match_id, idx))."""
    rs = rows(match_id, lo, hi)
    if rs:
        cols = list(rs[0].keys())
        ch().insert("match_events", [[r[c] for c in cols] for r in rs], column_names=cols)
    return len(rs)


# ---------- analysis ----------
def _squad_positions() -> dict:
    p = DATA / "squad_positions.json"
    return json.loads(p.read_text()) if p.exists() else {}


def _incoming_role(match_id: int, name: str) -> tuple[str | None, dict | None]:
    h = sql.history(match_id, name)
    if h and h["position"]:
        return h["position"], h
    sq = _squad_positions().get(name)
    return (sq["role"] if sq else None), h


def _job(role: str | None) -> str:
    return {
        "FW": "a striker, there to get on the end of things",
        "MD": "a midfielder, there to keep the ball moving",
        "DF": "a defender, there to keep things tight",
    }.get(role or "", "a fresh pair of legs")


@activity.defn
def analyse_sub(match_id: int, team: str, minute: int, fan_team: str, session_id: str) -> str:
    sub_id = f"{match_id}-{team}-{minute}"
    subs = sql.sub_events(match_id, team, minute)
    score = sql.score_at(match_id, minute)
    opp = next((t for t in sql.teams(match_id) if t != team), "")
    goal_diff = score.get(team, 0) - score.get(opp, 0)

    off, on, out_today, in_history = [], [], {}, {}
    for s in subs:
        r = sql.player_rates(match_id, s["player"], minute)
        off.append(OffPlayer(s["player"], r["role_today"] or s["role"], r["early_per10"], r["late_per10"], r["knocks_5"], r["actions_5"]))
        out_today[s["player"]] = {
            "role": r["role_today"] or s["role"],
            "actions_per_10_first_30": r["early_per10"],
            "actions_per_10_last_15": r["late_per10"],
            "duels_last_15": f"won {r['late_duels_won']} of {r['late_duels']}",
            "passes_last_15": f"{r['late_passes_ok']} of {r['late_passes']} found a teammate",
        }
        role, h = _incoming_role(match_id, s["on"])
        on.append(OnPlayer(s["on"], role))
        if h and h["sub_apps"]:
            in_history[s["on"]] = {
                "role": role,
                "bench_record_this_season": f"{h['sub_apps']} times off the bench, {h['sub_goals']} goals, "
                f"{h['sub_assists']} assists, about {h['avg_sub_mins']} minutes each time",
            }
        else:
            in_history[s["on"]] = {"role": role, "bench_record_this_season": "none in our data", "job": _job(role)}

    v = classify(SubFeatures(minute, goal_diff, minute in (45, 46), off, on))

    earlier = sql.earlier_subs(match_id, team, minute)
    earlier_roles = {n: _incoming_role(match_id, n)[0] or "" for _, n in earlier}
    before = sql.on_pitch_roles(match_id, team, minute, [o for o, _ in earlier], earlier_roles)
    after = sql.on_pitch_roles(match_id, team, minute, [o for o, _ in earlier] + [p.name for p in off],
                               {**earlier_roles, **{p.name: p.role or "" for p in on}})
    shift = sql.tactical_shift(match_id, team, minute, minute + 2)
    mom = sql.momentum(match_id, fan_team, minute)

    analysis = {
        "match_id": match_id, "sub_id": sub_id, "minute": minute, "team": team,
        "players_out": [p.name for p in off], "players_in": [p.name for p in on],
        "reason": v.reason, "confidence": v.confidence, "evidence": json.dumps(v.evidence),
        "statsbomb_label": ",".join(sorted({s["outcome"] for s in subs})),
        "shape_before": fmt_shape(before), "shape_after": fmt_shape(after),
        "out_today": json.dumps(out_today), "in_history": json.dumps(in_history),
        "momentum_before": mom["value"],
    }
    extra = {"shape_change": shape_words(before, after, shift), "flavour": v.flavour, "score": score,
             "momentum": mom, "scores": v.scores}

    with _observe(sub_id, session_id, name="analyse_sub", as_type="chain",
                  input={"team": team, "minute": minute, "score": score},
                  metadata={"sub_id": sub_id, "statsbomb_label": analysis["statsbomb_label"]}) as span:
        if span:
            span.update(output={"reason": v.reason, "confidence": v.confidence, "fired_signals": v.evidence,
                                "statsbomb_label": analysis["statsbomb_label"],
                                "agrees_with_statsbomb": analysis["statsbomb_label"].lower() == v.reason,
                                "shape": f"{analysis['shape_before']} -> {analysis['shape_after']}", "momentum": mom})
    cols = list(analysis.keys()) + ["followup"]
    ch().insert("sub_analysis", [[analysis[c] for c in analysis] + [json.dumps(extra)]], column_names=cols)
    _flush()
    activity.logger.info("analysed %s: %s (%s)", sub_id, v.reason, v.confidence)
    return sub_id


def _load_analysis(match_id: int, sub_id: str) -> dict:
    r = ch().query("SELECT * FROM sub_analysis FINAL WHERE match_id = %(m)s AND sub_id = %(s)s",
                   parameters={"m": match_id, "s": sub_id}).named_results()
    a = next(iter(r))
    a.pop("ts", None)
    return a


@activity.defn
def measure_impact(match_id: int, sub_id: str, followup_minute: int, full_time: bool, fan_team: str) -> str:
    recorded = ch().query("SELECT max(minute) FROM match_events WHERE match_id = %(m)s", parameters={"m": match_id}).result_rows[0][0]
    if recorded < followup_minute:  # replay hasn't written that minute yet (e.g. both resumed after a worker kill)
        raise RuntimeError(f"events only up to {recorded}', need {followup_minute}' - retrying")
    a = _load_analysis(match_id, sub_id)
    team, minute = a["team"], a["minute"]
    extra = json.loads(a["followup"] or "{}")
    mom_after = sql.momentum(match_id, fan_team, followup_minute, window=max(followup_minute - minute, 1))
    inv = sql.involvement(match_id, list(a["players_in"]), minute, followup_minute)
    score_now = sql.score_at(match_id, followup_minute)
    before = extra.get("score", {})
    opp = next((t for t in score_now.keys() | before.keys() if t != team), "")
    scored = score_now.get(team, 0) - before.get(team, 0)
    conceded = score_now.get(opp, 0) - before.get(opp, 0)
    sign = 1 if team == fan_team else -1  # momentum is stored from the fan's side
    delta = sign * (mom_after["value"] - a["momentum_before"])
    chances = sum(p["shots"] + p["box_passes"] for p in inv.values())
    defensive = extra.get("flavour") in ("protecting the lead", "game management")

    if scored > 0 or (defensive and conceded == 0 and delta >= -10):
        verdict = "it's working"
    elif conceded > 0 or delta <= -20:
        verdict = "not yet"
    elif delta >= 15 and chances > 0:
        verdict = "it's working"
    elif delta > 0 or chances > 0:
        verdict = "too early to tell"
    else:
        verdict = "not yet"

    extra["after"] = {"minute": followup_minute, "full_time": full_time, "momentum": mom_after,
                      "momentum_change_for_subbing_team": delta, "new_players": inv,
                      "goals_for_subbing_team_since": scored, "goals_against_since": conceded,
                      "score_now": score_now, "verdict_basis": "rules"}
    a.update(momentum_after=mom_after["value"], verdict=verdict, followup=json.dumps(extra))
    ch().insert("sub_analysis", [list(a.values())], column_names=list(a.keys()))
    return verdict


# ---------- the coach's words ----------
@activity.defn
def write_card(workflow_id: str, match_id: int, sub_id: str, kind: str, fan_team: str) -> dict:
    info = activity.info()
    a = _load_analysis(match_id, sub_id)
    extra = json.loads(a.pop("followup") or "{}")
    for k in ("evidence", "out_today", "in_history"):
        a[k] = json.loads(a[k])
    a.pop("statsbomb_label", None)  # ground truth is for the trace, not for the words
    a.pop("evidence", None)
    payload = {**a, **{k: v for k, v in extra.items() if k not in ("after", "scores")}}
    if kind == "sub_followup":
        after = extra.get("after", {})
        payload["after"] = after
        mins = after.get("minute", a["minute"]) - a["minute"]
        headline = "🏁 At full time: did it work?" if after.get("full_time") else f"⏱ {mins} minutes on: is it working?"
        user = FOLLOWUP.format(followup_minute=after.get("minute"), mins=mins, headline=headline,
                               analysis=json.dumps(payload, default=str, ensure_ascii=False))
        minute = float(after.get("minute", a["minute"]))
    else:
        user = NOW.format(analysis=json.dumps(payload, default=str, ensure_ascii=False))
        minute = float(a["minute"])
    system = SYSTEM.format(fan=fan_team)

    meta = {"kind": kind, "sub_id": sub_id, "minute": minute, "reason": a["reason"],
            "statsbomb_label": _load_analysis(match_id, sub_id)["statsbomb_label"], "attempt": info.attempt,
            "workflow_id": workflow_id}
    with _observe(sub_id, workflow_id, name=f"write_card:{kind}", as_type="generation", model=MODEL,
                  input=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                  metadata=meta) as gen:
        t0 = time.monotonic()
        try:
            if chaos() and info.attempt == 1:
                raise RuntimeError("CHAOS_FAIL_FIRST_ATTEMPT: simulated Claude outage on attempt 1")
            import os

            if not os.getenv("ANTHROPIC_API_KEY"):
                msg = _template_card(a, payload, kind)
            else:
                from anthropic import Anthropic

                msg = Anthropic(max_retries=0).messages.create(
                    model=MODEL, max_tokens=300, system=system, messages=[{"role": "user", "content": user}])
        except Exception as e:
            if gen:
                gen.update(level="ERROR", status_message=str(e))
            _flush()
            raise
        latency = int((time.monotonic() - t0) * 1000)
        text = "".join(b.text for b in msg.content if b.type == "text").strip()
        if gen:
            gen.update(output=text, usage_details={"input": msg.usage.input_tokens, "output": msg.usage.output_tokens})
    _flush()
    return {"text": text, "model": getattr(msg, "model", MODEL), "input_tokens": msg.usage.input_tokens,
            "output_tokens": msg.usage.output_tokens, "latency_ms": latency, "attempt": info.attempt, "minute": minute}


def _template_card(a: dict, payload: dict, kind: str):
    """No ANTHROPIC_API_KEY: deterministic words from the same JSON, so the pipeline still runs offline."""
    from types import SimpleNamespace as NS

    hedge = {"likely": "Looks like", "possibly": "Could be"}[a["confidence"]]
    why = {"tactical": f"a tactical change ({payload.get('flavour') or 'changing the shape'})",
           "fatigue": "tired legs", "injury": "a knock"}[a["reason"]]
    if kind == "sub_followup":
        after = payload.get("after", {})
        text = f"⏱ {after.get('minute', a['minute'])}': is it working?\n{(a.get('verdict') or 'too early to tell').capitalize()}."
    else:
        text = (f"🔁 {', '.join(a['players_out'])} off, {', '.join(a['players_in'])} on ({a['minute']}')\n"
                f"{hedge} {why}.\nShape: {a['shape_before']} -> {a['shape_after']}.\n"
                f"Right now: we're {payload['momentum']['word']}.")
    return NS(content=[NS(type="text", text=text)], usage=NS(input_tokens=0, output_tokens=0), model="template")


@activity.defn
def record_message(workflow_id: str, seq: int, fan_team: str, sub_id: str, kind: str, card: dict) -> None:
    row = {"workflow_id": workflow_id, "seq": seq, "fan_team": fan_team, "sub_id": sub_id, "kind": kind,
           "minute": card["minute"], "text": card["text"], "model": card["model"],
           "input_tokens": card["input_tokens"], "output_tokens": card["output_tokens"],
           "latency_ms": card["latency_ms"], "attempt": card["attempt"]}
    ch().insert("coach_messages", [list(row.values())], column_names=list(row.keys()))


ALL = [match_info, record_events, analyse_sub, measure_impact, write_card, record_message]
