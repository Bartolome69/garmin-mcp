"""What the coach knows about a runner (Dec 5), and the target times they set for their races.

The in-app coach's system prompt was the plan, Garmin's markers and the last few runs. What a
runner had agreed elsewhere ("my half pace is closer to 1:21 to 1:22", worked out with Claude on
the connector) never reached it, and with no target on a race Garmin's prediction was the only
number it had. Two things fix that, shared by the coach and the connector:

- A few short lines per person (store.coach_notes): at most MAX_LINES, each at most MAX_CHARS,
  encrypted like chat messages, deleted with the account. The coach proposes a line and the
  runner confirms it on a card (chat_pilot.py); on the connector the assistant asks in its own
  chat and writes it directly, like the other connector writes. The app lists them on You, each
  with Edit and Forget, and the runner can add one there by hand (it's theirs, typed by them, so no card).
  A line can carry a kind (KINDS: the app's older on-phone Coach memory, merged in Dec 6), shown
  as a heading in the app and as a label in the prompt; the coach's own lines have none.
- A target time for any race in the plan, a time or a range ("1:21 to 1:22"). Kept in the
  person's existing preferences row (store.native_prefs, key "race_targets"), the same row
  the native app keeps its plan notes in, and laid over the plan's races wherever get_plan is
  read, so the coach, the app and the connector all see it. A plan's own targets live in its
  Garmin workouts' notes; rewriting every workout of a plan to change one race's target would be
  dozens of Garmin writes, so the runner's own target is kept here and wins over the plan's.

Nothing here is held in memory between requests, and nothing runs in the background.
"""

from __future__ import annotations

import re
import time
from datetime import date
from typing import Any, Mapping, Sequence

from . import store

MAX_LINES = 12
MAX_CHARS = 140
# Saved race targets kept a person, the soonest first; past races drop off when one is written.
MAX_TARGETS = 12
TARGETS_KEY = "race_targets"
TARGET_MAX = 24
# An injury or niggle line this old is asked about (Dec 22): once by the coach, and on the list until it's kept
# again or forgotten. Which lines were asked about, and when, is in the person's preferences row.
CHECK_AFTER_DAYS = 28
ASKED_KEY = "notes_asked"
SOURCES = ("coach", "assistant", "app")
# What a line is about, optional: the app's kinds (mobile/src/features/coach/memory.ts), and the
# prompt's word for each.
# The apps no longer offer goal and tone for a new line (Dec 22): the goal is the plan's (plan_facts) and how
# Coach answers is the prompt's, the same for everyone. Lines kept under them stay, and an older app's still save.
KINDS = {"goal": "Goal", "days": "Day limits", "injury": "Injury or niggle", "preferences": "Preference",
         "travel": "Travel", "tone": "Tone of answers", "note": "Note"}


class NoteError(ValueError):
    """Why a line or a target can't be kept as asked, in words for the model or the person. `code`
    says which, for the app: empty, too_long, duplicate, full, missing, kind."""

    def __init__(self, message: str, code: str = "invalid"):
        super().__init__(message)
        self.code = code


# -- the lines ---------------------------------------------------------------------------------------------

def clean_line(text: Any) -> str:
    """One line as kept: trimmed, on one line. Too long or empty is refused, never cut."""
    said = re.sub(r"\s+", " ", str(text or "")).strip()
    if not said:
        raise NoteError("Say what to remember, in one short line.", "empty")
    if len(said) > MAX_CHARS:
        raise NoteError(f"Keep it to one line of at most {MAX_CHARS} characters (this is {len(said)}). Shorten it and try again.",
                        "too_long")
    return said


def clean_kind(kind: Any) -> str | None:
    """A line's kind as kept, or None for none. Anything but KINDS is refused."""
    if kind in (None, ""):
        return None
    if kind not in KINDS:
        raise NoteError("That kind of line isn't one the coach keeps.", "kind")
    return str(kind)


def lines(person: str | None) -> list[dict[str, Any]]:
    if not person:
        return []
    try:
        return store.coach_notes(person)
    except Exception:  # noqa: BLE001 - no store here (a local runner): nothing is known
        return []


