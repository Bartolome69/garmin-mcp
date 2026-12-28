"""The welcome series (BAR-69, Dec 13): each of the four emails goes to the right people at the right
time and never twice, not to anyone it shouldn't, and nothing at all with the flag off or in a dry run.
Its sign-in link works once, for 24 hours, and a spent or expired one offers a fresh link. With the
flag on, the Monday email leaves people alone for their first 14 days, then goes only with a plan.

Run: .venv/bin/python tests/welcome_test.py
"""

from __future__ import annotations

import asyncio
import html
import importlib
import io
import json
import logging
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DB = tempfile.mktemp(suffix=".sqlite3")
os.environ["GARMIN_MCP_DB"] = DB
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
os.environ["GARMIN_MCP_BASE_URL"] = "http://127.0.0.1:8999"
os.environ.pop("WELCOME_EMAILS_ENABLED", None)
os.environ.pop("WELCOME_EMAILS_DRY_RUN", None)
os.environ.pop("WELCOME_APP_URL", None)
from cryptography.fernet import Fernet  # noqa: E402
os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import app as app_mod, store, support_mail, welcome  # noqa: E402
from starlette.requests import Request  # noqa: E402

APP_JS = (ROOT / "garmin_mcp" / "app" / "app.js").read_text()

failures = 0


def check(name: str, ok: bool, detail: object = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f" ({str(detail)[:300]})"))
    if not ok:
        failures += 1


MIN, HOUR, DAY = 60, 3600, 86400
NOW = 2_000_000_000
store.set_setting(store.WELCOME_SINCE, "1")  # the feature shipped long ago, in this world
sent: list[dict] = []
events: list[tuple[str, str, dict]] = []
hosted.analytics.capture = lambda event, who, props=None, **k: events.append((event, who, props or {}))
n = 0


def person(age: float, *, used_ago: float | None = None, watch: bool = False, plan: bool = False,  # noqa: PLR0913
           opted_out: bool = False, address: bool = True, token_count: int = 1) -> str:
    """Someone who connected `age` seconds before NOW; returns their email fingerprint."""
    global n
    n += 1
    email = f"p{n}@example.com"
    fingerprint = store.email_fingerprint(email)
    for i in range(token_count):
        store.save_user(f"p{n}***@example.com", '{"di_token": "x"}', email_hash=fingerprint, email=email if address else None,
                        user_token=f"tok{n}-{i}")
    with store._connect() as conn:
        conn.execute("UPDATE users SET created_at = ?, last_seen_at = ?, email_opt_out = ? WHERE email_hash = ?",
                     (int(NOW - age), None if used_ago is None else int(NOW - used_ago), 1 if opted_out else None, fingerprint))
        if not address:
            conn.execute("UPDATE users SET email_enc = NULL WHERE email_hash = ?", (fingerprint,))
    if watch:
        store.mark_sent_to_watch(fingerprint, now=NOW - HOUR)
    if plan:
        store.mark_plan_made(fingerprint, now=NOW - HOUR)
    return fingerprint


def run(**kwargs) -> dict:
    sent.clear()
    kwargs.setdefault("spacing", 0)
    return hosted.welcome_email_once(NOW, send=lambda to, subject, text, page, unsub, **k: sent.append(
        {"to": to, "subject": subject, "text": text, "html": page, "unsub": unsub, **k}), **kwargs)


def got(fingerprint: str) -> list[str]:
    with store._connect() as conn:
        return sorted(r[0] for r in conn.execute("SELECT email_key FROM welcome_emails WHERE user_id = ?", (fingerprint,)))


def reset() -> None:
    with store._connect() as conn:
        conn.execute("DELETE FROM users")
        conn.execute("DELETE FROM welcome_emails")
        conn.execute("DELETE FROM watch_sends")
        conn.execute("DELETE FROM plans_made")
        conn.execute("DELETE FROM usage_weeks")
        conn.execute("DELETE FROM app_handoffs")
        conn.execute("DELETE FROM fresh_links")
    sent.clear()
    events.clear()


