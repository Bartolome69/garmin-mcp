"""Every kind of plan a chat makes, read back on every surface (Dec 17).

A plan made in a chat to get fit for a wedding showed 8 weeks on the chat card
and 11 in the app: its goal date was 3 weeks after its last session, and the
app ran the plan to the goal. The wedding was also drawn as a race: a race
flag, "weeks to race day", a taper week the plan never had.

Each plan here is made the way Claude or ChatGPT make one (create_plan's
arguments), then read as the chat card (get_plan), the web app (/app/api/plan)
and the native app (/app/api/v1/plan). The checks are what must hold for any
plan: the surfaces agree on its weeks, a goal date that isn't a race never
reads as one, and a goal past the plan's end is named as such, not drawn as
empty weeks.

    .venv/bin/python tests/plan_matrix_test.py
"""

from __future__ import annotations

import functools
import os
import re
import secrets
import sys
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("GARMIN_MCP_TOOLS_V2", "all")

import tests.app_test as base  # noqa: E402  (the demo account, its store and the clock set to a Monday)

from garmin_mcp import hosted, plan_checks, server, session as session_mod, store, training_plan  # noqa: E402
from garmin_mcp.domain import plan_frame  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

check, failures = base.check, base.failures
RACE_WORDS = re.compile(r"\brace\b|race day|\btaper\b", re.IGNORECASE)


@dataclass
class Case:
    name: str
    weeks: int                       # weeks with sessions
    goal: str | None = None          # milestone label
    tier: str | None = None
    goal_week: int | None = None     # the plan week (1 = this week) the goal falls in, on its Saturday
    gym: bool = True
    start_week: int = 1              # 2 = the plan starts next Monday
    kind: str = "race"               # what the goal is: race, event, none
    extra: dict[str, Any] = field(default_factory=dict)


CASES = [
    Case("5K in 6 weeks", 6, "Parkrun 5K", goal_week=6),
    Case("half in 12 weeks", 12, "Brighton Half", tier="goal", goal_week=12),
    Case("marathon in 20 weeks", 20, "London Marathon", goal_week=20, gym=False),
    Case("race the week after the last session", 7, "Bath Half", goal_week=8),
    Case("race 4 weeks after the plan ends", 6, "Cardiff 10K", goal_week=10),
    Case("wedding, tier given", 8, "Wedding", tier="event", goal_week=8, kind="event"),
    Case("wedding, no tier", 8, "Our wedding day", goal_week=8, kind="event"),
    Case("wedding 3 weeks after the plan (Dec 17)", 8, "Wedding day", goal_week=11, kind="event"),
    Case("holiday", 5, "Holiday in Greece", goal_week=5, kind="event"),
    Case("birthday, in Italian", 7, "Compleanno", goal_week=7, kind="event"),
    Case("get fitter, no date", 8, kind="none"),
    Case("strength only, no date", 4, kind="none", extra={"strength_only": True}),
    Case("one week", 1, kind="none"),
    Case("two weeks to a race", 2, "Club 10K", goal_week=2),
    Case("thirteen weeks", 13, kind="none"),
    Case("starts next Monday", 7, "Hackney Half", goal_week=8, start_week=2),
]


def sessions_for(case: Case, monday: date, today: date) -> list[dict[str, Any]]:
    out = []
    for w in range(case.start_week - 1, case.start_week - 1 + case.weeks):
        m = monday + timedelta(weeks=w)
        phase = "Base" if w < case.weeks // 2 else "Build"
        if not case.extra.get("strength_only"):
            for d, name, mins in ((1, "Easy run", 30), (3, "Steady run", 35), (5, "Long run", 50)):
                if m + timedelta(days=d) >= today:
                    out.append({"date": (m + timedelta(days=d)).isoformat(), "name": f"{name} {mins} min", "phase": phase,
                                "steps": [{"type": "interval", "duration_seconds": mins * 60}]})
        if (case.gym or case.extra.get("strength_only")) and m + timedelta(days=2) >= today:
            out.append({"date": (m + timedelta(days=2)).isoformat(), "name": "Strength", "sport": "strength",
                        "phase": phase, "exercises": [{"exercise": "goblet squat", "sets": 3, "reps": 10}]})
    return out


def fresh_user(n: int) -> tuple[str, dict[str, str]]:
    email = f"matrix{n}@example.test"
    token = store.save_user(session_mod.mask_email(email), '{"di_token": "x"}',
                            email_hash=store.email_fingerprint(email), email=email)
    bearer = secrets.token_urlsafe(32)
    store.save_oauth_token(bearer, kind="access", client_id="test", subject=token, scopes="",
                           resource=None, expires_at=int(time.time()) + 3600)
    return token, {"Authorization": f"Bearer {bearer}"}


def plan_weeks(card: dict[str, Any]) -> int:
    """The weeks the card says the plan has: the plan's own count (a long plan's later weeks are read as
    the card is scrolled), else its first week with a session to its last."""
    named = (card.get("current_plan") or card.get("upcoming_plan") or {}).get("weeks_total")
    if named:
        return int(named)
    weeks = [w for w in card.get("weeks") or [] if w.get("sessions")]
    if not weeks:
        return 0
    first, last = date.fromisoformat(weeks[0]["starts"]), date.fromisoformat(weeks[-1]["starts"])
    return (last - first).days // 7 + 1


