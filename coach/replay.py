"""Start a replay from the CLI: uv run python -m coach.replay [--start 50] [--speed 60]"""
import argparse
import asyncio
import time

from temporalio.client import Client

from coach.config import FAN_TEAM, MATCH_ID, SPEED, START_MINUTE, TASK_QUEUE, TEMPORAL_ADDRESS
from coach.workflows import CoachInput, CoachWorkflow, MatchReplayWorkflow, ReplayInput


async def start(start_minute: int = START_MINUTE, speed: float = SPEED) -> dict:
    client = await Client.connect(TEMPORAL_ADDRESS)
    run = time.strftime("%H%M%S")
    coach_id = f"{run}-coach-{MATCH_ID}-{FAN_TEAM}"
    replay_id = f"{run}-replay-{MATCH_ID}"
    await client.start_workflow(CoachWorkflow.run, CoachInput(MATCH_ID, FAN_TEAM), id=coach_id, task_queue=TASK_QUEUE)
    await client.start_workflow(
        MatchReplayWorkflow.run,
        ReplayInput(run, MATCH_ID, FAN_TEAM, coach_id, speed, start_minute),
        id=replay_id, task_queue=TASK_QUEUE)
    return {"run": run, "coach_id": coach_id, "replay_id": replay_id}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=START_MINUTE)
    ap.add_argument("--speed", type=float, default=SPEED)
    a = ap.parse_args()
    print(asyncio.run(start(a.start, a.speed)))