APP = {"value": None}  # what oauth.app_for_user answers, per test
hosted.oauth.assistant_for_user = lambda token: APP["value"]
LOGIN = re.compile(r"login=([\w-]+)")


def keyed(key: str) -> dict:
    return next(m for m in sent if m["email_key"] == key)


# ------------------------------------------------------------------------------------------- the schedule
print("\n== 1. day 0: on sign-up, a note from Bart and a button into the Daash app")
reset()
just = person(1 * MIN)
hours = person(20 * HOUR)
gone = person(26 * HOUR, watch=True)  # past day 0's window, and step 2 is skipped for them
counts = run()
check("goes to someone who signed up a minute ago", got(just) == ["d0_open"], got(just))
check("goes to someone who signed up 20 hours ago (the job was down)", got(hours) == ["d0_open"], got(hours))
check("not once its day has gone", got(gone) == [], got(gone))
d0 = keyed("d0_open")
check("subject and one button that signs them in", d0["subject"] == "Welcome to Daash"
      and "Open the Daash app: http://127.0.0.1:8999/app/#/today?login=" in d0["text"] and ">Open the Daash app</a>" in d0["html"], d0["text"])
check("no prompt to paste, no second link",
      "    " not in d0["text"].split("—")[0] and d0["text"].split("—")[0].count("http") == 1, d0["text"])
check("its link says where it came from, with no digits", "source=welcome_email&link=open" in d0["text"])
check("a personal note from Bart: thanks for joining, and reply with feedback",
      "I'm Bart. I built Daash on my own, so thanks for joining" in d0["text"] and "Just reply to this email" in d0["text"]
      and "home screen" in d0["text"], d0["text"])

print("\n== 2. day 1: a first workout on the watch, skipped if they have sent one")
reset()
idle = person(25 * HOUR)
done = person(25 * HOUR, watch=True)
early = person(23 * HOUR)
APP["value"] = "Claude"
run()
check("goes to someone a day in with nothing on the watch", got(idle) == ["d1_watch"], got(idle))
check("skipped for someone who has sent a workout already", got(done) == [], got(done))
check("someone 23 hours in still gets day 0, not day 1", got(early) == ["d0_open"], got(early))
d1 = keyed("d1_watch")
check("with Claude connected: a few short prompts to paste into Claude, and no sign-in link",
      "Paste one of these into Claude:" in d1["text"] and all(p in d1["text"] for p in welcome.WATCH_PROMPTS)
      and len(welcome.WATCH_PROMPTS) >= 2, d1["text"])
check("and a button into the Daash app's Plan, saying how chat and the app fit together",
      "See it in the Daash app: http://127.0.0.1:8999/app/#/plan?login=" in d1["text"] and "link=watch" in d1["text"]
      and "Planning and questions happen in Claude" in d1["text"] and "It's all one plan" in d1["text"], d1["text"])
check("each of them a short one-liner", all(len(p) <= 60 for p in welcome.WATCH_PROMPTS))
for named in ("ChatGPT", "Gemini", "Grok"):
    check(f"it names the AI app they connected: {named}", f"Paste one of these into {named}:"
          in welcome.compose("d1_watch", named, "u")[1] and "Claude" not in welcome.compose("d1_watch", named, "u")[1])
APP["value"] = None
reset()
appless = person(25 * HOUR)
run()
d1 = keyed("d1_watch")
check("with no AI app connected: one button into Plan to send a workout from the app",
      "New workout" in d1["text"] and "/#/plan?login=" in d1["text"] and "link=watch" in d1["text"]
      and "Paste this" not in d1["text"], d1["text"])

print("\n== 3. day 3: three example prompts")
reset()
three = person(3 * DAY + HOUR)
run()
d3 = keyed("d3_prompts")
check("goes three days in", got(three) == ["d3_prompts"], got(three))
check("three prompts, each one pasteable", all(p in d3["text"] for p in welcome.PROMPTS) and len(welcome.PROMPTS) == 3)
check("with no AI app known, it says how to connect one", welcome.CONNECT_URL in d3["text"])
check("its subject names Claude or ChatGPT when no AI app is known", d3["subject"] == "Three things to ask Claude or ChatGPT", d3["subject"])
check("and a button into the Daash app's Today", "Open the Daash app: http://127.0.0.1:8999/app/#/today?login=" in d3["text"]
      and "link=prompts" in d3["text"] and "shows up in the Daash app too" in d3["text"], d3["text"])
