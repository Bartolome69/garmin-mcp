"""The runner's niggles for ChatGPT, Claude and the other assistants connected to Daash (Dec 31, BAR-155). Only with niggles.FLAG on.

No tool of its own: get_coach_notes also gives the open niggles and the rules, and update_coach_notes takes a `niggle`. The records
are the in-app Coach's (niggles.py) and the rules are the same table (injury_rules.py), so a level chosen here holds there.

- With the flag off, neither tool shows or takes any of it: the listing is what it was (server._Server.list_tools).
- The assistant is the one talking, so what a runner has to have read first is checked here: a new niggle, or Keep running for one
  that is kept, needs `consent`, the version of the wording they agreed to. Without it nothing is saved and the answer is the wording.
- A stop is lifted only by the runner saying it has settled, never by a lower score.
- Free for everyone, like the rest of the safety rules. Nothing here goes to PostHog, and no error repeats what was sent.

The wording waits for the PRD's (its sections 4 and 8), as coach_choice.py's does.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from . import clock, coach_choice, coach_pain, injury_rules, niggles, store
from .injury_rules import FLOOR_PAIN, LEVELS

FIELDS = ("id", "area", "started_on", "pain", "tolerance", "next_morning", "red_flag", "settled", "under_18", "resolved", "forget", "consent")
MORNINGS = {"settled": "good", "not_settled": "bad", "worse": "bad"}
_FLAGS = ("settled", "under_18", "resolved", "forget")
# "high_pain" and "not_settling" are worked out from the score and the day it started, not reported.
RED_FLAGS = tuple(x for x in injury_rules.FLOOR_REASONS if x not in ("high_pain", "not_settling"))
LONG_DAYS = 7   # four or five out of ten for longer than this is a stop, as in Coach (injury_rules.read)

READ_DOC = " Also their open niggles, with the limit that holds for each now and the rules to follow (niggles, niggle_rules): read them before advising on any run when something hurts."
WRITE_DOC = ("\n\nOr save a niggle (niggle, alone): new with area, pain and tolerance, or an open one by its id with what changed. Ask where it hurts, how bad out of ten and since when, then let "
             "the user choose the tolerance from niggle_rules: never choose or suggest one. Called without consent it saves nothing and answers with the words to show them first.")


def _levels(person: str) -> tuple[str, ...]:
    return niggles.offered(person)


def schema(levels: Sequence[str]) -> dict[str, Any]:
    """What `niggle` takes, for the tool list. `levels`: the ones this person may choose."""
    return {"type": "object", "additionalProperties": False, "properties": {
        "id": {"type": "integer", "description": "An open niggle's id, to change it."},
        "area": {"type": "string", "description": "Where, in a few words: \"left knee\". Never a diagnosis."},
        "started_on": {"type": "string", "description": "YYYY-MM-DD."},
        "pain": {"type": "number", "description": "0 to 10, during a run."},
        "tolerance": {"type": "string", "enum": list(levels)},
        "next_morning": {"type": "string", "enum": list(MORNINGS), "description": "How it was the morning after a run."},
        "red_flag": {"type": "string", "enum": list(RED_FLAGS), "description": "Any the user describes. Always send it."},
        "settled": {"type": "boolean", "description": "True only when the user says it has settled or a professional cleared them."},
        "under_18": {"type": "boolean"},
        "resolved": {"type": "boolean", "description": "True when the user says it has gone."},
        "forget": {"type": "boolean", "description": "True to delete the record."},
        "consent": {"type": "string", "description": "The version of the wording the user has read and agreed to."}}}


# -- what is read -------------------------------------------------------------------------------------------------

def _do(now: injury_rules.Effective) -> str:
    """What holds for their runs, in a line for the assistant."""
    if now.kind in ("emergency", "stop"):
        return (("Tell them to stop and get medical help now. " if now.kind == "emergency" else "") + injury_rules.STOP["en"]
                + " Every run of the next seven days comes off. Suggest and send no run of any kind.")
    if now.kind == "rest":
        return "It hadn't settled by the next morning: the next session is rest or cross-training, whatever the score."
    down = f"It hadn't settled by the next morning, so {now.rule.name} holds for the next session. " if now.stepped_down else ""
    if now.kind == "ease":
        return (f"{down}Pain is over the limit of {now.rule.name} ({now.rule.pain_max} out of 10): today's and tomorrow's runs off, the week's other hard and long runs cut to 30 easy minutes, "
                "then ask how it feels before anything longer.")
    return f"{down}{_level(now.level)} Over {now.rule.pain_max} out of 10 during a run: stop the run."


_HARD = {"none": "no hard sessions (cross-training can replace them)", "one_eased": "the next hard or long run made easier or shorter", "planned": "hard sessions as planned"}


def _level(level: str) -> str:
    r = LEVELS[level]
    share = lambda x: "as planned" if x >= 1 else f"about {round(x * 100)}% of the plan's"  # noqa: E731
    return f"{r.name}: pain up to {r.pain_max} out of 10 during a run, weekly distance {share(r.volume)}, long run {share(r.long_share)}, {_HARD[r.hard]}."


def view(record: Mapping[str, Any], keep_running: bool) -> dict[str, Any]:
    now = niggles.effective(dict(record), keep_running)
    return {"id": record["id"], "area": record["area"], "started_on": record.get("started_on"), "pain": record.get("pain"), "tolerance": record.get("tolerance"),
            "holds_now": {"stop": "stop", "emergency": "stop"}.get(now.kind) or ("rest_next_session" if now.kind == "rest" else now.level),
            "may_run": now.may_run, "pain_limit": now.rule.pain_max if now.may_run else None,
            **({"why": now.reason} if now.reason else {}), "do": _do(now)}


def rules(levels: Sequence[str]) -> dict[str, Any]:
    return {
        "first": (f"The safety floor wins at every level and over what the user asks for: chest pain, trouble breathing, fainting or dizziness (get medical help now), sharp or worsening pain, swelling, "
                  f"bruising, a pop, a joint giving way, a limp or any change in how they run, pain at night or at rest, numbness, pain in a bone or a possible stress fracture, or more than {FLOOR_PAIN} out "
                  "of 10. Tell them to stop running and see a physio or doctor, and suggest no run at all."),
        "second": f"The next morning: not settled within {injury_rules.SETTLE_HOURS} hours, or worse, takes one level off for the next session, however low the score. From Careful that is rest or cross-training.",
        "third": "Then the tolerance the user chose for that niggle. None chosen, or they may be under 18: Careful.",
        "levels": {x: _level(x) for x in levels},
        "always": ("Never diagnose, treat, say it is safe or fine to run, or say which level to choose. Ask about the tolerance once for a niggle; if they don't choose, use Careful and don't ask again."),
    }


def read(person: str) -> dict[str, Any]:
    """What get_coach_notes adds, or {} with the flag off."""
    if not niggles.enabled(person):
        return {}
    keep = niggles.keep_running_on(person)
    return {"niggles": [view(r, keep) for r in niggles.open_ones(person)], "niggle_rules": rules(_levels(person))}


# -- what is saved ----------------------------------------------------------------------------------------------------

def _show(area: str, levels: Sequence[str]) -> str:
    """The levels with their risks, the consent line and the disclaimer: niggles.CONSENT_VERSION covers it, as it does coach_choice.offer."""
    lines = coach_choice.question(area, levels).split("\n\nReply with one of them.")[0]
    return (f"{lines}\n\nIf you agree, Daash saves this to your account: where it hurts, how bad, when it started, the level you chose, and the pain scores and next mornings you report later. "
            "It's health information: kept encrypted, and used only to adjust your training in Daash and in the AI apps you connect to it. You can change the level or delete it any time, here or in Coach. "
            "If you don't agree, nothing is saved and Careful applies.")


def _needs(person: str, area: str) -> dict[str, Any]:
    return {"saved": False, "needs": "consent", "show_the_user": _show(area, _levels(person)), "consent_version": niggles.CONSENT_VERSION,
            "next": ("Nothing was saved. Show the user those words in their language, leaving nothing out, and let them choose. Call again with the tolerance they chose and consent set to consent_version "
                     "only if they agree to saving it. If they skip it or say no, save nothing, use Careful in this chat and don't ask again.")}


def _error(message: str, code: str) -> niggles.NiggleError:
    return niggles.NiggleError(message, code)


def _report(said: Mapping[str, Any], started_on: str | None, today: date) -> injury_rules.Report:
    """What they reported, as Coach's own reading of it has it."""
    morning = said.get("next_morning")
    if morning is not None and morning not in MORNINGS:
        raise _error(f"next_morning is one of {', '.join(MORNINGS)}.", "morning")
    flag = said.get("red_flag")
    if flag is not None and flag not in RED_FLAGS:
        raise _error(f"red_flag is one of {', '.join(RED_FLAGS)}.", "floor")
    pain = None if said.get("pain") is None else niggles.clean_pain(said["pain"])
    if flag is None and pain is not None and coach_pain.MILD < pain <= FLOOR_PAIN and started_on and (today - date.fromisoformat(started_on)).days > LONG_DAYS:
        flag = "not_settling"
    return injury_rules.Report(urgent=flag == "emergency", floor=flag, pain=pain, morning=MORNINGS.get(morning), settled=bool(said.get("settled")) and flag is None, under_18=bool(said.get("under_18")))


