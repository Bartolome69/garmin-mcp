"""What Today and You are made of, and in which order: the apps draw this, and decide none of it themselves.

Bart, Jan 2: one order for both screens, one coach card, one line about who makes Daash. It is on the server so that any
app that draws the same answers has the same screens.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .domain.adjust import MEDICAL

# Today, top to bottom. An app leaves out a card it has nothing for.
#   alert       something to put right, or the trial's first card
#   race        the goal race, around race day
#   session     what was done today, then the next session
#   pro         the trial's later cards
#   confidence  the goal confidence score
#   pro_goal    what Pro would add for their own goal, for someone on Free (pro.today_line)
#   coach       the one way into the Coach
#   nudge       the home screen and notification cards
#   recent      the last few runs, when there is no plan
TODAY_CARDS = ("alert", "race", "session", "pro", "confidence", "pro_goal", "coach", "nudge", "recent", "readiness", "week", "crew")
COACH_CARD = {"title": "Ask the coach", "line": "About today's session, your week, or how a run went."}


# An empty conversation with the Coach: what it is for, and what it isn't.
COACH_INTRO = {"text": "Ask about your plan, your runs or how today looks. The coach reads the same numbers as the rest of Daash and "
                       "proposes changes you can review.", "medical": MEDICAL}


def independent(source: str | None) -> str:
    """The line at the foot of You, by where their runs come from."""
    return f"Daash is independent and not made or endorsed by {'Garmin' if source == 'Garmin' else 'your watch brand'}."


def today(answer: Any, coach: bool) -> Any:
    """Today's answer with its cards in order, and the coach card's words for someone who has the Coach."""
    if isinstance(answer, dict) and "error" not in answer:
        answer["cards"] = list(TODAY_CARDS)
        if coach:
            answer["coach_card"] = dict(COACH_CARD)
    return answer


def you(groups: Sequence[Mapping[str, Any]], *, support: Mapping[str, Any] | None, coach: bool) -> list[dict[str, Any]]:
    """You's sections in order, from its groups of rows. Some are drawn from elsewhere in the answer or by the device, and
    have no rows here: pro (the membership card), goal_confidence's score card (its row stands in until there is a score) and
    notifications (only the device knows if they're allowed)."""
    rows = {g["title"]: list(g["rows"]) for g in groups}
    race = [r for r in rows.get("Goal race", []) if r.get("word") != "goal_confidence"]
    score = [r for r in rows.get("Goal race", []) if r.get("word") == "goal_confidence"]
    daash = [{"l": "Back Daash 🍺", "sub": support["line"], "action": "back", "word": "back"}] if support else []
    daash += [r for r in rows.get("Account", []) if r.get("action") == "feedback"]
    training = [{"l": "What the coach knows", "sub": "Your plan and what you've told it", "href": "#/you/coach", "word": "coach"}] if coach else []
    if rows.get("Training"):
        training.append({"l": "Training settings", "sub": "Zones, threshold pace, units and usual run time", "href": "#/you/training", "word": "training"})
    training += [{**r, "l": f"Crew: {r['l']}" if r.get("v") else r["l"], "word": "crew"} for r in rows.get("Crew", [])]
    return [
        {"id": "connections", "title": "Connections", "rows": [{**r, "word": "connections"} for r in rows.get("Connections", [])]},
        {"id": "pro", "title": "Membership", "rows": []},
        {"id": "goal_race", "title": "Goal race", "rows": [{**r, "word": "goal_race"} for r in race]},
        {"id": "goal_confidence", "title": "", "rows": score},
        {"id": "runs", "title": "Runs", "rows": [
            {"l": "Your activities", "sub": "Your latest runs, rides and workouts", "href": "#/you/runs", "word": "activities"}]},
        {"id": "daash", "title": "Daash", "rows": daash},
        {"id": "notifications", "title": "Notifications", "rows": []},
        {"id": "training", "title": "Training", "rows": training},
        {"id": "settings", "title": "", "rows": [
            {"l": "Settings and account", "sub": "Assistants, theme, your data and sign out", "href": "#/you/settings", "word": "settings"}]},
    ]
