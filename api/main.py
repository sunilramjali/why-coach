"""uv run uvicorn api.main:app --port 8000  ->  http://localhost:8000

The API also runs the Temporal worker as a child process (MANAGE_WORKER=1, default) so the demo page can
kill and restart it. Set MANAGE_WORKER=0 to run `python -m coach.worker` yourself instead.
"""
import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from temporalio.client import Client  # noqa: E402

from coach.config import ROOT, SPEED, START_MINUTE, TEMPORAL_ADDRESS  # noqa: E402
from coach.replay import start  # noqa: E402

app = FastAPI(title="why-coach")
_client: Client | None = None
MANAGE = os.getenv("MANAGE_WORKER", "1") == "1"
CH_CONTAINER = os.getenv("CLICKHOUSE_CONTAINER", "tc-clickhouse")
LOG_FILE = ROOT / ".worker.log"

worker: subprocess.Popen | None = None
events: list[dict] = []  # demo timeline shown in the control panel
t0 = time.monotonic()


def log(msg: str) -> None:
    events.append({"t": round(time.monotonic() - t0, 1), "msg": msg})
    del events[:-40]


async def client() -> Client:
    global _client
    if _client is None:
        _client = await Client.connect(TEMPORAL_ADDRESS)
    return _client


# ---------- worker process ----------
def worker_alive() -> bool:
    return worker is not None and worker.poll() is None


def start_worker() -> None:
    global worker
    if worker_alive():
        return
    env = {k: v for k, v in os.environ.items() if k != "CHAOS_FAIL_FIRST_ATTEMPT"}
    worker = subprocess.Popen([sys.executable, "-m", "coach.worker"], cwd=ROOT, env=env,
                              stdout=open(LOG_FILE, "a"), stderr=subprocess.STDOUT)
    log(f"🟢 worker started (pid {worker.pid})")


def kill_worker() -> None:
    if worker_alive():
        worker.kill()  # SIGKILL: a real crash, no graceful shutdown
        worker.wait()
        log("💥 worker killed (SIGKILL)")


@app.on_event("startup")
async def _startup() -> None:
    if MANAGE:
        start_worker()


@app.on_event("shutdown")
def _shutdown() -> None:
    kill_worker()


@app.get("/worker")
def worker_status():
    return {"managed": MANAGE, "alive": worker_alive(), "pid": worker.pid if worker_alive() else None}


@app.post("/worker/kill")
def worker_kill():
    kill_worker()
    return worker_status()


@app.post("/worker/start")
def worker_start():
    start_worker()
    return worker_status()


# ---------- scenarios ----------
def match_secs(minute: int, start_minute: int, speed: float) -> float:
    return (minute - start_minute) * 60.0 / speed


async def _crash_worker(start_minute: int, speed: float) -> None:
    await asyncio.sleep(match_secs(60, start_minute, speed))  # after the 57' card, before its 67' follow-up
    kill_worker()
    log("⏳ 57' follow-up timer is pending in Temporal, no worker alive")
    await asyncio.sleep(10)
    start_worker()
    log("🔁 worker back: Temporal replays history, timer fires, nothing lost")


def _docker(*args: str) -> bool:
    r = subprocess.run(["docker", *args], capture_output=True, text=True)
    return r.returncode == 0


async def _clickhouse_outage(start_minute: int, speed: float) -> None:
    await asyncio.sleep(match_secs(55, start_minute, speed))  # outage spans the 57' sub analysis
    if _docker("stop", "-t", "0", CH_CONTAINER):
        log("🗄 ClickHouse stopped: record_events / analyse_sub start failing and retrying")
    else:
        log("⚠️ could not stop ClickHouse container (Cloud? docker down?)")
        return
    await asyncio.sleep(6)
    _docker("start", CH_CONTAINER)
    log("🗄 ClickHouse back: retries succeed, cards arrive late but complete")


SCENARIOS = {
    "normal": "✅ Normal match",
    "claude_blip": "🔌 Claude blip: every card's first call fails, retry succeeds",
    "worker_crash": "💥 Worker crash at 60', back 10 s later",
    "clickhouse_outage": "🗄 ClickHouse outage ~6 s around the 57' sub",
    "claude_down": "⚠️ Claude down past the retry budget (first card): fallback card",
}


@app.get("/scenarios")
def scenarios():
    return SCENARIOS


@app.post("/replay")
async def replay(start_minute: int = START_MINUTE, speed: float = SPEED, scenario: str = "normal"):
    if scenario not in SCENARIOS:
        raise HTTPException(400, f"unknown scenario {scenario}")
    if MANAGE and not worker_alive():
        start_worker()
    events.clear()
    r = await start(start_minute, speed, scenario if scenario in ("claude_blip", "claude_down") else "normal")
    log(f"▶️ kick off from {start_minute}': {SCENARIOS[scenario]}")
    if scenario == "worker_crash":
        asyncio.create_task(_crash_worker(start_minute, speed))
    elif scenario == "clickhouse_outage":
        asyncio.create_task(_clickhouse_outage(start_minute, speed))
    return r


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/feed/{coach_id}")
async def feed(coach_id: str, replay_id: str | None = None):
    status = {"worker": worker_alive() if MANAGE else None, "events": events}
    c = await client()
    try:
        cards = await c.get_workflow_handle(coach_id).query("feed")
    except Exception as e:  # worker down -> queries can't be answered; the page shows "reconnecting"
        raise HTTPException(503, detail={"error": f"coach unavailable: {type(e).__name__}", **status})
    minute = None
    if replay_id:
        try:
            minute = await c.get_workflow_handle(replay_id).query("current_minute")
        except Exception:
            minute = None
    return {"cards": cards, "minute": minute, **status}


@app.get("/events")
def get_events():
    return {"worker": worker_alive() if MANAGE else None, "events": events}
