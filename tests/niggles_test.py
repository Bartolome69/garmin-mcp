"""Niggle records (niggles.py, BAR-151): python tests/niggles_test.py. Every niggle is invented.

What has to hold: both flags are off by default and when PostHog fails, and then nothing is kept or read; what's kept is
encrypted, one person's never another's, and deleted with the account; nothing is kept without consent; a note about the
same place is linked, not copied; an existing database gets the table and keeps its rows.
"""

from __future__ import annotations

import os
import secrets
import sqlite3
import sys
import tempfile
import time
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cryptography.fernet import Fernet  # noqa: E402

DB = Path(tempfile.mkdtemp()) / f"test-{secrets.token_hex(6)}.sqlite3"
os.environ["GARMIN_MCP_DB"] = str(DB)
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"

from garmin_mcp import analytics, clock, coach_memory, injury_rules, niggles, store  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
FLAGS: dict[str, bool] = {}
failures: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


def flags(on: bool = False, keep: bool = False) -> None:
    FLAGS.update({niggles.FLAG: on, niggles.KEEP_RUNNING_FLAG: keep})
    analytics._fetch_flags = lambda who: {"flags": {k: {"enabled": v} for k, v in FLAGS.items()}}
    analytics._FLAGS.clear()


def refused(name: str, code: str, call, *args, **kwargs) -> None:
    try:
        call(*args, **kwargs)
        check(name, False, "went through")
    except niggles.NiggleError as exc:
        check(name, exc.code == code, exc.code)


def person() -> str:
    return "person-" + secrets.token_hex(8)


YES = {"consent": niggles.CONSENT_VERSION}

# -- an existing database -------------------------------------------------------------------------------------
store.init_db()
old = person()
store.add_coach_note(old, "Runs with a club on Tuesdays", "coach", 12)
with sqlite3.connect(DB) as conn:
    conn.execute("DROP TABLE niggles")
store.init_db()
with sqlite3.connect(DB) as conn:
    check("an existing database gets the table", conn.execute("SELECT COUNT(*) FROM niggles").fetchone()[0] == 0)
check("and keeps what it had", [x["text"] for x in store.coach_notes(old)] == ["Runs with a club on Tuesdays"])
store.init_db()
check("making it twice is fine", store.niggles(old) == [])

# -- the flags ------------------------------------------------------------------------------------------------
me = person()
analytics._fetch_flags = lambda who: {}
analytics._FLAGS.clear()
check("off when PostHog doesn't know the flags", not niggles.enabled(me) and not niggles.keep_running_on(me))
refused("off: nothing is kept", "off", niggles.create, me, "left knee", 2, **YES)
check("off: nothing was written", store.niggles(me) == [])
flags(on=True)
kept = niggles.create(me, "left knee", 2, "2026-12-01", "careful", **YES)


def broken(who: str) -> dict:
    raise OSError("PostHog is down")


analytics._fetch_flags = broken
analytics._FLAGS.clear()
check("off when PostHog fails", not niggles.enabled(me) and niggles.open_ones(me) == [])
flags(on=False, keep=True)
check("Keep running needs both flags", not niggles.keep_running_on(me))
key, analytics.KEY = analytics.KEY, ""
flags(on=True, keep=True)
check("off with no PostHog key at all", not niggles.enabled(me))
analytics.KEY = key
flags(on=True)
check("turned off and on again, the records are still there", [x["id"] for x in niggles.open_ones(me)] == [kept["id"]])
check("without its own flag, Keep running isn't offered", niggles.offered(me) == ("careful", "balanced"))
refused("nor taken when made", "keep_running_off", niggles.create, me, "right calf", 1, None, "keep_running", **YES)
refused("nor taken as a change", "keep_running_off", niggles.update, me, kept["id"], tolerance="keep_running")
flags(on=True, keep=True)
check("with it, it is", niggles.update(me, kept["id"], tolerance="keep_running")["tolerance"] == "keep_running")

# -- one record a niggle ----------------------------------------------------------------------------------------
check("what was kept", (kept["area"], kept["pain"], kept["started_on"], kept["tolerance"], kept["step_down"], kept["floor"],
                         kept["resolved_at"], kept["source"]) == ("left knee", 2, "2026-12-01", "careful", None, None, None, "coach"), kept)
