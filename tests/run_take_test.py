"""The coach's take on a run (garmin_mcp/run_take.py): what is said, when, and when nothing is.

Offline and pure: made-up answers of the run screen's shape. tests/run_detail_test.py covers it through the real route.

    .venv/bin/python tests/run_take_test.py
"""
from __future__ import annotations

import os
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("GARMIN_MCP_SECRET", "x" * 43 + "=")

from garmin_mcp import run_take, units  # noqa: E402

failures: list[str] = []
said: list[str] = []
MON = date(2026, 12, 28)
HARD_NEXT = {"name": "Threshold 3 × 3 km", "type": "threshold", "days": 1}
EASY_NEXT = {"name": "Easy 8 km", "type": "easy", "days": 1}


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({str(detail)[:400]})"))
    if not ok:
        failures.append(name)


def clock(s: float) -> str:
    return f"{int(s) // 60}:{int(s) % 60:02d}"


def splits(rows):
    return [{"km": str(i), "seconds": p, "pace": clock(p), **({"hr": h} if h else {})} for i, (p, h) in enumerate(rows, 1)]


def easy(rows, hi=145, **more):
    return {"view": "easy", "splits": splits(rows), "chart": {"band": {"kind": "hr", "lo": 120, "hi": hi}} if hi else {}, **more}


def take(d, kind="easy", **kw):
    out = run_take.take(d, kind=kind, today=MON, **kw)
    if out:
        said.append(out)
    return out


FLAT = [(320, 128)] + [(320, 136)] * 4 + [(320, 138)] * 4
CLIMB = [(320, 128)] + [(320, 132)] * 4 + [(320, 141)] * 4

print("easy and long runs")
t = take(easy(FLAT))
check("steady heart rate: the numbers, early and late", t == "Heart rate held steady, 136 early on and 138 late, at the same pace. That’s an easy run done right.", t)
check("a long run says what that is worth", "race day" in take(easy(FLAT), "long"))
t = take(easy(CLIMB), nxt=HARD_NEXT)
check("a climb at the same pace is advice, and never 'fresh' for tomorrow's session",
      t.startswith("Heart rate climbed from 132 early on to 141 late at the same pace") and "fresh" not in t and "a touch slower" in t, t)
t = take(easy([(330, 130)] * 5 + [(345, 137)] * 4))
check("slowing down leaves room for the hills", "You slowed from 5:30 to 5:45 /km while heart rate rose from 130 to 137. If that wasn’t the hills" in t, t)
t = take(easy([(330, 138)] * 5 + [(310, 152)] * 4), nxt=HARD_NEXT)
check("over the easy range: what happened, then what to do", "sped up from 5:30 to 5:10 /km" in t and "passes 145" in t, t)
check("a long run over its range isn't called an easy day", "Long runs work best" in take(easy([(330, 152)] * 9), "long"))
check("easy, then a hard session tomorrow", take(easy(FLAT), nxt=HARD_NEXT).endswith("You should be fresh for Threshold 3 × 3 km tomorrow."))
check("then an easy one: nothing about it", "tomorrow" not in take(easy(FLAT), nxt=EASY_NEXT).lower())
check("nothing worth saying is no take", take(easy([(320, None)] * 8)) is None and take(easy([(320, 130)] * 3)) is None)
check("a middling rise (5 bpm) says nothing", take(easy([(320, 128)] + [(320, 133)] * 4 + [(320, 138)] * 4)) is None)
check("splits a minute apart aren't one steady run", take(easy([(240, 160), (330, 140)] * 4, hi=None)) is None)
STEADY, THEN = {"km": 8.0, "p": 320.0, "hr": 137}, {"runs": 4, "km": 30, "p": 325.0, "hr": 142}
better = {**easy([(320, None)] * 3), "easy_trend": {"direction": "better"}}
t = take(better, figures={"steady": STEADY}, then=THEN)
check("against a month ago, as differences", t == "5 s/km quicker than your easy runs a month ago, with heart rate 5 bpm lower. The easy running is paying off.", t)
both = {**easy(FLAT), "easy_trend": {"direction": "better"}}
check("two good things take turns", len({take(both, figures={"steady": STEADY}, then=THEN, turn=n) for n in range(4)}) == 2)
t = take({**easy([(320, None)] * 3), "easy_trend": {"direction": "worse"}}, figures={"steady": {**STEADY, "p": 333.0, "hr": 142}}, then=THEN)
check("worse is said, and one run isn't made a verdict", t.startswith("8 s/km slower") and "One run proves little" in t, t)
t = take(easy(FLAT), "long", longest={"weeks": 6, "more": False}, nxt=EASY_NEXT)
check("the longest run in a while leads", t.startswith("Your longest run in 6 weeks. Heart rate held"), t)
fast = easy([(330, 140)] * 16 + [(245, 168)] * 3)
t = take(fast, "long", figures={"part": True, "km": 3.0, "p": 245.0, "hr": 168, "steady": {"km": 16.0, "p": 330.0, "hr": 140}})
check("a quick finish is what it was meant to be, not an easy run gone wrong", t == "3 km at 4:05 /km after 16 km of easy running. Holding pace on tired legs is what counts late in a race.", t)
plain = {**easy(FLAT, hi=None), "view": "plain"}
t = take(plain, None, nxt=HARD_NEXT)
check("a run with no plan isn't called easy or a rest for tomorrow", "easy" not in t and "fresh" not in t, t)

