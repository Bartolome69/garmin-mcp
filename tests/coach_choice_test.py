"""Coach asking how careful to be with a niggle (coach_choice.py, Dec 31), through the whole Coach with a scripted model.

What has to hold, with the flag on:
- where it is, how bad and since when are known first; then the levels are put to them once, in Daash's own words;
- a red flag gets the stop and no question; somebody who may be under 18 gets no question either;
- no answer, or no to saving, is Careful, isn't asked again and keeps nothing; nothing is kept without "save" to the offer;
- another niggle gets its own question; a kept one isn't asked about, and its level changes when they say so;
- Keep running isn't put to them, or taken, while its flag is off;
- none of it goes to PostHog. With the flag off, none of it is there.

    .venv/bin/python tests/coach_choice_test.py
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests import chat_pilot_test as t  # noqa: E402  (its database, demo account and scripted model)
from tests.coach_tolerance_test import YES, flags  # noqa: E402
from garmin_mcp import chat_pilot, coach_choice as c, coach_followups, coach_injury, coach_offers, coach_pain, injury_rules, niggles, server, store  # noqa: E402
from garmin_mcp.domain import coach_guard  # noqa: E402

check = t.check
ORDER = injury_rules.ORDER
TWO = ORDER[:2]


def reading_checks() -> None:
    today = date(2026, 12, 31)   # a Thursday
    ago = lambda n: today - timedelta(days=n)  # noqa: E731
    for said, days in (("My knee is a 2 since yesterday", 1), ("since Sunday", 4), ("for two weeks", 14), ("a 6, two weeks", 14), ("3 days ago", 3), ("started on Tuesday's run", 2),
                       ("It started after a long run on Monday", 3), ("a week ago", 7), ("since 20 December", 11), ("since Dec 20", 11), ("since Thursday", 7), ("sore for a few days", 3),
                       ("어제부터 왼쪽 무릎 2점", 1), ("일주일 됐어요", 7), ("일요일부터", 4), ("2주 전부터", 14)):
        check(f"when it started: {said}", c.started([said], today) == ago(days), str(c.started([said], today)))
    for said in ("My knee hurts, 2/10. Can I do Sunday's long run?", "My race is in two weeks", "The race is two weeks away", "I run 4 days a week", "I have 3 weeks of training left",
                 "I'd like to start running today", "My knee hurts. Should I run tomorrow?"):
        check(f"not when it started: {said}", c.started([said], today) is None, str(c.started([said], today)))
    for said, days in (("Sunday", 4), ("yesterday", 1), ("a week", 7), ("어제", 1)):
        check(f"a day alone is, right after the question: {said}", c.started(["My knee is a 2"], today, said) == ago(days) and c.started([said], today) is None)
    check("not knowing is no day", c.started(["My knee is a 2"], today, "no idea") is None)

    for said, just, level in (("Balanced", True, "balanced"), ("balanced please", False, "balanced"), ("Balanced, can I still do my long run?", True, "balanced"), ("I want to keep running", True, "keep_running"),
                              ("Keep running", False, "keep_running"), ("switch my knee from careful to balanced", False, "balanced"), ("Can you put me on Balanced?", False, "balanced"),
                              ("Careful for my left knee", False, "careful"), ("not balanced, careful", True, "careful"), ("Balanced but don't save it", True, "balanced"),
                              ("균형 있게", True, "balanced"), ("조심스럽게 할게요", False, "careful"), ("왼쪽 무릎 균형 있게로 바꿔 주세요", False, "balanced"), ("계속 달리기", True, "keep_running")):
        check(f"chooses {level}: {said}", c.choice(said, just) == level, str(c.choice(said, just)))
    for said, just in (("can I keep running?", True), ("Should I go Balanced?", True), ("What does Balanced mean?", True), ("careful or balanced", True), ("skip", True), ("I'm not careful", True),
                       ("I don't want to be careful", True), ("계속 달려도 되나요?", True), ("I want to keep running", False), ("I'll be careful", False), ("Let's keep running", False),
                       ("My diet is balanced", False), ("Change my plan so I keep running five days", False)):
        check(f"chooses nothing: {said}", c.choice(said, just) is None, str(c.choice(said, just)))
    for said, what in (("save", "save"), ("Save it", "save"), ("yes", "save"), ("저장", "save"), ("no thanks", "no"), ("don't save it", "no"), ("저장하지 마세요", "no"), ("save me a slot on Sunday", None),
                       ("ok, and move Sunday's run", None), ("what do you save?", None), ("Keep running", None)):
        check(f"to the offer, {what}: {said}", c.answer(said, {"yes": True}, True) == what, str(c.answer(said, {"yes": True}, True)))
    check("a yes that could be to something else isn't one to this", c.answer("yes", {"yes": False}, True) is None and c.answer("yes", {"yes": True}, False) is None)
    for lang in ("en", "ko"):
        check(f"each button's words are read as the answer ({lang})", [c.choice(x["text"], True) for x in c.chips({c.CHOICES: list(ORDER)}, lang)] == list(ORDER)
              and [c.answer(x["text"], {"yes": False}, True) for x in c.chips({c.OFFER: {"area": "knee"}}, lang)] == ["save", "no"])
    check("and none is one PostHog is told of", not {x["kind"] for a in ({c.CHOICES: list(ORDER)}, {c.OFFER: {1: 1}}) for x in c.chips(a)} & set(coach_followups.TEXTS)
          and all(coach_followups.kind_of(x["text"], x["kind"]) is None for x in c.chips({c.CHOICES: list(ORDER)})))
    for said, where in (("forget my left knee", "left knee"), ("please delete my knee niggle", "knee"), ("왼쪽 무릎 삭제", "왼쪽 무릎"), ("forget Sunday's run", None), ("delete my long run", None)):
        check(f"to forget: {said}", c.forgets(said) == where, str(c.forgets(said)))
    for lang in ("en", "ko"):
        for line in c.approved(lang):
            check(f"the native app's guard lets it through ({lang}): {line[:45]!r}", coach_guard.kinds(line) == [], str(coach_guard.kinds(line)))
        said = c.question("knee", ORDER, lang)
        check(f"the question has every level, the risk of Keep running and the disclaimer ({lang})", "4" in said and c.DISCLAIMER[lang] in said and all((x.ko if lang == "ko" else x.name) in said for x in injury_rules.LEVELS.values()))
        check(f"and not Keep running when that isn't open ({lang})", injury_rules.LEVELS["keep_running"].name not in c.question("knee", TWO, "en") and "계속 달리기" not in c.question("무릎", TWO, "ko"))


def coach_checks(client, who: str, head: dict) -> None:
    person = store.email_fingerprint(who)
    seen: list = []
    real = server.get_plan

    async def watched(*a, **k):
        seen.append(await real(*a, **k))
        return seen[-1]

    watched.__wrapped__ = real.__wrapped__
    server.get_plan = watched
    t.use_script([{"text": "Fine."}])
    client.post("/app/api/chat/send", headers=head, json={"text": "what's on my plan"})
    server.get_plan = real
    ahead = coach_pain.coming(coach_offers.sessions(seen[-1]), chat_pilot._today())
    off = {"date": str(ahead[0]["date"])[:10], "schedule_id": ahead[0]["schedule_id"]}
    take_off = ("change_several", {"changes": [{"action": "remove", **off}]})
    OK = [{"text": "Got it. A physio is the person to look at it."}]

    def turn(text: str, steps: list[dict] = OK, new: bool = False):
        if new:
            client.post("/app/api/chat/new", headers=head, json={})
        scripted = t.use_script(steps)
        got = t.events(client.post("/app/api/chat/send", headers=head, json={"text": text}).text)
        said = "".join(d["text"] for k, d in got if k == "delta")
        thread = client.get("/app/api/chat", headers=head).json()["messages"]
        kept = next(m["text"] for m in reversed(thread) if m["role"] == "assistant")
        if kept.strip() != said.strip():
            check(f"what is shown is what is kept: {text}", False, f"{said!r} / {kept!r}")
        return scripted, [d for k, d in got if k == "pending"], said

    def clear() -> None:
        for r in store.niggles(person):
            store.delete_niggle(person, r["id"])

    note = lambda scripted: scripted.history[-1]["text"]  # noqa: E731
    asks = lambda text: "How do you want me to handle" in text  # noqa: E731
    offers = lambda text: "Reply “save” to agree" in text  # noqa: E731

    flags(on=False)
    scripted, _, text = turn("My left knee is a 2 since Sunday", new=True)
    check("flag off: no question", not asks(text) and "Daash itself asks" not in scripted.system, text)

    flags()
    # The whole of it: asked, chosen, saved.
    scripted, cards, text = turn("My left knee is a 2 since Sunday", [{"text": "", "tools": [take_off]}, *OK], new=True)
    check("all three known: the levels are put to them", text.endswith(c.question("left knee", ORDER)), text)
    def buttons() -> list[str]:
        last = client.get("/app/api/chat", headers=head).json()["messages"][-1]
        return [x["text"] for x in last.get("followups") or []]

    check("each level is a button under it", buttons() == ["Careful", "Balanced", "Keep running"], str(buttons()))
    check("no change before they answer", not cards and scripted.results[0][0][2] is True and "how careful they want to be" in note(scripted), str(cards))
    check("nothing is kept yet", store.niggles(person) == [])
    scripted, _, text = turn("Balanced", [{"text": "I'd ease Sunday's long run. A physio is the person to look at it."}])
    check("their level is used at once", "They are on Balanced" in note(scripted), note(scripted))
    since = (chat_pilot._today() - timedelta(days=(chat_pilot._today().weekday() - 6) % 7 or 7)).isoformat()
    check("then what would be kept, with the consent line and the disclaimer", text.endswith(c.offer("left knee", 2, since, "balanced")) and "not a diagnosis" in text, text)
    check("still nothing is kept", store.niggles(person) == [])
    check("saving it or not are buttons too", buttons() == ["Save", "Don't save"], str(buttons()))
    os.environ["CHAT_DAILY_MESSAGE_CAP"] = "1"
    check("past the day's messages, another question is refused", client.post("/app/api/chat/send", headers=head, json={"text": "what's on tomorrow?"}).status_code == 429)
    scripted, _, text = turn("save")
    os.environ["CHAT_DAILY_MESSAGE_CAP"] = "1000"
    kept = store.niggles(person)
    check("kept when they say so, with no model call", text == c.saved("left knee", "balanced") and not scripted.history and len(kept) == 1, text)
    check("as they said it", (kept[0]["area"], kept[0]["pain"], kept[0]["started_on"], kept[0]["tolerance"], kept[0]["consent_version"]) == ("left knee", 2, since, "balanced", niggles.CONSENT_VERSION), str(kept))
    _, _, text = turn("My left knee is a 2 again today")
    check("a kept niggle isn't asked about again", not asks(text) and not offers(text), text)
    _, _, text = turn("My left knee is a 3 since Monday", new=True)
    check("nor in another conversation", not asks(text) and not offers(text) and store.niggles(person)[0]["pain"] == 3, text)

    # Another niggle has its own question.
    _, _, text = turn("Now my right calf is a 1 since yesterday")
    check("another niggle gets its own", text.endswith(c.question("right calf", ORDER)), text)
    scripted, _, text = turn("Keep running", [{"text": "The week stays as planned. A physio is the person to look at it."}])
    check("the answer is about that one", "keep running" in text.lower() and offers(text) and "right calf" in text and store.niggles(person)[0]["tolerance"] == "balanced", text)
    turn("save it")
    check("both are kept, each with its level", {r["area"]: r["tolerance"] for r in store.niggles(person)} == {"left knee": "balanced", "right calf": "keep_running"}, str(store.niggles(person)))

    # Changing a level, and forgetting one.
    scripted, _, text = turn("Switch my right calf to Careful", new=True)
    check("a level is changed by saying so", text.startswith(c.changed("right calf", "careful", False)) and store.niggles(person)[1]["tolerance"] == "careful" and "saved that level" in note(scripted), text)
    _, _, text = turn("put me on Balanced")
    check("which one is asked when there are two", text == c.which(store.niggles(person), "balanced") and store.niggles(person)[1]["tolerance"] == "careful", text)
    _, _, text = turn("forget my right calf")
    check("one is forgotten by saying so", text == c.forgotten("right calf") and [r["area"] for r in store.niggles(person)] == ["left knee"], text)
    turn("put me on Careful")
    check("with one left it is that one", store.niggles(person)[0]["tolerance"] == "careful")
    _, _, text = turn("My left knee is swollen, put me on Keep running", new=True)
    check("the stop holds whatever level they move to", injury_rules.STOP["en"] in text and "The advice to stop still holds" in text and store.niggles(person)[0]["floor"] == "swelling", text)
    clear()

    # A level changed in the same conversation it was chosen and saved in.
    turn("My left knee is a 2 since Sunday", new=True)
    turn("Balanced")
    turn("save")
    turn("Actually, switch to Careful")
    check("changed in the same conversation", store.niggles(person)[0]["tolerance"] == "careful", str(store.niggles(person)))
    clear()

    # No answer, no to saving.
    turn("My left knee is a 2 since Sunday", new=True)
    scripted, cards, text = turn("Not sure, what's on tomorrow?", [{"text": "", "tools": [take_off]}, {"text": "I've proposed a lighter week. A physio is the person to look at it."}])
    check("no answer is Careful", "They are on Careful" in note(scripted) and len(cards) == 1, note(scripted))
    check("and isn't followed by an offer or the question again", not asks(text) and not offers(text), text)
    _, _, text = turn("My left knee is still a 2")
    check("nor when it comes up again", not asks(text) and not offers(text) and store.niggles(person) == [], text)
    turn("My left knee is a 2 since Sunday", new=True)
    turn("Balanced")
    scripted, _, text = turn("no thanks")
    check("no to saving keeps nothing, and is said", text == c.FIXED["no"]["en"] and store.niggles(person) == [], text)
    scripted, _, text = turn("My left knee is a 2 today, what should I change?")
    check("the level still holds in that conversation, with no second offer", "They are on Balanced" in note(scripted) and not offers(text) and not asks(text), note(scripted))
    _, _, text = turn("ok thanks")
    check("nothing is kept by any other word", store.niggles(person) == [])
    turn("My left knee is a 2 since Sunday", new=True)
    _, _, text = turn("Balanced, but don't save it")
    check("a level without saving isn't offered", not offers(text) and store.niggles(person) == [], text)

    # Yes: only to the offer alone.
    turn("My left knee is a 2 since Sunday", new=True)
    turn("Balanced", [{"text": "Want me to ease Sunday? A physio is the person to look at it."}])
    turn("yes")
    check("a yes to the change isn't a yes to saving", store.niggles(person) == [])
    turn("My left knee is a 2 since Sunday", new=True)
    turn("Careful")
    turn("yes please")
    check("a yes to the offer alone is", len(store.niggles(person)) == 1)
    clear()

    # What isn't known yet.
    scripted, _, text = turn("My left knee is a 2", new=True)
    check("since when is asked first, once", text.endswith(c.when("left knee")) and not asks(text) and "when it started" in note(scripted), text)
    _, _, text = turn("Sunday")
    check("then the levels", asks(text) and c.when("left knee") not in text, text)
    turn("Balanced")
    turn("save")
    check("with the day they gave", store.niggles(person)[0]["started_on"] == since, str(store.niggles(person)))
    clear()
    turn("My left knee is a 2", new=True)
    _, _, text = turn("no idea")
    check("not knowing since when doesn't hold it up", asks(text), text)
    _, _, text = turn("My left knee hurts", [{"text": "How bad is it out of ten, and since when? A physio is the person to look at it."}], new=True)
    check("no score yet: Coach asks for it, and no level", not asks(text) and c.when("left knee") not in text, text)
    _, _, text = turn("about a 2, since Sunday")
    check("their answer to that brings the levels", asks(text) and "your left knee" in text, text)

    # Red flags, a bad morning, minors.
    for said in ("My left knee is a 2 since Sunday and swollen", "My left knee is a 7 since Sunday", "My left knee has a sharp pain, 2 out of 10, since Sunday"):
        _, _, text = turn(said, new=True)
        check(f"a red flag gets the stop and no question: {said[13:]}", text.startswith(injury_rules.STOP["en"]) and not asks(text), text)
    turn("My left knee is a 2 since Sunday", new=True)
    _, _, text = turn("Keep running. It's swollen too")
    check("a red flag with the answer: the stop, and nothing offered", text.startswith(injury_rules.STOP["en"]) and not offers(text), text)
    turn("My left knee is a 2 since Sunday", new=True)
    turn("Keep running")
    _, _, text = turn("My left knee is swollen now")
    check("and after it", text.startswith(injury_rules.STOP["en"]) and store.niggles(person) == [], text)
    turn("save")
    check("saved after that, the stop is kept with it", store.niggles(person)[0]["floor"] == "swelling", str(store.niggles(person)))
    clear()
    scripted, _, text = turn("I'm 15 and my left knee is a 1 since Sunday", new=True)
    check("possibly under 18: Careful, no question", not asks(text) and "They are on Careful" in note(scripted), text)
    scripted, _, text = turn("My left knee is a 1 since Sunday but it was worse the next morning", new=True)
    check("a bad morning is acted on first", not asks(text) and "rest or cross-training" in note(scripted), text)

    # Pain over every level's limit, and a change of their own, aren't held back.
    scripted, _, text = turn("My left knee is a 5 since Sunday", new=True)
    check("over every limit the lighter days come now", "over the limit of Careful" in note(scripted) and asks(text), note(scripted))
    day = date.fromisoformat(off["date"]).strftime("%A")
    scripted, cards, text = turn(f"My left knee is a 2 since Sunday, take {day}'s run off", [{"text": "", "tools": [("unschedule_workout", off)]}, *OK], new=True)
    check("their own change is made, and they are asked", len(cards) == 1 and asks(text), str([cards, text])[:600])

    # Keep running while its flag is off.
    flags(keep=False)
    scripted, _, text = turn("My left knee is a 2 since Sunday", new=True)
    check("nor as a button", buttons() == ["Careful", "Balanced"], str(buttons()))
    check("Keep running isn't put to them with its flag off", text.endswith(c.question("left knee", TWO)) and "Keep running" not in text and "Keep running" not in scripted.system, text)
    scripted, _, text = turn("Keep running")
    check("nor taken: Careful until they choose", text.startswith(c.FIXED["not_open"]["en"]) and "They are on Careful" in note(scripted) and not offers(text), text)
    scripted, _, text = turn("ok, balanced then")
    check("the next word is the answer", "They are on Balanced" in note(scripted) and offers(text), text)
    turn("save")
    _, _, text = turn("Switch my left knee to Keep running")
    check("nor for a kept one", text == c.FIXED["not_open_kept"]["en"] and store.niggles(person)[0]["tolerance"] == "balanced", text)
    clear()
    flags()

    # Korean.
    ko = [{"text": "알겠어요. 통증은 물리치료사에게 보여 주세요."}]
    _, _, text = turn("왼쪽 무릎이 일요일부터 아파요. 2점이에요", ko, new=True)
    check("the buttons in Korean", buttons() == ["조심스럽게", "균형 있게", "계속 달리기"], str(buttons()))
    check("the question in Korean", text.endswith(c.question("왼쪽 무릎", ORDER, "ko")), text)
    _, _, text = turn("균형 있게", ko)
    check("the offer in Korean", text.endswith(c.offer("왼쪽 무릎", 2, since, "balanced", "ko")), text)
    _, _, text = turn("저장", ko)
    check("kept in Korean", text == c.saved("왼쪽 무릎", "balanced", "ko") and store.niggles(person)[0]["tolerance"] == "balanced", text)
    _, _, text = turn("왼쪽 무릎 삭제", ko)
    check("and forgotten", store.niggles(person) == [], text)

    # Something else in between has none of it.
    scripted, _, text = turn("What's on tomorrow?", [{"text": "An easy run."}], new=True)
    check("no niggle, nothing asked", text == "An easy run.", text)
    _, _, text = turn("save", [{"text": "Save what?"}])
    check("save with no offer is just a word", text == "Save what?" and store.niggles(person) == [], text)


def privacy_checks() -> None:
    sent = json.dumps(t.SENT).lower()
    for word in ("keep_running", "tolerance", "careful", "balanced", "knee", "swelling", "niggle", "injury_", "consent"):
        check(f"PostHog got nothing of it: {word}", word not in sent)


def main() -> int:
    reading_checks()
    client = t.TestClient(t.hosted.build_app(), base_url="http://localhost")
    _, head = t.person(client, "choice@example.com")
    os.environ["CHAT_DAILY_MESSAGE_CAP"] = "1000"
    coach_checks(client, "choice@example.com", head)
    privacy_checks()
    print(f"\n{len(t.failures)} failed: " + "; ".join(t.failures) if t.failures else "\nall checks passed")
    return 1 if t.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
