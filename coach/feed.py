"""Print a coach workflow's feed: uv run python -m coach.feed [workflow_id]  (default: latest)"""
import asyncio
import sys

from temporalio.client import Client

from coach.config import TEMPORAL_ADDRESS


async def latest_coach(client: Client) -> str | None:
    async for wf in client.list_workflows('WorkflowType="CoachWorkflow"', limit=1):
        return wf.id
    return None


async def main(wf_id: str | None) -> None:
    client = await Client.connect(TEMPORAL_ADDRESS)
    wf_id = wf_id or await latest_coach(client)
    print("coach:", wf_id)
    for c in await client.get_workflow_handle(wf_id).query("feed"):
        print(f"\n#{c['seq']} {c['kind']} {c['minute']}' (attempt {c['attempt']}, {c['latency_ms']} ms)\n{c['text']}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else None))