def change(person: str, said: Any) -> dict[str, Any]:
    """Save, change, close or delete one niggle. Everything is checked before anything is written; a NiggleError is an answer."""
    try:
        return _change(person, said)
    except niggles.NiggleError as exc:
        return {"error": str(exc)}


def _change(person: str, said: Any) -> dict[str, Any]:
    if not niggles.enabled(person):
        raise _error("Saving niggles isn't available yet.", "off")
    if not isinstance(said, Mapping):
        raise _error("Give the niggle as its fields: area, pain, tolerance.", "change")
    if set(said) - set(FIELDS):
        raise _error(f"A niggle takes {', '.join(FIELDS)}.", "change")
    said = {k: v for k, v in said.items() if v is not None}
    if any(k in said and not isinstance(said[k], bool) for k in _FLAGS):
        raise _error(f"{', '.join(_FLAGS)} are true or false.", "change")
    today = clock.today()
    if "tolerance" in said:
        niggles.clean_tolerance(person, said["tolerance"])
    if "started_on" in said:
        niggles.clean_day(said["started_on"], today)
    agreed = said.get("consent") == niggles.CONSENT_VERSION
    if "id" not in said:
        return _new(person, said, agreed, today)

    kept = niggles.get(person, said["id"])
    if said.get("forget"):
        store.delete_niggle(person, kept["id"])
        return {"saved": True, "forgotten": kept["area"]}
    if kept["resolved_at"]:
        raise _error("That niggle has gone already. Save a new one if it's back.", "missing")
    if said.get("resolved"):
        niggles.resolve(person, kept["id"])
        return {"saved": True, "resolved": kept["area"]}
    fields = {k: said[k] for k in ("area", "started_on", "tolerance") if k in said}
    reports = {k: said[k] for k in ("pain", "next_morning", "red_flag", "settled", "under_18") if said.get(k) not in (None, False)}
    if not fields and not reports:
        raise _error("Say what changed: pain, next_morning, red_flag, settled, tolerance, resolved or forget.", "change")
    if "area" in fields:
        niggles.clean_area(fields["area"])
    if fields.get("tolerance") == "keep_running" and kept["tolerance"] != "keep_running" and not agreed:
        # The least careful one: they have to have read what it means, whichever they chose before.
        return _needs(person, kept["area"])
    report = _report(said, said.get("started_on") or kept.get("started_on"), today)
    if fields:
        niggles.update(person, kept["id"], **fields)
    if reports:
        niggles.report(person, kept["id"], report, today)
    return _saved(person, kept["id"])


