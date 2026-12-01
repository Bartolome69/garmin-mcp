"""The "what did you ask it?" follow-up on the heard-from question (Dec 1): it shows for AI picks only,
skips without a trace, strips email and phone before anything is kept or sent, isn't kept for someone
known to be under 18, and the weekly report groups prompts into themes.

Run: .venv/bin/python tests/ai_prompt_test.py
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DB = tempfile.mktemp(suffix=".sqlite3")
os.environ["GARMIN_MCP_DB"] = DB
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://127.0.0.1:8999"
from cryptography.fernet import Fernet  # noqa: E402
os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import heard, store  # noqa: E402

failures = 0


def check(name: str, ok: bool, detail: object = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f" ({str(detail)[:300]})"))
    if not ok:
        failures += 1


AI_PICKS = ("chatgpt", "claude", "gemini", "grok", "perplexity", "other_ai")
OTHER_PICKS = ("reddit", "friend", "instagram", "other")

# ----------------------------------------------------------------- the page

print("\n== the page")
parked = {"params": SimpleNamespace(redirect_uri="https://chatgpt.com/connector/oauth/abc"),
          "client_id": "c1", "client_name": "ChatGPT"}
body = hosted._consent_page("tok-page", parked, garmin=False).body.decode()
check("every AI assistant is a choice, as is another AI",
      all(f'name=heard value="{v}"' in body for v in AI_PICKS), body[-800:])
check("the other choices are still there", all(f'name=heard value="{v}"' in body for v in OTHER_PICKS))
check("the follow-up is one multi-line box, 500 characters at most, with the example placeholder",
      re.search(r"<textarea[^>]*name=ai_prompt[^>]*maxlength=500", body) is not None
      and 'placeholder="e.g. how do I get my Garmin data into ChatGPT"' in body, body[-900:])
check("it asks in the words given", "What did you ask it? Paste it if you can, even roughly." in body)
check("it is optional, and says so, and nothing in it is required", "required" not in body.split("name=ai_prompt")[1].split("</textarea>")[0])
check("there is a Skip", 'id=ask-skip' in body and ">Skip<" in body)
shown_for = set(re.findall(r"\.chips:has\(input\[value=(\w+)\]:checked\) ~ \.ask", body))
check("it shows for the AI picks and for nothing else", shown_for == set(AI_PICKS), shown_for)
check("and is hidden until then", re.search(r"\.ask \{ display: none;", body) is not None)
check("Allow doesn't wait on it: the button is a plain submit beside it, not inside a required field",
      "<button name=decision value=allow>Allow</button>" in body)
check("Skip empties the box and puts it away, and does nothing else",
      "t.value=''" in body and "className+=' skipped'" in body and "submit" not in hosted._ASK_SKIP_SCRIPT)

# ------------------------------------------------------------- what is kept

print("\n== what is kept")
form = lambda **kw: kw  # noqa: E731 - a dict stands in for the posted form
check("an AI pick keeps what was asked, tidied",
      hosted._heard_prompt(form(ai_prompt="  how do I get my Garmin data\n\n into ChatGPT  "), "chatgpt")
      == "how do I get my Garmin data\ninto ChatGPT")
check("every AI pick keeps it", all(hosted._heard_prompt(form(ai_prompt="a plan"), v) == "a plan" for v in AI_PICKS))
check("a prompt typed and then a non-AI chip chosen is dropped, whatever was in the box",
      all(hosted._heard_prompt(form(ai_prompt="a plan"), v) == "" for v in OTHER_PICKS + ("", "tiktok", "search")))
check("skipped, it is empty", hosted._heard_prompt(form(ai_prompt=""), "claude") == ""
      and hosted._heard_prompt(form(), "claude") == "" and hosted._heard_prompt(form(ai_prompt="   \n "), "claude") == "")
long = "x" * 700
check("at most 500 characters", len(hosted._heard_prompt(form(ai_prompt=long), "claude")) == 500)
check("control characters go", "\x00" not in hosted._heard_prompt(form(ai_prompt="a\x00b\x07c"), "claude"))

print("\n== email and phone stripped")
for raw, expect in (
    ("mail me at jo.bloggs+run@example.co.uk about it", "mail me at [email] about it"),
    ("call +44 7700 900123 please", "call [phone] please"),
    ("my number is (555) 123-4567", "my number is [phone]"),
    ("555.123.4567 or 07700900123", "[phone] or [phone]"),
    ("+1-202-555-0143", "[phone]"),
    ("write to a@b.io and c@d.org", "write to [email] and [email]"),
):
    check(f"{raw!r}", heard.strip_pii(raw) == expect, heard.strip_pii(raw))
for kept in ("a sub 4:00 10k plan", "half marathon in 1:45:30", "Forerunner 265 and a 12 week plan",
             "training plan for 2026", "10 km at 4:43 /km", "5 days a week, 3 runs, 40 km"):
    check(f"left alone: {kept!r}", heard.strip_pii(kept) == kept, heard.strip_pii(kept))
cleaned = hosted._heard_prompt(form(ai_prompt="plan for me, bob@example.com, +44 7700 900123"), "claude")
check("cleaned before it is kept, not after", "bob@" not in cleaned and "7700" not in cleaned and "[email]" in cleaned, cleaned)

# --------------------------------------------------------------- under 18

print("\n== under 18")
from datetime import date  # noqa: E402

today = date(2026, 12, 1)
check("under 18 by a day", heard.is_minor("2008-12-02", today) and not heard.is_minor("2008-12-01", today))
check("an adult isn't", not heard.is_minor("1985-03-09", today))
check("an unknown or unreadable date isn't a reason to hold the answer back",
      not heard.is_minor(None, today) and not heard.is_minor("", today) and not heard.is_minor("not a date", today))
check("Daash holds no age today, so nobody is held back yet", hosted._known_minor("anyone") is False)
real = hosted._known_minor
hosted._known_minor = lambda subject: True
try:
    check("someone known to be under 18 has no prompt kept", hosted._heard_prompt(form(ai_prompt="a plan"), "claude", "s1") == "")
    event = hosted._heard_event("claude", "", hosted._heard_prompt(form(ai_prompt="a plan"), "claude", "s1"))
    check("and the event carries the assistant but no prompt", event == {"answer": "claude", "ai_assistant": "Claude"}, event)
finally:
    hosted._known_minor = real

# --------------------------------------------------------------- the event

print("\n== the event")
check("an AI answer with a prompt carries both, beside the answer",
      hosted._heard_event("chatgpt", "", "a plan") == {"answer": "chatgpt", "ai_assistant": "ChatGPT", "ai_prompt": "a plan"})
check("an AI answer with the follow-up skipped carries the assistant only",
      hosted._heard_event("gemini", "", "") == {"answer": "gemini", "ai_assistant": "Gemini"})
check("another AI is named as one", hosted._heard_event("other_ai", "", "x")["ai_assistant"] == "Other AI")
check("a non-AI answer carries neither, even given a prompt",
      hosted._heard_event("reddit", "", "a plan") == {"answer": "reddit"}
      and hosted._heard_event("other", "Strava club", "a plan") == {"answer": "other", "where": "Strava club"})
check("the older helper is unchanged", hosted._heard_properties("claude", "") == {"answer": "claude"})

# ---------------------------------------------------------------- the store

print("\n== the store")
store.save_heard_from("p1", "chatgpt", "ChatGPT", "", "plan for a half marathon", now=1000)
store.save_heard_from("p2", "reddit", None, "", "", now=1100)
check("an answer is kept with who it was (a fingerprint) and what they asked",
      [r["answer"] for r in store.heard_from_rows(0)] == ["reddit", "chatgpt"]
      and store.heard_from_rows(0)[1]["ai_prompt"] == "plan for a half marathon")
store.save_heard_from("p1", "claude", "Claude", "", "workouts to my watch", now=1200)
check("answering again replaces the row, so a reconnect isn't counted twice",
      sorted(r["answer"] for r in store.heard_from_rows(0)) == ["claude", "reddit"])
check("rows are read by time", [r["answer"] for r in store.heard_from_rows(1150)] == ["claude"])
check("nothing is kept without a person or an answer",
      store.save_heard_from("", "claude") is None and store.save_heard_from("p3", "") is None and len(store.heard_from_rows(0)) == 2)
store.forget_usage("p1", None)
check("disconnecting deletes it", [r["answer"] for r in store.heard_from_rows(0)] == ["reddit"])
original = store.save_heard_from


def boom(*a, **k):  # noqa: ANN002, ANN003
    raise RuntimeError("database is locked")


store.save_heard_from = boom
try:
    hosted._record_heard("p9", "claude", "", "a plan")
    check("a failure keeping it never stands between someone and their connection", True)
except Exception as exc:  # noqa: BLE001
    check("a failure keeping it never stands between someone and their connection", False, exc)
finally:
    store.save_heard_from = original
hosted._record_heard("p4", "friend", "", "should not be kept")
check("a prompt is only kept against an AI answer", [r for r in store.heard_from_rows(0) if r["answer"] == "friend"][0]["ai_prompt"] == "")

# --------------------------------------------------------------- the report

print("\n== the report")
NOW = 2_000_000_000.0
DAY = 86400
FIXTURE = [
    # (days ago, answer, assistant, prompt)
    (0.5, "chatgpt", "ChatGPT", "how do I get my garmin data into chatgpt"),
    (1, "claude", "Claude", "can claude see my garmin runs and make a training plan"),
    (2, "chatgpt", "ChatGPT", "make me a 12 week half marathon plan"),
    (3, "gemini", "Gemini", "put my workouts on my watch"),
    (3.5, "chatgpt", "ChatGPT", "alternative to runna that is free"),
    (4, "claude", "Claude", "be my running coach"),
    (5, "perplexity", "Perplexity", "best way to send intervals to a forerunner"),
    (6, "grok", "Grok", "what is the weather"),
    (6.5, "reddit", None, ""),
    (7.5, "chatgpt", "ChatGPT", "garmin and chatgpt connect"),       # 30d only
    (12, "claude", "Claude", "coach me for a 10k plan"),             # 30d only
    (20, "other_ai", "Other AI", "a smarter runna"),                 # 30d only
    (25, "friend", None, ""),                                        # 30d only
    (29, "gemini", "Gemini", ""),                                    # 30d, skipped the follow-up
    (45, "chatgpt", "ChatGPT", "garmin chatgpt"),                    # outside both
]
rows = [{"answer": a, "assistant": s, "where": "", "ai_prompt": p, "at": int(NOW - d * DAY)} for d, a, s, p in FIXTURE]
rows.sort(key=lambda r: -r["at"])


def read(since: float) -> list[dict]:
    return [r for r in rows if r["at"] >= since]


out = heard.report(read, NOW)
seven, thirty = out["windows"]["7d"], out["windows"]["30d"]
check("both windows are there, with the time it was made",
      set(out["windows"]) == {"7d", "30d"} and out["generated_at"].endswith("Z") and seven["days"] == 7 and thirty["days"] == 30)
check("7 days: nine answers, eight of them an AI assistant, eight with a prompt",
      (seven["answers"], seven["ai_answers"], seven["prompts"]) == (9, 8, 8), seven)
check("7 days: split by assistant", seven["by_assistant"] == {"ChatGPT": 3, "Claude": 2, "Gemini": 1, "Grok": 1, "Perplexity": 1}, seven["by_assistant"])
themes7 = {t["theme"]: t["count"] for t in seven["themes"]}
check("7 days: themes group the prompts (a prompt can fall under several)",
      themes7 == {"garmin + chatgpt/claude": 2, "training plan": 2, "workouts to watch": 2, "runna/alternative": 1,
                  "coach": 1, "other": 1} | {}, themes7)
check("30 days: all but the one 45 days back", (thirty["answers"], thirty["ai_answers"], thirty["prompts"]) == (14, 12, 11), thirty)
check("30 days: Other AI is named, and a skipped follow-up still counts as an answer",
      thirty["by_assistant"].get("Other AI") == 1 and thirty["by_assistant"].get("Gemini") == 2, thirty["by_assistant"])
themes30 = {t["theme"]: t["count"] for t in thirty["themes"]}
check("30 days: coach and runna grow with the older prompts", themes30["coach"] == 2 and themes30["runna/alternative"] == 2, themes30)
check("themes are ranked, biggest first", [t["count"] for t in thirty["themes"]] == sorted((t["count"] for t in thirty["themes"]), reverse=True))
check("five recent prompts, newest first, with the assistant",
      [p["prompt"] for p in seven["recent_prompts"]] == [
          "how do I get my garmin data into chatgpt", "can claude see my garmin runs and make a training plan",
          "make me a 12 week half marathon plan", "put my workouts on my watch", "alternative to runna that is free"]
      and seven["recent_prompts"][0]["assistant"] == "ChatGPT", seven["recent_prompts"])
check("a skipped follow-up has no prompt to show", all(p["prompt"] for p in thirty["recent_prompts"]))
for prompt, expect in (
    ("make me a plan for a marathon", ["training plan"]),
    ("send workouts to my garmin watch", ["workouts to watch"]),
    ("can chatgpt read my garmin", ["garmin + chatgpt/claude"]),
    ("a runna alternative", ["runna/alternative"]),
    ("my running coach", ["coach"]),
    ("what is the weather", ["other"]),
    ("a coach that sends workouts to my watch", ["workouts to watch", "coach"]),
):
    check(f"theme of {prompt!r}", heard.themes_of(prompt) == expect, heard.themes_of(prompt))

# the script reads the same database, and prints JSON the digest can load
db2 = tempfile.mktemp(suffix=".sqlite3")
env = {**os.environ, "GARMIN_MCP_DB": db2}
seed = subprocess.run([sys.executable, "-c", (
    "import sys; sys.path.insert(0, %r)\n"
    "from garmin_mcp import store\n"
    "store.save_heard_from('a', 'chatgpt', 'ChatGPT', '', 'plan please', now=%d)\n"
    "store.save_heard_from('b', 'reddit', None, '', '', now=%d)\n") % (str(ROOT), int(NOW - DAY), int(NOW - 2 * DAY))],
    env=env, capture_output=True, text=True)
check("the script's database can be seeded", seed.returncode == 0, seed.stderr[-300:])
ran = subprocess.run([sys.executable, str(ROOT / "scripts" / "ai_prompt_report.py"), "--db", db2, "--now", str(NOW)],
                     env=env, capture_output=True, text=True)
try:
    printed = json.loads(ran.stdout)
except ValueError:
    printed = {}
check("scripts/ai_prompt_report.py prints JSON: two windows with answers, the split, themes and examples",
      ran.returncode == 0 and printed.get("windows", {}).get("7d", {}).get("answers") == 2
      and printed["windows"]["7d"]["by_assistant"] == {"ChatGPT": 1}
      and printed["windows"]["7d"]["themes"] == [{"theme": "training plan", "count": 1}]
      and printed["windows"]["30d"]["recent_prompts"][0]["prompt"] == "plan please", ran.stdout[:300] + ran.stderr[-200:])
outfile = tempfile.mktemp(suffix=".json")
subprocess.run([sys.executable, str(ROOT / "scripts" / "ai_prompt_report.py"), "--db", db2, "--now", str(NOW), "--out", outfile],
               env=env, capture_output=True, text=True)
check("and can write it to a file", json.loads(Path(outfile).read_text())["windows"]["30d"]["answers"] == 2)
empty = subprocess.run([sys.executable, str(ROOT / "scripts" / "ai_prompt_report.py"), "--db", tempfile.mktemp(suffix=".sqlite3"), "--now", str(NOW)],
                       env={**os.environ}, capture_output=True, text=True)
check("with nothing answered yet it still prints JSON, all zero", json.loads(empty.stdout)["windows"]["7d"]["answers"] == 0
      and json.loads(empty.stdout)["windows"]["7d"]["recent_prompts"] == [], empty.stdout[:200] + empty.stderr[-200:])

print("\nall checks passed" if not failures else f"\n{failures} FAILED")
raise SystemExit(1 if failures else 0)