check("the consent and when", kept["consent_version"] == niggles.CONSENT_VERSION and abs(kept["consent_at"] - time.time()) < 60)
refused("no consent, nothing kept", "consent", niggles.create, me, "right calf", 1)
refused("nor with an old wording", "consent", niggles.create, me, "right calf", 1, consent="2020-01-01")
check("a tolerance may be left unchosen", niggles.create(me, "right calf", **YES)["tolerance"] is None)
refused("the same place twice", "duplicate", niggles.create, me, "Left Knee", 3, **YES)
for bad in (-1, 10.5, "bad", None, True, float("nan")):
    refused(f"pain {bad!r}", "pain", niggles.update, me, kept["id"], pain=bad)
for good, want in ((0, 0), (10, 10), ("3", 3), (2.5, 2.5)):
    check(f"pain {good!r}", niggles.update(me, kept["id"], pain=good)["pain"] == want)
refused("a tolerance that isn't one", "tolerance", niggles.update, me, kept["id"], tolerance="reckless")
refused("a start in the future", "date", niggles.update, me, kept["id"], started_on=(clock.today() + timedelta(days=1)).isoformat())
refused("a start that isn't a date", "date", niggles.update, me, kept["id"], started_on="last week")
refused("no area", "area", niggles.create, me, "  ", **YES)
refused("a long area", "area", niggles.create, me, "x" * 41, **YES)
refused("a field that isn't kept", "change", niggles.update, me, kept["id"], diagnosis="x")
refused("a stop for no known reason", "floor", niggles.update, me, kept["id"], floor="because")

refused("a stop isn't lifted by a change", "floor", niggles.update, me, kept["id"], floor=None)
refused("nor is a step-down", "change", niggles.update, me, kept["id"], step_down=None)
stopped = niggles.report(me, kept["id"], injury_rules.Report(floor="swelling", morning="bad"))
check("a stop and a step-down leave the runner's choice alone", stopped["tolerance"] == "keep_running" and stopped["floor"] == "swelling"
      and stopped["floor_at"] and stopped["step_down"] == clock.today().isoformat(), stopped)
again = niggles.update(me, kept["id"], tolerance="careful")
check("a new tolerance leaves the stop alone", again["floor"] == "swelling" and again["floor_at"] == stopped["floor_at"])
check("two changes keep each other", (again["area"], again["pain"], again["started_on"]) == ("left knee", 2.5, "2026-12-01"))

# -- what holds, over days (BAR-152) -------------------------------------------------------------------------------
R = injury_rules.Report
runner, today = person(), clock.today()
day = [today + timedelta(days=i) for i in range(6)]
one = niggles.create(runner, "left shin", 1, None, "keep_running", **YES)["id"]


def now() -> tuple:
    e = niggles.effective_now(runner)
    return (e.kind, e.level)


check("the level they chose", now() == ("within", "keep_running"))
niggles.report(runner, one, R(pain=1, morning="bad"), day[0])
check("a bad morning with a low score: one level down, and kept", now() == ("within", "balanced"))
niggles.report(runner, one, R(pain=1, morning="bad"), day[0])
check("told twice the same day counts once", now() == ("within", "balanced"))
niggles.report(runner, one, R(pain=0, morning="good"), day[0])
check("the same day's better word doesn't undo it before the next session", now() == ("within", "balanced"))
check("nor does a low score", niggles.update(runner, one, pain=0)["steps"] == 1)
niggles.report(runner, one, R(morning="bad"), day[1])
check("a second bad morning, a second level", now() == ("within", "careful"))
niggles.report(runner, one, R(morning="bad"), day[2])
check("and from Careful, rest", now() == ("rest", "careful"))
check("their own choice was never written over", niggles.get(runner, one)["tolerance"] == "keep_running")
niggles.report(runner, one, R(pain=1, morning="good"), day[3])
check("a good morning after the session: back to what they chose", now() == ("within", "keep_running"))
two = niggles.create(runner, "right hip", 1, None, "careful", **YES)["id"]
check("two open: the most careful decides", now() == ("within", "careful"))
niggles.report(runner, one, R(floor="night_or_rest", pain=1))
check("a stop on one of them stops both", now()[0] == "stop")
for level in niggles.TOLERANCES:
    niggles.update(runner, one, tolerance=level)
    check(f"changing to {level} never lifts it", now()[0] == "stop")
