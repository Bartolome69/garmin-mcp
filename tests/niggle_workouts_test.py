"""What goes to the watch while a niggle is open (injury_workouts.py, Dec 31).

- During a stop no workout or plan tool writes a run, at any tolerance. Rest, strength and cross-training go on.
- Over the limit of the level, a run that breaks it isn't sent, and the answer names the change to make.
- With no niggle open, or the flag off, nothing about a call, its answer or the instructions changes.
- Coach's cards are held by a stop alone, a move never loses its session, and the app's own buttons aren't held.
- Nothing goes to PostHog.

    .venv/bin/python tests/niggle_workouts_test.py
"""

from __future__ import annotations

import json
import os
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import anyio  # noqa: E402

from tests import chat_pilot_test as t  # noqa: E402  (its database and demo account)
from tests.coach_tolerance_test import flags  # noqa: E402
from tests.fake_garmin import FakeGarmin  # noqa: E402
from garmin_mcp import app as app_routes, chat_pilot, clock, crews, injury_rules, injury_workouts, native, niggles, official, server, session as session_mod, store  # noqa: E402

check = t.check
EASY = [{"type": "interval", "duration_seconds": 1800}]
LONGER = [{"type": "interval", "duration_seconds": 3000}]
HARD = [{"type": "warmup", "duration_seconds": 900}, {"type": "repeat", "times": 5, "steps": [
    {"type": "interval", "distance_meters": 1000, "pace": "4:05"}, {"type": "recovery", "duration_seconds": 90}]}, {"type": "cooldown", "duration_seconds": 600}]
GYM = [{"exercise": "Barbell Bench Press", "sets": 3, "reps": 8}]


class Garmin(FakeGarmin):
    """Counts what is written."""

    writes = 0

    def upload_workout(self, payload):
        self.writes += 1
        return super().upload_workout(payload)

    def update_workout(self, *a):
        self.writes += 1
        return super().update_workout(*a)

    def schedule_workout(self, *a):
        self.writes += 1
        return super().schedule_workout(*a)

    def unschedule_workout(self, *a):
        self.writes += 1
        return super().unschedule_workout(*a)


garmin = Garmin()


def run(name, /, **args):
    return anyio.run(lambda: getattr(server, name)(**args))


def day(n: int) -> str:
    return (clock.today() + timedelta(days=n)).isoformat()


def held(got) -> bool:
    return isinstance(got, dict) and got.get("not_sent") is True and bool(got.get("error"))


def wrote(fn):
    """(the answer, how many writes it made)."""
    before = garmin.writes
    got = fn()
    return got, garmin.writes - before


