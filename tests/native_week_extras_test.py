"""The native Plan week's runs not on the plan and each session's outcome (native._week_view).

The web app's week lists a run that isn't on the plan as "Extra" on its day, counts it in the week's
done km, and tags each session On target, Over, Short or Missed (app._extra_row, app._outcome). The
native week reads the same Garmin plan answer, so it says the same: `extras` on the day, `doneKm`
with them in it, and `outcome` and `plannedKm` on each session. All of it is additive.

    .venv/bin/python tests/native_week_extras_test.py
"""

from __future__ import annotations

import asyncio
import os
import secrets
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-native-extras-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_BASE_URL"] = "http://localhost"

from garmin_mcp import native  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


MONDAY = date(2026, 11, 30)
TODAY = MONDAY + timedelta(days=6)  # Sunday: the whole week is behind it


def day(n: int) -> str:
    return (MONDAY + timedelta(days=n)).isoformat()


def session(sid: int, n: int, name: str, kind: str, planned: float | None, status: str, actual: float | None = None,
            aid: int | None = None) -> dict:
    return {"schedule_id": sid, "date": day(n), "name": name, "type": kind, "sport": "run", "planned_km": planned,
            "actual_km": actual, "status": status, "activity_id": aid}


GARMIN = {
    "weeks": [{
        "starts": MONDAY.isoformat(),
        "planned_km": 30.0, "run_km": 38.6,
        "sessions": [
            session(1, 0, "Easy run", "easy", 8.0, "done", 8.1, 901),       # on target
            session(2, 2, "Tempo", "tempo", 10.0, "done", 12.4, 902),       # over
            session(3, 4, "Easy run", "easy", 6.0, "missed"),               # missed
            session(4, 5, "Strength", "strength", None, "done", None, 903), # done, no distance: on
            session(5, 6, "Long run", "long", 6.0, "done", 4.8, 904),       # short
        ],
        "extra": [
            {"date": day(3), "name": "Lunch run", "sport": "run", "actual_km": 5.3, "actual": "28:40",
             "actual_min": 29, "activity_id": 905, "matched": "no_session"},
            {"date": day(5), "name": "Commute", "sport": "ride", "actual_km": 14.0, "actual": "41:00",
             "actual_min": 41, "activity_id": 906},
        ],
    }],
}


async def main() -> int:
    plan = native.Plan(GARMIN, None, "extras-test", TODAY)
    # Garmin lists the extra run under Friday too (a late-night run): it must not become the missed session's run.
    ran = {MONDAY + timedelta(days=4): [{"activityId": 905}]}
    week = await native._week_view(plan, MONDAY, TODAY, None, None, ran)
    days = {d["date"]: d for d in week["days"]}
    by_title = {s["title"]: s for d in week["days"] for s in d["sessions"] if s["type"] != "rest"}
    tempo = by_title["Tempo"]

    check("a session run long is Over, with what was planned and what was run",
          tempo["outcome"] == "over" and tempo["plannedKm"] == 10.0 and tempo["distanceKm"] == 12.4, str(tempo))
    check("a run session sends no doneKm of its own: today's app would read it as \"12.4 of 12.4 km\"",
          all("doneKm" not in s for s in by_title.values()))
    outcomes = sorted((s["date"], s.get("outcome")) for d in week["days"] for s in d["sessions"] if s["type"] != "rest")
    check("each session's outcome is the web app's: on target, over, missed, on (no distance), short",
          [o for _, o in outcomes] == ["on", "over", "missed", "on", "short"], str(outcomes))
    missed = days[day(4)]["sessions"][0]
    check("a missed session keeps its planned km", missed["outcome"] == "missed" and missed["plannedKm"] == 6.0, str(missed))
    check("and an extra run is never the run a planned session opens", "runId" not in missed, str(missed.get("runId")))

    run = days[day(3)].get("extras") or []
    check("a run not on the plan is on its own day, as Extra, opening its run",
          len(run) == 1 and run[0]["typeLabel"] == "Extra" and run[0]["km"] == 5.3 and run[0]["runId"] == "905"
          and run[0]["title"] == "Lunch run" and run[0]["sub"] == "Not on the plan · 28:40", str(run))
    ride = days[day(5)].get("extras") or []
    check("a ride not on the plan is listed as a Ride", len(ride) == 1 and ride[0]["typeLabel"] == "Ride", str(ride))
    check("Thursday stays a rest day: the extra is beside it, not a planned session",
          [s["type"] for s in days[day(3)]["sessions"]] == ["rest"], str(days[day(3)]["sessions"]))
    check("a day with no extra run carries no extras key (older apps see the same day)",
          "extras" not in days[day(0)])

    # Done sessions 8.1 + 12.4 + 4.8 (strength has none) plus the extra run's 5.3; the ride isn't running km.
    check("the week's done km counts the extra run but not the ride", week["doneKm"] == 30.6, str(week.get("doneKm")))
    check("and the summary says the same total", " · 31 of " in week["summary"], week["summary"])

    quiet = await native._week_view(native.Plan({"weeks": [{**GARMIN["weeks"][0], "extra": None}]}, None, "extras-test", TODAY),
                                    MONDAY, TODAY, None, None)
    check("a week with no extras sends no doneKm: the app adds up its sessions as before", "doneKm" not in quiet)

    ahead = native.Plan({"weeks": [{"starts": (MONDAY + timedelta(weeks=1)).isoformat(),
                                    "sessions": [session(9, 8, "Easy run", "easy", 8.0, "ahead")]}]}, None, "extras-test", TODAY)
    s = ahead.sessions[0]
    check("a session still ahead sends no outcome", native._outcome_fields(s) == {}, str(native._outcome_fields(s)))

    print("\nall checks passed" if not failures else f"\n{len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