_INJURY = re.compile(r"\b(injur\w*|pain|painful|hurts?|hurting|sore|soreness|niggles?|strain(ed)?|sprain(ed)?|tendon\w*|"
                     r"achilles|shin ?splints?|plantar|sciatica|stress fracture|calf|calves|knees?|hamstrings?|ankles?|hips?|"
                     r"groin|itb)\b|통증|부상|무릎|종아리|아킬레스|발목|햄스트링", re.I)


def about_injury(line: Mapping[str, Any]) -> bool:
    """Whether a line is an injury or a niggle: its kind says so, or, with no telling kind (the coach's own lines have
    none), its words do."""
    kind = line.get("kind")
    return kind == "injury" or (kind in (None, "", "note") and bool(_INJURY.search(str(line.get("text") or ""))))


def injury_line(person: str, area: str, taken: Sequence[int] = ()) -> dict[str, Any] | None:
    """The runner's own injury line about this place, for a niggle to be linked to rather than said twice (Dec 31): the
    newest that names it and isn't in `taken`. The side counts when both name one: a left knee isn't the right one's line."""
    def words(text: str) -> set[str]:
        return {re.sub(r"(?<=[a-z]{3})(?:es|s)$", "", w) for w in re.findall(r"[a-z]+|[가-힣]+", text.lower())}

    sides = {"left", "right", "왼쪽", "오른쪽"}
    wanted = words(area)
    for line in sorted(lines(person), key=lambda x: x["updated_at"], reverse=True):
        said = words(line["text"])
        place = wanted - sides
        # Korean joins a particle to the word ("무릎이"), so a word there may only start with the place.
        named = place and all(w in said or (re.match(r"[가-힣]", w) and any(x.startswith(w) for x in said)) for w in place)
        if about_injury(line) and line["id"] not in taken and named and (not wanted & sides or not said & sides or wanted & said & sides):
            return line
    return None


def needs_check(line: Mapping[str, Any], now: float | None = None) -> bool:
    """An injury line last saved over CHECK_AFTER_DAYS ago: worth asking whether it still holds."""
    return about_injury(line) and (now or time.time()) - (line.get("updated_at") or 0) > CHECK_AFTER_DAYS * 86400


def next_check(person: str, now: float | None = None) -> dict[str, Any] | None:
    """The oldest injury line to ask about now, marked as asked so the coach doesn't ask again for another
    CHECK_AFTER_DAYS. None when there is none, or it can't be marked (better not asked than asked every time)."""
    now = now or time.time()
    due = [x for x in lines(person) if needs_check(x, now)]
    if not due:
        return None
    prefs = store.native_prefs(person)
    asked = prefs.get(ASKED_KEY) if isinstance(prefs.get(ASKED_KEY), dict) else {}
    recent = {k: v for k, v in asked.items() if isinstance(v, (int, float)) and now - v <= CHECK_AFTER_DAYS * 86400}
    found = min((x for x in due if str(x["id"]) not in recent), key=lambda x: x["updated_at"], default=None)
    if found is None or not store.save_native_prefs(person, {**prefs, ASKED_KEY: {**recent, str(found["id"]): int(now)}}):
        return None
    return found


def _line(person: str, line: Any) -> dict[str, Any]:
    try:
        wanted = int(line)
    except (TypeError, ValueError):
        raise NoteError("Say which line by its number.") from None
    found = next((x for x in lines(person) if x["id"] == wanted), None)
    if found is None:
        raise NoteError(f"There's no line {wanted}. The lines kept now: "
                          + ("; ".join(f"{x['id']}: {x['text']}" for x in lines(person)) or "none") + ".", "missing")
    return found


