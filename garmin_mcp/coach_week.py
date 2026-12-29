"""The weekly review in the Coach (Dec 18): a compact block about one week, built without a model.

"Review my week" (a chip on Sundays and Mondays, coach_followups.py, or typed) gets a block like the
run review's (coach_review.py): Daash works out the week from what the turn already read (the plan,
readiness, and how runs felt), and the model only writes it up. The block holds:

- which week: on a Sunday the week ending today, on a Monday the week just finished, any other day
  this week so far;
- sessions planned against done, with what was missed by day and kind, and extra runs;
- the key sessions (races, long runs, threshold, intervals) and how each went: done, moved or
  missed, its pace and heart rate when Garmin has them, and the runner's own feel (run_feel.py);
- the week's distance against what was planned, in the runner's units (miles_text over the block,
  as the run review does); a week whose planned distance is incomplete says so, never compares;
- one pattern the numbers show, worked out by the Monday email's own rule (weekly._insight), when
  one stands out;
- the readiness trend in words: HRV and resting heart rate against their own weekly averages,
  training status, load ratio, never a number;
- what's next: the coming week's sessions by day and kind, and a race in it.

The answer shape and its number budget are the run review's (at most five numbers, 90 to 140
words, plain text). It may offer one change, from coach_offers' checked list, on a Confirm card.

Pure apart from the feel lookup, which is one SQLite read. Nothing is kept between requests.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Iterable, Mapping

from . import run_feel, weekly

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
KEY_TYPES = ("race", "long", "threshold", "intervals", "sub")
KIND_WORDS = {"race": "race", "long": "long run", "threshold": "tempo", "sub": "sub-threshold", "intervals": "intervals",
              "easy": "easy run", "recovery": "recovery run", "strength": "strength", "ride": "ride", "swim": "swim"}
MAX_CHARS = 3500

# "Review my week", "recap my training week", "look back on last week": asked for as a review. A plain "how did
# this week go?" stays the usual answer (with the plan card), as before.
TYPED = re.compile(
    r"\b(?:review|recap|sum up|summari[sz]e|look back (?:at|on))\b[^?.!]{0,20}?"
    r"\b(?:my|this|the|last)\s+(?:training\s+)?week\b", re.I)


def detect(text: str, followup: str | None = None) -> bool:
    """Whether this message asks for the weekly review: the chip, or the same thing typed."""
    if followup == "review_week":
        return True
    said = (text or "").replace("\u2019", "'")
    return bool(TYPED.search(said)) and not re.search(r"\bnext week\b|\bplan for\b", said, re.I)


def which_week(today: date) -> tuple[date, bool]:
    """The Monday of the week to review, and whether it's finished: Monday looks back at last week."""
    monday = today - timedelta(days=today.weekday())
    if today.weekday() == 0:
        return monday - timedelta(days=7), True
    return monday, today.weekday() == 6


def _d(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _when(d: date) -> str:
    return f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]}"


def _km(value: Any) -> str:
    return weekly._km(value)


def _kind(s: Mapping[str, Any]) -> str:
    return KIND_WORDS.get(str(s.get("type") or ""), str(s.get("type") or s.get("kind") or "session"))


def _week(plan: Mapping[str, Any], monday: date) -> dict[str, Any] | None:
    return next((w for w in plan.get("weeks") or [] if isinstance(w, Mapping) and w.get("starts") == monday.isoformat()), None)


def readiness_words(found: Any) -> str:
    """The readiness trend in words, from today's read: each marker against its own recent average. No numbers."""
    if not isinstance(found, Mapping) or found.get("error"):
        return "Readiness trend: not available."
    bits = []
    hrv = found.get("hrv") or {}
    last, avg = hrv.get("last_night_ms"), hrv.get("weekly_avg_ms")
    if isinstance(last, (int, float)) and isinstance(avg, (int, float)) and avg:
        share = (last - avg) / avg
        bits.append("HRV " + ("below" if share < -0.05 else "above" if share > 0.05 else "in line with") + " its weekly average")
    elif hrv.get("status"):
        bits.append(f"HRV {str(hrv['status']).lower()}")
    rhr = found.get("resting_hr") or {}
    now, week = rhr.get("today"), rhr.get("seven_day_avg")
    if isinstance(now, (int, float)) and isinstance(week, (int, float)):
        gap = now - week
        bits.append("resting heart rate " + ("above" if gap >= 3 else "below" if gap <= -3 else "in line with")
                    + " its weekly average")
    status = (found.get("training_status") or {}).get("status")
    if status:
        bits.append(f"training status {str(status).lower()}")
    ratio = (found.get("training_status") or {}).get("ratio_status")
    if ratio:
        bits.append(f"load against the last month {str(ratio).lower()}")
    level = ((found.get("readiness") or {}).get("level"))
    if level:
        bits.append(f"readiness today {str(level).lower()}")
    return "Readiness trend: " + (", ".join(bits) if bits else "not available") + "."


