"""Workflows hold only IDs and counters. No I/O, no time/random: workflow.sleep only."""
from dataclasses import dataclass, field
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError
from temporalio.workflow import ParentClosePolicy

with workflow.unsafe.imports_passed_through():
    from coach import activities as A

# Claude: strict budget (5 attempts, ~15 s), then the coach degrades to a basic card instead of waiting forever.
RETRY = RetryPolicy(initial_interval=timedelta(seconds=1), backoff_coefficient=2.0, maximum_attempts=5)
SHORT = dict(start_to_close_timeout=timedelta(seconds=30), retry_policy=RETRY)
# ClickHouse: blips are transient (restart, network), so keep retrying every <=5 s for up to 2 minutes.
DATA = dict(start_to_close_timeout=timedelta(seconds=30), schedule_to_close_timeout=timedelta(minutes=2),
            retry_policy=RetryPolicy(initial_interval=timedelta(seconds=1), backoff_coefficient=2.0,
                                     maximum_interval=timedelta(seconds=5), maximum_attempts=0))


@dataclass
class ReplayInput:
    run: str
    match_id: int
    fan_team: str
    coach_id: str
    speed: float = 60.0
    start_minute: int = 50
    scenario: str = "normal"


@dataclass
class SubInput:
    run: str
    match_id: int
    team: str
    minute: int
    fan_team: str
    coach_id: str
    speed: float
    final_minute: int


@dataclass
class CoachInput:
    match_id: int
    fan_team: str
    scenario: str = "normal"  # claude_blip -> every card fails once; claude_down -> first card fails past retries


@dataclass
class Card:
    seq: int
    sub_id: str
    kind: str
    minute: float
    text: str
    attempt: int
    latency_ms: int
    reason: str = ""
    statsbomb_label: str = ""
    degraded: bool = False
    viz: dict = field(default_factory=dict)


@workflow.defn
class MatchReplayWorkflow:
    def __init__(self) -> None:
        self.minute = 0
        self.paused = False
        self.children: list[tuple[str, int]] = []  # (child workflow id, follow-up minute) still waiting

    @workflow.query
    def current_minute(self) -> int:
        return self.minute

    @workflow.query
    def is_paused(self) -> bool:
        return self.paused

    @workflow.signal
    def pause(self) -> None:
        self.paused = True

    @workflow.signal
    def resume(self) -> None:
        self.paused = False

    @workflow.run
    async def run(self, inp: ReplayInput) -> int:
        info = await workflow.execute_activity(A.match_info, inp.match_id, **DATA)
        groups: dict[int, list[str]] = {}
        for g in info["sub_groups"]:
            groups.setdefault(g["minute"], []).append(g["team"])
        final = info["final_minute"]
        start = max(0, min(inp.start_minute, final))
        if start > 0:  # everything before the demo start: bulk load, no timers
            await workflow.execute_activity(A.record_events, args=[inp.match_id, 0, start - 1, inp.coach_id], **DATA)
        step = 60.0 / inp.speed  # one match-minute in real seconds
        started = 0
        t0 = workflow.now()
        for m in range(start, final + 1):
            # durable timer per match-minute, on a fixed schedule so activity time doesn't make the clock drift
            if self.paused:  # match clock stops; shift the schedule by however long we were paused
                stopped = workflow.now()
                await workflow.wait_condition(lambda: not self.paused)
                t0 += workflow.now() - stopped
            due = t0 + timedelta(seconds=(m - start + 1) * step)
            await workflow.sleep(max(due - workflow.now(), timedelta(milliseconds=1)))
            await workflow.execute_activity(A.record_events, args=[inp.match_id, m, m, inp.coach_id], **DATA)
            self.minute = m
            for cid, follow in list(self.children):  # tell waiting subs the match clock moved on
                try:
                    await workflow.get_external_workflow_handle(cid).signal(SubstitutionWorkflow.tick, m)
                except Exception:
                    pass
                if m >= follow:
                    self.children.remove((cid, follow))
            for team in groups.get(m, []):  # sub group = same team + same minute -> one child
                cid = f"{inp.run}-sub-{inp.match_id}-{team}-{m}"
                self.children.append((cid, min(m + 10, final)))
                await workflow.start_child_workflow(
                    SubstitutionWorkflow.run,
                    SubInput(inp.run, inp.match_id, team, m, inp.fan_team, inp.coach_id, inp.speed, final),
                    id=cid,
                    parent_close_policy=ParentClosePolicy.ABANDON,
                )
                started += 1
        coach = workflow.get_external_workflow_handle(inp.coach_id)
        await coach.signal(CoachWorkflow.full_time, 2 * len(info["sub_groups"]))
        return started