def plan_change(person: str, note: Any = None, line: Any = None, forget: bool = False) -> dict[str, Any]:
    """What a change would do, checked now: {"action": "add"|"change"|"forget", "text", "line", "before"}.
    Raises NoteError with what to fix."""
    if forget:
        if line in (None, ""):
            raise NoteError("Say which line to forget by its number.")
        found = _line(person, line)
        return {"action": "forget", "line": found["id"], "before": found["text"]}
    text = clean_line(note)
    if line not in (None, ""):
        found = _line(person, line)
        return {"action": "change", "line": found["id"], "text": text, "before": found["text"]}
    kept = lines(person)
    if any(x["text"].lower() == text.lower() for x in kept):
        raise NoteError("That line is already kept.", "duplicate")
    if len(kept) >= MAX_LINES:
        raise NoteError(f"The coach already keeps {MAX_LINES} lines, the most it keeps. Forget or change one first: "
                          + "; ".join(f"{x['id']}: {x['text']}" for x in kept) + ".", "full")
    return {"action": "add", "text": text}


def apply_change(person: str, note: Any = None, line: Any = None, forget: bool = False, source: str = "coach",
                 kind: Any = None) -> dict[str, Any]:
    """Make the change and answer what is kept now. Raises NoteError when it can't be made. `kind`
    goes with a new line (a changed line keeps its own)."""
    kind = clean_kind(kind)
    plan = plan_change(person, note, line, forget)
    source = source if source in SOURCES else "coach"
    if plan["action"] == "forget":
        if not store.delete_coach_note(person, plan["line"]):
            raise NoteError("That line has gone already.")
        said = {"forgot": plan["before"]}
    elif plan["action"] == "change":
        if not store.change_coach_note(person, plan["line"], plan["text"], source):
            raise NoteError("That line has gone already.")
        said = {"changed": plan["text"], "line": plan["line"]}
    else:
        made = store.add_coach_note(person, plan["text"], source, MAX_LINES, kind)
        if made is None:
            raise NoteError(f"The coach already keeps {MAX_LINES} lines. Forget or change one first.", "full")
        said = {"saved": plan["text"], "line": made}
    return {**said, "lines": [{"line": x["id"], "text": x["text"], **({"kind": x["kind"]} if x.get("kind") else {})}
                              for x in lines(person)], "max_lines": MAX_LINES}


def edit_line(person: str, line: Any, text: Any, kind: Any = None) -> None:
    """The runner's own change to one line, from the app (Dec 22): its words, and its kind when one is given.
    Raises NoteError: empty, too_long, kind, missing (forgotten meanwhile), duplicate (another line says it)."""
    said, kind = clean_line(text), clean_kind(kind)
    kept = lines(person)
    if not any(x["id"] == line for x in kept):
        raise NoteError("That line isn't there any more.", "missing")
    if any(x["id"] != line and x["text"].lower() == said.lower() for x in kept):
        raise NoteError("That line is already kept.", "duplicate")
    if not store.change_coach_note(person, line, said, "app", kind):
        raise NoteError("That line isn't there any more.", "missing")


def summary(plan: Mapping[str, Any]) -> str:
    """The card's sentence for a proposed change."""
    if plan["action"] == "forget":
        return f"Forget this from what the coach knows: “{plan['before']}”"
    if plan["action"] == "change":
        if plan["before"] == plan["text"]:
            return f"Keep this in what the coach knows: “{plan['text']}”"
        return f"Change “{plan['before']}” in what the coach knows to: “{plan['text']}”"
    return f"Save to what the coach knows: “{plan['text']}”"


def prompt_block(person: str | None) -> str:
    """The system prompt's block: the runner's own lines, ranked above Garmin's figures."""
    kept = lines(person)
    if not kept:
        return ("What the runner has told you: nothing saved yet. When they tell you something lasting (a pace "
                "they trust, a niggle to plan around, days they can't run), offer to save it with update_coach_notes.")
    return ("What the runner has told you (saved by them; trust it over Garmin's estimates; the number is the line for "
            "update_coach_notes, never said; this is the whole list, and they edit it on You under \"What the coach knows\"):\n  " + "\n  ".join(_prompt_line(x) for x in kept))


def _prompt_line(x: Mapping[str, Any]) -> str:
    label = KINDS.get(x.get("kind") or "")
    return f"{x['id']}. {label}: {x['text']}" if label else f"{x['id']}. {x['text']}"


