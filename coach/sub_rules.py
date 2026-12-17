"""Deterministic reason rules: features -> reason / confidence / evidence. Pure, no I/O. The LLM never decides this."""
from dataclasses import dataclass, field

ATTACK = {"DF": 1, "MD": 2, "FW": 3}


@dataclass
class OffPlayer:
    name: str
    role: str  # role of his slot today
    early_per10: float = 0.0  # actions + duels per 10 min, first 30 min
    late_per10: float = 0.0  # same, last 15 min before the sub
    knocks_5: int = 0  # fouled / injury stoppage in the 5 min before
    actions_5: int = 0  # his own actions in the 5 min before


@dataclass
class OnPlayer:
    name: str
    role: str | None  # usual role; None = unknown


@dataclass
class SubFeatures:
    minute: int
    goal_diff: int  # our goals - their goals, from the subbing team's side
    half_time: bool
    off: list[OffPlayer]
    on: list[OnPlayer] = field(default_factory=list)


@dataclass
class Verdict:
    reason: str  # tactical | fatigue | injury
    confidence: str  # likely | possibly
    evidence: list[str]
    scores: dict[str, int]
    flavour: str = ""  # e.g. "going for it", "protecting the lead", "game management"


def classify(f: SubFeatures) -> Verdict:
    s = {"tactical": 0, "fatigue": 0, "injury": 0}
    ev: list[str] = []

    def add(reason: str, pts: int, why: str) -> None:
        s[reason] += pts
        ev.append(f"{reason} +{pts}: {why}")

    roles_known = all(p.role for p in f.on) and len(f.on) == len(f.off)
    off_att = sum(ATTACK.get(p.role, 2) for p in f.off)
    on_att = sum(ATTACK.get(p.role or "", 2) for p in f.on) if roles_known else off_att
    like_for_like = roles_known and sorted(p.role for p in f.off) == sorted(p.role for p in f.on)
    role_change = roles_known and not like_for_like

    # injury
    if f.minute < 60 and not f.half_time:
        add("injury", 2, f"sub before 60' ({f.minute}') and not at half-time")
    hurt = [p for p in f.off if p.knocks_5 > 0 and p.actions_5 <= 2]
    if hurt:
        add("injury", 4, f"{hurt[0].name} was fouled/stopped in the 5 min before, then {hurt[0].actions_5} actions")
    if like_for_like and f.minute < 60:
        add("injury", 1, "like-for-like swap before 60'")

    # fatigue
    if f.minute >= 60:
        tired = [p for p in f.off if p.early_per10 > 0 and p.late_per10 <= 0.7 * p.early_per10]
        if tired:
            p = tired[0]
            add("fatigue", 2, f"{p.name}'s activity fell from {p.early_per10} to {p.late_per10} per 10 min")
        if like_for_like:
            add("fatigue", 2, "like-for-like swap after 60'")

    # tactical
    flavour = ""
    if role_change:
        add("tactical", 2, f"roles change: {'+'.join(p.role for p in f.off)} off, {'+'.join(p.role or '?' for p in f.on)} on")
    if f.goal_diff < 0 and on_att > off_att:
        add("tactical", 3, "behind and the change is more attacking")
        flavour = "going for it"
    if f.goal_diff > 0 and on_att < off_att:
        add("tactical", 3, "ahead and the change is more defensive")
        flavour = "protecting the lead"
    if f.half_time and not hurt:
        add("tactical", 2, "half-time change")
    if f.minute >= 85 and f.goal_diff > 0:
        add("tactical", 3, "85'+ while leading")
        flavour = "game management"

    ranked = sorted(s.items(), key=lambda kv: kv[1], reverse=True)
    (top, top_pts), (_, second_pts) = ranked[0], ranked[1]
    if top_pts == 0:
        top = "tactical"
    confidence = "likely" if top_pts >= 3 and top_pts - second_pts >= 2 else "possibly"
    if top == "injury" and not hurt:
        confidence = "possibly"  # never sound sure about an injury without a knock
    return Verdict(top, confidence, ev, s, flavour)


def shape_words(before: dict[str, int], after: dict[str, int], formation: str | None = None) -> str:
    if formation:
        return "-".join(formation)
    d = {k: after[k] - before[k] for k in before}
    if d["FW"] > 0:
        return "extra striker" if d["FW"] == 1 else f"{d['FW']} more strikers"
    if d["DF"] > 0 and before["DF"] == 4:
        return "back four -> back five"
    if d["DF"] > 0:
        return "extra defender"
    if d["DF"] < 0 and before["DF"] == 4:
        return "back four -> back three"
    return "like-for-like"


def fmt_shape(c: dict[str, int]) -> str:
    return f"{c['DF']}-{c['MD']}-{c['FW']}"
