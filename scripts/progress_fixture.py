"""The server's own answers to GET /app/api/v1/progress for made-up runners, for the tests of both apps.

Writes tests/fixtures/progress_answers.json by asking the real server (OAuth, routes, the native plan answer) with
only the Garmin client swapped for tests/demo_garmin.py, on one fixed day. The native app's tests and the web app's
read the same file, so what they are checked against is what the server sends. --check fails when it no longer is.

    .venv/bin/python scripts/progress_fixture.py          # rewrite it
    .venv/bin/python scripts/progress_fixture.py --check  # CI

Needs time-machine (the "test" extra), since the demo runner's calendar is laid out around today.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "tests" / "fixtures" / "progress_answers.json"

import time_machine  # noqa: E402

TODAY = date(2026, 12, 17)      # a Thursday, four weeks into the demo runner's plan
time_machine.travel(datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc), tick=True).start()

from cryptography.fernet import Fernet  # noqa: E402

scratch = tempfile.TemporaryDirectory()
os.environ.update(GARMIN_MCP_DB=str(Path(scratch.name) / "fixture.sqlite3"), GARMIN_MCP_SECRET=Fernet.generate_key().decode(),
                  GARMIN_MCP_OAUTH="1", GARMIN_MCP_BASE_URL="http://localhost", CHAT_PILOT_OPEN="0")
for name in ("DEMO_RAN", "DEMO_READINESS", "DEMO_MIXED", "CHAT_PILOT_USER_IDS", "GARMIN_MCP_POSTHOG_KEY"):
    os.environ.pop(name, None)

from garmin_mcp import session as session_mod  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

DEMO = DemoGarmin()
session_mod.build_client = lambda **_: DEMO

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, store  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

analytics._fetch_flags = lambda who: {}
MONDAY = TODAY - timedelta(days=TODAY.weekday())
KM = [31, 33, 36, 30, 38, 40, 42, 36, 44]       # the nine weeks before the plan began, oldest first


def lap(metres: float, seconds: float, hr0: int, hr1: int, intensity: str = "ACTIVE") -> dict[str, Any]:
    return {"metres": round(metres), "seconds": round(seconds), "hr0": hr0, "hr1": hr1, "intensity": intensity}


def record(aid: int, day: date, name: str, laps: list[dict[str, Any]], zones: tuple[float, ...]) -> None:
    metres, seconds = sum(x["metres"] for x in laps), sum(x["seconds"] for x in laps)
    row = {"activityId": aid, "activityName": name, "activityType": {"typeKey": "running"}, "startTimeLocal": f"{day.isoformat()} 07:05:00",
           "distance": float(metres), "duration": float(seconds), "movingDuration": float(seconds), "averageSpeed": metres / seconds,
           "averageHR": round(sum((x["hr0"] + x["hr1"]) / 2 * x["seconds"] for x in laps) / seconds), "maxHR": max(x["hr1"] for x in laps)}
    DEMO.demo_activities[aid] = {**row, **{f"hrTimeInZone_{i}": z * seconds for i, z in enumerate(zones, start=1)}}
    DEMO.demo_laps[aid] = laps


def before_the_plan() -> None:
    """Nine weeks of running before it: two easy runs, threshold reps, a long run, and a 10K race."""
    aid = 870001
    for i, km in enumerate(KM):
        monday = MONDAY - timedelta(weeks=3 + len(KM) - i)
        easy, reps, long = 348 - 2 * i, 254 - 2 * i, round(km * .38)
        quality = [lap(2000, 700, 120, 138, "WARMUP")]
        for _ in range(3):
            quality += [lap(2000, 2 * reps, 162, 169), lap(250, 90, 150, 140, "RECOVERY")]
        quality.append(lap(1500, 540, 140, 134, "COOLDOWN"))
        runs = [(1, "Morning Run", [lap(1000, easy, 138, 142) for _ in range(round(km * .2))], (.35, .55, .1, 0, 0)),
                (2, "Threshold 3 x 2 km", quality, (.25, .25, .15, .3, .05)),
                (3, "Morning Run", [lap(1000, easy, 138, 142) for _ in range(round(km * .18))], (.4, .5, .1, 0, 0)),
                (6, "Long run", [lap(1000, 352 - i, 136 + round(8 * k / long), 136 + round(8 * (k + 1) / long)) for k in range(long)], (.3, .6, .1, 0, 0))]
        if i == 7:
            runs[3] = (6, "City 10K race", [lap(1003, 247, 168, 178) for _ in range(10)], (0, .05, .15, .5, .3))
        for weekday, name, laps, zones in runs:
            record(aid, monday + timedelta(days=weekday), name, laps, zones)
            aid += 1


def ask(client: TestClient, email: str, paths: list[str]) -> Any:
    """The last path's answer, for a runner of their own: nobody's kept reads are another's."""
    who = store.save_user(session_mod.mask_email(email), '{"di_token": "x"}', email_hash=store.email_fingerprint(email), email=email)
    token = secrets.token_urlsafe(32)
    store.save_oauth_token(token, kind="access", client_id="fixture", subject=who, scopes="", resource=None,
                           expires_at=int(datetime.now().timestamp()) + 3600)
    # Asked once more at the end: the first look sends the server to read past laps, and this is the answer once it has.
    for path in [*paths, None, paths[-1]]:
        if path is None:
            session_mod._ahead.submit(lambda: None).result()
            continue
        res = client.get(path, headers={"Authorization": f"Bearer {token}"})
        if res.status_code != 200:
            raise SystemExit(f"{path}: {res.status_code} {res.text[:300]}")
    return res.json()


def answers() -> dict[str, Any]:
    client = TestClient(hosted.build_app(), base_url="http://localhost")
    before_the_plan()
    for a in DEMO.demo_activities.values():
        if a["activityName"].startswith("Easy run"):
            a.update({f"hrTimeInZone_{i}": z * a["duration"] for i, z in enumerate((.3, .56, .14, 0, 0), start=1)})
    progress = "/app/api/v1/progress"
    # Sessions somebody opened, further back than the laps the server reads by itself.
    opened = [f"/app/api/v1/runs/{aid}?detail=1" for aid, a in sorted(DEMO.demo_activities.items())
              if a["activityName"].startswith(("Threshold", "Long run"))]
    every, calendar = dict(DEMO.demo_activities), list(DEMO.scheduled)
    out = {"plan and history": ask(client, "one@example.test", [*opened, progress])}
    DEMO.scheduled = []
    out["history, no plan"] = ask(client, "two@example.test", [progress])
    DEMO.demo_activities = dict([(k, a) for k, a in sorted(every.items()) if a["distance"]][-3:])
    out["three runs, no plan"] = ask(client, "three@example.test", [progress])
    DEMO.demo_activities = {}
    out["nothing yet"] = ask(client, "four@example.test", [progress])
    DEMO.demo_activities, DEMO.scheduled = every, calendar
    return out


def main() -> int:
    cases = answers()
    text = "{\n" + ",\n".join(f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False, separators=(',', ':'))}" for k, v in cases.items()) + "\n}\n"
    if "--check" in sys.argv:
        same = OUT.exists() and OUT.read_text() == text
        print("progress_answers.json is what the server sends" if same else "tests/fixtures/progress_answers.json is behind the server. Run: scripts/progress_fixture.py")
        return 0 if same else 1
    OUT.write_text(text)
    print(f"{OUT.relative_to(ROOT)}: {len(cases)} answers, {len(text) // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