check("with an AI app known, the subject names it", welcome.compose("d3_prompts", "Grok", "u", "L")[0] == "Three things to ask Grok")
APP["value"] = "ChatGPT"
check("with one connected it doesn't", welcome.CONNECT_URL not in welcome.compose("d3_prompts", "ChatGPT", "u")[1])
check("with one connected it names only that one", "questions I'd try in Gemini with" in welcome.compose("d3_prompts", "Gemini", "u")[1]
      and "ChatGPT" not in welcome.compose("d3_prompts", "Gemini", "u")[1])
APP["value"] = None

print("\n== 4. day 7: a race plan or Coach, skipped if they have a plan")
reset()
no_plan = person(7 * DAY + HOUR)
has_plan = person(7 * DAY + HOUR, plan=True)
stopped = person(14 * DAY + HOUR)
run()
check("goes a week in to someone with no plan", got(no_plan) == ["d7_plan"], got(no_plan))
check("skipped for someone with a plan", got(has_plan) == [], got(has_plan))
check("nothing at all after 14 days", got(stopped) == [], got(stopped))
d7 = keyed("d7_plan")
check("one button into the plan builder, Coach named as the other way",
      "Build my plan in the Daash app: " in d7["text"] and "Claude or ChatGPT to build it" in d7["text"] and "/#/build?login=" in d7["text"] and "Coach" in d7["text"], d7["text"])
check("a plan built in the app counts as a plan too",
      not welcome.due("d7_plan", welcome.Person(NOW - 8 * DAY, False, True), NOW))

print("\n== the windows don't overlap, and the series ends at 14 days")
spans = [(e.after, e.before) for e in welcome.SERIES]
check("each step starts where the last one ends", all(spans[i][1] <= spans[i + 1][0] for i in range(3)), spans)
check("the last ends at day 14", spans[-1][1] == welcome.QUIET_DAYS * DAY)
check("steps are numbered 1-4", [e.step for e in welcome.SERIES] == [1, 2, 3, 4])

# ----------------------------------------------------------------------------------------- idempotency
print("\n== idempotent: once only, across restarts, two passes, Resend refusals")
reset()
a = person(5 * MIN)
first, second, third = run(), run(), run()
check("each email goes at most once: re-runs send nothing", first["sent"] == 1 and second["sent"] == 0 and third["sent"] == 0,
      (first, second, third))
importlib.reload(welcome)  # a restart or a deploy: nothing in memory survives, the table does
hosted.welcome = welcome
check("after a restart it still sends nothing new", run()["sent"] == 0 and got(a) == ["d0_open"])
check("a claim is True once only", store.claim_welcome(a, "d3_prompts", NOW) and not store.claim_welcome(a, "d3_prompts", NOW))

reset()
gap = person(25 * HOUR)
store.claim_welcome(gap, "d0_open", NOW - 2 * HOUR)  # day 0 went late, two hours ago
run()
check("no two steps within 12 hours of each other", got(gap) == ["d0_open"], got(gap))

reset()
failing = person(5 * MIN)


def refuse(*a, **k):
    raise OSError("not taken")


hosted.welcome_email_once(NOW, send=refuse, spacing=0)
check("when Resend refuses, the claim is given back", got(failing) == [])
run()
check("and the next pass sends it", got(failing) == ["d0_open"])

# --------------------------------------------------------------------------------------- the rules
print("\n== unsubscribes, no backfill, the flag, dry run, the daily cap")
reset()
out = person(5 * MIN, opted_out=True)
nowhere = person(5 * MIN, address=False)
run()
check("someone who unsubscribed is left alone", got(out) == [])
check("someone with no address kept is left alone", got(nowhere) == [])