SHORT = {"head": "Counts as done", "short": {"text": "14.5 of 23 km"}}
check("a long run cut well short: said before anything good", take(easy(FLAT, effect=SHORT), "long")
      == "Distance is the point of a long run, so protect the next one. Don’t add what’s missing to another day.")
check("an easy one cut short is no matter", "costs you little" in take(easy(FLAT, effect=SHORT)))
t = take(easy([(310, 128)] * 6 + [(252, 152)] + [(312, 129)] * 6))
check("one quick km doesn't hide the rest of the run", t is not None or run_take.early_late(splits([(310, 128)] * 6 + [(252, 152)] + [(312, 129)] * 6)), t)

print("reps")


def reps(paces, hrs=None, kinds=(), miss=None, target="3:45–3:55", **more):
    rows = [{"label": f"Rep {i}", "kind": "interval", "rep": i, "pace": clock(p), "target": target,
             **({"hr": hrs[i - 1]} if hrs else {}), **({"soft": True, "miss": miss[i - 1]} if miss and miss[i - 1] else {})}
            for i, p in enumerate(paces, 1)]
    return {"view": "steps", "planned_and_run": rows, "insights": [{"kind": k} for k in kinds], **more}


t = take(reps([221, 230, 231, 230], kinds=["opening"]), "threshold")
check("a quick first rep", t == "You went out too fast: rep 1 at 3:41, the rest around 3:50. Next time open at the slow end of the range (3:55) and make the last rep the quickest.", t)
check("a fade", take(reps([228, 230, 234], kinds=["fade"]), "threshold").startswith("The reps slipped from 3:48 to 3:54."))
t = take(reps([220, 221, 219, 230], miss=["quick"] * 3 + [None]), "threshold")
check("most reps too quick", t.startswith("3 of 4 reps were quicker than the range of 3:45–3:55.") and "hold back" in t, t)
check("most reps too slow is no pattern yet", "One session is no pattern" in take(reps([240, 241, 242], miss=["slow"] * 3), "threshold"))
LAST = {"this": {"pace": "3:50", "hr": 160}, "before": {"pace": "3:52", "hr": 166}, "day_text": "25 Nov", "pace": "quicker", "hr": "lower"}
t = take(reps([230] * 4, kinds=["evenness"], compare=LAST), "threshold", nxt=EASY_NEXT)
check("progress on the last one like it", t == "More speed for the same effort or less than on 25 Nov: 3:50 at 160 bpm, against 3:52 at 166. That’s real progress. Tomorrow’s run is easy: keep it that way.", t)
check("never against a session built differently", "25 Nov" not in take(reps([230] * 4, kinds=["evenness"], compare={**LAST, "note": "longer reps"}), "threshold"))
t = take(reps([230] * 3, hrs=[160] * 3, kinds=["evenness"]), "threshold", nxt=HARD_NEXT)
check("two hard days running: a way out", t.endswith("Threshold 3 × 3 km is tomorrow, so move it back a day if your legs are still heavy."), t)
check("stopped short", take(reps([230, 230], completion={"status": "partial"}), "threshold")
      == "Don’t make up the missing work another day: pick the plan up at the next run.")
check("reps by feel, with nothing in them", take(reps([230, 238], target=""), "intervals") is None)

print("the plan around it")
RUN = {"sport": "run", "status": "ahead"}
nxt = run_take.next_run([{**RUN, "date": "2026-12-29", "type": "strength", "sport": "strength"}, {**RUN, "date": "2026-12-30", "type": "long", "name": "Long"},
                         {**RUN, "date": "2026-12-29", "type": "easy", "optional": True}], MON, MON)
check("the next run, never strength or an optional one", nxt == {"name": "Long", "type": "long", "days": 2}, nxt)
check("read a day later, tomorrow has gone", run_take.next_run([{**RUN, "date": "2026-12-29", "type": "easy"}], date(2026, 12, 27), MON) is None)
weeks = {"weeks": [{"sessions": [{"date": "2026-11-15", "actual_km": 20.0, "activity_id": 1}, {"date": "2026-12-20", "actual_km": 16.0, "activity_id": 2}],
                    "extra": [{"date": "2026-12-13", "actual_km": 60.0, "kind": "ride", "activity_id": 3}]}]}
check("the longest since, a ride never counted", run_take.longest_in(weeks, MON, 18.0, 9) == {"weeks": 6, "more": False})
check("longer than anything in the plan", run_take.longest_in(weeks, MON, 22.0, 9) == {"weeks": 6, "more": True})
check("not a longest run", run_take.longest_in(weeks, MON, 15.0, 9) is None)

print("every take")
token = units.use(True)
t = take(better, figures={"steady": STEADY}, then=THEN)
units.reset(token)
check("in miles, the difference is per mile", t.startswith("8 s/mi quicker"), t)
check("short enough for Today's card", max(map(len, said)) <= 240, max(said, key=len))
check("no cause, nothing medical, no filler", not any(re.search(r"because|due to|injur|doctor|doesn’t change the plan|Runs like this|!|\bAI\b", s) for s in said))
check("every sentence ends", all(s.endswith(".") and ".." not in s for s in said))

print(f"\n{len(failures)} failed" if failures else "\nall checks passed")
sys.exit(1 if failures else 0)
