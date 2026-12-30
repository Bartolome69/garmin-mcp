"""What AI assistants are told about changing a plan (Dec 30).

An assistant that wanted a new block, or new names, deleted past workouts and uploaded the plan again: the
history went with them, and some days ended up with two runs. The tools now say, in their descriptions and
in what they answer: a new block has its own " · CODE"; rename or change future sessions in place with
update_workout; don't delete and re-upload; later weeks of the same block reuse its code.

    python tests/plan_guidance_test.py
"""

from __future__ import annotations

import asyncio
import copy
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_mcp import clock, server, training_plan  # noqa: E402

FAILED: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{' — ' + detail[:400] if not ok and detail else ''}")
    if not ok:
        FAILED.append(name)


def plain(text: str) -> str:
    return " ".join(text.split())


class Garmin:
    """Enough of a Garmin account for one workout and the calendar."""

    def __init__(self, workout: dict) -> None:
        self.workout, self.calls = workout, []

    def get_workout_by_id(self, _wid):
        return copy.deepcopy(self.workout)

    def update_workout(self, _wid, payload):
        self.calls.append("update")
        self.workout = copy.deepcopy(payload)

    def delete_workout(self, _wid):
        self.calls.append("delete")

    def upload_workout(self, _payload):
        self.calls.append("upload")
        return {"workoutId": 9}

    def schedule_workout(self, *_a):
        return {"workoutScheduleId": 1}

    def unschedule_workout(self, *_a):
        self.calls.append("unschedule")


def description_checks() -> None:
    listed = {t.name: plain(t.description or "") for t in asyncio.run(server.mcp.list_tools())}
    for where, text in (("chat apps", listed), ("Garmin's official sign-in", {k: plain(v) for k, v in server.OFFICIAL_DESCRIPTIONS.items()})):
        create, update, delete, remove = (text[n] for n in ("create_plan", "update_workout", "delete_workout", "remove_plan"))
        check(f"{where}: a new block needs its own code, later weeks reuse the block's", "A new block needs its own code; later weeks of the same block reuse its code" in create, create)
        # The app directory's texts can't name another tool (signup_test).
        named = where == "chat apps"
        check(f"{where}: create_plan says to change sessions in place", ("update_workout" if named else "in place") in create, create)
        check(f"{where}: update_workout is the way, not deleting and re-uploading", "future sessions" in update and "re-upload" in update
              and "loses history" in update and "duplicates" in update, update)
        check(f"{where}: and moves a session to another block by its name", "· MAR" in update and "to that block" in update, update)
        check(f"{where}: delete_workout points there too", ("update_workout" if named else "in place") in delete and "history" in delete, delete)
        check(f"{where}: remove_plan is for abandoning a block", "abandoning a block, not for changing sessions" in remove, remove)
    check("a session added to a plan is told to carry its code", "end it with the plan's code" in listed["create_workout"])


async def message_checks() -> None:
    note = "Easy running.\n\nPlan HM: Half marathon, 2026-12-07 to 2027-02-28.\nPhase: Bridge"
    garmin = Garmin({"workoutId": 7, "workoutName": "Long run 18k · HM", "description": note, "sportType": {"sportTypeKey": "running"}})

    async def call(fn):
        return fn(garmin)

    today = clock.today()
    calendar = [{"id": n, "workoutId": 7, "date": (today + timedelta(days=n)).isoformat(), "title": "Long run 18k · HM", "sportTypeKey": "running"}
                for n in (3, 5)]

    async def on_calendar(*_a, **_k):
        return calendar

    real = server._call, server._plan_calendar
    server._call, server._plan_calendar = call, on_calendar
    try:
        asked = await server.delete_workout(7)
        check("asked to delete, nothing goes, and it names the better way",
              asked.get("confirmation_required") and "update_workout" in asked["note"] and not garmin.calls, str(asked))

        moved = await server.update_workout(7, name="Long run 18k · MAR")
        check("a new code in the name moves the session, in place", moved.get("name") == "Long run 18k · MAR" and garmin.calls == ["update"], str(moved))
        check("and says the old block's phase is still in its description", "plan MAR" in moved["note"] and "plan HM's goal or phase" in moved["note"], moved["note"])
        both = await server.update_workout(7, name="Long run 18k · HM", description="Easy running.")
        check("with a new description there is nothing left to say", "description still" not in both["note"], both["note"])
        same = await server.update_workout(7, name="Long run 20k")
        check("a name without a code stays in its block", same.get("name") == "Long run 20k · HM" and "description still" not in same["note"], str(same))

        day = (today + timedelta(days=3)).isoformat()
        session = {"date": day, "name": "Easy 5k", "steps": [{"type": "interval", "distance_meters": 5000}]}
        last = {**session, "date": (today + timedelta(days=6)).isoformat()}
        garmin.calls.clear()
        again = await server.create_plan("Half marathon", [session, last], label="HM")
        said = str(again.get("question") or again.get("error"))
        check("uploading a block that's already there writes nothing", not garmin.calls, str(garmin.calls))
        check("and says how to change it, add weeks to it or start the next",
              all(x in said for x in ("update_workout", "only the new dates with this code", "its own code", "Don't delete and re-upload")), said)

        would = await server.remove_plan("HM")
        check("asked to remove a plan, it says what to use to change one", would.get("confirmation_required")
              and "update_workout" in would["note"] and "own code" in would["note"] and not garmin.calls, str(would))

        # Later weeks of the same block, same code: added, not refused.
        async def only_near(first, last, *_a, **_k):
            return [i for i in calendar if first.isoformat() <= i["date"] <= last.isoformat()]

        server._plan_calendar = only_near
        later = {**session, "date": (today + timedelta(days=17)).isoformat()}
        try:
            await server.create_plan("Half marathon", [later], label="HM")
        except Exception:  # noqa: BLE001 - the card's own reads aren't in this account
            pass
        check("later weeks with the same code go on", garmin.calls == ["upload"], str(garmin.calls))
    finally:
        server._call, server._plan_calendar = real


def line_checks() -> None:
    check("a block's own lines are known", all(training_plan.has_plan_lines(t) for t in
          ("Plan HM: Half, 2026-12-07 to 2027-02-28.", "Easy.\nPhase: Base", "Block: Base block", "Phases: Base 1-4")))
    check("and someone's own note isn't one", not training_plan.has_plan_lines("Plan to run easy. In this phase: relax") and not training_plan.has_plan_lines(None))


def main() -> int:
    description_checks()
    asyncio.run(message_checks())
    line_checks()
    print(f"\n{len(FAILED)} failed: {', '.join(FAILED)}" if FAILED else "\nall checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