def run_case(client: TestClient, n: int, case: Case) -> None:
    base.DEMO.scheduled.clear()
    session_mod.session.reset()
    monday = base._monday
    today = date.today()
    token, auth = fresh_user(n)
    sessions = sessions_for(case, monday, today)
    milestones = None
    goal_day = None
    if case.goal:
        goal_day = monday + timedelta(weeks=case.goal_week - 1, days=5)
        milestones = [{"label": case.goal, "date": goal_day.isoformat(), **({"tier": case.tier} if case.tier else {})}]
    made = hosted._as_person(token, functools.partial(
        server.create_plan, goal=f"{case.goal or 'Fitness'} plan", sessions=sessions, label=f"M{n}",
        name=case.name[:30], milestones=milestones))
    tag = f"[{case.name}]"
    check(f"{tag} the plan is made", "error" not in made and made.get("weeks"), str(made.get("error")))
    if "error" in made:
        return
    card = hosted._as_person(token, server.get_plan)
    web = client.get("/app/api/plan", headers=auth).json().get("block") or {}
    native = client.get("/app/api/v1/plan", headers=auth).json().get("block") or {}
    card_weeks = plan_weeks(card)
    web_weeks = len(web.get("bars") or [])
    native_weeks = native.get("totalWeeks")
    last_session_week = case.start_week - 1 + case.weeks
    gap = (case.goal_week - last_session_week) if case.goal_week else 0
    # A goal the week after the last session still belongs to the plan: its week is the plan's last.
    expect = case.weeks + (1 if gap == 1 else 0)
    check(f"{tag} the card shows the plan's {case.weeks} weeks", card_weeks == case.weeks, str(card_weeks))
    check(f"{tag} the web app and native app agree on {expect} weeks", web_weeks == expect and native_weeks == expect,
          f"web {web_weeks}, native {native_weeks}")
    words = " ".join(str(x) for x in (web.get("title"), web.get("dates"), native.get("title"), native.get("raceDate")))
    races = [r for r in card.get("races") or [] if r.get("date") == (goal_day.isoformat() if goal_day else None)]
    if case.kind == "event":
        check(f"{tag} the date is marked as an event on the card, not a race",
              races and races[0].get("tier") == training_plan.EVENT_TIER, str(races))
        check(f"{tag} nothing calls it a race", not RACE_WORDS.search(words), words)
        phases = [p.get("name") for p in native.get("phases") or []]
        check(f"{tag} no taper week the plan didn't make", "Taper" not in phases, str(phases))
    if case.kind == "race" and gap <= 1:
        check(f"{tag} a race is still the goal race", races and races[0].get("tier") == "goal", str(races))
        check(f"{tag} and the app counts down to it", str(native.get("title", "")).endswith(case.goal)
              and "race" in str(web.get("title")), words)
    if gap >= 2:
        check(f"{tag} the app names the goal as after the plan", case.goal in str(native.get("after"))
              and f"{gap} weeks" in str(native.get("after")) and f"{gap} weeks later" in str(web.get("dates")), words)
        check(f"{tag} create_plan tells the chat the plan stops short", bool(made.get("stops_short")), str(made.get("stops_short")))
    elif case.goal:
        check(f"{tag} no stops-short note for a goal in the plan", not made.get("stops_short"), str(made.get("stops_short")))


def unit_checks() -> None:
    check("a wedding milestone with no tier is an event", plan_frame.is_event({"label": "Our wedding"}))
    check("so is a holiday in Korean", plan_frame.is_event({"label": "제주 여행"}))
    check("a half marathon is not", not plan_frame.is_event({"label": "Brighton Half"}))
    check("a tier given wins over the words", not plan_frame.is_event({"label": "Wedding 10K", "tier": "goal"}))
    check("tier event is accepted by create_plan's checks",
          training_plan.check_milestones([{"label": "Wedding", "date": "2027-03-06", "tier": "event"}])[0]["tier"] == "event")
    weeks = [{"week": i + 1, "starts": (date(2027, 1, 4) + timedelta(weeks=i)).isoformat(), "sessions": []} for i in range(8)]
    notes = plan_checks.check_weeks(weeks, races=[{"name": "Wedding", "date": "2027-03-20", "tier": "event"}])
    check("the plan checker says when the goal is weeks past the plan", any(c["rule"] == "goal_after_end" for c in notes),
          str([c["rule"] for c in notes]))
    notes = plan_checks.check_weeks(weeks, races=[{"name": "Wedding", "date": "2027-02-27", "tier": "event"}])
    check("and doesn't put a race taper on a wedding", not any("taper" in c["rule"] for c in notes),
          str([c["rule"] for c in notes]))


def main() -> int:
    unit_checks()
    with TestClient(hosted.build_app(), base_url="http://localhost") as client:
        for n, case in enumerate(CASES, start=1):
            run_case(client, n, case)
    print()
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