reset()
store.set_setting(store.WELCOME_SINCE, str(NOW - 10 * MIN))
before = person(20 * MIN)
after = person(5 * MIN)
run()
check("someone who signed up before this series shipped gets nothing", got(before) == [], got(before))
check("someone after does", got(after) == ["d0_open"], got(after))
store.set_setting(store.WELCOME_SINCE, "1")

reset()
one = person(5 * MIN, token_count=2)
run()
check("one person with two connections gets one email", len(sent) == 1 and got(one) == ["d0_open"], len(sent))

reset()
person(5 * MIN)
check("off by default", hosted.welcome_enabled() is False and hosted.welcome_dry_run() is False)
mailed: list = []
real_can, real_send = support_mail.can_send, support_mail.send_weekly
support_mail.can_send = lambda: True
support_mail.send_weekly = lambda *a, **k: mailed.append(a)
try:
    hosted.welcome_email_pass()
    with store._connect() as conn:
        claimed = conn.execute("SELECT COUNT(*) FROM welcome_emails").fetchone()[0]
    check("with the flag off, the pass sends nothing and claims nothing", not mailed and claimed == 0)
finally:
    support_mail.can_send, support_mail.send_weekly = real_can, real_send
os.environ["WELCOME_EMAILS_ENABLED"] = "on"
check("on, WELCOME_EMAILS_ENABLED reads on", hosted.welcome_enabled() is True)
os.environ.pop("WELCOME_EMAILS_ENABLED", None)

reset()
dry_a, dry_b = person(5 * MIN), person(25 * HOUR)
counts = run(dry_run=True)
with store._connect() as conn:
    claimed = conn.execute("SELECT COUNT(*) FROM welcome_emails").fetchone()[0]
    links = conn.execute("SELECT COUNT(*) FROM app_handoffs").fetchone()[0]
check("a dry run sends nothing, claims nothing, makes no link, and counts what it would send",
      not sent and claimed == 0 and links == 0 and counts["would_send"] == 2 and not events, (counts, claimed, links))

reset()
for _ in range(3):
    person(5 * MIN)
real_cap, real_reserve = hosted.EMAIL_DAILY_CAP, hosted.EMAIL_RESERVE
hosted.EMAIL_DAILY_CAP, hosted.EMAIL_RESERVE = 22, 20  # room for two
counts = run()
hosted.EMAIL_DAILY_CAP, hosted.EMAIL_RESERVE = real_cap, real_reserve
check("it keeps Resend's reserve for sign-in codes", counts["sent"] == 2 and counts["held"] == 1, counts)

# ---------------------------------------------------------------------------------------- privacy
print("\n== nothing private in PostHog or the logs")
reset()
who = person(5 * MIN)
logged = io.StringIO()
handler = logging.StreamHandler(logged)
logging.getLogger().addHandler(handler)
logging.getLogger().setLevel(logging.DEBUG)
run()
code = LOGIN.search(sent[0]["text"]).group(1)
person(5 * MIN)
run(dry_run=True)
logging.getLogger().removeHandler(handler)
logging.getLogger().setLevel(logging.WARNING)
sends = [e for e in events if e[0] == "lifecycle_email_sent"]
check("one lifecycle_email_sent a send, carrying the step number and nothing else",
      len(sends) == 1 and sends[0][2] == {"step": 1, "$process_person_profile": False}, sends)
check("no address and no link code in an event", "@" not in str(events) and code not in str(events))
check("no address and no link code in the logs", "@" not in logged.getvalue() and code not in logged.getvalue()
      and "would get step 1" in logged.getvalue(), logged.getvalue()[-300:])

# ------------------------------------------------------------------------------------------ magic link
print("\n== the sign-in link: random, single use, hashed, bound to the person, 24 hours")
reset()
owner = person(5 * MIN)
run()
code = LOGIN.search(keyed("d0_open")["text"]).group(1)
token = store.tokens_for(owner)[-1]
with store._connect() as conn:
    rows = conn.execute("SELECT code_hash, subject, expires_at FROM app_handoffs").fetchall()
