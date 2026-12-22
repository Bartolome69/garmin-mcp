"""A person's language, and the Korean Daash writes for them (Dec 4).

Which language a person has (stored, chosen, or from their address), clipping that never cuts a
Hangul syllable, the Korean names and notes of a generated plan, the Korean welcome series, the
Coach's language line, and that English output is exactly what it was.

    python tests/user_language_test.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import unicodedata
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DB = tempfile.mktemp(suffix=".sqlite3")
os.environ["GARMIN_MCP_DB"] = DB
os.environ["GARMIN_MCP_BASE_URL"] = "http://127.0.0.1:8999"
from cryptography.fernet import Fernet  # noqa: E402
os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

from garmin_mcp import chat_pilot, language, plan_builder as pb, server, store, welcome  # noqa: E402
from garmin_mcp import native, training_plan  # noqa: E402

failures = 0


def check(name: str, ok: bool, detail: object = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f" ({str(detail)[:300]})"))
    if not ok:
        failures += 1


HANGUL = lambda s: any("가" <= c <= "힣" for c in s)  # noqa: E731

print("which language")
check("Korean mail domains are Korean, in any case, and their subdomains",
      all(language.from_email(a) == "ko" for a in ("a@naver.com", "a@HANMAIL.net", "a@nate.com", "a@kakao.com",
                                                    "a@daum.net", "a@mail.kakao.com", "a@company.co.kr")))
check("other mail, and no address, is English",
      all(language.from_email(a) == "en" for a in ("a@gmail.com", "a@naver.com.au", "a@notnaver.com", "", None, "nonsense")))
check("normalise reads codes", [language.normalise(x) for x in ("ko", "KO", "ko-KR", "ko_KR", "en-GB", "fr", None, 3)]
      == ["ko", "ko", "ko", "ko", "en", None, None, None])

print("\nclipping")
syl = "가나다라마바사아자차" * 40
check("Hangul is cut by characters: 255 syllables, none broken", language.clip(syl, 255) == syl[:255])
check("English is cut where it always was", language.clip("x" * 300, 100) == "x" * 100 and language.clip("  hi  ", 100) == "hi")
jamo = unicodedata.normalize("NFD", "한글")
check("separate jamo are joined into whole syllables first", language.clip(jamo, 100) == "한글", repr(language.clip(jamo, 100)))
byte_cut = language.clip("한" * 50, 100, max_bytes=100)
check("with a byte limit it stops on a character boundary",
      len(byte_cut.encode()) <= 100 and byte_cut == "한" * 33 and byte_cut.encode().decode("utf-8") == byte_cut, byte_cut)
check("a cut that would end on a joiner takes the joiner too", language.clip("ab\u200dcd", 3) == "ab")
check("nothing becomes None or fails", language.clip(None, 10) == "" and language.clip(123, 2) == "12")

print("\nstoring it")
token = store.save_user("n***@naver.com", '{"di_token": "x"}', email_hash="h-ko", email="someone@naver.com")
other = store.save_user("g***@gmail.com", '{"di_token": "x"}', email_hash="h-en", email="someone@gmail.com")
check("nothing stored: the address decides", store.language_of(token) == "ko" and store.language_of(other) == "en")
check("no one at all is English", store.language_of(None) == "en" and store.language_of("nobody") == "en")
check("recording a sign-in's language fills it in", store.set_language(other, "ko") and store.language_of(other) == "ko")
check("a language they chose is kept, and later guesses don't overwrite it",
      store.set_language(other, "en", chosen=True) and not store.set_language(other, "ko") and store.language_of(other) == "en")
check("choosing the same thing again changes nothing", not store.set_language(other, "en", chosen=True))
check("an unknown language is ignored", not store.set_language(other, "xx") and store.language_of(other) == "en")
check("the email hash finds the person too (the Coach is given that)", store.language_of("h-en") == "en" and store.language_of("h-ko") == "ko")
again = store.save_user("g***@gmail.com", '{"di_token": "y"}', email_hash="h-en", email="someone@gmail.com")
check("signing in again keeps a language they chose", store.language_of(again) == "en"
      and store.set_language(again, "ko", chosen=True) and store.language_of(again) == "ko")
third = store.save_user("g***@gmail.com", '{"di_token": "z"}', email_hash="h-en", email="someone@gmail.com")
check("and keeps it through the next sign-in as well", store.language_of(third) == "ko")

print("\nthe tools' instructions")
check("one line asks for the user's language, for replies, workout names and step notes",
      "Reply in the language the user writes in" in server._INSTRUCTIONS and "workout names" in server._INSTRUCTIONS)

print("\nnames and notes")
check("a name goes through untouched, Hangul and all", language.clip("아침 이지런 8km", language.NAME_MAX) == "아침 이지런 8km")

TODAY = date(2026, 11, 6)
FIT = pb.Fitness(predictions={"5k": 1450, "10k": 3020, "half": 6720, "marathon": 14280}, threshold_pace=290, threshold_hr=168)
raw = {"avg_km": 26, "longest_km": 12, "level": "regular", "days": 4, "out": [4], "long_day": 6, "amount": "build",
       "injury": "none", "style": "balanced", "goal_time": "1:48",
       "races": [{"name": "Riverside 10K", "date": "2027-02-14", "km": 10, "tier": "B"},
                 {"name": "Cambridge Half", "date": "2027-03-21", "km": 21.1, "tier": "A"}]}
en_default = pb.build(pb.Answers.from_json(raw), FIT, TODAY)
en_explicit = pb.build(pb.Answers.from_json(raw), FIT, TODAY, lang="en")
ko_plan = pb.build(pb.Answers.from_json(raw), FIT, TODAY, lang="ko")
check("English users get exactly the plan they always got",
      [(s["name"], s["description"]) for s in en_default.sessions] == [(s["name"], s["description"]) for s in en_explicit.sessions]
      and not any(HANGUL(s["name"] + s["description"]) for s in en_default.sessions))
check("a Korean plan has the same sessions, dates and steps",
      [(s["date"], s["steps"]) for s in ko_plan.sessions] == [(s["date"], s["steps"]) for s in en_default.sessions])
ko_names = [s["name"] for s in ko_plan.sessions]
check("every session is named in Korean, with its distances kept as written",
      all(HANGUL(n) for n in ko_names if not n.startswith(("Race:", "Riverside", "Cambridge"))) and any(n.startswith("롱런 ") for n in ko_names)
      and any(n.startswith("이지 ") for n in ko_names), ko_names[:6])
left = {s["description"] for s in ko_plan.sessions if not HANGUL(s["description"])}
check("every note is Korean (none left in English)", not left, left)
check("a Korean name never carries a ' · ' of its own, which would be read as the plan's tag",
      not any(" · " in n for n in ko_names))
check("a Korean name still gives its distance to km_from_name",
      all(training_plan.km_from_name(n) is not None for n in ko_names if n.startswith(("롱런 ", "이지 "))))
check("the preview still reads a Korean long run as 'Long run'", pb._plain("롱런 16k") == "Long run" and pb._plain("Long 16k") == "Long run")
check("a run named in Korean is still read as a long run, a tempo or intervals",
      native._run_type({"activityName": "롱런 16k"}) == "long" and native._run_type({"activityName": "템포 3x10분"}) == "tempo"
      and native._run_type({"activityName": "인터벌 6x1k"}) == "intervals" and native._run_type({"activityName": "Long run"}) == "long"
      and native._run_type({"activityName": "Morning run"}) == "easy")

print("\nthe welcome emails")
LINK = "https://u.example/app/#/today?login=abc"
for key in welcome.KEYS:
    for app in ("Claude", None):
        link = LINK if welcome.needs_link(key, app) else None
        en = welcome.compose(key, app, "https://u.example/x", link)
        ko = welcome.compose(key, app, "https://u.example/x", link, lang="ko")
        check(f"{key}/{app}: English has no Korean, and lang='en' is the default",
              not any(HANGUL(p) for p in en) and en == welcome.compose(key, app, "https://u.example/x", link, lang="en"))
        check(f"{key}/{app}: Korean subject, text and html, with the unsubscribe and the not-Garmin line",
              HANGUL(ko[0]) and HANGUL(ko[1]) and HANGUL(ko[2]) and "https://u.example/x" in ko[1] and "https://u.example/x" in ko[2]
              and "Garmin이 만들거나 보증한" in ko[1] and 'lang="ko"' in ko[2] and (link is None or link in ko[1]))
        check(f"{key}/{app}: no password route is mentioned", "password" not in ko[1].lower() and "비밀번호" not in ko[1])
ko_watch = welcome.compose("d1_watch", "ChatGPT", "https://u.example/x", lang="ko")[1]
check("day 1 names the app they connected, and the prompts are in Korean",
      "ChatGPT에" in ko_watch and all(p in ko_watch for p in welcome.KO_WATCH_PROMPTS))
for key in welcome.KEYS:
    for app in ("Claude", None):
        subject, pre, _lines, label = welcome._lines(key, app, True)
        page = welcome.compose(key, app, "https://u.example/x", LINK, lang="ko")[2]
        check(f"{key}/{app}: Korean button says Daash 앱, Korean preheader hidden in the HTML",
              "Daash 앱" in label and HANGUL(pre) and f">{label}</a>" in page and 'display:none' in page and pre in page)
check("day 3's Korean subject names their AI app, or Claude나 ChatGPT", welcome.compose("d3_prompts", "Gemini", "u", LINK, lang="ko")[0]
      == "Gemini에게 물어볼 세 가지" and welcome.compose("d3_prompts", None, "u", LINK, lang="ko")[0] == "Claude나 ChatGPT에게 물어볼 세 가지")
check("the Korean fresh-link email opens the Daash 앱", "Daash 앱 열기" in welcome.fresh_link_email(LINK, lang="ko")[2])
check("day 3's prompts are Korean", all(p in welcome.compose("d3_prompts", "Claude", "u", lang="ko")[1] for p in welcome.KO_PROMPTS))

print("\nthe Coach")
check("everyone gets the language rule: theirs, whatever it is, and English only if they haven't written (Dec 22)",
      all("in the language the runner writes in, whatever it is" in chat_pilot.language_line(x)
          and "If they haven't written yet, use English" in chat_pilot.language_line(x) for x in ("en", "xx")))
check("a language they ask for holds for every later reply, and the app's own English never changes it",
      "in every later reply until they ask for another" in chat_pilot.language_line("en")
      and "they never change the language you answer in" in chat_pilot.language_line("en"))
check("Korean gets the same rule: answer in the language they write in, Korean if they haven't written",
      "language the runner writes in" in chat_pilot.language_line("ko") and "Korean" in chat_pilot.language_line("ko"))

print()
if failures:
    print(f"{failures} check(s) failed")
    raise SystemExit(1)
print("all checks passed")