def _session_line(s: Mapping[str, Any], feel: Mapping[str, Any] | None) -> str:
    day = _d(s.get("done_on")) or _d(s.get("date"))
    status = str(s.get("status") or "")
    head = f"- {DAYS[day.weekday()] if day else '?'} {weekly._name(dict(s))} ({_kind(s)}): "
    if status.startswith("done"):
        bits = ["done" + (", moved from " + _when(_d(s['date'])) if status == "done, moved" and _d(s.get("date")) else "")]
        if s.get("actual_km"):
            bits.append(f"{_km(s['actual_km'])} km")
        # Not for a session of reps: its whole-run average has the warm-up in it.
        if s.get("actual_pace") and s.get("type") not in ("threshold", "intervals"):
            bits.append(f"average {s['actual_pace']}")
        if s.get("actual_bpm"):
            bits.append(f"average heart rate {s['actual_bpm']}")
        said = run_feel.line(feel)
        return head + ", ".join(bits) + "." + (f" {said}" if said else "")
    if status == "missed":
        return head + "missed."
    return head + "still to come."


def build(plan: Any, readiness: Any, today: date, *, feels: Mapping[int, Mapping[str, Any]] | None = None,
          frame: Any = None) -> str:
    """The block, or "" when there's no plan or weeks to review (the usual flow then answers)."""
    if not isinstance(plan, Mapping) or plan.get("error") or not plan.get("weeks"):
        return ""
    feels = feels or {}
    monday, finished = which_week(today)
    week = _week(plan, monday)
    if week is None:
        return ""
    sunday = monday + timedelta(days=6)
    logged = plan.get("source") == "log"
    span = f"{_when(monday)} to {_when(sunday)}" + ("" if finished else ", so far")
    lines = [f"The week to review ({span}; read just now by Daash: interpret it, don't read it back)"]
    sessions = [s for s in week.get("sessions") or [] if isinstance(s, Mapping)]
    past = [s for s in sessions if str(s.get("status") or "").startswith("done") or s.get("status") == "missed"]
    done = [s for s in sessions if str(s.get("status") or "").startswith("done")]
    missed = [s for s in sessions if s.get("status") == "missed"]
    extras = [x for x in week.get("extra") or [] if isinstance(x, Mapping)]
    if logged or not sessions:
        lines.append("Plan: nothing planned this week, so there is nothing to compare against.")
    else:
        due = len(past) if not finished else len(sessions)
        said = f"Sessions: {len(done)} of {due} {'planned' if finished else 'due so far'} done"
        if missed:
            said += "; missed: " + ", ".join(f"{DAYS[_d(s['date']).weekday()]} {_kind(s)}" for s in missed if _d(s.get("date")))
        lines.append(said + ".")
    if extras:
        lines.append(f"Extra runs not on the plan: {len(extras)}.")
    keys = [s for s in sessions if s.get("type") in KEY_TYPES and (str(s.get("status") or "").startswith("done")
                                                                   or s.get("status") == "missed")]
    if keys:
        lines.append("Key sessions and how they went:")
        lines += [_session_line(s, feels.get(int(s["activity_id"])) if str(s.get("activity_id") or "").isdigit() else None)
                  for s in keys]
    felt = [f"{DAYS[_d(s.get('done_on') or s.get('date')).weekday()]} {_kind(s)}: {run_feel.line(feels[int(s['activity_id'])])}"
            for s in done if s.get("type") not in KEY_TYPES and str(s.get("activity_id") or "").isdigit()
            and int(s["activity_id"]) in feels and _d(s.get("done_on") or s.get("date"))]
    if felt:
        lines.append("How other runs felt, in the runner's words: " + " ".join(felt))
    run_km, planned_km = week.get("run_km"), week.get("planned_km")
    if run_km is not None:
        if week.get("distance_incomplete") or not planned_km or logged:
            lines.append(f"Distance: {_km(run_km)} km run" + (
                " (the planned total leaves out a run that ends on the lap button: don't compare them)."
                if week.get("distance_incomplete") else "."))
        else:
            lines.append(f"Distance: {_km(run_km)} km run of {_km(planned_km)} km planned"
                         + ("" if finished else " for the whole week") + ".")
    if finished:
        try:
            insight = weekly._insight(dict(plan), monday + timedelta(days=7), plan.get("primary") == "ride")
        except Exception:  # noqa: BLE001 - a pattern is a nice-to-have
            insight = None
        if insight:
            lines.append(f"One pattern Daash found: {insight}")
    lines.append(readiness_words(readiness))
    block = weekly._block(dict(plan), monday, frame)
    if block and block.get("week") and block.get("weeks"):
        lines.append(f"Plan: week {block['week']} of {block['weeks']}" + (f" of {block['name']}" if block.get("name") else "") + ".")
    nxt_monday = monday + timedelta(days=7)
    nxt = _week(plan, nxt_monday) if finished else week
    coming = sorted((s for s in (nxt or {}).get("sessions") or [] if isinstance(s, Mapping)
                     and s.get("status") in ("ahead", "today") and _d(s.get("date"))), key=lambda s: str(s["date"]))
    if coming:
        lines.append(("Next week" if finished else "Still to come this week") + ": "
                     + ", ".join(f"{DAYS[_d(s['date']).weekday()]} {_kind(s)}" for s in coming) + ".")
    else:
        lines.append(("Next week" if finished else "Still to come this week") + ": nothing on the plan.")
    race = next((s for s in coming if s.get("type") == "race"), None)
    if race:
        lines.append(f"Race coming: {weekly._name(dict(race))} on {_when(_d(race['date']))}.")
    text = "\n".join(lines)
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS].rsplit("\n", 1)[0]