check("kept only as a hash, never the code itself", len(rows) == 1 and rows[0][0] == store.token_hash(code) and code not in str(rows))
check("bound to the person it was sent to", rows[0][1] == token)
check("good for 24 hours", abs(rows[0][2] - time.time() - 24 * HOUR) < 60, rows[0][2] - time.time())
check("long and random (32 characters)", len(code) >= 32)
check("the first use signs them in", store.redeem_handoff(code) == (token, "success"))
check("the second use doesn't: it's spent", store.redeem_handoff(code) == (token, "used"))
other = hosted.welcome_link(token, "today", "open")
with store._connect() as conn:
    conn.execute("UPDATE app_handoffs SET expires_at = ? WHERE code_hash = ?",
                 (int(time.time()) - 1, store.token_hash(LOGIN.search(other).group(1))))
check("past 24 hours it doesn't work", store.redeem_handoff(LOGIN.search(other).group(1)) == (token, "expired"))
check("two links are never the same", LOGIN.search(hosted.welcome_link(token, "today", "open")).group(1)
      != LOGIN.search(hosted.welcome_link(token, "today", "open")).group(1))
with store._connect() as conn:
    conn.execute("UPDATE app_handoffs SET expires_at = ? WHERE code_hash = ?",
                 (int(time.time()) - 10 * DAY, store.token_hash(code)))
store.new_handoff("someone-else")  # making a link prunes old ones
check("an old link is still known 10 days later, so it can offer a fresh one",
      store.peek_handoff(code) == (token, "used"))

os.environ["WELCOME_APP_URL"] = "daash://open"
check("WELCOME_APP_URL changes where the link goes (for the native app later)",
      hosted.welcome_link(token, "today", "open").startswith("daash://open/#/today?login="))
os.environ.pop("WELCOME_APP_URL", None)
check("by default it is the web app on this server", hosted.welcome_app_url() == "http://127.0.0.1:8999/app")

print("\n== a used or expired link offers a fresh one, no dead end")


def post(fn, body: dict) -> tuple[int, dict]:
    async def receive():
        return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
    scope = {"type": "http", "method": "POST", "path": "/", "query_string": b"", "client": ("192.0.2.1", 1),
             "headers": [(b"content-type", b"application/json")]}
    response = asyncio.run(fn(Request(scope, receive)))
    return response.status_code, json.loads(response.body)


status, said = post(app_mod.sign_in_handoff, {"code": code, "source": "welcome_email", "link": "open"})
check("a used welcome link answers 'used', and offers a fresh one", status == 401 and said["result"] == "used"
      and said["fresh"] is True and "already been used" in said["error"], said)
expired = hosted.welcome_link(token, "today", "open")
expired_code = LOGIN.search(expired).group(1)
with store._connect() as conn:
    conn.execute("UPDATE app_handoffs SET expires_at = ? WHERE code_hash = ?", (int(time.time()) - 1, store.token_hash(expired_code)))
status, said = post(app_mod.sign_in_handoff, {"code": expired_code, "source": "welcome_email"})
check("an expired one says so, with the fresh offer", said["result"] == "expired" and said["fresh"] is True and "24 hours" in said["error"], said)
status, said = post(app_mod.sign_in_handoff, {"code": "x" * 32, "source": "welcome_email"})
check("one nobody knows offers no fresh link (the app shows the usual sign-in instead)", said["fresh"] is False, said)
# Dec 18: a chat card's link (15 minutes, once) offers the same fresh email when it's spent or late.
card_code = store.new_handoff(token)
store.redeem_handoff(card_code)
status, said = post(app_mod.sign_in_handoff, {"code": card_code, "source": "card"})
check("a used chat card link offers a fresh one too", status == 401 and said["result"] == "used"
      and said["fresh"] is True and "from the chat" in said["error"], said)
late_code = store.new_handoff(token)
with store._connect() as conn:
    conn.execute("UPDATE app_handoffs SET expires_at = ? WHERE code_hash = ?", (int(time.time()) - 1, store.token_hash(late_code)))