def checks(who: str) -> None:
    person = store.email_fingerprint(who)

    def niggle(level: str | None, pain: float = 1, **more) -> None:
        for r in store.niggles(person):
            store.delete_niggle(person, r["id"])
        if level:
            made = niggles.create(person, "left knee", pain, None, level, consent=niggles.CONSENT_VERSION, source="assistant")
            if more:
                niggles.report(person, made["id"], injury_rules.Report(pain=pain, **more))

    # Saved before anything hurt.
    flags()
    niggle(None)
    plain = run("create_workout", name="Easy run", steps=EASY)
    check("no niggle: a workout is made as before", "workout_id" in plain and "niggle_now" not in plain, str(plain))
    easy_id = plain["workout_id"]
    hard_id = run("create_workout", name="Threshold 5x1k", steps=HARD)["workout_id"]
    gym_id = run("create_strength_workout", name="Gym", exercises=GYM)["workout_id"]
    on = run("schedule_workout", workout_id=easy_id, date=day(2))
    check("no niggle: it is scheduled as before", "schedule_id" in on and "niggle_now" not in on, str(on))
    plan = [{"date": day(3), "name": "Easy run", "steps": EASY}, {"date": day(5), "name": "Easy run 2", "steps": EASY}]
    gym_plan = [{"date": day(3), "name": "Gym", "sport": "strength", "exercises": GYM}]

    runs = {
        "create_workout": lambda: run("create_workout", name="Easy run", steps=EASY),
        "create_workout with a date": lambda: run("create_workout", name="Easy run", steps=EASY, date=day(30)),
        "create_workout, a run called a walk": lambda: run("create_workout", name="Easy jog", steps=EASY, sport="walking"),
        "create_workout, a run called cardio": lambda: run("create_workout", name="Easy run", steps=EASY, sport="cardio"),
        "schedule_workout": lambda: run("schedule_workout", workout_id=easy_id, date=day(1)),
        "update_workout": lambda: run("update_workout", workout_id=easy_id, steps=EASY),
        "update_workout, a gym session made a run": lambda: run("update_workout", workout_id=gym_id, steps=EASY, sport="running"),
        "move_workouts": lambda: run("move_workouts", changes=[{"date": day(2), "workout_id": easy_id, "to": day(4)}]),
        "move_workouts, a saved run put on": lambda: run("move_workouts", changes=[{"workout_id": easy_id, "to": day(40)}]),
        "create_plan": lambda: run("create_plan", goal="10k in spring", sessions=plan, label="TK"),
        "create_plan with gym days too": lambda: run("create_plan", goal="10k in spring", sessions=[*gym_plan, plan[1]], label="TK"),
    }
    for level in injury_rules.ORDER:
        for reason in ("swelling", "emergency"):
            niggle(level, floor=reason)
            for name, call in runs.items():
                got, writes = wrote(call)
                check(f"{reason} on {level}: {name} is refused and nothing is written", held(got) and writes == 0 and injury_rules.STOP["en"] in got["error"], str(got)[:300])
            check(f"{reason} on {level}: medical help {'first' if reason == 'emergency' else 'only for an emergency'}", got["error"].startswith("Please get medical help now") == (reason == "emergency"))
        niggle(level, 6)
        check(f"6 out of 10 on {level} is a stop", held(runs["create_workout"]()))
        niggle(level, floor="swelling")
        for name, call in {"strength": lambda: run("create_strength_workout", name="Gym", exercises=GYM),
                           "cycling": lambda: run("create_workout", name="Easy spin", steps=EASY, sport="cycling", date=day(1)),
                           "pilates": lambda: run("create_workout", name="Pilates for runners", steps=EASY, sport="pilates"),
                           "a walk": lambda: run("create_workout", name="Walk", steps=EASY, sport="walking"),
                           "a gym session put on a day": lambda: run("schedule_workout", workout_id=gym_id, date=day(1)),
                           "a plan of gym days": lambda: run("create_plan", goal="Stronger", sessions=gym_plan, label="ST" + level[0].upper())}.items():
            got, writes = wrote(call)
            check(f"a stop on {level} leaves {name} alone", writes > 0 and "error" not in got, str(got)[:300])
        got = run("get_plan")
        check(f"a stop on {level} is on get_plan", got["niggle_now"]["may_run"] is False and "Suggest and send no run" in got["niggle_now"]["do"], str(got.get("niggle_now")))
        check("without the body area", "knee" not in json.dumps(got["niggle_now"]))
    got, writes = wrote(lambda: run("move_workouts", changes=[{"date": day(2), "workout_id": easy_id, "to": day(12)}]))
    check("in a stop a planned run can be put off past the week", writes == 2 and "error" not in got, str(got)[:300])
    got, writes = wrote(lambda: run("move_workouts", changes=[{"date": day(12), "workout_id": easy_id}]))
    check("and taken off", writes == 1 and "error" not in got, str(got)[:300])

    # Within the limit.
    for level in injury_rules.ORDER:
        rule = injury_rules.LEVELS[level]
        niggle(level, rule.pain_max)
        got = run("create_workout", name="Easy run", steps=LONGER, date=day(0))
        now = got.get("niggle_now") or {}
        check(f"{level}: an easy run at its limit goes, with the rules beside it", "workout_id" in got and now.get("pain_limit") == rule.pain_max and "swelling" in now.get("safety_floor", ""), str(got)[:300])
        got, writes = wrote(lambda: run("create_workout", name="Threshold 5x1k", steps=HARD, date=day(3)))
        check(f"{level}: a hard session {'is not sent' if level == 'careful' else 'goes'}", (held(got) and writes == 0) == (level == "careful"), str(got)[:300])
    niggle("careful")
    check("careful: the change to make is named", "30 easy minutes" in run("schedule_workout", workout_id=hard_id, date=day(3))["error"])
    check("careful: a saved hard session isn't scheduled", held(run("schedule_workout", workout_id=hard_id, date=day(3))))
    check("careful: a hard name with no targets isn't either", held(run("create_workout", name="Tempo run", steps=LONGER, date=day(3))))
    check("careful: cut to 30 easy minutes it goes", "workout_id" in run("create_workout", name="Threshold, made easy", steps=EASY, date=day(3)))
    check("careful: one weeks away goes", "schedule_id" in run("schedule_workout", workout_id=hard_id, date=day(20)))
    hard_plan = [plan[0], {"date": day(5), "name": "Threshold 5x1k", "steps": HARD}]
    got, writes = wrote(lambda: run("create_plan", goal="10k in spring", sessions=hard_plan, label="TK"))
    check("careful: a plan with a hard session this week isn't written, and says which", held(got) and writes == 0 and [s["date"] for s in got["not_sent_sessions"]] == [day(5)], str(got)[:300])

    # What is counted of a refused call is a category, from its words.
    for tool in ("create_workout", "create_plan", "update_workout"):
        words = {t.hosted.error_category(got["error"]), t.hosted.write_check(tool, got["error"])} - {None}
        check(f"{tool}: a refusal is counted without saying why", words <= {"other", "invalid_input"}, str(words))

    # Over it, and the next morning.
    niggle("balanced", 4)
    check("over the limit: no run today or tomorrow", all(held(run("create_workout", name="Easy run", steps=EASY, date=day(n))) for n in (0, 1)))
    check("over the limit: 30 easy minutes after that", "workout_id" in run("create_workout", name="Easy run", steps=EASY, date=day(3)))
    check("over the limit: no long run that week", held(run("create_workout", name="Long run", steps=[{"type": "interval", "duration_seconds": 6000}], date=day(4))))
    niggle("keep_running", 4)
    check("Keep running: 4 out of 10 is within it", "workout_id" in run("create_workout", name="Easy run", steps=LONGER, date=day(0)))
    flags(keep=False)
    check("with Keep running's flag off it is Balanced, so over the limit", held(run("create_workout", name="Easy run", steps=LONGER, date=day(0))))
    flags()
    niggle("careful", 1, morning="bad")
    check("not settled from Careful: no run, however low the score", held(run("create_workout", name="Easy run", steps=EASY, date=day(1))))
    niggle("balanced", 1, morning="bad")
    got = run("create_workout", name="Threshold 5x1k", steps=HARD, date=day(3))
    check("not settled from Balanced: Careful's limit holds", held(got) and got["niggle_now"]["tolerance"] == "careful", str(got)[:300])

    # Coach's cards, and the app's own hand.
    niggle("careful")
    go = lambda name, /, **args: anyio.run(lambda: chat_pilot.execute(name, args))  # noqa: E731
    check("a card the runner confirmed isn't held by a level", "workout_id" in go("create_workout", name="Threshold 5x1k", steps=HARD, date=day(3)))
    niggle("keep_running", floor="bone")
    got, writes = wrote(lambda: go("create_workout", name="Easy run", steps=EASY, date=day(3)))
    check("a stop saved since the card was drawn holds it", held(got) and writes == 0, str(got)[:300])
    real = app_routes._chosen

    async def chosen(*_):
        return {"schedule_id": 77, "workout_id": easy_id, "name": "Easy run", "sport": "run"}, garmin.get_workout_by_id(easy_id)

    app_routes._chosen = chosen
    try:
        got, writes = wrote(lambda: go("move_session", date=day(2), to=day(4)))
        check("Coach's move is refused before the session comes off its day", injury_rules.STOP["en"] in got.get("error", "") and writes == 0, str(got))
        got, writes = wrote(lambda: anyio.run(app_routes.move, day(2), day(4)))
        check("the app's own Move still moves it", writes == 2 and got.get("schedule_id"), str(got))
    finally:
        app_routes._chosen = real

    async def by_hand():
        with native._own_hand():
            return await server.schedule_workout(easy_id, day(6))

    check("nor is the native app's", "schedule_id" in anyio.run(by_hand))
    check("the check is back on after them", server.NIGGLE_CHECK.get() == "all" and held(runs["schedule_workout"]()))
    said = anyio.run(app_routes._held_for_niggle, {"sessions": plan})
    check("the plan builder is told before it takes the old plan off", said and injury_rules.STOP["en"] in said, str(said))
    check("and sends a gym plan", anyio.run(app_routes._held_for_niggle, {"sessions": gym_plan}) is None)

    # A store that can't be read: nothing is sent on a guess.
    kept, niggles.open_ones = niggles.open_ones, lambda *_: 1 / 0
    try:
        got, writes = wrote(runs["create_workout"])
        check("if the niggles can't be read, no run goes", writes == 0 and "error" in got, str(got))
        check("and the plan still shows", "error" not in run("get_plan"))
    finally:
        niggles.open_ones = kept

    # Off again: the same calls, the same stored stop, nothing held.
    flags(on=False)
    for name in ("create_workout", "schedule_workout", "update_workout"):
        got, writes = wrote(runs[name])
        check(f"flag off: {name} is as it was", writes > 0 and "error" not in got and "niggle_now" not in got, str(got)[:300])
    check("flag off: get_plan too", "niggle_now" not in run("get_plan"))


