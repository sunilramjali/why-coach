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


_client = None


def ch():
    """Shared ClickHouse client (Cloud or local Docker, from .env)."""
    global _client
    if _client is None:
        import clickhouse_connect

        _client = clickhouse_connect.get_client(
            host=os.getenv("CLICKHOUSE_HOST", "localhost"),
            port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
            username=os.getenv("CLICKHOUSE_USER", "default"),
            password=os.getenv("CLICKHOUSE_PASSWORD", ""),
            secure=os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true",
        )
    return _client
