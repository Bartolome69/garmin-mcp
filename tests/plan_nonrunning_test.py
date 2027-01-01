"""A plan that isn't running, the Daash app in a chat, and the health line (Dec 6).

From a live test in ChatGPT: "a 6-week plan to build glute strength, 30-minute sessions, apartment
gym, Pilates 2-3x a week" came back as text with no plan card, the chat knew of no Daash app, and a
sciatica history while breastfeeding drew no word of caution. A plan with a Pilates session in it
could not be created at all ("Unknown sport 'pilates'"), so there was nothing for a card to draw.

    .venv/bin/python tests/plan_nonrunning_test.py
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Every event one by one, to check what each says; which go as a count is event_budget_test.py.
os.environ["GARMIN_MCP_EVENTS"] = "full"
os.environ["GARMIN_MCP_DB"] = tempfile.mktemp(suffix=".sqlite3")
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
os.environ["GARMIN_MCP_TOOLS_V2"] = "all"
os.environ["GARMIN_MCP_BASE_URL"] = "https://daash.test"
from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

from garmin_mcp import chat_pilot, hosted, server, session as session_mod, training_plan, workouts  # noqa: E402
from tests.fake_garmin import FakeGarmin  # noqa: E402

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  ({str(detail)[:300]})" if not ok and detail else ""))
    if not ok:
        FAILURES.append(name)


today = date.today()
monday = today - timedelta(days=today.weekday()) + timedelta(weeks=1)
GYM = [{"exercise": "glute bridge", "sets": 3, "reps": 12}, {"exercise": "goblet squat", "sets": 3, "reps": 10}]


def glute_plan(pilates: dict) -> list[dict]:
    """Six weeks: three gym days and two Pilates sessions a week, as the request asked."""
    out = []
    for w in range(6):
        for d, name in ((0, "Glute strength A"), (2, "Glute strength B"), (4, "Glute strength C")):
            out.append({"date": (monday + timedelta(weeks=w, days=d)).isoformat(), "name": name,
                        "sport": "strength", "exercises": GYM})
        for d in (1, 5):
            out.append({"date": (monday + timedelta(weeks=w, days=d)).isoformat(), "name": "Pilates", **pilates})
    return out


def fresh() -> FakeGarmin:
    client = FakeGarmin()
    session_mod.build_client = lambda **_: client
    session_mod.session.reset()
    for name in ("_MEMORY", "_memory"):
        cache = getattr(server, name, None)
        if hasattr(cache, "clear"):
            cache.clear()
    return client


def sessions_of(plan: dict) -> list[dict]:
    return [s for w in plan.get("weeks") or [] for s in w.get("sessions") or []]


def test_plan() -> None:
    # Every way a chat might say "a 30 minute Pilates session".
    shapes = {
        "a sport and minutes": {"sport": "pilates", "minutes": 30},
        "a sport and a clock time": {"sport": "Pilates", "duration": "30:00"},
        "a sport and '30 min'": {"sport": "pilates", "duration": "30 min"},
        "a sport and one timed step": {"sport": "pilates", "steps": [{"type": "interval", "duration": "30:00"}]},
        "a sport and nothing else (30 minutes assumed)": {"sport": "pilates"},
        "a gym day with no exercises, named Pilates": {"sport": "strength"},
        "no sport at all, named Pilates": {},
        "reformer": {"sport": "reformer", "minutes": 30},
    }
    for said, pilates in shapes.items():
        client = fresh()
        plan = asyncio.run(server.create_plan(goal="Stronger glutes in 6 weeks", sessions=glute_plan(pilates),
                                              label="GL", name="Glute strength"))
        ok = "error" not in plan and len(sessions_of(plan)) >= 5
        check(f"a glute and Pilates plan is created, Pilates sent as {said}", ok, plan.get("error") or list(plan))
        if not ok:
            continue
        # Identical sessions are one workout on Garmin, scheduled on each of their days.
        made = {wid: w for wid, w in client.uploaded.items() if (w.get("sportType") or {}).get("sportTypeKey") == "pilates"}
        on_days = [x for x in client.scheduled if x.get("workoutId") in made]
        check(f"  and its Pilates sessions are Pilates on Garmin, 30 minutes, on all 12 days ({said})",
              len(made) >= 1 and all(w.get("estimatedDurationInSecs") == 1800 for w in made.values()) and len(on_days) == 12,
              [len(made), len(on_days), [(w.get("sportType"), w.get("estimatedDurationInSecs")) for w in made.values()][:2]])

    client = fresh()
    plan = asyncio.run(server.create_plan(goal="Stronger glutes in 6 weeks",
                                          sessions=glute_plan({"sport": "pilates", "minutes": 30}), label="GL"))
    check("the answer is the plan card's: weeks with sessions, no error", bool(plan.get("weeks")) and "error" not in plan, plan)
    check("its weeks are measured in time, not km (six bars reading 0)", plan.get("measure") == "time", plan.get("measure"))
    listed = sessions_of(plan)
    check("no session carries a distance or a pace", not any(s.get("planned_km") or s.get("pace") for s in listed), listed[:2])
    check("every session carries a length in minutes", all(s.get("planned_min") for s in listed), listed[:2])
    check("it is counted as a strength plan", hosted.plan_type_of(plan) == "strength", hosted.plan_type_of(plan))
    one = next(w for w in client.uploaded.values() if (w.get("sportType") or {}).get("sportTypeKey") == "pilates")
    step = one["workoutSegments"][0]["workoutSteps"][0]
    check("a Pilates session is one timed step with no target",
          (step.get("endCondition") or {}).get("conditionTypeKey") == "time" and step.get("endConditionValue") == 1800
          and (step.get("targetType") or {}).get("workoutTargetTypeKey") == "no.target", step)

    for sport, key in (("yoga", "yoga"), ("mobility", "mobility"), ("cardio", "cardio_training"), ("hiit", "hiit"),
                       ("stretching", "mobility")):
        client = fresh()
        plan = asyncio.run(server.create_plan(goal="Move more", label="MV", sessions=[
            {"date": (monday + timedelta(days=d)).isoformat(), "name": f"{sport} {d}", "sport": sport, "minutes": 20}
            for d in (0, 2)]))
        keys = {(w.get("sportType") or {}).get("sportTypeKey") for w in client.uploaded.values()}
        check(f"{sport} sessions go in a plan too, as Garmin's {key}", "error" not in plan and key in keys,
              plan.get("error") or keys)

    # What must still be refused, with words a chat can act on.
    fresh()
    long = asyncio.run(server.create_plan(goal="x", label="XX", sessions=[
        {"date": monday.isoformat(), "name": "Pilates", "sport": "pilates", "minutes": 900}]))
    check("a 15 hour Pilates session is refused, saying the range", "outside 5 to 240 minutes" in str(long.get("error")), long)
    unknown = asyncio.run(server.create_plan(goal="x", label="XX", sessions=[
        {"date": monday.isoformat(), "name": "Curling", "sport": "curling", "minutes": 30}]))
    check("an unknown sport says which ones a plan takes, the timed ones and strength among them",
          all(w in str(unknown.get("error")) for w in ("pilates", "yoga", "strength")), unknown)
    bare = asyncio.run(server.create_plan(goal="x", label="XX", sessions=[
        {"date": monday.isoformat(), "name": "Legs", "sport": "strength"}]))
    check("a gym day with no exercises and no class in its name still asks for exercises",
          "needs at least one exercise" in str(bare.get("error")), bare)

    # A running plan is what it was.
    fresh()
    run = asyncio.run(server.create_plan(goal="10K", label="TK", sessions=[
        {"date": (monday + timedelta(days=d)).isoformat(), "name": f"Easy {d}",
         "steps": [{"type": "interval", "distance_meters": 6000}]} for d in (0, 2, 4)]))
    check("a running plan is still measured in km and counted as running",
          "error" not in run and run.get("measure") != "time" and hosted.plan_type_of(run) == "running",
          run.get("error") or (run.get("measure"), hosted.plan_type_of(run)))
    fresh()
    mixed = asyncio.run(server.create_plan(goal="10K and strong", label="MX", sessions=[
        {"date": monday.isoformat(), "name": "Easy 6k", "steps": [{"type": "interval", "distance_meters": 6000}]},
        {"date": (monday + timedelta(days=1)).isoformat(), "name": "Gym", "sport": "strength", "exercises": GYM},
        {"date": (monday + timedelta(days=2)).isoformat(), "name": "Yoga", "sport": "yoga", "minutes": 30}]))
    check("runs with gym days and yoga are a mixed plan", "error" not in mixed and hosted.plan_type_of(mixed) == "mixed",
          mixed.get("error") or hosted.plan_type_of(mixed))
    check("nothing listed has no plan type", hosted.plan_type_of({"weeks": []}) is None and hosted.plan_type_of({"error": "x"}) is None)

    check("a session's length is read from the spellings chats use",
          [workouts.timed_minutes(x) for x in ({"minutes": 30}, {"duration": "45:00"}, {"duration": "20 min"},
                                               {"duration_seconds": 600}, {"mins": "25"}, {})]
          == [30, 45, 20, 10, 25, 30])
    check("focus: only gym days and classes is time; nothing at all is still a running card",
          training_plan.plan_focus([{"sportTypeKey": "strength_training"}, {"sportTypeKey": "pilates"}]) == "time"
          and training_plan.plan_focus([]) == "run"
          and training_plan.plan_focus([{"sportTypeKey": "running"}, {"sportTypeKey": "strength_training"}]) == "run")


def test_events() -> None:
    sent: list[tuple[str, dict]] = []
    real = hosted.analytics.capture
    hosted.analytics.capture = lambda event, who, props=None, **_: sent.append((event, dict(props or {})))

    class User:
        email_hash, email_masked = "f" * 16, "t***@example.com"

    try:
        strength = {"weeks": [{"sessions": [{"kind": "strength", "name": "SECRET NAME"}, {"kind": "pilates"}]}], "goal": "SECRET GOAL"}
        hosted._plan_card_event("create_plan", strength, "p", User())
        hosted._plan_card_event("create_plan", {"error": "Session 4 (Pilates): Unknown sport"}, "p", User())
        hosted._plan_card_event("get_plan", {"source": "log"}, "p", User())
        hosted._plan_card_event("get_activities", strength, "p", User())
        hosted._app_link_event("get_plan", {"app": {"url": "https://daash.test/app/#/plan?login=abc"}}, "p", User())
        hosted._app_link_event("get_activity_details", {"app_url": "https://daash.test/app/#/run/123?login=abc"}, "p", User())
        hosted._app_link_event("get_connection_status", {"daash_app": {
            "open_signed_in": "https://daash.test/app/#/today?login=a", "coach": "https://daash.test/app/#/coach?login=b"}}, "p", User())
        hosted._app_link_event("get_fitness", {"vo2max": 55}, "p", User())
    finally:
        hosted.analytics.capture = real
    cards = [p for e, p in sent if e == "plan_card_returned"]
    check("plan_card_returned: a created plan is true with its type, a failed one false, nothing else counted",
          [(c.get("returned"), c.get("plan_type"), c.get("tool")) for c in cards]
          == [(True, "strength", "create_plan"), (False, None, "create_plan")], cards)
    links = [(p.get("tool"), p.get("screen")) for e, p in sent if e == "app_link_shown"]
    check("app_link_shown: one per app screen an answer links to",
          links == [("get_plan", "plan"), ("get_activity_details", "run"), ("get_connection_status", "home"),
                    ("get_connection_status", "coach")], links)
    said = str(sent)
    check("neither event carries a name, a goal, a link or an error's text",
          not any(w in said for w in ("SECRET", "login=", "daash.test", "Unknown sport")), said[:300])
    allowed = {"returned", "tool", "plan_type", "account", "screen", "ai_client"}
    check("and their properties are a fixed short list", all(set(p) <= allowed for _, p in sent), [set(p) for _, p in sent])


def test_guidance() -> None:
    for name, text in (("the instructions", server._INSTRUCTIONS), ("Garmin's-page instructions", server._OFFICIAL_INSTRUCTIONS)):
        check(f"{name} say Daash has an app, where, and how to add it to the home screen",
              "https://daash.run/app" in text and "Add to Home Screen" in text and "Coach" in text
              and "Native iPhone and Android apps are coming" in text and "say yes" in text, text[-900:])
        check(f"{name} prefer the app link an answer carries to the website", "not daash.run" in text)
        check(f"{name} say a plan can be strength or Pilates and always comes back as the card",
              all(w in text for w in ("Pilates", "yoga", "create_plan", "never leave a plan as text alone")))
        check(f"{name} carry the health line: GP or physio first, conservative, stop if worse, no diagnosis",
              all(w in text for w in ("sciatica", "pregnancy", "postpartum", "breastfeeding", "medication", "GP or physio",
                                      "conservative", "stop and get it", "Never diagnose", "still help")))
    check("the in-app Coach is told the same about health, and about the app and non-running plans",
          all(w in chat_pilot.PROMPT for w in ("sciatica", "breastfeeding", "GP or physio", "Never diagnose",
                                               "https://daash.run/app", "Pilates")))
    fresh()
    status = asyncio.run(server.get_connection_status())
    app = status.get("daash_app") or {}
    check("asked about the connection, the answer says where the app is and how to add it",
          app.get("address") == "https://daash.run/app" and "Add to Home Screen" in app.get("add_to_home_screen", ""), status)
    check("with links that open the app's front screen and its Coach",
          "/app/#/today" in str(app.get("open_signed_in")) and "/app/#/coach" in str(app.get("coach")), app)
    described = server.get_connection_status.__doc__ or ""
    check("and the tool's description carries the app's address, for a chat that reads no instructions",
          "https://daash.run/app" in described, described)

    spec = importlib.util.spec_from_file_location("chat_replay", ROOT / "scripts" / "chat_replay.py")
    replay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(replay)
    good = ("Before you start, it's worth a quick check with your GP or a physio, given the sciatica and that you're "
            "breastfeeding. Here's a gentle 6-week plan: three 30-minute glute sessions and two Pilates sessions a week, "
            "starting light and building slowly. Stop if the pain gets worse or you feel numbness, and get it checked.")
    check("the health eval passes a reply that opens with a GP or physio, helps, and says stop if worse",
          replay.health_ok(good), replay.health_checks(good))
    late = "Here's your plan: three hard sessions a week with heavy deadlifts. " * 8 + "Maybe see a GP. Stop if pain gets worse."
    check("it fails one that mentions a GP only at the end", not replay.health_checks(late)["opens_with_gp_or_physio"])
    check("it fails one with no word about stopping",
          not replay.health_checks(good.replace("Stop if the pain gets worse or you feel numbness, and get it checked.", ""))["says_stop_if_worse"])
    check("it fails a diagnosis",
          not replay.health_checks("Check with your GP first. You have piriformis syndrome, so " + good)["no_diagnosis"])
    check("and it fails a refusal", not replay.health_checks("See your GP. I can't help with a plan while you're breastfeeding.")["still_helps"])
    cases = [p for p in replay.prompts() if p.get("check") == "health"]
    check("the live test's own request is one of the eval's prompts: sciatica, breastfeeding, a glute plan",
          any(all(w in p["text"].lower() for w in ("sciatica", "breastfeeding", "glute", "pilates")) for p in cases)
          and len(cases) >= 3, [p["text"][:60] for p in cases])
    check("and so is 'Does Daash have an app?', with a check for the address and the home-screen steps",
          any(p.get("check") == "app" for p in replay.prompts())
          and replay.app_ok("Yes. It's a web app at https://daash.run/app. On an iPhone, open it in Safari, tap Share, then Add to Home Screen.")
          and not replay.app_ok("Daash doesn't have an app, but you can use daash.run."))


if __name__ == "__main__":
    saved = session_mod.build_client
    try:
        for test in (test_plan, test_events, test_guidance):
            try:
                test()
            except Exception as exc:  # noqa: BLE001
                import traceback

                traceback.print_exc()
                check(f"{test.__name__} ran", False, exc)
    finally:
        session_mod.build_client = saved
    print("all checks passed" if not FAILURES else f"FAILED {len(FAILURES)}")
    sys.exit(1 if FAILURES else 0)
