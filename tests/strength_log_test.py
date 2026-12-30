"""The strength log (strength_log.py): what is kept, who sees it, and two devices changing the same workout.

    python tests/strength_log_test.py
"""

from __future__ import annotations

import copy
import os
import secrets
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SCRATCH = Path(os.environ.get("TMPDIR", "/tmp")) / "garmin-strength-test"
SCRATCH.mkdir(parents=True, exist_ok=True)

from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_DB"] = str(SCRATCH / f"test-{secrets.token_hex(6)}.sqlite3")
os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()

from starlette.testclient import TestClient  # noqa: E402

from garmin_mcp import app, native, store, strength_log, strength_watch  # noqa: E402
from garmin_mcp.server import mcp  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({str(detail)[:300]})"))
    if not ok:
        failures.append(name)


NOW = int(time.time() * 1000)


def workout(wid: str = "w1", **over) -> dict:
    return {"id": wid, "title": "Runner strength A, 5 km legs", "date": "2026-12-28", "startedAt": NOW - 2_400_000, "endedAt": NOW - 300_000,
            "clock": 2100, "runningSince": None, "sessionId": "g123", "defaultRest": 90, "rest": None, "feel": "right",
            "exercises": [{"id": "e1", "name": "Goblet squat", "equipment": "dumbbell", "load": "weight", "measure": "reps", "perSide": False,
                           "rest": None, "note": None, "sets": [{"id": "s1", "kg": 22.5, "amount": 10, "doneAt": NOW - 2_000_000}]}], **over}


def change(w: dict | None, wid: str = "w1", at: int = NOW - 100_000) -> dict:
    return {"id": wid, "at": at, "workout": w}


def refused(body: object) -> bool:
    try:
        return bool(strength_log.read(body)[3])
    except strength_log.LogError:
        return True