# -- what the plan already says (Dec 22) ------------------------------------------------------------------------

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
# The weeks read for the usual running days: this one and the three after it.
DAYS_WEEKS = 4


def _dated(name: Any, day: date, target: Any = None) -> str:
    # The runner's own target, or the plan's; a race without one says so, as Coach's own list does.
    said = f"{name or 'Race'}, {WEEKDAYS[day.weekday()]} {day.day} {day.strftime('%b')}"
    return said if target is None else f"{said}, {f'target {target}' if target else 'no target set'}"


def dated_race(race: Mapping[str, Any]) -> str:
    """A race in the words plan_facts uses: "Harbour 10K, Sun 6 Dec, target 42:00"."""
    return _dated(race.get("name"), _day(race.get("date")), race.get("target") or "")


def plan_facts(plan: Any, today: date) -> list[dict[str, str]]:
    """What the coach takes from the plan, so nobody types it as a note: the goal, the next race when it's another
    one, and the days the plan has them running. [{key, label, text}], in words both apps draw; [] with no plan."""
    from .domain import plan_frame

    if not isinstance(plan, Mapping) or plan.get("error"):
        return []
    rows = []
    ahead = sorted((r for r in plan.get("races") or [] if isinstance(r, Mapping) and _day(r.get("date"))
                    and _day(r["date"]) >= today), key=lambda r: str(r["date"]))
    season = plan_frame.season_of(plan) or {}
    goal = plan_frame.season_goal(season) or next((r for r in ahead if r.get("tier") == "goal"), None) or {}
    day = _day(goal.get("date"))
    if day and day >= today:
        listed = next((r for r in ahead if abs((_day(r["date"]) - day).days) <= 1), goal)
        rows.append({"key": "goal", "label": "Goal", "text": _dated(goal.get("name") or listed.get("name"), day, listed.get("target") or "")})
    else:
        day = None
        event = season.get("event") or {}
        words = str((plan.get("current_plan") or plan.get("upcoming_plan") or {}).get("goal") or "").strip()
        if _day(event.get("date")) and _day(event["date"]) >= today:
            day = _day(event["date"])
            rows.append({"key": "goal", "label": "Goal", "text": _dated(event.get("name"), day)})
        elif words:
            rows.append({"key": "goal", "label": "Goal", "text": words})
    # An event (a wedding) is a date, not a race.
    nxt = next((r for r in ahead if r.get("tier") != plan_frame.EVENT_TIER), None)
    if nxt and not (day and abs((_day(nxt["date"]) - day).days) <= 1):
        rows.append({"key": "race", "label": "Next race", "text": _dated(nxt.get("name"), _day(nxt["date"]), nxt.get("target") or "")})
    days = _running_days(plan, today)
    if days:
        rows.append({"key": "days", "label": "Running days", "text": days})
    return rows


def _running_days(plan: Mapping[str, Any], today: date) -> str:
    """The weekdays with a run in at least half of the weeks read: "Tue, Thu, Sat and Sun"."""
    monday = today.toordinal() - today.weekday()
    weeks: dict[int, set[int]] = {}
    for week in plan.get("weeks") or []:
        for s in week.get("sessions") or []:
            day = _day(s.get("date"))
            at = (day.toordinal() - monday) // 7 if day else -1
            if 0 <= at < DAYS_WEEKS and (s.get("sport") or "run") == "run" and (s.get("kind") or "run") == "run" \
                    and s.get("type") != "rest":
                weeks.setdefault(at, set()).add(day.weekday())
    names = [WEEKDAYS[i] for i in range(7) if weeks and sum(i in w for w in weeks.values()) * 2 >= len(weeks)]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else ""


# -- the days a runner says they can't run (Dec 22) -------------------------------------------------------------

_DAY_WORD = (r"(?:mon(?:day)?s?|tue(?:s|sday|sdays)?|wed(?:nesday|nesdays)?s?|thu(?:r|rs|rsday|rsdays)?|fri(?:day)?s?|"
             r"sat(?:urday)?s?|sun(?:day)?s?|weekends?|weekdays?)")
