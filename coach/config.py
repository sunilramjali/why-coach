"""Env config + ClickHouse client. Imported only from activities / scripts, never workflow code."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA = ROOT / "data"
MATCH_ID = 3749603
FAN_TEAM = "Fulham"
TASK_QUEUE = "touchline-coach"
TEMPORAL_ADDRESS = os.getenv("TEMPORAL_ADDRESS", "localhost:7233")
MODEL = os.getenv("COACH_MODEL", "claude-haiku-5-5")
SPEED = float(os.getenv("REPLAY_SPEED", "60"))
START_MINUTE = int(os.getenv("REPLAY_START_MINUTE", "50"))


def chaos() -> bool:
    return os.getenv("CHAOS_FAIL_FIRST_ATTEMPT", "0") == "1"


import threading

_local = threading.local()


def ch():
    """One ClickHouse client per thread (activities run in a thread pool; a client can't run concurrent queries)."""
    if getattr(_local, "client", None) is None:
        import clickhouse_connect

        _local.client = clickhouse_connect.get_client(
            autogenerate_session_id=False,
            host=os.getenv("CLICKHOUSE_HOST", "localhost"),
            port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
            username=os.getenv("CLICKHOUSE_USER", "default"),
            password=os.getenv("CLICKHOUSE_PASSWORD", ""),
            secure=os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true",
        )
    return _local.client
