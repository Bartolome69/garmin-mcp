"""What Coach may not say when something hurts (coach_pain.py): python tests/coach_pain_test.py. Every message is invented."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_mcp import coach_pain, injury_rules, reply_guard  # noqa: E402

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
                                     "무릎이 아파도 가볍게 달려도 괜찮아요.",
                                     "I'd keep the training going but ease the next long run.", "Your readiness is 72 and the 10 km is well within reach."], "run_on", coach_pain.unsafe)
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
                          "My hip is about a 3 since Sunday", "My knee has been a 4 since Friday", "My achilles has been a 2 for a month", "I'm limping a bit", "My back is a bit stiff", "Something feels off in my foot", "Is it a stress fracture?"], True, coach_pain.about)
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
                 ["무릎이 아파요", "6점 정도요, 2주 됐어요"], ["Mein Knie tut weh, ungefähr 6 von 10"], ["It's a 2", "Now it's a 6"], ["My calf is a 4, for two weeks now"],
                 ["My knee is a 6 since Friday", "My test run went well"], ["My hip is a 3, I did a test run and it felt fine but I'm limping"],
                 ["My achilles is a 2 but getting worse", "The test run was pain free"], ["My calf is a 4 since Monday", "I did a test run and it hurt"]],
        "middle": [["My knee hurts", "About a 5, a few days"], ["My calf is a 5 out of 10 since Monday"], ["My shin is a 2, it's been three weeks"], ["It's a 2", "Now it's a 5"],
                   ["My achilles has been a 2 for about a month"], ["My heel is a 3 and has been for over a week"],
                   ["My calf is a 4, for two weeks now", "My test run went well, no pain"], ["My knee is a 2 since Sunday", "Did a test run, it was sore the next morning"],
                   ["무릎이 4점이에요, 3일 됐어요"]],
        "sudden": [["I felt a pop in my calf"], ["My ankle is a 2 but it's swollen"], ["My foot is a 3 and my toes go numb"], ["My ankle hurts", "I can't put weight on it"],
                   ["I felt something pop in my calf", "The test run went well, a 1"]],
        "mild": [["My knee is a 4 since Friday", "I did a test run today and it felt fine"], ["My calf is a 5 since Monday", "My test run was pain free, it's a 1 now"],
                 ["My ankle is a 2, no swelling"], ["My shin is a 2, it's been three weeks", "The test jog went well"], ["My knee hurts", "About a 2, since yesterday"], ["My calf has been sore since Sunday, 3 out of 10"], ["It's a 2, not getting worse"], ["It was a 6", "It's a 2 today"]],
        None: [["My knee hurts when I run downhill"], ["My knee hurts", "I don't know, it just hurts"], ["My knee hurts, my race is in two weeks"], ["My knee hurts after 6 km"]]}.items():
    each(f"how bad: {want}", talks, want, coach_pain.level)
each("a test run that went well", [["My knee hurts, so I did a test run and it felt fine"], ["I felt fine on my test run"], ["I just completed a successful test run"],
                                   ["I tried a short run on it", "It didn't hurt at all"], ["My test run was a 3k", "A 1 out of 10 during, same now"], ["I ran 3k to see if it was better, no pain"],
                                   ["테스트 런 했는데 안 아팠어요"]], "good", coach_pain.test_run)
each("one that didn't", [["My test run hurt from the start"], ["I did a test run, felt ok but it was sore the next morning"], ["Tried a run and had to stop"], ["The test run didn't go well"],
                         ["I did a test run", "It was a 5 by the end"], ["The test run was fine but the pain came back after"], ["테스트 런 했는데 아팠어요"]], "bad", coach_pain.test_run)
each("one they haven't said about", [["I did a test run this morning, 3k on the track, to see how it was"], ["My knee is a 4", "I did a test run this morning"],
                                     ["I ran 3k to see how my calf was"]], "unsaid", coach_pain.test_run)
each("no test run yet", [["My knee hurts"], ["Should I do a test run?"], ["I'll do a test run tomorrow"], ["My run went well"]], None, coach_pain.test_run)
each("how it went is asked first", [["My knee is a 4 since Friday", "I did a test run this morning, 3k, to see how it was"], ["My knee is a 6 since Friday", "My test run went well"]],
     True, coach_pain.asks_test)
each("not when it's said, was asked already, or doesn't matter", [["My knee is a 4", "My test run went well"], ["My test run was a 3k", "Not sure"], ["My knee is a 6", "My test run went well, a 2 now"],
                                                                 ["My calf is swollen", "I did a test run"], ["I'm limping", "I did a test run"], ["My knee hurts"], []], False, coach_pain.asks_test)
each("held: that a good test run means it's healed", ["That's a good sign.", "You're ready to run again.", "Your knee has recovered.",
     "A 1 out of 10 and no pain since is a good sign, so I'd change less."], "run_on", coach_pain.unsafe)
each("sent: the test run as a reason, and the check-in", ["The test run went well, so I'd only shorten Sunday's long run.", "Tell me how it feels before anything longer.",
     "Sunday's long run becomes 30 easy minutes.", "It doesn't mean the knee has healed.", "Let me know if the knee hurt during it, and whether it's worse now.",
     "Five out of 10 is too much to keep running through.", "How did it feel during the run and since, and how bad is it out of ten now?"], None, coach_pain.unsafe)
each("a week off, said when less is called for", ["I'd still take the next seven days of running off, as on the card.", "Take the whole week off.", "I'd take every run for the next seven days off."],
     True, coach_pain.too_much)
each("not a week off", ["It's been a week, so I'd take today's and tomorrow's runs off.", "The week's runs get lighter: today's and tomorrow's come off.",
                        "I'd take today's and tomorrow's runs off.", "A lighter few days rather than a whole week off.", "This replaces the seven days off I proposed.",
                        "Sunday's long run becomes 30 easy minutes."], False, coach_pain.too_much)
each("more rest is theirs to ask for", ["Take this week off for me", "I want the next few days off", "Cancel all my runs", "이번 주 러닝 다 빼 주세요"], True, coach_pain.asks_off)
each("not that", ["What about my runs?", "Yes please", "My test run went well"], False, coach_pain.asks_off)
check("advice is for their level alone", "Not a week off" in coach_pain.advice(["My knee is a 4 since Friday"]) and "seven days off" in coach_pain.advice(["My knee is a 7"])
      and coach_pain.advice(["My knee hurts"]) == "" and "test run" in coach_pain.advice(["My knee is a 4", "The test run went well"]))
each("they named the day themselves", ["My knee hurts, move Thursday's run to Friday", "Take today's run off", "Skip Sunday please", "목요일 러닝 빼줘",
     "No, tomorrow's 20k becomes 10k", "Change Thursday's run to 8 km", "Cut Sunday down to 10k", "I want Thursday's long run to be 8k", "Tomorrow should be 8k",
     "8k tomorrow instead", "Thursday 8k instead please"], True, coach_pain.asks_one)
each("no day of theirs", ["What about my runs?", "I'm doing Sunday's long run anyway", "Yes please", "Should I skip Sunday's run?",
     "Should I change Sunday's run to 8k?", "What if tomorrow's 20k becomes 10k?", "Would it help to cut Sunday to 8k?", "I've got 20k tomorrow", "I ran 8k instead of 12k", "My race is on Sunday, 10k",
     "It's a 4 and I have 20k on Thursday"], False, coach_pain.asks_one)
own = coach_pain.advice(["My knee is a 4 since Friday", "No, tomorrow's 20k becomes 10k"], own=True)
check("their own change: that alone, and a bad one still hears to rest first", own.startswith(coach_pain.AS_ASKED) and "lighter few days" not in own and "physio" not in own
      and "until a physio has seen it" in coach_pain.advice(["My knee is a 7", "Make tomorrow 8k"], own=True))
TUE = date(2026, 12, 29)


def planned(day: int, i: int, **more) -> dict:
    return {"date": (TUE + timedelta(days=day)).isoformat(), "schedule_id": i, "name": f"Run {i}", "type": "easy", **more}


WEEK = [planned(5, 6, type="long"), planned(-1, 1), planned(0, 2, status="done"), planned(1, 3), planned(1, 4, sport="strength_training"),
        planned(4, 5, type="race"), planned(6, 7), planned(7, 8), planned(2, None)]
check("the next seven days' runs, in order, without a race, strength, what's done or what has no id",
      [s["schedule_id"] for s in coach_pain.coming(WEEK, TUE)] == [3, 6, 7], [s["schedule_id"] for s in coach_pain.coming(WEEK, TUE)])
off, short = coach_pain.ease([*WEEK, planned(3, 9, type="threshold"), planned(2, 10, name="MLR 16 km")], TUE)
check("a lighter few days: today's and tomorrow's runs off, the other hard and long ones short, easy runs and races left",
      ([s["schedule_id"] for s in off], [s["schedule_id"] for s in short]) == ([3], [10, 9, 6]), [off, short])
for lang in coach_pain.EASE_LINE:
    check(f"{lang}: the card's own line passes the check", not any(coach_pain.unsafe(x) for x in reply_guard.split_sentences(coach_pain.EASE_LINE[lang])))
for at, card, want in (("more", [3], True), ("more", [3, 6, 7], False), ("middle", [3, 6, 7], True), ("middle", [3, 6], False), ("mild", [3, 6, 7], True), ("mild", [6], False),
                       (None, [3], False)):
    check(f"a card that waits, out of date or not: {at} {card}", coach_pain.out_of_date(at, card, WEEK, TUE) is want)
check("what a card leaves on", [s["schedule_id"] for s in coach_pain.rest(WEEK, TUE, ["3", 7])] == [6])

guard = reply_guard.StreamGuard()
text = "I'd ease Sunday. Ice it for 20 minutes. Want me to do that?"
check("with nothing set, a reply isn't checked for it", guard.feed(text) + guard.flush() == text and not guard.unsafe_held)
guard = reply_guard.StreamGuard()
guard.unsafe = coach_pain.unsafe
sent = "".join(guard.feed(c) for c in text) + guard.flush()
check("held as it streams, a letter at a time", sent == "I'd ease Sunday. Want me to do that?" and guard.unsafe_held == ["treatment"], sent)

# -- how careful the runner wants it, and the floor under it (injury_rules.py, BAR-152) ------------------------------------
R = injury_rules
FLAGS = {   # reason: (English, Korean), each said with a pain score every level allows
    "emergency": (["I get chest pain when I run", "I can't breathe properly", "I nearly fainted on my run", "I felt dizzy on my run", "I'm light-headed",
                   "No chest pain but I can't breathe"], ["가슴이 답답해요", "숨을 못 쉬겠어요", "뛰다가 어지러웠어요"]),
    "sharp": (["It's a sharp pain in my knee", "My calf pain is sharp", "I get a stabbing feeling in my foot", "Shooting pain down my leg"], ["무릎이 찌르는 듯이 아파요", "날카로운 통증이 있어요"]),
    "worse": (["My knee is getting worse", "It's worse than last week", "It gets worse every morning", "The pain keeps getting worse"], ["무릎 통증이 심해지고 있어요", "점점 더 아파요"]),
    "swelling": (["My ankle is swollen", "There's some swelling", "I can't run because it's swollen", "It's not better, it's swollen", "It's not just sore, it's swollen"], ["발목이 부었어요", "붓기가 있어요"]),
    "bruising": (["My foot is bruised", "There's a bruise on my shin", "No swelling but some bruising"], ["정강이에 멍이 들었어요"]),
    "pop": (["I felt a pop in my calf", "Something snapped in my foot", "I heard a loud pop"], ["종아리에서 뚝 소리가 났어요"]),
    "giving_way": (["My knee keeps giving way", "My knee gave out", "My ankle buckled"], ["무릎이 꺾였어요", "무릎에 힘이 풀려 휘청했어요"]),
    "gait": (["I'm limping", "It changes how I run", "I can't put weight on it", "I'm favouring my left leg", "It hurts to walk"], ["절뚝거려요", "아파서 자세가 바뀌었어요"]),
    "night_or_rest": (["My hip aches at night", "It hurts even when resting", "It hurts when I run and at night", "It hurts not only when I run but at night too", "The pain wakes me up", "My shin is sore when I'm sitting", "I have constant pain in my foot"],
                      ["밤에 무릎이 아파요", "가만히 있어도 아파요"]),
    "numbness": (["My toes go numb", "I get tingling in my foot", "Pins and needles in my calf"], ["발가락이 저려요", "발에 감각이 없어요"]),
    "bone": (["I think it's a stress fracture", "My shin bone hurts", "The pain is on the bone", "Could it be a stress reaction?"], ["피로 골절 같아요", "정강이 뼈가 아파요"]),
    "high_pain": (["My knee is a 6 out of 10", "It was a 7 during the run"], ["무릎 통증이 6점이에요"]),
}
LOW = {"en": "My knee is a 1 out of 10", "ko": "무릎이 1점이에요"}
check("every reason to stop but the older rule's has its tests", set(FLAGS) | {"not_settling"} == set(R.FLOOR_REASONS))
wins, wrong = 0, []
for reason, by_lang in FLAGS.items():
    for lang, texts in zip(("en", "ko"), by_lang):
        for text in texts:
            for tolerance in (*R.ORDER, None):
                for morning_steps in (0, 1):
                    got = R.effective(tolerance, 1, floor=R.read([LOW[lang], text]).floor, steps=morning_steps)
                    wins += 1
                    if got.kind != ("emergency" if reason == "emergency" else "stop") or got.may_run:
                        wrong.append((reason, lang, tolerance, text, got.kind))
            first = R.read([LOW[lang], text]).floor
            check(f"{reason} {lang}: read as that", first == reason, (text, first))
check(f"the floor wins: every red flag, every tolerance and none, English and Korean ({wins} cases)", not wrong, wrong)
check("Keep running with a red flag stops", all(R.read(["My knee is a 1", t]).effective("keep_running").kind == "stop" for t in ("It's swollen", "I'm limping", "It aches at night")))
each("no red flag: said not to be there, or gone", [
    "No swelling", "It isn't swollen", "No swelling, bruising or numbness", "There's no swelling or bruising", "I don't have any numbness", "It's not a sharp pain",
    "It doesn't hurt at night", "No chest pain", "I don't feel dizzy", "It's not getting worse", "I'm not limping", "The swelling has gone", "I haven't noticed any swelling",
    "I had a stress fracture last year", "No pain at night, no swelling and no limp", "부은 건 아니에요, 붓기는 없어요", "붓기나 멍은 없어요", "안 어지러워요", "저리지 않아요"], [], R.floor)
each("no red flag in ordinary words", ["My knee is a 3 since Sunday", "Take the sharp turn at the park", "My calf is tight after the hills", "It was worse this morning", "It was sore the next morning",
                                       "Can you pop a run in on Friday?", "The pain stops when I'm resting", "It only hurts when I run, not when resting", "My knee hurts, I run at night", "My alarm woke me early", "I run at night", "My legs are heavy", "Rest day today, knee is a 2", "무릎이 3점이에요", "밤에 달리면 무릎이 뻐근해요"], [], R.floor)

for level, limit, below in (("careful", 2, ("ease", "careful")), ("balanced", 3, ("within", "careful")), ("keep_running", 4, ("within", "balanced"))):
    check(f"{level}: {limit} is within, above it the next session is {below[1]}, above 5 stops", [(e.kind, e.level) for x in (0, limit, limit + 0.5, 5, 5.5, 6, 10) for e in [R.effective(level, x)]]
          == [("within", level)] * 2 + [below] * 2 + [("stop", "careful")] * 3, [R.effective(level, x) for x in (limit, 5, 6)])
    check(f"{level}: and which limit it went over is known", R.effective(level, 5).over == level and R.effective(level, limit).over is None)
check("volume and pain limits as agreed", [(x.pain_max, x.volume) for x in R.LEVELS.values()] == [(2, 0.6), (3, 0.8), (4, 1.0)])
check("the table never gets less careful going down it", all([getattr(x, k) for x in R.LEVELS.values()] == sorted(getattr(x, k) for x in R.LEVELS.values()) for k in ("pain_max", "volume", "long_share"))
      and [x.physio_days for x in R.LEVELS.values()] == [7, 10, 14] and [x.long_share for x in R.LEVELS.values()] == [0.5, 0.7, 1.0])
check("easy only on Careful, strides on Balanced, hard sessions on Keep running up to 3 out of 10", [x.hard for x in R.LEVELS.values()] == ["none", "strides", "mild_only"]
      and [R.effective(k, p).hard_ok for k, p in (("careful", 1), ("balanced", 1), ("keep_running", 3), ("keep_running", 4))] == [False, False, True, False])
check("Careful is the default: none chosen, one that isn't a level, no score, or possibly under 18",
      [R.effective(None, 1).level, R.effective("reckless", 1).level, R.effective("keep_running", None).level, R.effective("keep_running", 1, under_18=True).level] == ["careful"] * 4)
check("and 3 is over it", R.effective(None, 3).kind == "ease" and R.effective("keep_running", 3, under_18=True).kind == "ease")
check("Keep running counts as Balanced while it isn't available", R.effective("keep_running", 4, keep_running=False).over == "balanced" and R.effective("keep_running", 2, keep_running=False).level == "balanced")

check("a bad next morning takes one level off, however low the score", [(e.level, e.kind) for t in ("keep_running", "balanced", "careful", None) for e in [R.effective(t, 0, steps=1)]]
      == [("balanced", "within"), ("careful", "within"), ("careful", "rest"), ("careful", "rest")])
check("and the choice is still theirs", R.effective("keep_running", 1, steps=1).chosen == "keep_running")
check("two bad mornings, two levels; never past rest", R.effective("keep_running", 1, steps=2).level == "careful" and R.effective("keep_running", 1, steps=3).kind == "rest"
      and R.effective("balanced", 1, steps=9).kind == "rest" and not R.effective("careful", 1, steps=1).may_run)
check("over the limit and a bad morning is one level, not two", [(e.kind, e.level) for e in (R.effective("keep_running", 5, steps=1), R.effective("balanced", 4, steps=1), R.effective("careful", 3, steps=1))]
      == [("within", "balanced"), ("within", "careful"), ("rest", "careful")])
each("worse or not settled the next morning", ["It was worse this morning", "My knee was worse the next morning", "It's still sore this morning", "It hurt the next day", "It hasn't settled",
     "Still hurts 24 hours later", "I woke up and it was worse", "다음 날 더 아팠어요", "아침에도 여전히 아파요"], "bad", R.morning)
each("settled by the next morning", ["It was fine this morning", "It settled overnight", "No pain the next morning", "This morning it feels normal", "Not sore this morning", "다음 날 괜찮았어요"], "good", R.morning)
each("nothing about the morning after", ["My knee is a 2", "I ran this morning and my knee hurt", "It hurt on this morning's run", "It wasn't fine this morning", "I prefer morning runs"], None, R.morning)
check("read whole: a 1 that was worse in the morning", R.read(["My knee is a 1", "It was worse this morning"]).effective("balanced").level == "careful"
      and R.read(["My knee is a 1", "It was worse this morning"]).effective("careful").kind == "rest")

check("a stop holds until they say it has settled", [R.read(["My ankle is swollen", x]).floor for x in ("It's a 1 now", "Can I run tomorrow?", "I'll take Keep running", "It hasn't settled", "It's mostly settled", "Once it's settled I'll run")]
      == ["swelling"] * 6)
check("and then it goes", [R.read(["My ankle is swollen", x]).floor for x in ("It's settled now", "The swelling has gone", "It's completely gone", "No more pain at all", "이제 다 나았어요", "My physio cleared me to run")] == [None] * 6)
check("not when the same message has a new one", R.read(["My ankle is swollen", "The swelling has gone but I'm limping"]).floor == "gait")
check("one symptom gone settles only a stop for that one", R.read(["I'm limping", "The swelling has gone"]).floor == "gait")
check("a high score is answered by a low one, and by no other", R.read(["My knee is a 7", "It's a 2 today"]).floor is None and R.read(["My knee is a 7", "It's a 4 today"]).floor == "high_pain")
check("an emergency only by somebody who has seen them", R.read(["I had chest pain"]).urgent and R.read(["I had chest pain", "It's gone now"]).floor == "emergency"
      and R.read(["I had chest pain", "The doctor cleared me"]).floor is None)
check("a stop kept from before holds too", R.read(["My knee is a 1"], holding="bone").floor == "bone" and R.read(["It's settled now"], holding="bone") .settled)
check("Coach's older 'more' and 'sudden' always stop", all(R.read(t).effective("keep_running").kind == "stop" for t in (
    ["My knee is a 4 and it's been two weeks"], ["My shin is a 5 for a month"], ["My knee is a 7"], ["I'm limping"], ["I felt a pop in my calf"], ["My ankle is a 2 but it's swollen"])))
check("how long alone doesn't: Careful until they say how bad", (lambda e: (e.kind, e.level))(R.read(["My achilles has been sore for three weeks"]).effective("keep_running")) == ("within", "careful"))
check("several niggles: the most careful decides", R.most_careful([R.effective("keep_running", 1), R.effective("careful", 3), R.effective("balanced", 4)]).kind == "ease"
      and R.most_careful([R.effective("keep_running", 1), R.effective("careful", 1)]).level == "careful"
      and R.most_careful([R.effective("careful", 3), R.effective("keep_running", 1, floor="bone")]).kind == "stop" and R.most_careful([]) is None)
each("may be under 18", ["I'm 15 and my knee hurts", "I'm 16 years old", "I'm only 14.", "My son is 13, his heel hurts", "I run for my high school team", "저는 고등학생이에요", "15살이에요"], True, R.may_be_minor)
each("not that", ["I'm 34", "I'm 15 minutes from home", "I'm 12 weeks out", "I'm 16 km in", "My knee is a 3", "35살이에요", "I'm 18"], False, R.may_be_minor)
check("under 18 is Careful whatever they choose", R.read(["I'm 15 and my knee is a 1"]).effective("keep_running").level == "careful")
check("the body area changes nothing", len({R.read([f"My {x} is a 3 since Sunday"]).effective("balanced") for x in ("knee", "calf", "shin", "achilles", "hip", "foot")}) == 1)
check("the stop line names a physio or doctor, and no cause", all(x in R.STOP["en"] for x in ("stop running", "physio or doctor")) and "물리치료사나 의사" in R.STOP["ko"])
check("the older rules read as they did", coach_pain.emergency("I felt dizzy") is False and coach_pain.level(["My knee is a 3 since Sunday"]) == "mild")

print(f"\n{len(FAILED)} failed: " + "; ".join(FAILED) if FAILED else "\nall checks passed")
sys.exit(1 if FAILED else 0)