niggles.report(runner, one, R(pain=0))
check("nor does a low score", now()[0] == "stop")
niggles.report(runner, one, R(pain=1, settled=True))
check("their word that it has settled does", now() == ("within", "careful"))
niggles.update(runner, two, pain=6)
check("a score above 5 is a stop however it is saved", now()[0] == "stop" and niggles.get(runner, two)["floor"] == "high_pain")
niggles.update(runner, two, pain=1)
check("and lowering the score by hand doesn't lift it", now()[0] == "stop")
niggles.resolve(runner, two)
check("gone: only the other counts", now() == ("within", "keep_running"))
flags(on=True)
check("Keep running turned off: a saved one counts as Balanced", now() == ("within", "balanced"))
flags(on=False)
check("all of it off: nothing holds", niggles.effective_now(runner) is None)
flags(on=True, keep=True)
niggles.report(runner, one, R(under_18=True, pain=1))
check("possibly under 18: Careful, and remembered", now() == ("within", "careful"))
check("a new one above 5 starts as a stop", niggles.create(you_ := person(), "left foot", 7, None, "keep_running", **YES)["floor"] == "high_pain")
check("no score, or no choice: Careful", niggles.effective(niggles.create(you_, "right foot", None, None, "keep_running", **YES), True).level == "careful"
      and niggles.effective(niggles.create(you_, "left heel", 1, **YES), True).level == "careful")

# -- encrypted, and nobody else's --------------------------------------------------------------------------------
with sqlite3.connect(DB) as conn:
    raw = b" ".join(str(x).encode() if not isinstance(x, bytes) else x for row in conn.execute("SELECT * FROM niggles") for x in row)
check("no health word is readable in the database", not any(w in raw for w in (b"knee", b"calf", b"keep_running", b"careful", b"swelling", b"2026-12-01")))
you = person()
refused("another person can't read it", "missing", niggles.get, you, kept["id"])
refused("nor change it", "missing", niggles.update, you, kept["id"], pain=9)
refused("nor close it", "missing", niggles.resolve, you, kept["id"])
check("nor delete it", not store.delete_niggle(you, kept["id"]) and not store.change_niggle(you, kept["id"], {"pain": 9}))
check("nor see it listed", niggles.open_ones(you) == [])
check("it is as it was", niggles.get(me, kept["id"])["pain"] == 2.5)

# -- gone ----------------------------------------------------------------------------------------------------------
gone = niggles.resolve(me, kept["id"])
check("resolved: closed, with its stop and step-down", gone["resolved_at"] and gone["floor"] is None and gone["step_down"] is None)
check("and no longer open", kept["id"] not in [x["id"] for x in niggles.open_ones(me)])
refused("a closed one isn't changed", "missing", niggles.update, me, kept["id"], pain=1)
check("the same place later is a new record", niggles.create(me, "left knee", 1, **YES)["id"] != kept["id"])
for i in range(niggles.MAX_OPEN - 2):
    niggles.create(me, f"place {i}", **YES)
refused("no more than the most kept open", "full", niggles.create, me, "one more", **YES)

# -- the notes ----------------------------------------------------------------------------------------------------
noted = person()
coach_memory.apply_change(noted, "Right knee gets sore on long runs")
left = coach_memory.apply_change(noted, "Left knee sore since October")["line"]
first = niggles.create(noted, "left knee", 2, **YES)
check("a note about the same place is linked, and the side counts", first["note_id"] == left, first["note_id"])
check("and no second note is made", len(coach_memory.lines(noted)) == 2)
check("no note about it, no link", niggles.create(noted, "right ankle", 2, **YES)["note_id"] is None)
other = coach_memory.apply_change(noted, "Prefers morning runs")["line"]
refused("a note that isn't an injury isn't linked", "missing", niggles.create, noted, "left hip", 2, note_id=other, **YES)
refused("nor is one with a niggle already", "missing", niggles.create, noted, "left hip", 2, note_id=left, **YES)
coach_memory.apply_change(noted, line=left, forget=True)
check("a note forgotten: the niggle stays, without the link", niggles.get(noted, first["id"])["note_id"] is None)
korean = person()
line = coach_memory.apply_change(korean, "왼쪽 무릎이 아파요")["line"]
check("a Korean note is found too", niggles.create(korean, "무릎", 2, **YES)["note_id"] == line)
store.clear_coach_notes(noted)
check("Clear memory takes the niggles too, theirs only", store.niggles(noted, resolved=True) == [] and len(store.niggles(korean)) == 1)

# -- the account ----------------------------------------------------------------------------------------------------
store.forget_chat(me)
check("deleted with the account, open and closed", store.niggles(me, resolved=True) == [] and len(store.niggles(korean)) == 1)
check("nothing here sends an event", SENT == [], SENT)

print()
if failures:
    print(f"{len(failures)} failed: " + "; ".join(failures))
    sys.exit(1)
print("all passed")
