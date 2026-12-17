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
            from langfuse import get_client  # v5: reads LANGFUSE_PUBLIC_KEY / SECRET_KEY / BASE_URL

            _lf = get_client()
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


JARGON = ("xg", "ppda", "low block", "half-space", "half space", "transition", "pressing trigger", "overload")


def incident(session_id: str, name: str, detail: dict | None = None, level: str = "WARNING") -> None:
    """One 'incidents' trace per match session: crashes, outages and recovered retries, in time order."""
    client = lf()
    if not client:
        return
    from langfuse import propagate_attributes

    with propagate_attributes(session_id=session_id, trace_name="incidents", tags=["touchline-coach", "incident"]):
        client.create_event(trace_context={"trace_id": client.create_trace_id(seed=f"{session_id}:incidents")},
                            name=name, metadata=detail or {}, level=level, status_message=name)
    client.flush()


def _note_retry(session_id: str, what: str) -> None:
    """Called at the start of an activity: if this is a retry, record that it recovered (visible in Langfuse)."""
    a = activity.info().attempt
    if a > 1 and session_id:
        incident(session_id, f"🔁 {what} recovered on attempt {a}",
                 {"activity": activity.info().activity_type, "workflow_id": activity.info().workflow_id, "attempt": a})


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
def record_events(match_id: int, lo: int, hi: int, session_id: str = "") -> int:
    """Insert all events with lo <= minute <= hi. Idempotent (ReplacingMergeTree on (match_id, idx))."""
    rs = rows(match_id, lo, hi)
    if rs:
        ch().insert("match_events", [[r[c] for c in rs[0]] for r in rs], column_names=list(rs[0].keys()))
    _note_retry(session_id, f"record_events {lo}'-{hi}'")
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
    _note_retry(session_id, f"analyse_sub {sub_id}")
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
            agree = analysis["statsbomb_label"].lower() == v.reason
            span.score_trace(name="agrees_with_statsbomb", value=1.0 if agree else 0.0, data_type="BOOLEAN",
                             comment=f"ours={v.reason}/{v.confidence}, statsbomb={analysis['statsbomb_label']}")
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


REASON_WORDS = {
    ("tactical", "likely"): "looks like a tactical change", ("tactical", "possibly"): "probably a tactical change",
    ("fatigue", "likely"): "looks like tired legs", ("fatigue", "possibly"): "could be tired legs",
    ("injury", "likely"): "could be a knock", ("injury", "possibly"): "could be a knock, but that's a guess",
}


def _side(team: str, fan: str) -> str:
    return "we" if team == fan else team


def _card_facts(a: dict, extra: dict, kind: str, fan: str) -> dict:
    """Curated, human-sized facts for the card. No raw scores/indices: Claude can't misread what it never sees."""
    team, opp = a["team"], next((t for t in extra.get("score", {}) if t != a["team"]), "the other side")
    them = opp if team == fan else team
    sc = extra.get("score", {})
    us_g, them_g = sc.get(fan, 0), sc.get(them, 0)
    hi, lo = max(us_g, them_g), min(us_g, them_g)
    score = f"we're {hi}-{lo} {'up' if us_g > them_g else 'down'}" if us_g != them_g else f"it's {us_g}-{them_g}"
    mom = extra.get("momentum", {}).get("value", 0)
    right_now = "we're on top" if mom >= 20 else f"{them} are on top" if mom <= -20 else "it's fairly even"
    off_today = {}
    for name, r in json.loads(a["out_today"]).items():
        e, l = r["actions_per_10_first_30"], r["actions_per_10_last_15"]
        trend = "had gone quiet compared with early on" if e and l <= 0.7 * e else \
            "was busier than early on" if l >= 1.2 * e else "was about as involved as early on"
        won, total = (int(x) for x in r["duels_last_15"].replace("won ", "").split(" of "))
        f = {"position": {"FW": "striker", "MD": "midfielder", "DF": "defender", "GK": "goalkeeper"}.get(r["role"], "player"),
             "today": trend}
        if total >= 3:
            f["battles_last_15_min"] = f"won {won} of {total}"
        off_today[name] = f
    on = {}
    for name, h in json.loads(a["in_history"]).items():
        role = {"FW": "striker", "MD": "midfielder", "DF": "defender"}.get(h.get("role") or "", "unknown position")
        on[name] = {"position": role, "bench_record": h["bench_record_this_season"]}
        if "job" in h:
            on[name]["job"] = h["job"]
    facts = {
        "minute": a["minute"], "change_made_by": _side(team, fan), "players_off": list(a["players_out"]),
        "players_on": list(a["players_in"]), "score_then": score,
        "leading_team": (fan if us_g > them_g else them) + f" lead {hi}-{lo}" if us_g != them_g else "level",
        "team_making_change_is": ("winning" if (us_g > them_g) == (team == fan) else "losing") if us_g != them_g else "level",
        "reason": REASON_WORDS[(a["reason"], a["confidence"])], "intent": extra.get("flavour") or None,
        "shape_change": extra.get("shape_change"), "right_now": right_now,
        "players_off_today": off_today, "players_coming_on": on,
    }
    if kind == "sub_followup":
        af = extra.get("after", {})
        d = af.get("momentum_change_for_subbing_team", 0)
        who = "us" if team == fan else team
        swing = f"swung towards {who}" if d >= 15 else f"swung away from {who}" if d <= -15 else "about the same"
        new = {}
        for n, p in af.get("new_players", {}).items():
            bits = [f"{p['touches']} touches"]
            if p["shots"]:
                bits.append(f"{p['shots']} shots")
            if p["box_passes"]:
                bits.append(f"{p['box_passes']} passes into the box")
            new[n] = ", ".join(bits)
        facts["followup"] = {
            "verdict_for_" + ("us" if team == fan else team): a.get("verdict"),
            "goals_since": f"{af.get('goals_for_subbing_team_since', 0)} for {who}, {af.get('goals_against_since', 0)} against",
            "momentum_since_change": swing, "new_players_since": new, "full_time": af.get("full_time", False),
        }
        m2 = af.get("momentum", {}).get("value", 0)
        facts["right_now"] = "we're on top" if m2 >= 20 else f"{them} are on top" if m2 <= -20 else "it's fairly even"
        facts["score_then"] = facts.pop("score_then")  # score when the change was made
        sn = af.get("score_now", {})
        u2, t2 = sn.get(fan, 0), sn.get(them, 0)
        facts["score_now"] = (f"we're {max(u2, t2)}-{min(u2, t2)} {'up' if u2 > t2 else 'down'}" if u2 != t2 else f"it's {u2}-{t2}")
    return facts