def instructions(who: str) -> None:
    person = store.email_fingerprint(who)
    before = server.mcp._lowlevel_server.instructions if hasattr(server.mcp, "_lowlevel_server") else server.mcp._mcp_server.instructions

    def told(alone: bool = False, listed: bool = False) -> str:
        async def go():
            token, a, li = await server.use_niggle_guide(person), server.use_alone(alone), server.use_listed(listed)
            try:
                return server.mcp.instructions
            finally:
                server.reset_listed(li)
                server.reset_alone(a)
                server.reset_niggle_guide(token)
        return anyio.run(go)

    flags(on=False)
    check("flag off: the instructions are what they were", told() == before and server._HEALTH_GUIDE in before and told(alone=True) == server._OFFICIAL_INSTRUCTIONS)
    flags()
    for name, text in (("everyone's", told()), ("Garmin's own sign-in", told(alone=True)), ("the directories' address", told(listed=True))):
        for part in ("2/10", "3/10", "4/10", "5/10", "24 hours", "worse", "one level more careful for the next session", "pregnancy", "medical condition", "never diagnose", "use Careful until they choose", "medical help now"):
            check(f"{name}: has {part}", part in text)
        order = [text.index(x) for x in ("1. The safety floor", "2. The next morning", "3. Their injury tolerance")]
        check(f"{name}: the floor, the next morning, then the level", order == sorted(order) and server._HEALTH_GUIDE not in text)
        check(f"{name}: names only a tool it has", ("get_coach_notes, niggles" in text) == (name != "the directories' address"))
    flags(keep=False)
    check("Keep running isn't named with its flag off", "Keep running" not in told() and "4/10" not in told())
    check("and off again outside a request", server.mcp.instructions == before)
    check("the words cover every level", all(injury_rules.LEVELS[x].name in injury_workouts.guide(injury_rules.ORDER) for x in injury_rules.ORDER))
    for path in ("PROMPT.md", "skills/half-marathon-pfitzinger/SKILL.md"):
        text = " ".join((ROOT / path).read_text().split())
        check(f"{path}: the floor, 24 hours and no diagnosis", all(x in text for x in ("5/10", "24 hours", "diagnose", "physio or doctor", "giving way")) and "say so plainly and stop there" not in text)


def main() -> int:
    client = t.TestClient(t.hosted.build_app(), base_url="http://localhost")
    token, _ = t.person(client, "watch@example.com")
    reset, real, demo = official._user.set(token), crews.available, server.schedule_workout
    crews.available, server.schedule_workout = (lambda: True), t.REAL_SCHEDULE
    os.environ.update(GARMIN_EMAIL="watch@example.com", GARMIN_PASSWORD="for-the-test")
    session_mod.build_client = lambda **_: garmin
    session_mod.session.reset()
    try:
        checks("watch@example.com")
        instructions("watch@example.com")
    finally:
        crews.available, server.schedule_workout = real, demo
        official._user.reset(reset)
    sent = json.dumps(t.SENT).lower()
    for word in ("tolerance", "knee", "swelling", "niggle", "physio"):
        check(f"PostHog got nothing of it: {word}", word not in sent)
    print(f"\n{len(t.failures)} failed: " + "; ".join(t.failures) if t.failures else "\nall checks passed")
    return 1 if t.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