_DAY_LIST = rf"{_DAY_WORD}(?:(?:\s*(?:,|\band\b|\bor\b|&|/|\+)\s*|\s+)+(?:on\s+)?{_DAY_WORD}\b)*"
# "can't run Mondays", "no running on Mon or Fri", "never Fridays"; "Mondays off", "rest day: Friday"; "only run Tue, Thu".
_CANT = re.compile(rf"\b(?:can(?:'|’)?t|cannot|can not|never|don(?:'|’)?t|do not|won(?:'|’)?t|no|not|unable to)\s+"
                   rf"(?:(?:run|running|runs|train|training|available|free|able to run|on|at)\s+)*({_DAY_LIST})(?=\W|$)", re.I)
_OFF = re.compile(rf"\b({_DAY_LIST})\s+(?:is |are |as )?(?:always )?(?:off|(?:my |a )?rest(?: days?)?|no running|no runs?)\b|"
                  rf"\b(?:rest|off)(?: days?)?\s*(?:is|are|on|:|=)?\s*({_DAY_LIST})(?=\W|$)", re.I)
_ONLY = re.compile(rf"\bonly\s+(?:(?:can|run|running|train|training|available|free|on)\s+)*({_DAY_LIST})(?=\W|$)|"
                   rf"\b({_DAY_LIST})\s+only\b", re.I)
# A line with a condition in it ("no long runs on Monday", "not Fridays before 9") is Coach's to weigh, never a plain no.
_CONDITION = re.compile(r"\b(hard|long|easy|speed|tempo|intervals?|quality|before|after|until|till|unless|except|if|when|"
                        r"more than|less than|over|under|mornings?|evenings?|afternoons?|nights?|lunch\w*|every other|"
                        r"alternate|sometimes|usually|prefer\w*|ideally|try|week of|this|next|gym|strength)\b|\d", re.I)


def _days_named(text: str) -> set[int]:
    found: set[int] = set()
    for word in re.findall(_DAY_WORD, text, re.I):
        w = word.lower()
        if w.startswith("weekend"):
            found |= {5, 6}
        elif w.startswith("weekday"):
            found |= {0, 1, 2, 3, 4}
        else:
            found.add([d.lower() for d in WEEKDAYS].index(w[:3]))
    return found


def days_out(line: Mapping[str, Any]) -> set[int]:
    """The weekdays (Monday 0) a line plainly says they don't run on. Empty when it says no such thing, or says it with a
    condition: better to leave a line to the prompt than to read a limit into it."""
    said = str(line.get("text") or "")
    if line.get("kind") not in (None, "", "days", "note", "preferences") or _CONDITION.search(said):
        return set()
    out: set[int] = set()
    only = _ONLY.search(said)
    if only:
        return set(range(7)) - _days_named(only.group(0))
    for rx in (_CANT, _OFF):
        for m in rx.finditer(said):
            out |= _days_named(m.group(0))
    return out if len(out) < 7 else set()


def day_limit(person: str | None, day: date) -> str | None:
    """The runner's own line that rules this day out, in their words, or None."""
    return next((str(x["text"]) for x in lines(person) if day.weekday() in days_out(x)), None)


# -- race targets ---------------------------------------------------------------------------------------------

_TIME = r"\d{1,2}(?::[0-5]\d){1,2}"
_ONE = re.compile(rf"(?:(sub|under)\s*)?({_TIME})", re.I)
_RANGE = re.compile(rf"({_TIME})\s*(?:to|-|–|—|and)\s*({_TIME})", re.I)
CLEAR_WORDS = ("", "none", "clear", "remove", "no target")