def _short(name: str) -> str:
    return name.split()[-1] if name else name


def _counts(shape: str) -> dict:
    d, m, f = (int(x) for x in shape.split("-"))
    return {"DF": d, "MD": m, "FW": f}


def _viz(a: dict, extra: dict, kind: str, fan: str) -> dict:
    """Structured numbers for the phone's charts (the words come from Claude, the pictures from these)."""
    out_today, in_hist = json.loads(a["out_today"]), json.loads(a["in_history"])
    sc = extra.get("score", {})
    them = next((t for t in sc if t != fan), "Arsenal")
    v = {
        "team": a["team"], "is_us": a["team"] == fan, "fan": fan, "opp": them,
        "off": [{"name": _short(n), "role": out_today.get(n, {}).get("role", "")} for n in a["players_out"]],
        "on": [{"name": _short(n), "role": (in_hist.get(n, {}) or {}).get("role") or ""} for n in a["players_in"]],
        "reason": a["reason"], "confidence": a["confidence"], "intent": extra.get("flavour") or "",
        "shape_before": _counts(a["shape_before"]), "shape_after": _counts(a["shape_after"]),
        "score": {"us": sc.get(fan, 0), "them": sc.get(them, 0)},
        "momentum_then": extra.get("momentum", {}).get("value", 0), "sub_minute": a["minute"],
    }
    if kind == "sub_followup":
        af = extra.get("after", {})
        sn = af.get("score_now", {})
        v.update(verdict=a.get("verdict") or "too early to tell", momentum_now=af.get("momentum", {}).get("value", 0),
                 now_minute=af.get("minute"), full_time=af.get("full_time", False),
                 score={"us": sn.get(fan, 0), "them": sn.get(them, 0)},
                 new_players=[{"name": _short(n), **p} for n, p in af.get("new_players", {}).items()])
    return v


