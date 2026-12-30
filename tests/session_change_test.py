"""A session changed from a chat is shown as it now is (Dec 30).

Asked to put a shorter run in today's place, a chat looked the day up with
get_session, which drew the old run as a card, then made the change and drew
nothing more. Now a change takes the session's date, so there's nothing to look
up; the answer sends the model to the new session's card; and that card says what
the run was, whether it was edited in place or another workout took its day.

    python tests/session_change_test.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["GARMIN_MCP_DB"] = tempfile.mktemp(suffix=".sqlite3")
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
os.environ["GARMIN_MCP_TOOLS_V2"] = "all"
os.environ["GARMIN_MCP_PREVIEW"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "https://daash.test"
from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

from garmin_mcp import chat_pilot, clock, server, session as session_mod  # noqa: E402
from tests.fake_garmin import FakeGarmin  # noqa: E402

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  ({str(detail)[:500]})" if not ok and detail else ""))
    if not ok:
        FAILURES.append(name)


def call(tool: str, /, **args) -> dict:
    """A tool as a chat calls it: through the server, so memory empties after a write as it does live."""
    return asyncio.run(server.mcp.call_tool(tool, args)).structured_content


def easy(km: float) -> list[dict]:
    return [{"type": "interval", "distance_meters": km * 1000, "hr": {"max": 145}}]


TODAY = clock.today().isoformat()
TOMORROW = (clock.today() + timedelta(days=1)).isoformat()
LATER = (clock.today() + timedelta(days=8)).isoformat()


def fresh(*days: str) -> tuple[FakeGarmin, int]:
    """An account with one 12 km easy run, on these days."""
    client = FakeGarmin()
    session_mod.build_client = lambda **_: client
    session_mod.session.reset()
    session_mod.session.forget()
    server._CHANGES.clear()
    made = call("create_workout", name="12 km easy", steps=easy(12))["workout_id"]
    for day in days:
        call("schedule_workout", workout_id=made, date=day)
    server._DAY_CHANGES.clear()
    return client, made


def on(client: FakeGarmin, day: str) -> list[str]:
    return [s["title"] for s in client.scheduled if s["date"] == day]


print("changed in place, by its date")
client, wid = fresh(TODAY)
done = call("update_workout", date="today", name="5 km easy", steps=easy(5))
check("the session on that day changes, with no id given", done.get("workout_id") == wid and on(client, TODAY) == ["5 km easy"], done)
check("the answer sends the model to that day's card, once, and not to the week",
      f"call get_session for {TODAY}" in done.get("show_the_change", "") and "doesn't count" in done["show_the_change"], done)
card = call("get_session", date="today")
check("the card shows the new run", card["session"]["name"] == "5 km easy" and card["totals"]["km"] == 5, card)
check("and what it was", (card.get("change") or {}).get("was") == "12 km easy", card.get("change"))
check("the card knows when it was read", isinstance(card.get("as_of"), int))
text = asyncio.run(server.mcp.call_tool("get_session", {"date": "today"})).content[0].text
check("which the model isn't sent", '"as_of"' not in text and '"card":"session"' in text)

print("\nreplaced by a new workout")
for order in ("off first", "on first", "looked up, on first, off by its id", "deleted"):
    client, wid = fresh(TODAY)
    if order == "off first":
        call("unschedule_workout", date="today")
        said = call("create_workout", name="5 km easy", steps=easy(5), date="today")
    elif order == "on first":
        call("create_workout", name="5 km easy", steps=easy(5), date="today")
        said = call("unschedule_workout", date="today", name="12 km")
    elif order == "deleted":
        call("get_session", date="today")
        call("delete_workout", workout_id=wid)
        call("delete_workout", workout_id=wid, confirm="12 km easy")
        client.scheduled = [s for s in client.scheduled if s["workoutId"] != wid]
        said = call("create_workout", name="5 km easy", steps=easy(5), date="today")
    else:
        entry = call("get_session", date="today")["session"]["schedule_id"]
        call("create_workout", name="5 km easy", steps=easy(5), date="today")
        said = call("unschedule_workout", schedule_id=entry)
    check(f"{order}: the last answer asks for the session's card, not the week",
          "call get_session for" in said.get("note", "") and "call get_plan on its own" not in said["note"], said)
    card = call("get_session", date="today")
    check(f"{order}: the card has the new run and what it was",
          card["session"]["name"] == "5 km easy" and (card.get("change") or {}).get("was") == "12 km easy", card)

print("\na move or a swap is still the week's")
client, wid = fresh(TODAY)
call("unschedule_workout", date="today")
said = call("schedule_workout", workout_id=wid, date="tomorrow")
check("a moved session ends with get_plan", "call get_plan on its own" in said["note"], said)
check("and its card claims no change", "change" not in call("get_session", date="tomorrow"))
client, wid = fresh(TODAY)
other = call("create_workout", name="Threshold 5 x 1 km", steps=easy(9), date="tomorrow")["workout_id"]
server._DAY_CHANGES.clear()
said = call("move_workouts", changes=[{"date": TODAY, "to": TOMORROW}, {"date": TOMORROW, "to": TODAY}])
check("a swap ends with get_plan", "call get_plan on its own" in said["note"] and on(client, TODAY) == ["Threshold 5 x 1 km"], said)
check("and neither day says it was something else",
      "change" not in call("get_session", date=TODAY) and "change" not in call("get_session", date=TOMORROW))
client, wid = fresh(TODAY)
call("unschedule_workout", date="today")
call("schedule_workout", workout_id=wid, date="today")
check("taken off and put back is no change", "change" not in call("get_session", date="today"))

print("\none workout on several days")
client, wid = fresh(TODAY, LATER)
done = call("update_workout", date="today", name="5 km easy", steps=easy(5))
check("only the day asked for changes", on(client, TODAY) == ["5 km easy"] and on(client, LATER) == ["12 km easy"], client.scheduled)
check("the answer says so, and asks for the card", "Only " in done.get("note", "") and "get_session" in done.get("show_the_change", ""), done)
check("and carries the steps it replaced", bool(done.get("replaced_steps")), done)
card = call("get_session", date="today")
check("the card has the new run and what it was",
      card["session"]["name"] == "5 km easy" and (card.get("change") or {}).get("was") == "12 km easy", card)
client, wid = fresh(TODAY, LATER)
named = call("update_workout", date="today", name="Shake-out")
check("a new name alone would change every day, so nothing changes and it says how",
      "Nothing was changed" in named.get("error", "") and on(client, TODAY) == ["12 km easy"], named)
both = call("update_workout", workout_id=wid, name="Shake-out")
check("by its id, every day changes, as before", both.get("workout_id") == wid and on(client, LATER) == ["Shake-out"], both)

print("\nwhat can't be done is said")
client, wid = fresh(TODAY)
check("nothing on that day", "No workout is on the calendar" in call("update_workout", date="tomorrow", steps=easy(5)).get("error", ""))
check("neither a date nor an id", "error" in call("update_workout", steps=easy(5)) and "error" in call("get_workout"))
call("create_workout", name="Core", steps=[{"type": "interval", "duration_seconds": 1200}], sport="strength", date="today")
two = call("update_workout", date="today", steps=easy(5))
check("two that day are listed with their ids, and nothing changes",
      two.get("needs_choice") is True and {c["name"] for c in two["candidates"]} == {"12 km easy", "Core"}
      and all(c.get("workout_id") for c in two["candidates"]) and "12 km easy" in on(client, TODAY), two)

print("\nreading a day's steps without a card")
client, wid = fresh(TODAY)
read = call("get_workout", date="today")
check("get_workout takes the date", read.get("workout_id") == wid and bool(read.get("steps")), read)

print("\nan app with no session card isn't sent to one")
token = server.use_cards(False)
client, wid = fresh(TODAY)
check("no card, no pointer", "show_the_change" not in call("update_workout", date="today", steps=easy(5)))
server.reset_cards(token)

print("\nthe in-app Coach still names the workout")
spec = next(t for t in chat_pilot.tool_specs(None) if t["name"] == "update_workout")
check("its update_workout has no date", "date" not in spec["parameters"]["properties"]
      and spec["parameters"]["required"] == ["workout_id"] and "Instead of workout_id" not in spec["description"], spec)
check("and a call with one is turned down", "change one day" in (chat_pilot._check_args("update_workout", {"date": TODAY, "steps": []}) or ""))

print(f"\n{len(FAILURES)} failed" if FAILURES else "\nall checks passed")
sys.exit(1 if FAILURES else 0)
