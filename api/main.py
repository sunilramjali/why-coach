"""uv run uvicorn api.main:app --port 8000  ->  http://localhost:8000"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from temporalio.client import Client  # noqa: E402

from coach.config import ROOT, SPEED, START_MINUTE, TEMPORAL_ADDRESS  # noqa: E402
from coach.replay import start  # noqa: E402

app = FastAPI(title="touchline-coach")
_client: Client | None = None


async def client() -> Client:
    global _client
    if _client is None:
        _client = await Client.connect(TEMPORAL_ADDRESS)
    return _client


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


@app.post("/replay")
async def replay(start_minute: int = START_MINUTE, speed: float = SPEED):
    return await start(start_minute, speed)


@app.get("/feed/{coach_id}")
async def feed(coach_id: str, replay_id: str | None = None):
    c = await client()
    try:
        cards = await c.get_workflow_handle(coach_id).query("feed")
    except Exception as e:  # worker down -> queries can't be answered; the page shows "reconnecting"
        raise HTTPException(503, f"coach unavailable: {e}")
    minute = None
    if replay_id:
        try:
            minute = await c.get_workflow_handle(replay_id).query("current_minute")
        except Exception:
            minute = None
    return {"cards": cards, "minute": minute}