# ---------- the coach's words ----------
@activity.defn
def write_card(workflow_id: str, match_id: int, sub_id: str, kind: str, fan_team: str, fault: str = "") -> dict:
    """fault: "" | "first" (fail attempt 1, demo Claude blip) | "all" (fail every attempt, demo long outage)."""
    info = activity.info()
    a = _load_analysis(match_id, sub_id)
    extra = json.loads(a["followup"] or "{}")
    facts = _card_facts(a, extra, kind, fan_team)
    if kind == "sub_followup":
        after = extra.get("after", {})
        mins = after.get("minute", a["minute"]) - a["minute"]
        headline = "🏁 At full time: did it work?" if after.get("full_time") else f"⏱ {mins} minutes on: is it working?"
        user = FOLLOWUP.format(followup_minute=after.get("minute"), mins=mins, headline=headline,
                               analysis=json.dumps(facts, ensure_ascii=False, indent=1))
        minute = float(after.get("minute", a["minute"]))
    else:
        user = NOW.format(analysis=json.dumps(facts, ensure_ascii=False, indent=1))
        minute = float(a["minute"])
    payload = {**extra, "verdict": a.get("verdict")}
    system = SYSTEM.format(fan=fan_team)

    meta = {"kind": kind, "sub_id": sub_id, "minute": minute, "reason": a["reason"],
            "statsbomb_label": a["statsbomb_label"], "attempt": info.attempt,
            "workflow_id": workflow_id}
    with _observe(sub_id, workflow_id, name=f"write_card:{kind}", as_type="generation", model=MODEL,
                  input=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                  metadata=meta) as gen:
        t0 = time.monotonic()
        try:
            if (chaos() or fault == "first") and info.attempt == 1:
                raise RuntimeError("Simulated Claude outage on attempt 1 (demo fault)")
            if fault == "all":
                raise RuntimeError(f"Simulated long Claude outage (demo fault), attempt {info.attempt}")
            import os

            if not os.getenv("ANTHROPIC_API_KEY"):
                msg = _template_card(a, payload, kind)
            else:
                from anthropic import Anthropic

                # Haiku 5.5 thinks by default and thinking counts toward max_tokens. Cards are short:
                # thinking off + low effort = ~1.2s/card (vs ~4.7s adaptive). COACH_THINKING=adaptive to compare.
                thinking = os.getenv("COACH_THINKING", "off")
                kw = {"thinking": {"type": "disabled"}, "max_tokens": 400} if thinking == "off" else {"max_tokens": 2000}
                msg = Anthropic(max_retries=0).messages.create(
                    model=MODEL, system=system, messages=[{"role": "user", "content": user}],
                    output_config={"effort": os.getenv("COACH_EFFORT", "low")}, **kw)
                if msg.stop_reason == "refusal" or not any(b.type == "text" and b.text.strip() for b in msg.content):
                    raise RuntimeError(f"no card text (stop_reason={msg.stop_reason}) - retrying")
        except Exception as e:
            if gen:
                gen.update(level="ERROR", status_message=str(e))
            _flush()
            raise
        latency = int((time.monotonic() - t0) * 1000)
        text = "".join(b.text for b in msg.content if b.type == "text").strip()
        if gen:
            gen.update(output=text, usage_details={"input": msg.usage.input_tokens, "output": msg.usage.output_tokens})
            words = len(text.split())
            used = [j for j in JARGON if j in text.lower()]
            gen.score(name="jargon_free", value=0.0 if used else 1.0, data_type="BOOLEAN", comment=", ".join(used) or None)
            gen.score(name="word_count", value=float(words), data_type="NUMERIC")
            gen.score(name="within_50_words", value=1.0 if words <= 50 else 0.0, data_type="BOOLEAN")
            gen.score(name="needed_retry", value=1.0 if info.attempt > 1 else 0.0, data_type="BOOLEAN",
                      comment=f"attempt {info.attempt}")
            gen.score(name="latency_ms", value=float(latency), data_type="NUMERIC")
            gen.score_trace(name="fell_back", value=0.0, data_type="BOOLEAN")
    _flush()
    return {"text": text, "model": getattr(msg, "model", MODEL), "input_tokens": msg.usage.input_tokens,
            "output_tokens": msg.usage.output_tokens, "latency_ms": latency, "attempt": info.attempt, "minute": minute,
            "reason": a["reason"], "statsbomb_label": a["statsbomb_label"], "degraded": False,
            "viz": _viz(a, extra, kind, fan_team)}


@activity.defn
def fallback_card(match_id: int, sub_id: str, kind: str, fan_team: str, session_id: str = "") -> dict:
    """Claude failed past the retry budget: plain template words from the same rules, so the fan still gets a read."""
    a = _load_analysis(match_id, sub_id)
    extra = json.loads(a["followup"] or "{}")
    msg = _template_card(a, {**extra, "verdict": a.get("verdict")}, kind)
    after = extra.get("after", {})
    minute = float(after.get("minute", a["minute"])) if kind == "sub_followup" else float(a["minute"])
    text = "(Coach's having trouble, here's the basic read)\n" + msg.content[0].text
    if session_id:
        incident(session_id, f"⚠️ Claude unavailable past retry budget: fallback card for {sub_id} ({kind})", level="ERROR")
    with _observe(sub_id, session_id or f"fallback-{sub_id}", name=f"fallback_card:{kind}", as_type="span",
                  input={"why": "write_card exhausted retries"}, metadata={"sub_id": sub_id, "kind": kind}) as sp:
        if sp:
            sp.update(output=text, level="WARNING")
            sp.score_trace(name="fell_back", value=1.0, data_type="BOOLEAN", comment="Claude failed past retry budget")
    _flush()
    return {"text": text, "model": "template", "input_tokens": 0, "output_tokens": 0, "latency_ms": 0, "attempt": 0,
            "minute": minute, "reason": a["reason"], "statsbomb_label": a["statsbomb_label"], "degraded": True,
            "viz": _viz(a, extra, kind, fan_team)}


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
                f"Right now: {payload.get('momentum', {}).get('word', 'even')}.")
    return NS(content=[NS(type="text", text=text)], usage=NS(input_tokens=0, output_tokens=0), model="template")


@activity.defn
def record_message(workflow_id: str, seq: int, fan_team: str, sub_id: str, kind: str, card: dict) -> None:
    row = {"workflow_id": workflow_id, "seq": seq, "fan_team": fan_team, "sub_id": sub_id, "kind": kind,
           "minute": card["minute"], "text": card["text"], "model": card["model"],
           "input_tokens": card["input_tokens"], "output_tokens": card["output_tokens"],
           "latency_ms": card["latency_ms"], "attempt": card["attempt"]}
    ch().insert("coach_messages", [list(row.values())], column_names=list(row.keys()))


ALL = [match_info, record_events, analyse_sub, measure_impact, write_card, fallback_card, record_message]