status, said = post(app_mod.sign_in_handoff, {"code": late_code, "source": "chat"})
check("so does an expired one from a chat answer", said["result"] == "expired" and said["fresh"] is True
      and "2 hours" in said["error"], said)
status, said = post(app_mod.sign_in_handoff, {"code": "z" * 32, "source": "card"})
check("an unknown chat link still offers none", said["result"] == "invalid" and said.get("fresh") is not True, said)
status, said = post(app_mod.sign_in_handoff, {"code": card_code, "source": "weekly_email"})
check("a used weekly email link offers a fresh one too (Dec 28)", said["result"] == "used" and said["fresh"] is True
      and "from your email" in said["error"], said)
check("the app shows the fresh-link page for these", "step === \"fresh\"" in APP_JS and "Email me a fresh link" in APP_JS
      and "err.fresh" in APP_JS and "Sign in another way" in APP_JS)

links_sent: list[tuple] = []
real_can, real_link = support_mail.can_send, support_mail.send_link
support_mail.can_send = lambda: True
support_mail.send_link = lambda to, subject, text, page: links_sent.append((to, subject, text, page))
try:
    status, said = post(app_mod.sign_in_fresh, {"code": code, "source": "weekly_email"})
    check("asking for a fresh one emails it", status == 200 and said.get("ok") and len(links_sent) == 1, said)
    to, subject, text, _page = links_sent[0]
    check("to the address the account is under", to == store.email_for(token), to)
    fresh = LOGIN.search(text).group(1)
    check("marked as a fresh link, not a welcome email's", "source=fresh_email&link=fresh" in text, text)
    check("with a new link that works, once", fresh != code and store.redeem_handoff(fresh) == (token, "success")
          and store.redeem_handoff(fresh) == (token, "used"))
    status, said = post(app_mod.sign_in_fresh, {"code": code})
    check("one fresh link per old link", status == 400 and said["result"] == "limited" and len(links_sent) == 1, said)
    status, said = post(app_mod.sign_in_fresh, {"code": expired_code})
    check("an expired link gets one too", status == 200 and len(links_sent) == 2, said)
    for _ in range(3):
        spare = LOGIN.search(hosted.welcome_link(token, "today", "open")).group(1)
        store.redeem_handoff(spare)
        post(app_mod.sign_in_fresh, {"code": spare})
    check("at most 3 a day for one person, however many old links", len(links_sent) == store.FRESH_LINKS_PER_DAY, len(links_sent))
    unused = LOGIN.search(hosted.welcome_link(token, "today", "open")).group(1)
    status, said = post(app_mod.sign_in_fresh, {"code": unused})
    check("a link still unused gets nothing (it works: use it)", said.get("result") == "unknown", said)
    status, said = post(app_mod.sign_in_fresh, {"code": "y" * 32})
    check("an unknown link gets nothing, and says sign in instead", said.get("result") == "unknown" and "Sign in" in said["error"])
    check("no address in what it answers", "@" not in json.dumps(said))
finally:
    support_mail.can_send, support_mail.send_link = real_can, real_link
asks = [e for e in events if e[0] == "app_fresh_link_requested"]
check("each ask is counted once with where the link was from and what came of it, and nothing else",
      [a[2] for a in asks[:3]] == [{"source": "weekly_email", "result": "sent"}, {"source": "other", "result": "limited"},
                                   {"source": "other", "result": "sent"}]
      and asks[-1][2] == {"source": "other", "result": "unknown"}
      and not any(e[0] == "welcome_fresh_link_sent" for e in events), [a[2] for a in asks])
check("against the person the link was for, and nobody when it's unknown",
      asks[0][1] == store.get_user(token).email_hash and asks[-1][1] is None, [a[1] for a in asks])
check("a fresh link issued says so", any(e[0] == "app_link_issued" and e[2].get("source") == "fresh_email"
                                         and e[2].get("route") == "today" for e in events))

# --------------------------------------------------------------------------------------- weekly email
print("\n== the Monday email: none in the first 14 days with the flag on, then only with a plan")
reset()
monday = datetime(2033, 5, 16).date()
week_now = datetime(2033, 5, 16, 9, tzinfo=timezone.utc).timestamp()


