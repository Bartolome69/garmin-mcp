"""What Coach already said isn't said again (garmin_mcp/coach_repeats.py). Every line here is made up."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_mcp import coach_repeats as rep  # noqa: E402
from garmin_mcp import reply_guard  # noqa: E402

FAILED: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {detail}"))
    if not ok:
        FAILED.append(name)


def out(message: str, replies: list[str], text: str, carded: bool = False) -> tuple[str, dict[str, int]]:
    """The reply as it reaches the phone, streamed in small pieces."""
    guard = reply_guard.StreamGuard(lambda: frozenset({"move_session"}) if carded else frozenset())
    trim = guard.trim = rep.Trimmer(message, replies, lambda: carded)
    return ("".join(guard.feed(text[i:i + 9]) for i in range(0, len(text), 9)) + guard.flush()).strip(), trim.cut


TODAY = "Run the easy 6 km today. Readiness is 72 (High) and sleep was good, so you're fit for it. Aim for about 5:30/km."

# -- which kind of message ------------------------------------------------------------------------------
for t in ("I'll probably run later today. I normally run in the morning.", "No thanks", "Thanks!", "My legs felt heavy this morning"):
    check(f"said, not asked: {t}", rep.is_remark(t))
for t in ("What should I do today?", "Move it to Friday", "Yes", "Yes please", "I want to run on Saturday", "Can't run Thursday, swap it",
          "Wie war mein Lauf?", "Verschieb den Lauf auf Freitag"):
    check(f"not a remark: {t}", not rep.is_remark(t))
for t in ("Yes", "yes please", "Go ahead", "Ok, do it", "Ja bitte", "네"):
    check(f"a yes: {t}", rep.is_yes(t))
for t in ("Yes but on Friday", "Ok what about Sunday", "No"):
    check(f"not a bare yes: {t}", not rep.is_yes(t))

# -- the note ---------------------------------------------------------------------------------------------
offer = "Thursday is busy. Do you want me to move it to Friday?"
check("a yes is tied to the question it answers, and done now", "“Do you want me to move it to Friday?”" in rep.note("Yes", [offer])
      and "call the tool now" in rep.note("Yes", [offer]))
check("a yes to an offer that isn't a question counts too", "I can move it to Friday" in
      rep.note("Yes please", ["Could you run in the morning? If not, I can move it to Friday, which is free."]))
check("a yes with a card waiting, or to no question, gets nothing", rep.note("Yes", [offer], pending=True) == "" and rep.note("Yes", [TODAY]) == "")
check("a remark asks for a short answer", "not asking" in rep.note("I'll run later today", [TODAY]))
check("a clash with the plan gets one change to say yes to, on the first message too",
      "yes or no question" in rep.note("I'm busy on Thursday evening", []))
check("a change is one the calendar can hold", "never a time of day" in rep.note("I'm busy on Thursday evening", []))
check("how they feel is asked about", "They are telling you how they feel" in rep.note("My legs feel pretty heavy today", [TODAY])
      and "how they feel." not in rep.note("I'm busy on Thursday evening", []))
check("a question asks for what is new", "Give what is new" in rep.note("What about tomorrow?", [TODAY]))
check("nothing on the first message, or about pain", rep.note("What should I do today?", []) == "" and rep.note("My knee is sore", [TODAY], sore=True) == "")

# -- the reply --------------------------------------------------------------------------------------------
said, cut = out("I'll probably run later today.", [TODAY],
                "Running later is fine, evenings often feel easier anyway. Your readiness of 72 supports it. Keep it around 5:30 per km. How are the legs feeling?")
check("after a remark, figures given before go and the rest stays", said == "Running later is fine, evenings often feel easier anyway. How are the legs feeling?" and cut == {"figure": 2}, (said, cut))
said, _ = out("My legs felt heavy this morning", [TODAY], "Heavy legs count. Swap the 6 km for a rest day.")
check("advice to change something stays, with a figure they know", "Swap the 6 km" in said, said)
said, _ = out("I'll run later today.", [TODAY], "Fine. Readiness is 58 now, so keep it short.")
check("a figure that changed stays", "58" in said, said)
said, cut = out("What about tomorrow?", [TODAY], "Tomorrow is 8 km easy. Readiness is 72 (High) and sleep was good, so you are fit for it. Eat early.")
check("a sentence they have read goes", said == "Tomorrow is 8 km easy. Eat early." and cut == {"copy": 1}, (said, cut))
said, _ = out("Should I still run hard?", [TODAY], "Yes. At 72 your readiness leaves room for the hard session.")
check("a figure used for a new question stays", "72" in said, said)
said, _ = out("What was my readiness again?", [TODAY], "It's this. Readiness is 72 (High) and sleep was good, so you're fit for it.")
check("asked for again, it's said again", "72 (High)" in said, said)
said, _ = out("What about tomorrow?", [offer], "It's a rest day. Do you want me to move the run to Friday?")
check("an offer made before isn't made again", said == "It's a rest day.", said)
said, _ = out("How did I sleep?", [TODAY], "You slept well. Do you want me to check your recovery on Thursday morning?")
check("no offer to check on a later day", said == "You slept well.", said)
said, _ = out("How did I sleep?", [TODAY], "You slept well. Do you want me to look at tomorrow's session?")
check("an offer it can do now stays", "tomorrow's session" in said, said)
said, _ = out("thanks", [TODAY], TODAY.split(". ")[1] + ".")
check("a reply is never emptied", said.startswith("Readiness is 72"), said)

said, cut = out("Move it to Friday", [], "I've proposed moving it to Friday, which keeps two easy days before the long run. It's waiting for your "
                "Confirm. Nothing changes until you tap Confirm.", carded=True)
check("the card says the rest", said == "I've proposed moving it to Friday, which keeps two easy days before the long run." and cut == {"card": 2}, (said, cut))
said, cut = out("Move it to Friday", [], "Confirm the card to make the move. Friday keeps the week balanced.", carded=True)
check("a reply doesn't open by pointing at the card", said == "Friday keeps the week balanced.", (said, cut))
lone = rep.Trimmer("Move it to Friday", [], lambda: True)
check("a card line said alone is kept for an empty reply", lone("Confirm the card to make the move.") == "" and lone.spare.startswith("Confirm"))
said, _ = out("Move it", [], "The long run moves to Saturday and the shakeout to Sunday. The long run moves to Saturday, and the shakeout to Sunday.")
check("nor is a thing said twice in one reply", said.count("shakeout") == 1, said)
said, _ = out("I'll run later today.", [TODAY], "Thanks for the heads-up. Keep it around 5:30 per km.")
check("a short reply isn't cut down to nothing useful", "5:30" in said, said)
said, _ = out("Move it to Friday", [], "I've proposed Friday instead, and it's waiting for your Confirm on the card.", carded=True)
check("on the end of a sentence too", said == "I've proposed Friday instead.", said)
said, _ = out("Is it moved?", [], "Not yet. It's waiting for your Confirm.")
check("with no card made in this reply, nothing about one is cut by this rule", "Not yet." in said, said)
text = "Two things:\n- Easy run, 6 km.\n- Strength after it.\n\nEnjoy."
check("lists and line breaks come out whole", out("Today?", [], text)[0] == text, out("Today?", [], text))
said, cut = out("내일은?", ["오늘은 쉬운 6 km 달리기 입니다 그리고 천천히 하세요."], "내일은 휴식 입니다. 오늘은 쉬운 6 km 달리기 입니다 그리고 천천히 하세요.")
check("a near copy goes in any language", said == "내일은 휴식 입니다.", (said, cut))

print("\nall checks passed" if not FAILED else f"\n{len(FAILED)} failed: {FAILED}")
sys.exit(1 if FAILED else 0)