def _new(person: str, said: Mapping[str, Any], agreed: bool, today: date) -> dict[str, Any]:
    if any(said.get(k) for k in ("resolved", "forget", "settled")):
        raise _error("Give the id of the niggle, from get_coach_notes.", "missing")
    area = niggles.clean_area(said.get("area"))
    report = _report(said, said.get("started_on"), today)
    if any(coach_choice.same(r["area"], area) or r["area"].lower() == area.lower() for r in niggles.open_ones(person)):
        raise _error("A niggle there is saved already. Change it by its id, from get_coach_notes.", "duplicate")
    if report.floor or (report.pain is not None and report.pain > FLOOR_PAIN):
        if not (agreed and "tolerance" in said) or report.under_18:
            # No choosing how much to run with a red flag: the stop, and nothing else to read first.
            now = report.effective()
            return {"saved": False, "holds_now": "stop", "may_run": False, "do": _do(now), "next": "Say that now. Don't ask about tolerance or saving until it has settled."}
    elif report.under_18:
        return {"saved": False, "holds_now": "careful", "do": _do(report.effective()), "next": "They may be under 18, so Careful applies. Don't ask about tolerance, and don't save it."}
    if report.pain is None:
        raise _error("Ask how bad it is during a run, from 0 to 10, and give it as pain.", "pain")
    if not agreed or "tolerance" not in said:
        return _needs(person, area)
    made = niggles.create(person, area, report.pain, said.get("started_on"), said["tolerance"], consent=said["consent"], source="assistant", under_18=report.under_18)
    if report.floor or report.morning:
        niggles.report(person, made["id"], report, today)
    return _saved(person, made["id"])


def _saved(person: str, niggle_id: int) -> dict[str, Any]:
    return {"saved": True, "niggle": view(niggles.get(person, niggle_id), niggles.keep_running_on(person))}