def joined(days: float, plan: bool) -> str:
    fingerprint = person(0)
    with store._connect() as conn:
        conn.execute("UPDATE users SET created_at = ? WHERE email_hash = ?", (int(week_now - days * DAY), fingerprint))
    PLANS[store.tokens_for(fingerprint)[-1]] = plan
    return fingerprint


PLANS: dict[str, bool] = {}
real = (hosted._plan_answer, hosted._plan_frame, hosted.weekly.summary, hosted.weekly_message)
hosted._plan_answer = lambda token: {"token": token}
hosted._plan_frame = lambda *a: None
hosted.weekly.summary = lambda answer, today, frame=None: (
    {"this_week": {"sessions": 3, "km": "30"}, "no_plan": False} if PLANS[answer["token"]]
    else {"last_week": "3 runs, 20 km", "no_plan": True})
hosted.weekly_message = lambda base, token, fingerprint, said, monday: ("s", "t", "h")
new_plan, mid_plan, old_plan, old_runs = joined(3, True), joined(10, True), joined(20, True), joined(20, False)


def weekly() -> set[str]:
    mailed_to: list[str] = []
    with store._connect() as conn:
        conn.execute("UPDATE users SET weekly_sent = NULL")
    hosted._WEEKLY_NOTHING.clear()
    hosted.weekly_email_once(monday, send=lambda to, *a: mailed_to.append(to), spacing=0, now=week_now, room=50)
    return {store.email_fingerprint(t) for t in mailed_to}


try:
    off = weekly()
    os.environ["WELCOME_EMAILS_ENABLED"] = "on"
    os.environ["WELCOME_EMAILS_DRY_RUN"] = "on"
    dry = weekly()
    os.environ.pop("WELCOME_EMAILS_DRY_RUN", None)
    on = weekly()
finally:
    os.environ.pop("WELCOME_EMAILS_ENABLED", None)
    os.environ.pop("WELCOME_EMAILS_DRY_RUN", None)
    hosted._plan_answer, hosted._plan_frame, hosted.weekly.summary, hosted.weekly_message = real
check("flag off: unchanged (everyone past their first 7 days, plan or not)", off == {mid_plan, old_plan, old_runs}, off)
check("flag on in a dry run: the Monday email as with the flag off (no welcome email goes, so none is replaced)",
      dry == off, dry)
check("flag on: nobody in their first 14 days, even with a plan", new_plan not in on and mid_plan not in on, on)
check("flag on: after 14 days, people with a plan on the go get it", old_plan in on)
check("flag on: after 14 days, people with no plan don't", old_runs not in on)
check("active plan means sessions planned, not runs logged",
      hosted.weekly_has_active_plan({"this_week": {"sessions": 2}, "no_plan": False})
      and not hosted.weekly_has_active_plan({"last_week": "x", "no_plan": True}) and not hosted.weekly_has_active_plan(None))

# ------------------------------------------------------------------------------------------ the copy
print("\n== the copy")
unsub = "https://example.test/stop"
link = "https://example.test/app/#/today?login=abc"
for lang in ("en", "ko"):
    for app in ("Claude", None):
        for key in welcome.KEYS:
            subject, text, page = welcome.compose(key, app, unsub, link if welcome.needs_link(key, app) else None, lang=lang)
            body = text.split("—")[0]
            check(f"{lang}/{app}/{key}: signed Bart, unsubscribe link, not-Garmin line, at most one button",
                  "Bart" in body and unsub in text and unsub in page and body.count(link) <= 1
                  and ("Garmin이 만들거나" in text if lang == "ko" else "not made or endorsed by Garmin" in text), text)
            check(f"{lang}/{app}/{key}: no password route", "password" not in text.lower() and "비밀번호" not in text)