def activity_ids(plan: Any, today: date) -> list[int]:
    """The recorded runs in the week to review, for their feel."""
    if not isinstance(plan, Mapping):
        return []
    monday, _ = which_week(today)
    week = _week(plan, monday) or {}
    out: list[int] = []
    for s in list(week.get("sessions") or []) + list(week.get("extra") or []):
        aid = s.get("activity_id") if isinstance(s, Mapping) else None
        if str(aid or "").isdigit():
            out.append(int(aid))
    return out


PROMPT = """The message above asks for a weekly review. Daash has already read the week: it is the block "The week to review" above. Answer from that block; don't call get_plan, get_progress or get_readiness for what it holds.

Write it the way a good coach looks back on a week with a runner, not as a report. This reply replaces the short-answer rule above. It has exactly this shape, in plain text with no headings and no bold:
Line 1: exactly one sentence, under 30 words: how the week went, in a few words, and what it means for where they are in the plan.
Then two or three lines that each start with "- ": what went well (a key session that went to plan, consistency), one pattern the block shows (the pattern line, the runner's feel against the numbers, a missed session), and the readiness trend in words when it matters. Agree with the block; don't invent a pattern it doesn't show.
What's next: the coming sessions by day and kind only, then whether the plan stands. It stands when the week went to plan and readiness is fine. When sessions were missed, the runner said runs felt hard or very hard, or readiness is trending down, say what you would ease or swap as a suggestion.

The number rule matters most. The whole reply may hold at most five numbers: count every time, pace, heart rate, distance, date and count of days or weeks. Most lines should have none. Use the week's distance once at most. "What's next" carries no distances, dates or paces. Say distances in the runner's units, as the block does.
Plain, warm, confident and short: 90 to 140 words, never more than 150. No exclamation marks, no emoji, no comparing with other runners.
Say what the data shows, not why a body did something. Never say sleep, HRV, readiness, stress or load caused or explains anything. The runner's feel is what they said: treat it as their observation. No diagnosis or treatment advice; if they mention pain or a niggle, say in one short line that a physio is the person to look at it, and ask how bad it is out of ten and when it started; if they mention illness, suggest easing off and checking with a doctor.
A weekly review makes no change by itself. Never say you saved, scheduled, moved or deleted anything."""