def main() -> int:
    paired = workout()
    paired["exercises"][0]["superset"] = "s1"
    check("a superset is kept, and a workout without one has none",
          strength_log.clean(paired, "w1")["exercises"][0]["superset"] == "s1" and "superset" not in strength_log.clean(workout(), "w1")["exercises"][0])
    # What a watch has of a session (strength_watch.py): a free activity is one unknown "set" in Garmin, as long as it all.
    def lap(name: str | None, reps: int | None, kg: float | None = None, seconds: float = 40) -> dict:
        return {"setType": "ACTIVE", "repetitionCount": reps, "weight": kg and kg * 1000, "duration": seconds,
                "exercises": [{"category": name or "UNKNOWN", "name": name, "probability": 90}]}
    check("a free activity has no sets", strength_watch.lifted({"exerciseSets": [lap(None, 8, seconds=2673)]}) == []
          and strength_watch.lifted({"exerciseSets": []}) == [] and strength_watch.lifted(None) == [])
    check("sets the watch couldn't name are still sets", strength_watch.lifted({"exerciseSets": [lap(None, 8), lap(None, 6)]})
          == [{"exercise": "Unnamed exercise", "sets": [{"reps": 8}, {"reps": 6}]}])
    check("named ones come with their weights", strength_watch.lifted({"exerciseSets": [lap("GOBLET_SQUAT", 10, 20), lap("PLANK", None, seconds=45)]})
          == [{"exercise": "Goblet squat", "sets": [{"reps": 10, "kg": 20}]}, {"exercise": "Plank", "sets": [{"seconds": 45}]}])
    seen = strength_watch.figures({"startTimeGMT": "2026-12-28 17:25:22", "duration": 2673.4, "averageHR": 93.0, "maxHR": 0})
    check("its figures, and nothing where the watch had none", seen == {"started_at": 1798478722000, "seconds": 2673, "hr": 93, "max_hr": None, "calories": None}, seen)

    a, b = "person-a", "person-b"

    # Two devices of one person.
    first = strength_log.sync(a, {"since": 0, "changes": [change(workout())]})
    check("a workout is kept and comes back as it was sent", first["workouts"] == [{"id": "w1", "at": NOW - 100_000, "workout": workout()}] and first["rev"] == 1, first)
    other = strength_log.sync(a, {"since": 0})
    check("the other device gets it", other["workouts"] == first["workouts"] and other["rev"] == 1 and other["more"] is False, other)
    check("and nothing the next time it asks", strength_log.sync(a, {"since": 1, "owner": first["owner"]}) ==
          {"owner": first["owner"], "rev": 1, "more": False, "workouts": [], "deleted": [], "refused": []})
    check("someone else never does", strength_log.sync(b, {"since": 0})["workouts"] == [])
    again = strength_log.sync(a, {"since": 1, "changes": [change(workout())]})
    check("the same change sent twice writes once", again["rev"] == 1 and len(again["workouts"]) == 1, again)

    late = strength_log.sync(a, {"since": 1, "changes": [change(workout(title="Later"), at=NOW - 50_000)]})
    old = strength_log.sync(a, {"since": 2, "changes": [change(workout(title="Older"), at=NOW - 90_000)]})
    check("the later change stays, and the device with the older one is told", late["rev"] == 2 and old["rev"] == 2
          and [w["workout"]["title"] for w in old["workouts"]] == ["Later"], old)
    ahead = strength_log.sync(a, {"since": 2, "changes": [change(workout(title="Fast clock"), at=NOW + 86_400_000)]})
    check("a clock that runs ahead can't lock the workout", ahead["workouts"][0]["at"] <= int(time.time() * 1000), ahead)

    # Deleting.
    gone = strength_log.sync(a, {"since": 3, "changes": [change(None, at=NOW - 500_000)]})
    check("a delete is passed on", gone["deleted"] == ["w1"] and strength_log.sync(a, {"since": 0})["deleted"] == ["w1"], gone)
    back = strength_log.sync(a, {"since": gone["rev"], "changes": [change(workout(title="Back?"), at=int(time.time() * 1000))]})
    check("and it stays deleted, whatever another device still sends", back["workouts"] == [] and back["deleted"] == ["w1"], back)

    # The wrong account.
    wrong = strength_log.sync(b, {"since": 0, "owner": first["owner"], "changes": [change(workout("w9"), "w9")]})
    check("a device holding someone else's workouts writes nothing", wrong == {"owner": strength_log.owner_of(b), "other": True}
          and strength_log.sync(b, {"since": 0})["workouts"] == [], wrong)
    check("and the word for an account says nothing about it", a not in first["owner"] and first["owner"] != wrong["owner"])

    # Pages.
    for start in range(0, 120, 40):
        strength_log.sync(b, {"since": 0, "changes": [change(workout(f"p{i}"), f"p{i}") for i in range(start, start + 40)]})
    got, since, calls = [], 0, 0
    while True:
        page = strength_log.sync(b, {"since": since})
        got += [w["id"] for w in page["workouts"]]
        since, calls = page["rev"], calls + 1
        if not page["more"]:
            break
    check("a long log comes in pages, each once", got == [f"p{i}" for i in range(120)] and calls == 2, (len(got), calls))
    most, strength_log.KEPT_MAX = strength_log.KEPT_MAX, 120
    full = strength_log.sync(b, {"since": 120, "changes": [change(workout("n1"), "n1"), change(workout("p1", title="Edited"), "p1", NOW)]})
    strength_log.KEPT_MAX = most
    check("a full log refuses a new one and still takes an edit", full["refused"] == ["n1"] and [w["id"] for w in full["workouts"]] == ["p1"], full)
    mixed = strength_log.sync(b, {"since": full["rev"], "changes": [change(workout("m1", title=""), "m1"), change(workout("m2"), "m2")]})
    check("one that can't be read doesn't hold up the next", mixed["refused"] == ["m1"] and [w["id"] for w in mixed["workouts"]] == ["m2"], mixed)

    # What is refused, and what is dropped.
    def broken(**over):
        return {"changes": [change(workout(**over))]}

    ex = workout()["exercises"][0]
    def with_set(**over):
        return broken(exercises=[{**ex, "sets": [{**ex["sets"][0], **over}]}])

    bad = {"one still in progress": broken(endedAt=None), "another id": {"changes": [change(workout("w2"))]}, "no date": broken(date="yesterday"),
           "a long name": broken(title="x" * 121), "an unknown feel": broken(feel="great"), "a set not done": with_set(doneAt=None),
           "no reps": with_set(amount=0), "a weight that isn't one": with_set(kg="20"), "a weight of nothing real": with_set(kg=float("nan")),
           "true as a count": with_set(amount=True), "no sets": broken(exercises=[{**ex, "sets": []}]), "too many sets": broken(exercises=[{**ex, "sets": ex["sets"] * 61}]),
           "a list": [], "a word for since": {"since": "1"}, "too many changes": {"changes": [change(workout())] * 51},
           "an id with a path in it": {"changes": [change(None, "../x")]}, "no workout and no delete": {"changes": [{"id": "w1", "at": NOW}]}}
    for why, body in bad.items():
        check(f"refused: {why}", refused(body))
    extra = workout()
    extra["secret"] = "x"
    extra["exercises"][0]["sets"][0]["heartRate"] = 180
    kept = strength_log.clean(copy.deepcopy(extra), "w1")
    check("a field nobody named isn't kept", kept == workout(), kept)

    # At rest, and gone with the account.
    with store._connect() as conn:
        raw = b"".join(r[0] for r in conn.execute("SELECT data_enc FROM strength_log WHERE data_enc IS NOT NULL").fetchall())
    check("what is stored is encrypted", raw and b"Goblet" not in raw and b"strength A" not in raw)
    store.forget_native(b)
    check("deleting the account deletes the log", strength_log.sync(b, {"since": 0})["workouts"] == [])

    # Over HTTP.
    client = TestClient(mcp.streamable_http_app())
    native._person = lambda: a
    r = client.post("/app/api/strength/sync", json={"since": 0, "changes": [change(workout("h1"), "h1")]})
    check("the route answers", r.status_code == 200 and r.json()["workouts"][0]["workout"]["title"] == "Runner strength A, 5 km legs"
          and r.headers["cache-control"] == "no-store", r.text)
    check("in the same words for a runner on miles", "5 km legs" in r.text)
    check("a body that isn't JSON is a readable 400", client.post("/app/api/strength/sync", content=b"{").status_code == 400)
    check("one that is too large is a 413", client.post("/app/api/strength/sync", content=b"x" * (strength_log.BODY_MAX + 1)).status_code == 413)
    native._person = lambda: ""
    check("nobody signed in is a 401", client.post("/app/api/strength/sync", json={}).status_code == 401)

    # The steps the web app's logger reads are the native app's.
    steps = [{"kind": "repeat", "times": 3, "steps": [{"kind": "interval", "amount": "10 reps", "label": "Goblet squat", "note": "Dumbbell"},
                                                      {"kind": "rest", "amount": "90 s", "label": "Rest"}]}]
    check("the web session carries its exercises as the phone's does", app._strength_steps(steps)[0]["steps"][0]["detail"] == "Goblet squat · Dumbbell"
          and app._strength_steps(steps)[0]["times"] == 3 and app._strength_steps(steps)[0]["steps"][1]["kind"] in ("rest", "recovery"), app._strength_steps(steps))

    print(f"\n{len(failures)} failed: {', '.join(failures)}" if failures else "\nall checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
