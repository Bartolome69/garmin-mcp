"""The welcome series (Dec 3): each of the four emails goes to the right people at the right time and
never twice, not to anyone it shouldn't, and nothing at all with the flag off or in a dry run.

Run: .venv/bin/python tests/welcome_test.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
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
from cryptography.fernet import Fernet  # noqa: E402
os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import store, support_mail, welcome  # noqa: E402

failures = 0


def check(name: str, ok: bool, detail: object = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f" ({str(detail)[:300]})"))
    if not ok:
        failures += 1


MIN, HOUR, DAY = 60, 3600, 86400
NOW = 2_000_000_000
store.set_setting("welcome_since", "1")  # the feature shipped long ago, in this world
sent: list[dict] = []
events: list[tuple[str, str, dict]] = []
hosted.analytics.capture = lambda event, who, props=None, **k: events.append((event, who, props or {}))
n = 0


def person(age: float, *, used_ago: float | None = None, watch: bool = False, plan: bool = False,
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
    sent.clear()
    events.clear()


# ----------------------------------------------------------------------------------------------- welcome
print("\n== 1. welcome: about 15 minutes after connecting, one job, a first workout")
reset()
ready = person(20 * MIN)
too_soon = person(5 * MIN)
has_workout = person(20 * MIN, watch=True)
long_ago = person(8 * HOUR)
counts = run()
check("goes to someone connected 20 minutes ago", got(ready) == ["welcome"], got(ready))
check("not to someone connected 5 minutes ago", got(too_soon) == [])
check("not to someone who has already sent a workout to the watch", got(has_workout) == [])
check("not to someone whose moment has gone (8 hours on, from a late first run)", got(long_ago) == [])
check("one email went, as counted", counts["sent"] == 1 and len(sent) == 1, counts)

# --------------------------------------------------------------------------------------------- the nudge
print("\n== 2. nudge: a day after connecting, only if nothing is on the watch")
reset()
idle = person(25 * HOUR)
done = person(25 * HOUR, watch=True)
early = person(23 * HOUR)
late = person(3 * DAY)
run()
check("goes to someone a day in with nothing on the watch", got(idle) == ["nudge"], got(idle))
check("not to someone who has sent a workout", got(done) == [])
check("not before 24 hours", got(early) == [])
check("not after the day is over", got(late) == [])
nudge = next(m for m in sent if m["email_key"] == "nudge")
check("its subject names the problem", nudge["subject"] == "Nothing's on your watch yet", nudge["subject"])
check("it names the unfinished step, says it takes 2 minutes, gives the prompt and the app fallback",
      "haven't sent a workout to your watch" in nudge["text"] and "2 minutes" in nudge["text"]
      and welcome.PROMPT in nudge["text"] and "https://daash.run/app" in nudge["text"]
      and "https://daash.run/app" in nudge["html"], nudge["text"])

# ------------------------------------------------------------------------------------------------ day 7
print("\n== 3. day 7: has used the connector, no plan yet")
reset()
used_no_plan = person(8 * DAY, used_ago=2 * DAY)
never_used = person(8 * DAY)
has_plan = person(8 * DAY, used_ago=2 * DAY, plan=True)
stopped = person(15 * DAY, used_ago=2 * DAY)
run()
check("goes to someone who used it and has no plan", "day7" in got(used_no_plan), got(used_no_plan))
check("not to someone who never used the connector", got(never_used) == [])
check("not to someone with a plan", got(has_plan) == [])
check("not after the series stops, 14 days after connecting", "day7" not in got(stopped), got(stopped))
check("a plan built in the app counts as a plan too", not welcome.due(
    "day7", welcome.Person(NOW - 8 * DAY, NOW - DAY, False, True), NOW))

# ----------------------------------------------------------------------------------------------- day 21
print("\n== 4. day 21: hasn't used the connector for 7 days or more")
reset()
lapsed = person(22 * DAY, used_ago=10 * DAY)
active = person(22 * DAY, used_ago=2 * DAY)
never = person(22 * DAY)
too_late = person(30 * DAY, used_ago=20 * DAY)
reconnected = person(22 * DAY)
with store._connect() as conn:  # a new sign-in cleared last_seen_at, but they used it this week
    conn.execute("INSERT INTO usage_weeks (person, week_start, tool_calls, watch_sends) VALUES (?, ?, 3, 0)",
                 (reconnected, store.week_start(NOW)))
run()
check("goes to someone not seen for 10 days", got(lapsed) == ["day21"], got(lapsed))
check("goes to someone who connected and never used it", got(never) == ["day21"], got(never))
check("not to someone who used it two days ago", got(active) == [])
check("not to someone a new sign-in made look unused, whose weekly counts show they used it", got(reconnected) == [])
check("not after its window", got(too_late) == [])
d21 = next(m for m in sent if m["email_key"] == "day21")
check("it is one line and a prompt", d21["subject"] == "Want me to set up next week?"
      and "Want me to set up next week?" in d21["text"] and welcome.WEEK_PROMPT in d21["text"], d21["text"])

# -------------------------------------------------------------------------------------------- the rules
print("\n== rules: once only, unsubscribes, no backfill, flag, dry run")
reset()
a = person(20 * MIN)
first = run()
second = run()
third = run()
check("each email goes at most once: a re-run sends nothing", first["sent"] == 1 and second["sent"] == 0 and third["sent"] == 0, (first, second))
check("it is recorded as (user_id, email_key, sent_at)", got(a) == ["welcome"])
with store._connect() as conn:
    cols = [r[1] for r in conn.execute("PRAGMA table_info(welcome_emails)")]
check("in the new table", cols == ["user_id", "email_key", "sent_at"], cols)

reset()
stopped_emails = person(20 * MIN, opted_out=True)
no_address = person(20 * MIN, address=False)
run()
check("someone who unsubscribed is left alone", got(stopped_emails) == [])
check("someone with no address kept is left alone", got(no_address) == [])

reset()
old = person(20 * MIN)
store.set_setting("welcome_since", str(NOW - 10 * MIN))  # the feature shipped 10 minutes ago
before = person(20 * MIN)
with store._connect() as conn:
    conn.execute("UPDATE users SET created_at = ? WHERE email_hash = ?", (NOW - 3600 - 20 * MIN, before))
    conn.execute("UPDATE users SET created_at = ? WHERE email_hash = ?", (NOW - 20 * MIN + 1, old))
store.set_setting("welcome_since", str(NOW - 30 * MIN))
before_ship = person(2 * HOUR)
run()
check("someone connected before the feature shipped gets nothing, however their age fits a window",
      got(before) == [] and got(before_ship) == [], (got(before), got(before_ship)))
check("someone connected after it shipped does", got(old) == ["welcome"], got(old))
store.set_setting("welcome_since", "1")

reset()
one = person(20 * MIN, token_count=2)
run()
check("one person with two connections gets one email", len(sent) == 1 and got(one) == ["welcome"], len(sent))

reset()
person(20 * MIN)
check("off by default", hosted.welcome_enabled() is False and hosted.welcome_dry_run() is False)
sent.clear()
mailed: list = []
real_can, real_send, real_once = support_mail.can_send, support_mail.send_weekly, hosted.welcome_email_once
support_mail.can_send = lambda: True
support_mail.send_weekly = lambda *a, **k: mailed.append(a)
try:
    hosted.welcome_email_pass()
    check("with the flag off, the pass sends nothing and claims nothing", not mailed and got(store.email_fingerprint("p6@example.com")) == [])
    os.environ["WELCOME_EMAILS_ENABLED"] = "on"
    hosted.welcome_email_pass()
finally:
    support_mail.can_send, support_mail.send_weekly = real_can, real_send
    os.environ.pop("WELCOME_EMAILS_ENABLED", None)
check("the flag is read from WELCOME_EMAILS_ENABLED", hosted.welcome_enabled() is False)
os.environ["WELCOME_EMAILS_ENABLED"] = "on"
check("on, it reads on", hosted.welcome_enabled() is True)
os.environ.pop("WELCOME_EMAILS_ENABLED", None)

reset()
dry_a = person(20 * MIN)
dry_b = person(25 * HOUR)
counts = run(dry_run=True)
with store._connect() as conn:
    claimed = conn.execute("SELECT COUNT(*) FROM welcome_emails").fetchone()[0]
check("a dry run sends nothing, claims nothing and counts what it would send",
      not sent and claimed == 0 and counts["would_send"] == 2 and counts["sent"] == 0 and not events, (counts, claimed))
due = hosted.welcome_due(NOW)
check("and the same people go out when it isn't a dry run", {(k, p) for k, p, _t, _c in due} == {("welcome", dry_a), ("nudge", dry_b)}, due)
real = run()
check("really sending afterwards still works", real["sent"] == 2 and len(sent) == 2, real)

reset()
failing = person(20 * MIN)
sent.clear()


def refuse(*a, **k):
    raise OSError("not taken")


hosted.welcome_email_once(NOW, send=refuse, spacing=0)
check("when Resend refuses, the claim is given back and the next pass tries again", got(failing) == [])
run()
check("and it goes then", got(failing) == ["welcome"])

reset()
for _ in range(3):
    person(20 * MIN)
real_cap, real_reserve = hosted.EMAIL_DAILY_CAP, hosted.EMAIL_RESERVE
hosted.EMAIL_DAILY_CAP, hosted.EMAIL_RESERVE = 22, 20  # room for two
counts = run()
hosted.EMAIL_DAILY_CAP, hosted.EMAIL_RESERVE = real_cap, real_reserve
check("it keeps Resend's reserve for sign-in codes: the rest wait for the next pass", counts["sent"] == 2 and counts["held"] == 1, counts)
check("the held one still goes later", run()["sent"] == 1)

reset()
for _ in range(5):
    person(20 * MIN)
check("candidates come in batches, never everyone at once", len(store.welcome_candidates("welcome", NOW - 6 * HOUR, NOW - 15 * MIN, limit=2)) == 2)

# -------------------------------------------------------------------------------------------------- events
print("\n== tracking")
reset()
who = person(20 * MIN)
run()
sends = [e for e in events if e[0] == "lifecycle_email_sent"]
check("one small lifecycle_email_sent event a send, carrying the email_key", len(sends) == 1
      and sends[0][2].get("email_key") == "welcome" and set(sends[0][2]) <= {"email_key", "$process_person_profile"}, sends)
check("and no address in it", "@" not in str(sends))

# ------------------------------------------------------------------------------------------------- copy
print("\n== the copy")
unsub = "https://example.test/stop"
copies = {k: welcome.compose(k, "Claude", unsub) for k in welcome.KEYS}
every = " ".join(t + h for _s, t, h in copies.values()).lower()
check("none mentions a password route", "password" not in every and "sign in with" not in every)
check("none says Garmin made or backs Daash; each says it is independent",
      all("not made or endorsed by Garmin" in t for _s, t, _h in copies.values()) and "approved" not in every and "official" not in every)
check("each is signed Bart, with an unsubscribe link and the stops-on-its-own line",
      all(t.rstrip().split("\n")[-4].strip() == "Bart" or "\nBart\n" in t for _s, t, _h in copies.values())
      and all(unsub in t and unsub in h and "stop on their own after a couple of weeks" in t for _s, t, h in copies.values()))
welcome_s, welcome_t, welcome_h = copies["welcome"]
check("the welcome gives the example prompt, asks them to reply if confused, and names their app",
      welcome.PROMPT in welcome_t and "reply to this email" in welcome_t and "Paste this into Claude" in welcome_t, welcome_t)
check("with no app known it says the AI they connected", "the AI you connected Daash to" in welcome.compose("welcome", None, unsub)[1])
check("the day-7 email suggests a plan towards a goal race", "goal race" in copies["day7"][1] and welcome.PLAN_PROMPT in copies["day7"][1])
check("the copy escapes what it shows", "&" not in welcome_h.split("<body")[1].replace("&amp;", "").replace("&#x27;", "").replace("&quot;", ""))

# ---------------------------------------------------------------------------------------- the mailer
print("\n== the mailer: from support@, tagged")
posted: list[dict] = []
real_request, real_counted = support_mail._request, support_mail._counted
support_mail._request = lambda method, path, body=None, *a, **k: posted.append(body)
support_mail._counted = lambda kind: None
try:
    support_mail.send_weekly("a@example.com", "s", "t", "<p>h</p>", "https://x/stop", kind="lifecycle",
                             sender=support_mail.WELCOME_FROM, email_key="nudge")
    support_mail.send_weekly("a@example.com", "s", "t", "<p>h</p>", "https://x/stop")
finally:
    support_mail._request, support_mail._counted = real_request, real_counted
check("the series comes from support@daash.run, tagged with its kind and key",
      "support@daash.run" in posted[0]["from"]
      and {"name": "email_key", "value": "nudge"} in posted[0]["tags"] and {"name": "kind", "value": "lifecycle"} in posted[0]["tags"]
      and "List-Unsubscribe" in posted[0]["headers"], posted[0])
check("the Monday email is unchanged: its own sender, no email_key tag", "hello@daash.run" in posted[1]["from"]
      and all(t["name"] != "email_key" for t in posted[1]["tags"]), posted[1])

# ---------------------------------------------------------------------------------------- the data it reads
print("\n== what it reads")
reset()
tracked = person(20 * MIN)
user_token = store.tokens_for(tracked)[-1]
user = store.get_user(user_token)
check("a plan put on the watch from a chat is noted, so day 7 knows", not store.has_plan(tracked))
hosted.sent_to_watch(user_token, user, "chat_plan", 5, False)
check("create_plan marks the person as having a plan", store.has_plan(tracked))
other = person(20 * MIN)
hosted.sent_to_watch(store.tokens_for(other)[-1], store.get_user(store.tokens_for(other)[-1]), "chat_schedule", 1, False)
check("a single scheduled workout doesn't", not store.has_plan(other) and store.has_sent_to_watch(other))
store.claim_welcome(tracked, "welcome")
store.forget_usage(user_token, tracked)
with store._connect() as conn:
    left = conn.execute("SELECT COUNT(*) FROM welcome_emails WHERE user_id = ?", (tracked,)).fetchone()[0]
check("disconnecting deletes what the series kept about them", left == 0 and not store.has_plan(tracked))

print("\nall checks passed" if not failures else f"\n{failures} FAILED")
raise SystemExit(1 if failures else 0)