PRE = re.compile(r'<div style="display:none[^"]*">([^<]+)</div>')
for lang in ("en", "ko"):
    for app in ("Claude", None):
        for key in welcome.KEYS:
            subject, pre, lines, label = welcome._lines(key, app, lang == "ko")
            _s, text, page = welcome.compose(key, app, unsub, link, lang=lang)
            check(f"{lang}/{app}/{key}: the button says it opens the Daash app", ("Daash 앱" if lang == "ko" else "Daash app") in label
                  and f">{label}</a>" in page and "Claude" not in label and "ChatGPT" not in label, label)
            found = PRE.search(page)
            check(f"{lang}/{app}/{key}: a preheader in the HTML, not in the plain text",
                  found is not None and found.group(1) == html.escape(pre) and pre and pre not in text, (pre, text[:80]))
fresh_s, fresh_t, fresh_h = welcome.fresh_link_email(link)
check("the fresh-link email's button opens the Daash app and says so",
      ">Open the Daash app</a>" in fresh_h and "This opens the Daash app and signs you in." in fresh_t and PRE.search(fresh_h))
check("no App Store or Google Play links, no Garmin password line",
      not any(w in " ".join(welcome.compose(k, a, unsub, link, lang=l)[1] for k in welcome.KEYS for a in ("Claude", None) for l in ("en", "ko")).lower()
              for w in ("app store", "google play", "play.google", "apps.apple", "password", "비밀번호")))
check("English is signed off the Kiwi way", "Kia ora," in welcome.compose("d0_open", None, unsub, link)[1]
      and "Cheers,\nBart" in welcome.compose("d0_open", None, unsub, link)[1])
check("without a link the button is left out, never pointing nowhere",
      "Open the Daash app" not in welcome.compose("d0_open", None, unsub, None)[1] and 'href=""' not in welcome.compose("d0_open", None, unsub, None)[2])
check("the html escapes what it shows", "<script>" not in welcome.compose("d0_open", None, unsub, "x\"><script>")[2])

# ---------------------------------------------------------------------------------------- the mailer
print("\n== the mailer")
posted: list[dict] = []
real_request, real_counted = support_mail._request, support_mail._counted
support_mail._request = lambda method, path, body=None, *a, **k: posted.append(body)
support_mail._counted = lambda kind: None
try:
    support_mail.send_weekly("a@example.com", "s", "t", "<p>h</p>", "https://x/stop", kind="lifecycle",
                             sender=support_mail.WELCOME_FROM, email_key="d1_watch")
    support_mail.send_link("a@example.com", "s", "t", "<p>h</p>")
finally:
    support_mail._request, support_mail._counted = real_request, real_counted
check("the series comes from support@daash.run (replies reach Bart), tagged, with List-Unsubscribe",
      "support@daash.run" in posted[0]["from"] and {"name": "email_key", "value": "d1_watch"} in posted[0]["tags"]
      and "List-Unsubscribe" in posted[0]["headers"], posted[0])
check("a fresh link is transactional, like a code", "hello@daash.run" in posted[1]["from"] and "headers" not in posted[1])

# ---------------------------------------------------------------------------------------- the data it reads
print("\n== what it reads, and forgetting")
reset()
tracked = person(5 * MIN)
user_token = store.tokens_for(tracked)[-1]
hosted.sent_to_watch(user_token, store.get_user(user_token), "chat_plan", 5, False)
check("create_plan marks the person as having a plan, and a workout on the watch",
      store.has_plan(tracked) and store.has_sent_to_watch(tracked))
store.claim_welcome(tracked, "d0_open")
store.claim_fresh_link("z" * 32, user_token)
store.forget_usage(user_token, tracked)
with store._connect() as conn:
    left = conn.execute("SELECT COUNT(*) FROM welcome_emails WHERE user_id = ?", (tracked,)).fetchone()[0]
    fresh_left = conn.execute("SELECT COUNT(*) FROM fresh_links WHERE subject = ?", (user_token,)).fetchone()[0]
check("disconnecting deletes what the series kept about them", left == 0 and fresh_left == 0 and not store.has_plan(tracked))

print("\nall checks passed" if not failures else f"\n{failures} FAILED")
raise SystemExit(1 if failures else 0)
