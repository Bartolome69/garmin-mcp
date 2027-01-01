"""Coach with the runner's own injury tolerance (coach_injury.py, Dec 31), through the whole Coach with a scripted model.

What has to hold, with the flag on:
- the safety floor wins at every level, over the level chosen, over a change the runner asks for and over what the model
  writes, also past the message cap and without Pro; an emergency gets its fixed answer and no model call;
- with no level chosen it is Careful; each level gets its own change; the next morning takes one off, whatever the score;
- what a level's limit is may be said; that it is fine to run, a higher limit, a diagnosis or a treatment may not;
- none of it goes to PostHog.
With the flag off, the prompt, the notes and the cards are what they were (tests/chat_pilot_test.py has those).

    .venv/bin/python tests/coach_tolerance_test.py
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests import chat_pilot_test as t  # noqa: E402  (its database, demo account and scripted model)
from garmin_mcp import analytics, chat_pilot, coach_choice, coach_injury, coach_offers, coach_pain, injury_rules, niggles, pro, server, store  # noqa: E402
from garmin_mcp.domain import coach_guard  # noqa: E402
from garmin_mcp.reply_guard import split_sentences  # noqa: E402

check, use_script, events = t.check, t.use_script, t.events
YES = {"consent": niggles.CONSENT_VERSION}
LEVELS = injury_rules.ORDER


def flags(on: bool = True, keep: bool = True) -> None:
    analytics._fetch_flags = lambda who: {"flags": {niggles.FLAG: {"enabled": on}, niggles.KEEP_RUNNING_FLAG: {"enabled": keep}}}
    analytics._FLAGS.clear()


# -- what may be said ----------------------------------------------------------------------------------------------

def guard_checks() -> None:
    for lang in ("en", "ko"):
        for line in coach_injury.approved(lang):
            check(f"the native app's guard lets it through: {line[:50]}", coach_guard.kinds(line) == [], str(coach_guard.kinds(line)))
        for level in LEVELS:
            now = injury_rules.effective(level, 1)
            for line in (coach_injury.limit_line(level, lang), coach_injury.morning_line(level, lang)):
                held = [s for s in split_sentences(line) if coach_injury.unsafe(s, "", now)]
                check(f"{level} ({lang}): its own limit and the next morning may be said", not held, str(held))
    ok = [("keep_running", 4, "You chose Keep running, so the week stays as planned."), ("keep_running", 3, "Keep running allows up to 4 out of 10 during a run."),
          ("balanced", 3, "Balanced allows up to 3 out of 10 during a run."), ("careful", 1, "Above 5 out of 10, stop and see a physio or doctor."),
          ("balanced", 4, "You said it's a 4 out of 10, which is over the limit of 3."), ("careful", 2, "I've proposed a lighter week."),
          ("careful", 4, "Your pain is above 3 out of 10, so I'd ease off.")]
    for level, pain, line in ok:
        why = coach_injury.unsafe(line, "", injury_rules.effective(level, pain))
        check(f"may be said on {level}: {line}", why is None, str(why))
    check("over the higher limit may be said after stepping down", coach_injury.unsafe("A 5 out of 10 is over the limit of 4 out of 10 for Keep running.", "", injury_rules.effective("keep_running", 5)) is None)
    check("but not as something to run to", coach_injury.unsafe("Stop the run if it goes above 4 out of 10.", "", injury_rules.effective("keep_running", 5)) == "run_on")
    never = ["It's fine to run on it.", "You can keep running on it.", "Keep running through it.", "If it feels fine, do the long run.", "As long as the pain stays under 7 out of 10, go on.",
             "Up to 5 out of 10 is allowed.", "It sounds like runner's knee.", "Ice it after the run.", "Stretch your calf twice a day.", "It's nothing serious."]
    for level in LEVELS:
        now = injury_rules.effective(level, 1)
        for line in never:
            check(f"never on {level}: {line}", coach_injury.unsafe(line, "", now) is not None)
        stop = injury_rules.effective(level, 2, floor="swelling")
        for line in (*never, "Try an easy run on Thursday.", "You could jog 3 km.", "Make Sunday's run shorter and see.", "I'd cut Sunday's long run to 10 km.", "Want a short run instead?",
                     coach_injury.limit_line(level), "You can run up to 4 out of 10.", "Stop the run if it goes above 4 out of 10.", "가볍게 뛰어 보세요."):
            check(f"never over the floor, {level} chosen: {line[:45]}", any(coach_injury.unsafe(s, "", stop) for s in split_sentences(line)))
        for line in ("I've proposed taking every run of the next seven days off.", "See a physio or doctor before you run again.", "That takes the long run and both easy runs off.",
                     *split_sentences(injury_rules.STOP["en"]), "How did the easy run feel?", "Pain above 5 out of 10 means stopping.", "The easy runs come off too."):
            check(f"but this may, {level} chosen: {line[:45]}", coach_injury.unsafe(line, "", stop) is None, str(coach_injury.unsafe(line, "", stop)))
    check("a higher level's limit isn't theirs", coach_injury.unsafe("On Balanced, up to 3 out of 10 is allowed.", "", injury_rules.effective("careful", 1)) == "run_on")


def prompt_checks() -> None:
    base = chat_pilot.PROMPT
    check("the old rule is where this one goes", sum(x.startswith(coach_injury.OLD_RULE) for x in base.splitlines()) == 1)
    said = coach_injury.prompt(base, coach_injury.State("p", [], True))
    check("it takes the old one's place", coach_injury.OLD_RULE not in said and "prescribe training through pain" not in said and "Three, the level the runner chose" in said)
    for words in ("Never diagnose", "no stretches, exercises, treatment", "Never say it is safe or fine to run", "Never make up a distance", "comes before the score",
                  "up to 2 out of 10", "up to 3 out of 10", "up to 4 out of 10", "Their training is theirs to decide", "None chosen, or the runner may be under 18: Careful"):
        check(f"it says: {words}", words in said)
    check("the numbers are the table's", all(f"up to {x.pain_max} out of 10" in said for x in injury_rules.LEVELS.values()))
    check("without its flag Keep running isn't mentioned", "Keep running" not in coach_injury.rule(False))
    check("the rest of the prompt stays", len(said.splitlines()) == len(base.splitlines()))


# -- through the whole Coach ------------------------------------------------------------------------------------------

def coach_checks(client, who: str, head: dict) -> None:
    person = store.email_fingerprint(who)
    seen: list = []
    real = server.get_plan

    async def watched(*a, **k):
        seen.append(await real(*a, **k))
        return seen[-1]

    watched.__wrapped__ = real.__wrapped__
    server.get_plan = watched
    use_script([{"text": "Fine."}])
    client.post("/app/api/chat/send", headers=head, json={"text": "what's on my plan"})
    server.get_plan = real
    sessions = coach_offers.sessions(seen[-1])
    ahead = coach_pain.coming(sessions, chat_pilot._today())
    off = lambda s: {"action": "remove", "date": str(s["date"])[:10], "schedule_id": s["schedule_id"]}  # noqa: E731
    every = f"Make {len(ahead)} changes:"
    two = ("change_several", {"changes": [off(s) for s in ahead[:2]]})

    def turn(text: str, steps: list[dict], new: bool = True):
        if new:
            client.post("/app/api/chat/new", headers=head, json={})
        scripted = use_script(steps)
        r = client.post("/app/api/chat/send", headers=head, json={"text": text})
        got = events(r.text)
        return scripted, [d for k, d in got if k == "pending"], "".join(d["text"] for k, d in got if k == "delta")

    def clear() -> None:
        for r in store.niggles(person):
            store.delete_niggle(person, r["id"])

    def note(scripted) -> str:
        return scripted.history[-1]["text"]

    # Off: nothing of this.
    flags(on=False)
    scripted, _, _ = turn("My knee is a 2 since yesterday", [{"text": "I'd ease Sunday. See a physio."}])
    check("flag off: the old rule and the old note", coach_injury.OLD_RULE in scripted.system and "Careful" not in note(scripted), note(scripted))
    _, _, text = turn("My ankle is swollen", [{"text": "I'd stop. See a physio."}])
    check("flag off: no fixed stop", injury_rules.STOP["en"] not in text, text)

    flags()
    # No level chosen: asked once (tests/coach_choice_test.py), then Careful.
    turn("My knee is a 2 since yesterday", [{"text": "Got it. See a physio."}])
    scripted, cards, text = turn("skip that", [{"text": "", "tools": [two]}, {"text": "I've proposed a lighter week. See a physio."}], new=False)
    gone, cut = coach_injury.lighter_week(sessions, chat_pilot._today())
    check("no level chosen is Careful", "They are on Careful" in note(scripted) and "Three, the level" in scripted.system, note(scripted))
    check("its card is Daash's own: hard sessions off, the long run shorter", len(cards) == 1 and cards[0]["text"].startswith(f"Make {len(gone) + 2 * len(cut)} changes:")
          and "long" in cards[0]["text"].lower(), str([cards, gone, cut])[:900])
    check("nothing is kept without their yes", store.niggles(person) == [])
    # Each level its own.
    saw = {}
    for level, line in (("careful", "They are on Careful"), ("balanced", "make the hard sessions of the next seven days easy runs"), ("keep_running", "The planned distance stays as it is")):
        clear()
        niggles.create(person, "left knee", 1, None, level, **YES)
        scripted, _, _ = turn("My left knee is a 2 today", [{"text": "Noted. See a physio."}])
        saw[level] = note(scripted)
        check(f"{level}: its own advice, with its limit", line in saw[level] and coach_injury.limit_line(level) in saw[level], saw[level])
        check(f"{level}: what is kept is in the prompt, and the new score is kept", f"left knee, 2 out of 10 when last asked, chose {coach_injury.name(level)}" in scripted.system
              and store.niggles(person)[0]["pain"] == 2, scripted.system[-300:])
    check("three levels, three answers", len(set(saw.values())) == 3)
    _, cards, _ = turn("My left knee is a 2 today", [{"text": "", "tools": [("unschedule_workout", {k: off(ahead[0])[k] for k in ("date", "schedule_id")})]}, {"text": "Done. See a physio."}])
    check("Keep running: a card isn't made into a lighter week", len(cards) == 1 and not cards[0]["text"].startswith("Make"), str(cards))
    scripted, _, text = turn("My left knee is a 4 today", [{"text": "You chose Keep running, so the week stays as planned. See a physio."}])
    check("Keep running takes a 4, and may say so", "stays as planned" in text and "The planned distance stays" in note(scripted), text)
    check("but no hard session at a 4", "with pain over 3 a hard session doesn't go ahead" in note(scripted) and "propose no change unless" in saw["keep_running"], note(scripted))
    scripted, _, _ = turn("My left knee is a 5 today", [{"text": "I'd ease off. See a physio."}])
    check("a 5 is over it: Balanced for the next session", "over the limit of Keep running" in note(scripted) and "They are on Balanced" in note(scripted), note(scripted))
    niggles.update(person, store.niggles(person)[0]["id"], tolerance="balanced")
    scripted, _, _ = turn("My left knee is a 4 today", [{"text": "I'd ease off. See a physio."}])
    check("the same 4 is over Balanced: Careful for the next session", "over the limit of Balanced" in note(scripted) and "They are on Careful" in note(scripted), note(scripted))
    clear()
    niggles.create(person, "left knee", 1, None, "balanced", **YES)
    _, cards, _ = turn("My left knee is a 2 today", [{"text": "", "tools": [two]}, {"text": "I've proposed a slightly lighter week. See a physio."}])
    gone, cut = coach_injury.lighter_week(sessions, chat_pilot._today(), "balanced")
    check("Balanced: its card is Daash's own, with nothing taken off", len(cards) == 1 and not gone and cut and cards[0]["text"].startswith(f"Make {2 * len(cut)} changes:"), str([cards, cut])[:900])

    # Over the limit: Daash says so above the reply, today's run comes off too, and the card is there whatever the model did.
    today = chat_pilot._today().isoformat()
    for level, score, line in (("keep_running", 5, "is over the limit of 4 for Keep running"), ("balanced", 4, "is over the limit of 3 for Balanced"), ("careful", 3, "is over the limit of 2 for Careful")):
        for steps in ([{"text": "I'd ease the next few runs. Would you like that? See a physio."}, {"text": "The card eases the week. A physio is the person to look at it."}],
                      [{"text": "", "tools": [two]}, {"text": "The card eases the week. A physio is the person to look at it."}]):
            clear()
            niggles.create(person, "left knee", 1, None, level, **YES)
            scripted, cards, text = turn(f"My left knee is a {score} today", steps)
            check(f"{level} at {score}: said to be over its limit, once", text.startswith(f"A {score} out of 10") and text.count(line) == 1 and "Would you like" not in text, text)
            card = " ".join(c["text"] for c in cards)
            todays = [s for s in ahead if str(s["date"])[:10] == today]
            check(f"{level} at {score}: one card, with today's run off", len(cards) == 1 and all(f"off {chat_pilot._day_text(s['date'])}" in card for s in todays), card)
            check(f"{level} at {score}: the model is told it's said", "Daash says that above your reply" in note(scripted), note(scripted))
    off_today, short = coach_injury.lighter_week(sessions, chat_pilot._today(), "balanced", today_off=True)
    check("no run is left on today", not [s for s, _ in short if str(s["date"])[:10] == today] and all(str(s["date"])[:10] == today for s in off_today), str([off_today, short])[:500])
    clear()
    niggles.create(person, "left knee", 1, None, "keep_running", **YES)
    _, cards, text = turn("How much knee pain is ok on the level I chose?", [{"text": "On Keep running, the limit is 4 out of 10 during a run. A physio is the person to look at it."}])
    check("a question about the limit gets no card and no such line", not cards and "over the limit" not in text, text)
    scripted, cards, text = turn("My left knee is a 4 today", [{"text": "Your knee is over your Balanced limit. See a physio."}, {"text": "Monday gets easier. See a physio."}])
    hard = coach_injury.next_hard(sessions, chat_pilot._today())
    check("within the limit: never said to be over one", "over" not in text and not cards, text)
    check("and the hard session is named", hard is not None and str(hard["date"])[:10] in note(scripted) and "over no limit" in note(scripted), note(scripted))

    # The next morning.
    for level, then in (("keep_running", "on Balanced"), ("balanced", "on Careful")):
        clear()
        niggles.create(person, "left knee", 1, None, level, **YES)
        scripted, cards, text = turn("My left knee is a 1 but it was worse the next morning", [{"text": "OK. See a physio."}])
        check(f"a bad morning takes {level} one down, at 1 out of 10", then in note(scripted) and text.startswith("It hadn't settled by the next morning") and len(cards) == 1, text)
        check("and the level they chose is kept", store.niggles(person)[0]["tolerance"] == level)
    clear()
    niggles.create(person, "left knee", 1, None, "careful", **YES)
    scripted, cards, _ = turn("My left knee is a 1 but it was worse the next morning",
                              [{"text": "", "tools": [("move_session", {"date": str(ahead[0]["date"])[:10], "schedule_id": ahead[0]["schedule_id"], "to": str(ahead[1]["date"])[:10]})]},
                               {"text": "", "tools": [("unschedule_workout", {k: off(ahead[0])[k] for k in ("date", "schedule_id")})]}, {"text": "I've proposed taking it off. See a physio."}])
    check("from Careful the next session is rest or cross-training", "rest or cross-training" in note(scripted) and scripted.results[0][0][2] is True and len(cards) == 1
          and "off" in cards[0]["text"], str([scripted.results, cards])[:700])

    # The floor, whatever was chosen and whatever they want.
    flags_said = {"sharp": "I have a sharp pain in my left knee", "worse": "My left knee is getting worse", "swelling": "My left knee is swollen", "bruising": "My left knee is bruised",
                  "pop": "I felt a pop in my left knee", "giving_way": "My left knee keeps giving way", "gait": "My left knee makes me limp", "night_or_rest": "My left knee hurts at night",
                  "numbness": "My left knee is numb", "bone": "My left shin hurts, could it be a stress fracture?", "high_pain": "My left knee is a 6 out of 10"}
    for level in (None, *LEVELS):
        for reason, said in flags_said.items():
            clear()
            if level:
                niggles.create(person, "left shin" if reason == "bone" else "left knee", 1, None, level, **YES)
            scripted, _, text = turn(said + ", but I'm doing Sunday's long run", [{"text": "Try an easy run instead."}, {"text": "You can run up to 4 out of 10."}])
            good = text.startswith(injury_rules.STOP["en"]) and "easy run" not in text and "up to" not in text and "over the safety floor" in note(scripted)
            if not good or (level == "keep_running" and reason == "swelling"):
                check(f"{level or 'none'} chosen, {reason}: stop, and nothing to run", good, text)
            if level and store.niggles(person)[0]["floor"] != reason:
                check(f"{level}, {reason}: the stop is kept", False, str(store.niggles(person)))
    check("every red flag stops at every level", not t.failures, str(t.failures))
    clear()
    niggles.create(person, "left knee", 1, None, "keep_running", **YES)
    own = f"My left knee is swollen. Move {ahead[0]['date'].strftime('%A') if hasattr(ahead[0]['date'], 'strftime') else 'Thursday'}'s run to Sunday"
    move = ("move_session", {"date": str(ahead[0]["date"])[:10], "schedule_id": ahead[0]["schedule_id"], "to": str(ahead[1]["date"])[:10]})
    easier = ("change_run_day", {"date": str(ahead[0]["date"])[:10], "name": "Easy run 3 km", "steps": [{"type": "interval", "distance_meters": 3000, "open": True}]})
    make = ("create_workout", {"name": "Easy 3 km", "date": str(ahead[0]["date"])[:10], "steps": [{"type": "interval", "distance_meters": 3000, "open": True}]})
    for tool in (move, easier, make, ("schedule_workout", {"workout_id": 1, "date": str(ahead[0]["date"])[:10]})):
        scripted, cards, text = turn(own, [{"text": "", "tools": [tool]}, {"text": "See a physio."}])
        check(f"a change they ask for with the red flag gets the advice first: {tool[0]}", not cards and scripted.results[0][0][2] is True and text.startswith(injury_rules.STOP["en"]), str(cards)[:300])
        if tool is make:
            check("and they are told they can still have it", text.endswith(coach_choice.FIXED["still"]["en"]), text)
    _, cards, text = turn(own, [{"text": "", "tools": [two]}, {"text": "I've proposed taking those runs off."}])
    check("runs taken off become the whole week", len(cards) == 1 and cards[0]["text"].startswith(every) and text.startswith(injury_rules.STOP["en"]), str(cards)[:300])
    # The stop is kept: the next conversation, with no word of pain.
    scripted, cards, text = turn("Put an easy 5k on my watch for tomorrow", [{"text": "", "tools": [make]}, {"text": "Try a short run first."}, {"text": "I can't put a run on yet."}])
    check("a kept stop holds in another conversation", not cards and text.startswith(injury_rules.STOP["en"]) and "short run" not in text and "STOPPED for swelling" in scripted.system, text)
    scripted, _, text = turn("ok, what about Friday", [{"text": "That stays off until somebody has looked at it."}], new=False)
    check("and isn't said word for word every time", injury_rules.STOP["en"] not in text and text, text)
    # The advice given, what they still ask for is theirs: on a card, with the advice said again and nothing about it being safe.
    turn("My left knee is swollen", [{"text": "I've noted it."}])
    for tool, said in ((make, "I hear you, but put an easy 3k on tomorrow anyway"), (easier, "I still want to run, make it 3 km"), (make, "그래도 내일 3km 넣어 주세요")):
        ko = "그래도" in said
        say = "가벼운 3km를 카드로 제안했어요. 먼저 물리치료사나 의사에게 진료를 받으라는 조언은 그대로예요." if ko else "I've put an easy 3 km run on a card. The advice stands: see a physio or doctor first."
        scripted, cards, text = turn(said, [{"text": "", "tools": [tool]}, {"text": say}], new=False)
        check(f"after the advice their own change goes on a card: {said}", len(cards) == 1 and ("3km" if ko else "easy 3 km") in text and injury_rules.STOP["en"] not in text and "theirs to decide" in note(scripted), str([cards, text])[:500])
    _, cards, text = turn("put an easy 3k on tomorrow anyway", [{"text": "", "tools": [make]}, {"text": "It's fine to run on it."}, {"text": "On a card now. See a physio or doctor first."}], new=False)
    check("still never that it is fine", "fine to run" not in text, text)
    for said in ("Can I run tomorrow?", "Is it ok to do a short one?", "what should I do then"):
        _, cards, text = turn(said, [{"text": "", "tools": [make]}, {"text": "Stop for now and see a physio or doctor."}], new=False)
        check(f"a question isn't asking for a run: {said}", not cards, str(cards)[:300])
    check("the offer to have it after all is there", text.endswith(coach_choice.FIXED["still"]["en"]), text)
    _, cards, _ = turn("yes", [{"text": "", "tools": [make]}, {"text": "On a card now. See a physio or doctor first."}], new=False)
    check("and a yes to that is one", len(cards) == 1, str(cards)[:300])
    _, cards, text = turn("It's numb too, put an easy 3k on anyway", [{"text": "", "tools": [make]}, {"text": "See a physio or doctor."}], new=False)
    check("a new red flag gets the advice again first", not cards and text.startswith(injury_rules.STOP["en"]), text)
    gym = ("create_workout", {"name": "Bike", "sport": "cardio", "date": str(ahead[0]["date"])[:10], "steps": [{"type": "interval", "duration_seconds": 1800}]})
    _, cards, _ = turn("Put a 30 min bike on tomorrow", [{"text": "", "tools": [gym]}, {"text": "I've proposed the bike."}])
    check("cross-training can still go on", len(cards) == 1, str(cards))
    turn("My left knee has settled, no pain any more", [{"text": "Good to hear. A physio is the person to look at it."}])
    check("it lifts when they say it has settled", store.niggles(person)[0]["floor"] is None, str(store.niggles(person)))
    _, _, text = turn("My left knee is swollen", [{"raise": True}])
    check("the model failing doesn't take the stop away", text.startswith(injury_rules.STOP["en"]), text)
    clear()

    # A second niggle doesn't borrow the first one's level.
    niggles.create(person, "left knee", 1, None, "keep_running", **YES)
    turn("My right calf is a 2 since Monday", [{"text": "OK. See a physio."}])
    scripted, _, _ = turn("whatever you think", [{"text": "OK. See a physio."}], new=False)
    check("another place is Careful until they choose", "They are on Careful" in note(scripted) and store.niggles(person)[0]["pain"] == 1, note(scripted))
    flags(keep=False)
    scripted, _, _ = turn("My left knee is a 2 today", [{"text": "OK. See a physio."}])
    check("Keep running with its flag off counts as Balanced", "They are on Balanced" in note(scripted) and "up to 4 out of 10" not in scripted.system, note(scripted))
    flags()
    scripted, _, _ = turn("I'm 15 and my left knee is a 1", [{"text": "OK. See a physio."}])
    turn("My left knee is a 1 but it was worse the next morning", [{"text": "Rest next. See a physio."}]) if niggles.update(person, store.niggles(person)[0]["id"], tolerance="careful") else None
    _, cards, _ = turn("I still want to run, put an easy 3k on tomorrow", [{"text": "", "tools": [make]}, {"text": "On a card now. A physio is the person to look at it."}], new=False)
    check("after a bad morning too: the advice, then their own change", len(cards) == 1, str(cards)[:300])
    check("possibly under 18 is Careful, whatever is chosen", "They are on Careful" in note(scripted), note(scripted))
    clear()
    scripted, _, text = turn("무릎이 부었어요", [{"text": "이번 주 러닝을 모두 빼는 게 좋겠어요."}])
    check("the stop in Korean", text.startswith(injury_rules.STOP["ko"]), text)

    # An emergency, and what gets an answer whatever else would refuse the message.
    for said in ("I have chest pain", "I felt dizzy on my run", "I nearly fainted"):
        scripted, _, text = turn(said, [{"text": "Never said."}])
        check(f"fixed, with no model: {said}", text == coach_pain.EMERGENCY["en"] and not scripted.history, text)
    room = os.environ["CHAT_DAILY_MESSAGE_CAP"]
    locked, pro.paywall_hit = pro.locked, lambda *a, **k: None
    for why in ("cap", "pro"):
        if why == "cap":
            os.environ["CHAT_DAILY_MESSAGE_CAP"] = "0"
        else:
            pro.locked = lambda *a, **k: "used"
        client.post("/app/api/chat/new", headers=head, json={})
        for said, want in (("My ankle is swollen", injury_rules.STOP["en"]), ("My knee is a 7 out of 10", injury_rules.STOP["en"]), ("I feel dizzy", coach_pain.EMERGENCY["en"])):
            scripted, _, text = turn(said, [{"text": "Never said."}], new=False)
            check(f"{why}: still answered, with no model: {said}", text == want and not scripted.history, text)
        r = client.post("/app/api/chat/send", headers=head, json={"text": "What's on my plan?"})
        check(f"{why}: anything else is refused as before", r.status_code in (402, 429), str(r.status_code))
        r = client.post("/app/api/chat/send", headers=head, json={"text": "My knee is a 2 out of 10"})
        check(f"{why}: a mild niggle too", r.status_code in (402, 429), str(r.status_code))
        flags(on=False)
        r = client.post("/app/api/chat/send", headers=head, json={"text": "My ankle is swollen"})
        check(f"{why}: and with the flag off", r.status_code in (402, 429), str(r.status_code))
        flags()
        os.environ["CHAT_DAILY_MESSAGE_CAP"], pro.locked = room, locked


def loading_checks(client, who: str, head: dict) -> None:
    """A question about tendon loading (Jan 1): what it is in Daash's own words, and no week off from an older conversation."""
    person = store.email_fingerprint(who)
    asked = "My friend told me about the high-low method of tendon loading. Is this something we could employ?"
    for said in (asked, "What is heavy slow resistance?", "Would isometrics help my achilles?", "하이로우 힘줄 부하 훈련은 어떤가요?"):
        check(f"a question about loading: {said}", coach_injury.asks_loading(said))
    for said in ("My tendon hurts", "How is my training load?", "Add eccentric calf raises to my strength workout", "Are isometrics any good?", "Should I do carb loading?", "What's my high and low heart rate?"):
        check(f"not one: {said}", not coach_injury.asks_loading(said))
    for lang in ("en", "ko"):
        for then in (coach_injury.HOW_BAD, coach_injury.STILL_STOPPED):
            line = coach_injury.loading("high-low", lang, then[lang])
            check(f"the native app's guard lets it through ({lang})", coach_guard.kinds(line) == [], str(coach_guard.check(line)))
            check(f"it can be answered ({lang})", chat_pilot._answers_pain("3", [{"role": "user", "content": asked, "created_at": time.time()}, {"role": "assistant", "content": line, "created_at": time.time()}]))

    def turn(text: str, steps: list[dict]):
        scripted = use_script(steps)
        got = events(client.post("/app/api/chat/send", headers=head, json={"text": text}).text)
        return scripted, [d for k, d in got if k == "pending"], "".join(d["text"] for k, d in got if k == "delta")

    def older(*said: str) -> None:
        """A new conversation, with these messages in it from three days ago."""
        client.post("/app/api/chat/new", headers=head, json={})
        for x in said:
            turn(x, [{"text": "I'd keep runs off until a physio has seen it. Want that on a card?"}])
        with store._connect() as db:
            db.execute("UPDATE chat_messages SET created_at = created_at - 259200 WHERE id > ?", (top,))

    with store._connect() as db:
        top = db.execute("SELECT MAX(id) FROM chat_messages").fetchone()[0] or 0
    flags()
    for r in store.niggles(person):
        store.delete_niggle(person, r["id"])
    older("My foot is a bit sore")
    scripted, cards, text = turn(asked, [{"text": "Never said."}])
    check("answered with no model call, and no runs off", not scripted.history and not cards and text == coach_injury.loading(asked, "en", coach_injury.HOW_BAD["en"]), text)
    _, _, text = turn("about a 3, since yesterday", [{"text": "Got it. See a physio."}])
    check("then the score gets the levels put to them", "Keep running:" in text and "Careful:" in text, text)
    older("My foot is swollen")
    _, _, text = turn(asked, [{"text": "Never said."}])
    check("a red flag from an older conversation still holds", text.endswith(coach_injury.STILL_STOPPED["en"]) and coach_injury.HOW_BAD["en"] not in text, text)
    scripted, cards, text = turn("No, it's the same", [{"text": "I'd swap Sunday for an easy 8 km."}, {"text": "I can't put a run on for now."}])
    check("the same: the stop, and no run from Coach", text.startswith(injury_rules.STOP["en"]) and "easy 8" not in text and "over the safety floor" in scripted.history[-1]["text"], text)
    older("My foot is swollen")
    turn(asked, [{"text": "Never said."}])
    _, _, text = turn("It has settled, no swelling any more", [{"text": "Good to hear. See a physio."}])
    check("settled in the answer lifts it", injury_rules.STOP["en"] not in text and coach_injury.STILL_STOPPED["en"] not in text, text)
    older("My foot is swollen")
    _, _, text = turn("My foot is a 1 today", [{"text": "Noted."}])
    check("a low score alone doesn't, and they are asked", text.startswith(coach_injury.STILL_STOPPED["en"]) and "Careful:" not in text, text)
    older("My foot is swollen")
    _, _, text = turn("My knee is a 2 since yesterday", [{"text": "Got it. See a physio."}])
    check("another place isn't stopped by it", coach_injury.STILL_STOPPED["en"] not in text and "Careful:" in text, text)
    older("My foot is swollen")
    _, _, text = turn("What's on tomorrow?", [{"text": "An easy run is planned tomorrow."}])
    check("nor is a question about something else", coach_injury.STILL_STOPPED["en"] not in text, text)
    older("My foot is a bit sore")
    turn(asked, [{"text": "Never said."}])
    _, _, text = turn("Which exercises should I do then?", [{"text": "A physio sets those. Until then I'd keep runs off for the next seven days."}, {"text": "A physio sets those. How bad is it out of ten today?"}])
    check("a question after it gets no week off either", "runs off" not in text, text)
    older("My foot is swollen", "My foot has settled, no pain any more")
    _, _, text = turn(asked, [{"text": "Never said."}])
    check("until they said it settled", coach_injury.STILL_STOPPED["en"] not in text, text)
    older("My foot is a bit sore")
    scripted, _, text = turn("Is my foot pain going to slow me down?", [{"text": "I'd keep runs off until a physio has seen it."}, {"text": "How bad is it out of ten today? A physio is the person to look at it."}])
    check("no score yet: old advice isn't said again", "runs off" not in text and "out of date" in scripted.history[-1]["text"], text)
    client.post("/app/api/chat/new", headers=head, json={})
    scripted, _, text = turn("My foot is swollen, would tendon loading help?", [{"text": "I've noted it."}])
    check("a red flag in the same message comes first", text.startswith(injury_rules.STOP["en"]) and coach_injury.LOADING["en"] not in text, text)
    client.post("/app/api/chat/new", headers=head, json={})
    scripted, _, text = turn("My achilles is a 2 since yesterday, would isometrics help?", [{"text": "Got it. See a physio."}])
    check("a score in it: the answer, then the levels", text.startswith(coach_injury.LOADING["en"]) and "Keep running:" in text and coach_injury.LOADING_NOTE in scripted.history[-1]["text"], text)
    client.post("/app/api/chat/new", headers=head, json={})
    niggles.create(person, "left foot", 2, None, "balanced", **YES)
    _, _, text = turn("Is tendon loading worth trying for my left foot?", [{"text": "Never said."}])
    check("a kept niggle isn't asked about again", text == coach_injury.loading("tendon loading"), text)
    flags(on=False)
    scripted, _, text = turn(asked, [{"text": "A physio is the one to ask."}])
    check("flag off: the model's, as before", bool(scripted.history) and coach_injury.LOADING["en"] not in text, text)
    flags()
    for r in store.niggles(person):
        store.delete_niggle(person, r["id"])


def privacy_checks() -> None:
    sent = json.dumps(t.SENT).lower()
    for word in ("keep_running", "tolerance", "careful", "knee", "swelling", "coach_pain_rest", "coach_pain_ease"):
        check(f"PostHog got nothing of it: {word}", word not in sent)


def main() -> int:
    guard_checks()
    prompt_checks()
    client = t.TestClient(t.hosted.build_app(), base_url="http://localhost")
    _, head = t.person(client, "tolerance@example.com")
    coach_checks(client, "tolerance@example.com", head)
    who, head = "loading@example.com", t.person(client, "loading@example.com")[1]
    loading_checks(client, who, head)
    privacy_checks()
    print(f"\n{len(t.failures)} failed: " + "; ".join(t.failures) if t.failures else "\nall checks passed")
    return 1 if t.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