@workflow.defn
class SubstitutionWorkflow:
    def __init__(self) -> None:
        self.match_minute = 0

    @workflow.signal
    def tick(self, minute: int) -> None:
        self.match_minute = max(self.match_minute, minute)

    @workflow.run
    async def run(self, s: SubInput) -> str:
        self.match_minute = max(self.match_minute, s.minute)
        sub_id = await workflow.execute_activity(
            A.analyse_sub, args=[s.match_id, s.team, s.minute, s.fan_team, s.coach_id], **DATA)
        coach = workflow.get_external_workflow_handle(s.coach_id)
        await coach.signal(CoachWorkflow.sub_now, {"sub_id": sub_id, "minute": s.minute})

        follow = min(s.minute + 10, s.final_minute)
        await workflow.sleep(timedelta(seconds=(follow - s.minute) * 60.0 / s.speed))  # durable: survives worker kill
        await workflow.wait_condition(lambda: self.match_minute >= follow)  # match paused? wait for the clock
        verdict = await workflow.execute_activity(
            A.measure_impact, args=[s.match_id, sub_id, follow, follow == s.final_minute, s.fan_team], **DATA)
        await coach.signal(CoachWorkflow.sub_followup, {"sub_id": sub_id, "minute": follow})
        return verdict


@workflow.defn
class CoachWorkflow:
    """One per fan. Turns analyses into cards, in arrival order."""

    def __init__(self) -> None:
        self.queue: list[tuple[int, str, str]] = []  # (minute, kind, sub_id)
        self.feed_items: list[Card] = []
        self.expected: int | None = None

    @workflow.signal
    def sub_now(self, item: dict) -> None:
        self.queue.append((item["minute"], "sub_now", item["sub_id"]))

    @workflow.signal
    def sub_followup(self, item: dict) -> None:
        self.queue.append((item["minute"], "sub_followup", item["sub_id"]))

    @workflow.signal
    def full_time(self, expected_cards: int) -> None:
        self.expected = expected_cards

    @workflow.query
    def feed(self) -> list[Card]:
        return self.feed_items

    @workflow.query
    def pending(self) -> int:
        return len(self.queue)

    @workflow.run
    async def run(self, c: CoachInput) -> int:
        wf_id = workflow.info().workflow_id
        while True:
            await workflow.wait_condition(
                lambda: bool(self.queue) or (self.expected is not None and len(self.feed_items) >= self.expected))
            if not self.queue:
                return len(self.feed_items)
            self.queue.sort()  # earliest match-minute first, whatever order signals arrived in
            _, kind, sub_id = self.queue.pop(0)
            fault = "first" if c.scenario == "claude_blip" else \
                "all" if c.scenario == "claude_down" and not self.feed_items else ""
            try:
                card = await workflow.execute_activity(
                    A.write_card, args=[wf_id, c.match_id, sub_id, kind, c.fan_team, fault], **SHORT)
            except ActivityError:
                # retries exhausted: degrade, don't die. The fan still gets the rules' read.
                card = await workflow.execute_activity(
                    A.fallback_card, args=[c.match_id, sub_id, kind, c.fan_team, wf_id], **DATA)
            seq = len(self.feed_items) + 1
            await workflow.execute_activity(
                A.record_message, args=[wf_id, seq, c.fan_team, sub_id, kind, card], **DATA)
            self.feed_items.append(Card(seq, sub_id, kind, card["minute"], card["text"], card["attempt"], card["latency_ms"],
                                        card["reason"], card["statsbomb_label"], card["degraded"], card.get("viz", {})))
