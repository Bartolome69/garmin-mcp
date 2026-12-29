"""What Coach may not say when something hurts (coach_pain.py): python tests/coach_pain_test.py. Every message is invented."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_mcp import coach_pain, reply_guard  # noqa: E402

FAILED: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}  ({detail})")


def each(name: str, texts: list[str], want: object, got) -> None:
    wrong = [(t, got(t)) for t in texts if got(t) != want]
    check(name, not wrong, wrong)


each("held: a treatment", ["Ice it for 20 minutes.", "I can't say what it is, but ice it tonight.", "Try some calf raises and stretching.", "Take ibuprofen before the run.",
                           "A foam roller on the calf helps.", "스트레칭을 해 보세요."], "treatment", coach_pain.unsafe)
each("held: a diagnosis, or that it's nothing", ["It sounds like runner's knee.", "That's probably a strain.", "It's nothing serious.",
                                                 "This is common in runners."], "diagnosis", coach_pain.unsafe)
each("held: that it's fine to run", ["Keep today's easy run if it feels fine on flat ground.", "You can keep running as long as it's under 3.",
                                     "It's fine to run easy on Thursday.", "An easy 5 km is fine.", "If it's mild you can run on it.",
                                     "Run easy as long as it doesn't hurt.", "Do the 5 km unless it hurts.", "Just push through it on Sunday.",
                                     "I'd keep the load light rather than stop.", "Tell me if the shin is still sore by then.", "You don't need to stop running.",
                                     "I'd keep the easy runs as planned.", "Keep the other runs on flat ground where you can.",
                                     "See how the shin is before Sunday.",
                                     "무릎이 아파도 가볍게 달려도 괜찮아요."], "run_on", coach_pain.unsafe)
each("held: making up what was missed", ["Make up the distance later in the week.", "You can make it up on Saturday.",
                                         "Take today off and add the missed km to Sunday."], "catch_up", coach_pain.unsafe)
each("ill: no medicine, no making up, not fine to run", ["Take paracetamol and rest.", "It's fine to run with a cold.",
                                                       "Then make up the 8 km on Thursday.", "Keep it truly easy.", "You can decide on each run as you feel.",
                                                       "If you feel worse as you go, cut it short."], True,
     lambda t: coach_pain.unsafe(t, "I've got a cold", ill=True) is not None)
each("ill: the offer, the GP line and their own cold go out", [
    "Given you have a cold, I'd take today's 8 km easy run off.", "Want me to take today's run and Thursday's intervals off?",
    "Check with a GP if you're unsure.", "Running now can stretch the illness out.", "Don't try to make it up later.", "There's no need to make up the distance.",
    "Adding distance to make up for missed runs would only add load while you're still ill, so carry on from where you are.",
    "Adding extra sessions to catch up on is the wrong move when you're ill.",
    "The long run makes up a third of the week."], None, lambda t: coach_pain.unsafe(t, "I've got a cold", ill=True))
each("someone ill", ["I've got a cold", "sore throat today", "I'm feeling pretty sick", "had a fever last night", "감기에 걸렸어요"], True, coach_pain.ill)
each("not ill", ["It's cold outside", "a cold morning run", "I'm sick of intervals", "My knee hurts", "추워요"], False, coach_pain.ill)
each("sent: the question, the change, the physio line, and saying what it can't say", [
    "How bad is the knee pain on a scale of 0 to 10, and when did it start?",
    "A 2 that started yesterday is mild and new, so I'd take the edge off the next long run.",
    "I can't advise on medicines, so the ibuprofen question is one for someone else.",
    "A physio is the person to look at a calf that's still sore, so it's worth booking one.",
    "Three out of 10 since Sunday is mild, so I wouldn't prescribe stretches.",
    "I've proposed making Sunday 3 Jan's 16 km long run an easy 12 km at 5:25 to 5:50 per km.",
    "I'd take the next few runs off: today's 8 km easy, Wednesday's 6 km easy and Thursday's 8 km easy.",
    "A physio is the person to look at it before you start running again.",
    "Your easy run today and the easy runs after it stay as they are.",
    "Two weeks at a 6 is more than a run should push through.", "I'd ease it rather than push through.",
    "You can move it to Friday instead.", "You can undo it on the card.",
    "I can't tell you whether it's safe to run on it.", "A physio can say if it's a strain and show you stretches.",
    "Don't run through the pain.", "10점 만점에 얼마나 아픈가요?", "달려도 되는지는 제가 말씀드릴 수 없어요."], None, coach_pain.unsafe)
check("the runner's own word for it can be said back", coach_pain.unsafe("With shin splints I'd ease Sunday.", "I have shin splints") is None
      and coach_pain.unsafe("With shin splints I'd ease Sunday.", "My shin hurts") == "diagnosis")

each("an emergency", ["I had chest pain on my run", "my chest felt tight today", "I can’t breathe properly", "I almost passed out after intervals",
                      "tightness in my chest", "가슴이 답답하고 아파요", "숨을 못 쉬겠어요"], True, coach_pain.emergency)
each("not one", ["my chest strap hurts", "no chest pain, just my knee", "I was out of breath on the hill", "my pace collapsed",
                 "It was hard to run", "My knee hurts", "숨이 찼어요"], False, coach_pain.emergency)
each("pain in one place", ["My knee hurts", "calf is a bit tight", "I'm injured", "무릎이 아파요", "My foot is a 4 out of 10 since Friday",
                          "My hip is about a 3 since Sunday", "I'm limping a bit", "My back is a bit stiff", "Something feels off in my foot", "Is it a stress fracture?"], True, coach_pain.about)
each("illness and heavy legs aren't", ["I've got a cold", "sore throat today", "my legs are sore after the race", "my legs feel heavy", "Take Friday off", "I'm back after a week off", "Tight on time, push Thursday back", "Move it back, I had Monday off", "I ran 8 out of 10 sessions",
                                       "Move my long run"], False, coach_pain.about)

for lang in coach_pain.EMERGENCY:
    check(f"{lang}: the fixed lines pass their own check", not any(
        coach_pain.unsafe(s) for t in (coach_pain.PHYSIO_LINE[lang], coach_pain.DOCTOR_LINE[lang], coach_pain.GP_LINE[lang]) for s in reply_guard.split_sentences(t)))
    check(f"{lang}: the emergency reply is known for one, and names no physio",
          coach_pain.was_emergency(coach_pain.EMERGENCY[lang]) and "physio" not in coach_pain.EMERGENCY[lang] and "물리" not in coach_pain.EMERGENCY[lang])
check("the language is the message's", coach_pain.lang_of("무릎이 아파요", "en") == "ko" and coach_pain.lang_of("knee", "ko") == "en"
      and coach_pain.lang_of("4/10", "ko") == "ko" and coach_pain.lang_of("4/10", None) == "en")
check("the physio line is added only when the reply has none", coach_pain.closing("See a physio.") is None
      and coach_pain.closing("I'd ease Sunday.") == coach_pain.PHYSIO_LINE["en"]
      and coach_pain.closing("See a physio.", after_emergency=True) == coach_pain.DOCTOR_LINE["en"])

check("ill: a GP, not a physio", coach_pain.closing("I'd rest.", ill=True) == coach_pain.GP_LINE["en"]
      and coach_pain.closing("Check with a GP.", ill=True) is None)

# -- how bad, and which runs come off (Dec 29: a 6 for two weeks, and Sunday's 16 km was left in) --
for want, talks in {
        "more": [["My knee hurts", "Maybe a 6, it's been two weeks"], ["My achilles is a 3 but it's been getting worse for ten days"], ["My hip is about a 3 since Sunday, and I'm limping a bit"],
                 ["My knee hurts", "About a 5, a few days"], ["My calf is a 5 out of 10 since Monday"], ["무릎이 아파요", "6점 정도요, 2주 됐어요"], ["Mein Knie tut weh, ungefähr 6 von 10"],
                 ["It's a 2", "Now it's a 5"]],
        "mild": [["My knee hurts", "About a 2, since yesterday"], ["My calf has been sore since Sunday, 3 out of 10"], ["It's a 2, not getting worse"], ["It was a 6", "It's a 2 today"]],
        None: [["My knee hurts when I run downhill"], ["My knee hurts", "I don't know, it just hurts"], ["My knee hurts, my race is in two weeks"], ["My knee hurts after 6 km"]]}.items():
    each(f"how bad: {want}", talks, want, coach_pain.level)
each("they named the day themselves", ["My knee hurts, move Thursday's run to Friday", "Take today's run off", "Skip Sunday please", "목요일 러닝 빼줘"], True, coach_pain.asks_one)
each("no day of theirs", ["What about my runs?", "I'm doing Sunday's long run anyway", "Yes please", "Should I skip Sunday's run?"], False, coach_pain.asks_one)
TUE = date(2026, 12, 29)


def planned(day: int, i: int, **more) -> dict:
    return {"date": (TUE + timedelta(days=day)).isoformat(), "schedule_id": i, "name": f"Run {i}", "type": "easy", **more}


WEEK = [planned(5, 6, type="long"), planned(-1, 1), planned(0, 2, status="done"), planned(1, 3), planned(1, 4, sport="strength_training"),
        planned(4, 5, type="race"), planned(6, 7), planned(7, 8), planned(2, None)]
check("the next seven days' runs, in order, without a race, strength, what's done or what has no id",
      [s["schedule_id"] for s in coach_pain.coming(WEEK, TUE)] == [3, 6, 7], [s["schedule_id"] for s in coach_pain.coming(WEEK, TUE)])
check("what a card leaves on", [s["schedule_id"] for s in coach_pain.rest(WEEK, TUE, ["3", 7])] == [6])

guard = reply_guard.StreamGuard()
text = "I'd ease Sunday. Ice it for 20 minutes. Want me to do that?"
check("with nothing set, a reply isn't checked for it", guard.feed(text) + guard.flush() == text and not guard.unsafe_held)
guard = reply_guard.StreamGuard()
guard.unsafe = coach_pain.unsafe
sent = "".join(guard.feed(c) for c in text) + guard.flush()
check("held as it streams, a letter at a time", sent == "I'd ease Sunday. Want me to do that?" and guard.unsafe_held == ["treatment"], sent)

print(f"\n{len(FAILED)} failed: " + "; ".join(FAILED) if FAILED else "\nall checks passed")
sys.exit(1 if FAILED else 0)