def clean_target(text: Any) -> str | None:
    """A target as kept: "1:21", "1:21:30", "sub 3:00" or "1:21 to 1:22". None clears it."""
    said = re.sub(r"\s+", " ", str(text or "")).strip()
    if said.lower() in CLEAR_WORDS:
        return None
    found = _RANGE.fullmatch(said)
    if found:
        return f"{found.group(1)} to {found.group(2)}"
    found = _ONE.fullmatch(said)
    if found:
        return f"sub {found.group(2)}" if found.group(1) else found.group(2)
    raise NoteError('Write the target as a finish time like 1:21 or 45:00, a range like "1:21 to 1:22", or "sub 3:00".')


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def find_race(plan: Any, race: Any = None, day: Any = None, today: date | None = None) -> dict[str, Any]:
    """The race in the plan a target is for: by its date when given, else by name. Raises NoteError."""
    races = [r for r in (plan or {}).get("races") or [] if isinstance(r, Mapping) and _day(r.get("date"))] \
        if isinstance(plan, Mapping) else []
    if today:
        races = [r for r in races if _day(r["date"]) >= today]
    if not races:
        raise NoteError("There's no race ahead in the plan to set a target for.")
    wanted_day = _day(day) if day else None
    name = re.sub(r"\s+", " ", str(race or "")).strip().lower()
    if wanted_day:
        near = [r for r in races if abs((_day(r["date"]) - wanted_day).days) <= 1]
        if len(near) > 1 and name:
            near = [r for r in near if name in str(r.get("name") or "").lower()] or near
        if near:
            return dict(near[0])
    elif name:
        hits = [r for r in races if name in str(r.get("name") or "").lower() or str(r.get("name") or "").lower() in name]
        if len(hits) == 1:
            return dict(hits[0])
        if len(hits) > 1:
            raise NoteError("More than one race matches: " + "; ".join(f"{r.get('name')} on {r['date']}" for r in hits)
                              + ". Give its date too.")
    raise NoteError("That race isn't in the plan. The races ahead: "
                      + "; ".join(f"{r.get('name')} on {str(r['date'])[:10]}" for r in races) + ".")


def targets(person: str | None) -> list[dict[str, Any]]:
    if not person:
        return []
    try:
        found = store.native_prefs(person).get(TARGETS_KEY)
    except Exception:  # noqa: BLE001 - no store here: no saved targets
        return []
    return [t for t in found or [] if isinstance(t, Mapping) and _day(t.get("date")) and t.get("target")] \
        if isinstance(found, list) else []


def save_target(person: str, race: Mapping[str, Any], target: str | None, today: date, source: str = "coach") -> dict[str, Any]:
    """Keep (or with None clear) the runner's target for one race, and answer what's kept for it."""
    day = str(race["date"])[:10]
    kept = [t for t in targets(person) if _day(t["date"]) >= today and t["date"] != day]
    if target:
        kept.append({"date": day, "name": str(race.get("name") or "Race")[:60], "target": target,
                     "source": source if source in SOURCES else "coach", "at": int(time.time())})
    kept = sorted(kept, key=lambda t: t["date"])[:MAX_TARGETS]
    prefs = store.native_prefs(person)
    if not store.save_native_prefs(person, {**prefs, TARGETS_KEY: kept}):
        raise NoteError("That couldn't be kept just now.")
    return {"race": race.get("name"), "date": day, "target": target}


def target_summary(race: Mapping[str, Any], target: str | None, short_date: str) -> str:
    if not target:
        return f"Clear the target for {race.get('name')} ({short_date})."
    before = f" It replaces {race['target']}." if race.get("target") and race.get("target") != target else ""
    return f"Set your target for {race.get('name')} ({short_date}) to {target}.{before}"


def with_targets(plan: Any, saved: Sequence[Mapping[str, Any]]) -> Any:
    """The plan answer with the runner's own targets laid over its races (a copy; the answer read stays as it was)."""
    if not saved or not isinstance(plan, Mapping) or not isinstance(plan.get("races"), list):
        return plan
    races = []
    changed = False
    for r in plan["races"]:
        day = _day(r.get("date")) if isinstance(r, Mapping) else None
        hit = next((t for t in saved if day and abs((_day(t["date"]) - day).days) <= 1), None) if day else None
        if hit:
            races.append({**r, "target": hit["target"], "target_by": "runner"})
            changed = True
        else:
            races.append(r)
    return {**plan, "races": races} if changed else plan
