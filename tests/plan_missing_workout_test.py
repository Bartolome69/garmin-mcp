"""A plan whose calendar still lists a workout Garmin no longer has.

Someone deletes their plan; a calendar entry or two can be left pointing at a deleted workout.
Garmin answers 404 for it. That one session loses its detail; it must not take Today and Plan down
with it. A sign-in or connection failure on the same lookup still fails the answer, as before.

    .venv/bin/python tests/plan_missing_workout_test.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["GARMIN_MCP_DB"] = tempfile.mktemp(suffix=".sqlite3")
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

from garminconnect.exceptions import GarminConnectConnectionError, GarminConnectNotFoundError  # noqa: E402

from garmin_mcp import server, session as session_mod  # noqa: E402
from tests.fake_garmin import FakeGarmin  # noqa: E402

FAILURES: list[str] = []
GONE = 777777


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if not ok and detail else ""))
    if not ok:
        FAILURES.append(name)


today = date.today()
monday = today - timedelta(days=today.weekday())
ITEMS = [
    {"id": 1, "date": (monday + timedelta(days=d)).isoformat(), "workoutId": wid, "title": f"HM: session {d}",
     "sportTypeKey": "running"}
    for d, wid in ((0, 555001), (2, GONE), (4, 555001), (9, GONE))
]


class Left(FakeGarmin):
    """Workout GONE was deleted; the calendar still lists it. `down` makes every lookup a connection failure."""

    down = False

    def get_workout_by_id(self, workout_id):
        if self.down:
            raise GarminConnectConnectionError("connection reset")
        if int(workout_id) == GONE:
            raise GarminConnectNotFoundError("404 Client Error: Not Found")
        return super().get_workout_by_id(workout_id)


async def calendar(start, end):
    return [dict(i) for i in ITEMS]


async def read(client: Left):
    session_mod.build_client = lambda **_: client
    session_mod.session.reset()
    server._plan_calendar = calendar
    # The memory would answer a repeat lookup without asking Garmin again.
    for name in ("_MEMORY", "_memory"):
        cache = getattr(server, name, None)
        if hasattr(cache, "clear"):
            cache.clear()
    return await server.get_plan()


def main() -> None:
    saved = server._plan_calendar, session_mod.build_client
    try:
        answer = asyncio.run(read(Left()))
        check("a deleted workout on the calendar doesn't fail the plan", "error" not in answer, str(answer)[:200])
        days = [s.get("date") for w in answer.get("weeks") or [] for s in w.get("sessions") or []]
        check("the sessions are all still listed, the deleted one too", len(days) >= 3, days)

        down = Left()
        down.down = True
        answer = asyncio.run(read(down))
        check("a connection failure on the same lookup still fails it", "error" in answer, str(answer)[:200])
    finally:
        server._plan_calendar, session_mod.build_client = saved
    print("all checks passed" if not FAILURES else f"FAILED {len(FAILURES)}")
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
