"""Run: uv run python -m coach.worker   (Ctrl-C to kill it mid-match for the durability demo)"""
import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.worker import Worker

from coach.activities import ALL
from coach.config import TASK_QUEUE, TEMPORAL_ADDRESS
from coach.workflows import CoachWorkflow, MatchReplayWorkflow, SubstitutionWorkflow


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    client = await Client.connect(TEMPORAL_ADDRESS)
    with ThreadPoolExecutor(max_workers=16) as pool:
        worker = Worker(
            client,
            task_queue=TASK_QUEUE,
            workflows=[MatchReplayWorkflow, SubstitutionWorkflow, CoachWorkflow],
            activities=ALL,
            activity_executor=pool,
        )
        print(f"worker up on {TEMPORAL_ADDRESS}, queue {TASK_QUEUE}")
        await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
