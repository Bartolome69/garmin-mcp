"""The welcome email (Dec 29): one email about an hour after connecting, to the right people, within the
caps, as a 50/50 test whose groups are given as people connect and never change; and nothing at all with
the flag off or in a dry run. Its sign-in link works once, for 3 days, and a spent or expired one offers a fresh link, good for a
day. Turning the weekly email off leaves the stuck-connection email and Garmin's activity pushes alone.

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
os.environ["WELCOME_HOLDOUT_PCT"] = "0"  # everyone in "test"; the section on the two groups below sets its own
from cryptography.fernet import Fernet  # noqa: E402
os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import app as app_mod, jobs, store, support_mail, welcome, worker  # noqa: E402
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
store.set_setting(store.WELCOME_SINCE, "1")  # started long ago, in this world
sent: list[dict] = []
events: list[tuple[str, str, dict]] = []
hosted.analytics.capture = lambda event, who, props=None, **k: events.append((event, who, props or {}))
profiles: dict[str, dict] = {}  # what was set on each PostHog person, by their distinct id


def capture_person(event: str, who: str, props=None, person=None) -> None:
    events.append((event, who, props or {}))
    profiles.setdefault(who, {}).update(person or {})


hosted.analytics.capture_person = capture_person
n = 0


def connect(fingerprint: str, client: str, token: str | None = None) -> None:
    """This person's app or connector collects its sign-in."""
    subject = token or store.tokens_for(fingerprint)[-1]
    store.save_oauth_token(f"{subject}-{client}", kind="access", client_id=client, subject=subject, scopes="",
                           resource=None, expires_at=None)


def person(age: float, *, opted_out: bool = False, address: bool = True, token_count: int = 1,  # noqa: PLR0913
           client: str | None = "claude-client", app_too: bool = False, keep_ever: bool = False,
           assign: bool = True) -> str:
    """Someone who connected `age` seconds before NOW, with `client`, and was given their
    group then, as a sign-in does it; returns who they are to Daash."""
    global n
    n += 1
    email = f"p{n}@example.com"
    fingerprint = store.email_fingerprint(email) if address else None
    who = fingerprint or f"tok{n}-0"
    for i in range(token_count):
        store.save_user(f"p{n}***@example.com", '{"di_token": "x"}', email_hash=fingerprint, email=email if address else None,
                        user_token=f"tok{n}-{i}")
    with store._connect() as conn:
        for i in range(1, token_count):  # save_user keeps one row a person; older data can have more
            conn.execute("INSERT INTO users (user_token, email_masked, token_blob, created_at, email_hash, email_enc) "
                         "SELECT ?, email_masked, token_blob, created_at, email_hash, email_enc FROM users WHERE user_token = ?",
                         (f"tok{n}-{i - 1}", f"tok{n}-{token_count - 1}"))
        conn.execute("UPDATE users SET created_at = ?, email_opt_out = ? WHERE COALESCE(email_hash, user_token) = ?",
                     (int(NOW - age), 1 if opted_out else None, who))
        if not keep_ever:
            conn.execute("UPDATE people_ever SET first_at = ? WHERE person = ?", (int(NOW - age), who))
    for i in range(token_count):
        for each in (client, store.APP_CLIENT_ID if app_too else None):
            if each:
                connect(who, each, f"tok{n}-{i}")
    if assign and (since := store.welcome_since()) is not None:
        hosted.welcome_assign(NOW - age, since)
    return who


def state(who: str) -> tuple | None:
    """(group, outcome) kept for them, or None."""
    with store._connect() as conn:
        return conn.execute("SELECT grp, outcome FROM welcome_people WHERE person = ?", (who,)).fetchone()


def rows(table: str) -> int:
    with store._connect() as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def named(event: str) -> list[dict]:
    return [e[2] for e in events if e[0] == event]


def run(now: float = NOW, **kwargs) -> dict:
    sent.clear()
    kwargs.setdefault("spacing", 0)
    return hosted.welcome_email_once(now, send=lambda to, subject, text, page, unsub, **k: sent.append(
        {"to": to, "subject": subject, "text": text, "html": page, "unsub": unsub, **k}), **kwargs)


def got(fingerprint: str) -> list[str]:
    with store._connect() as conn:
        return sorted(r[0] for r in conn.execute("SELECT email_key FROM welcome_emails WHERE user_id = ?", (fingerprint,)))


def reset() -> None:
    with store._connect() as conn:
        conn.execute("DELETE FROM users")
        conn.execute("DELETE FROM welcome_emails")
        for table in ("welcome_people", "people_ever", "oauth_tokens", "email_sends"):
            conn.execute(f"DELETE FROM {table}")
        conn.execute("DELETE FROM app_handoffs")
        conn.execute("DELETE FROM fresh_links")
    sent.clear()
    events.clear()


APP = {"value": None}  # what oauth.app_for_user answers, per test
real_assistant = hosted.oauth.assistant_for_user
hosted.oauth.assistant_for_user = lambda token: APP["value"]
LOGIN = re.compile(r"login=([\w-]+)")


# ----------------------------------------------------------------------------------------- who and when
print("\n== one email, about an hour after connecting")
reset()
fresh_in, hour_in = person(59 * MIN), person(61 * MIN)
counts = run()
check("nothing before the hour, though the group is there from the start", state(fresh_in) == ("test", None) and got(fresh_in) == [], state(fresh_in))
check("sent once an hour has passed", got(hour_in) == [welcome.KEY] and state(hour_in) == ("test", "sent") and counts["sent"] == 1, counts)
check("one only, however many passes, now or weeks later",
      run()["sent"] == 0 and [run(NOW + d * DAY)["sent"] for d in (1, 3, 7, 30)] == [1, 0, 0, 0]  # the 1: fresh_in's own
      and got(hour_in) == [welcome.KEY] and got(fresh_in) == [welcome.KEY])
importlib.reload(welcome)  # a restart or a deploy: nothing in memory survives, the tables do
hosted.welcome = welcome
check("nor after a restart", run()["sent"] == 0)
check("the claim is True once only", store.claim_welcome("x", welcome.KEY, NOW) and not store.claim_welcome("x", welcome.KEY, NOW))

reset()
two = person(2 * HOUR, token_count=2)
run()
check("one person with two connections gets one email", len(sent) == 1 and got(two) == [welcome.KEY], len(sent))

reset()
old_series = person(2 * HOUR)
for key in ("welcome", "d0_open", "d7_plan"):
    store.claim_welcome(old_series, key, NOW - 90 * DAY)
run()
check("rows of the earlier series stay, and don't stand for this email", got(old_series) == ["d0_open", "d7_plan", "welcome", welcome.KEY])

print("\n== only people new since the launch")
reset()
with store._connect() as conn:
    conn.execute("DELETE FROM settings WHERE name = ?", (store.WELCOME_SINCE,))
earlier = person(2 * HOUR)
run(dry_run=True)
check("a dry run doesn't start it", store.welcome_since() is None)
run()
check("the first real pass does, and nobody who connected before gets anything",
      store.welcome_since() == NOW and state(earlier) is None and not sent, store.welcome_since())
later = person(-HOUR)
run(NOW + 3 * HOUR)
check("someone who connects after does", got(later) == [welcome.KEY] and store.welcome_since() == NOW)
store.set_setting(store.WELCOME_SINCE, "1")

reset()
back = person(30 * MIN, assign=False)
with store._connect() as conn:
    conn.execute("UPDATE people_ever SET first_at = ? WHERE person = ?", (NOW - 60 * DAY, back))
run()
check("someone back after disconnecting months ago isn't new", state(back) is None and not sent)
reset()
again = person(2 * HOUR)
run()
again_token = store.tokens_for(again)[-1]
store.delete_user(again_token)
store.forget_usage(again_token, again)
n -= 1
person(-10 * MIN, keep_ever=True)
run(NOW + 2 * HOUR)
check("nor someone who got it, disconnected and came back the same day", not sent, sent)

# --------------------------------------------------------------------------------------- skipping
print("\n== who is skipped, and why")
reset()
opened = person(2 * HOUR, app_too=True)
joined_in_app = person(2 * HOUR, client=store.APP_CLIENT_ID)
stopped = person(2 * HOUR, opted_out=True)
nowhere = person(2 * HOUR, address=False)
unfinished = person(2 * HOUR, client=None)
run()
check("someone who has opened the app", state(opened) == ("test", "opened_app"), state(opened))
check("someone who joined through the app itself", state(joined_in_app) == ("test", "opened_app"), state(joined_in_app))
check("someone who unsubscribed", state(stopped) == ("test", "opted_out"), state(stopped))
check("someone with no address", state(nowhere) == ("test", "no_address"), state(nowhere))
check("someone whose AI app never finished connecting isn't in the test", state(unfinished) is None)
check("none of them got an email, all of them were given a group first", not sent and len(named("welcome_assigned")) == 4
      and [e[0] for e in events[:4]] == ["welcome_assigned"] * 4, [e[0] for e in events])
check("each skip is recorded once, with its reason and its group",
      (run(), sorted((p["reason"], p["detail"], p["group"]) for p in named("welcome_email_skipped")))[1]
      == [("opened_app", "opened_app", "test"), ("opened_app", "opened_app", "test"),
          ("other", "no_address", "test"), ("other", "opted_out", "test")], named("welcome_email_skipped"))
connect(unfinished, "claude-client")
run()
check("nor if it finishes hours later", state(unfinished) is None and not sent)

reset()
for _ in range(5):
    person(3 * HOUR, client=None)
behind = person(2 * HOUR, assign=False)
hosted_batch = store.welcome_candidates(NOW - 2 * DAY, NOW - HOUR, 1)
check("unfinished connections never crowd out the people behind them", [c[0] for c in hosted_batch] == [behind])

# ------------------------------------------------------------------------------------------- the caps
print("\n== the caps, carrying over, and giving up")


def used(kind: str, count: int, at: float = NOW) -> None:
    with store._connect() as conn:
        conn.execute("INSERT OR REPLACE INTO email_sends VALUES (?, ?, ?)",
                     (datetime.fromtimestamp(at, timezone.utc).date().isoformat(), kind, count))


def room(at: float = NOW) -> int:
    return hosted.email_room("welcome", hosted.WELCOME_CAP, at)


check("80 a day by default", hosted.WELCOME_CAP == 80)
reset()
check("80 on a fresh day", room() == 80, room())
used("welcome", 30)
check("less what has gone today", room() == 50, room())
used("lifecycle", 15)
check("other emails come out of the day's 100, after the 20 kept", room() == 100 - 20 - 45, room())
used("weekly", 40)
check("20 a day are always left for sign-in codes", room() == 0, room())
reset()
month_start = datetime(2033, 5, 1, 12, tzinfo=timezone.utc).timestamp()
at_18 = datetime(2033, 5, 18, 12, tzinfo=timezone.utc).timestamp()  # 14 days left, this one counted
used("weekly", 2700, month_start)
check("the month's 3,000 keeps 20 for each day to come", room(at_18) == 3000 - 2700 - 14 * 20, room(at_18))
used("weekly", 2990, month_start)
check("and nothing goes past it", room(at_18) == 0)

reset()
line = [person(5 * HOUR), person(4 * HOUR), person(3 * HOUR)]
used("welcome", 78)
counts = run()
check("the day's cap holds back whoever doesn't fit, oldest sent first",
      [got(p) for p in line] == [[welcome.KEY], [welcome.KEY], []] and counts["sent"] == 2 and counts["held"] == 1, counts)
check("everyone has their group already, sent or not", [state(p)[0] for p in line] == ["test"] * 3
      and len(named("welcome_assigned")) == 3)
newer = person(-20 * HOUR)
used("welcome", 79, NOW + DAY)
run(NOW + DAY)
check("the next day the carried-over one goes first", got(line[2]) == [welcome.KEY] and got(newer) == [], (got(line[2]), got(newer)))
check("still one assignment each", sorted(e[1] for e in events if e[0] == "welcome_assigned")
      == sorted(hosted.analytics.distinct_id(p) for p in (*line, newer)))

reset()
used("welcome", 80)
waits, looked = person(2 * HOUR), person(2 * HOUR)
run()
connect(looked, store.APP_CLIENT_ID)
used("welcome", 80, NOW + DAY)
run(NOW + DAY)
check("held for two days running, still waiting inside 48 hours", state(waits) == ("test", None))
run(NOW + 46 * HOUR - MIN)
check("someone who opened the app while waiting isn't sent it", state(looked) == ("test", "opened_app") and got(looked) == [], state(looked))
check("and 48 hours, less a minute, still sends", got(waits) == [welcome.KEY])
reset()
used("welcome", 80)
late = person(2 * HOUR)
run()
run(NOW + 46 * HOUR + MIN)
check("past 48 hours it's dropped, and says why", state(late) == ("test", "cap_expired") and got(late) == []
      and [(p["reason"], p["group"]) for p in named("welcome_email_skipped")] == [("cap", "test")], state(late))
check("for good", run(NOW + 3 * DAY)["sent"] == 0)

reset()
used("welcome", 80)
quits, gone = person(2 * HOUR), person(2 * HOUR)
run()
store.opt_out_of_email(quits)
store.delete_user(store.tokens_for(gone)[-1])
used("welcome", 0)
run()
check("unsubscribed while waiting", state(quits) == ("test", "opted_out") and got(quits) == [])
check("account gone while waiting", state(gone) == ("test", "no_address") and not sent)

# ------------------------------------------------------------------------------------- Resend's refusals
print("\n== when Resend says no, or nothing")


def refuse(*a, **k):
    tried.append(a[0])
    raise OSError("not taken")


def silent(*a, **k):
    tried.append(a[0])
    raise support_mail.Unanswered("no answer")


tried: list[str] = []
reset()
failing = person(2 * HOUR)
hosted.welcome_email_once(NOW, send=refuse, spacing=0)
check("a refusal gives the claim back", got(failing) == [] and state(failing) == ("test", None))
hosted.welcome_email_once(NOW + 5 * MIN, send=refuse, spacing=0)
check("it isn't tried again on every pass", len(tried) == 1)
run(NOW + 16 * MIN)
check("but is a quarter of an hour on", got(failing) == [welcome.KEY] and not named("welcome_email_skipped"))
reset()
tried.clear()
never = person(2 * HOUR)
for h in range(0, 48):
    hosted.welcome_email_once(NOW + h * HOUR, send=refuse, spacing=0)
check("refused for two days: failed, after a handful of tries", state(never) == ("test", "failed") and 3 <= len(tried) <= 8, (state(never), len(tried)))
reset()
maybe = person(2 * HOUR)
hosted.welcome_email_once(NOW, send=silent, spacing=0)
check("no answer: it may have gone, so it's never sent again", state(maybe) == ("test", "failed")
      and got(maybe) == [welcome.KEY] and run(NOW + HOUR)["sent"] == 0)
reset()
cut_off = person(2 * HOUR)
store.claim_welcome(cut_off, welcome.KEY, NOW)
run(NOW + 5 * MIN)
check("claimed a moment ago by another pass: left to it", state(cut_off) == ("test", None) and not sent)
run(NOW + 2 * HOUR)
check("claimed by a pass that died: failed, not sent twice", state(cut_off) == ("test", "failed") and not sent)

# ----------------------------------------------------------------------------------------- the two groups
print("\n== the two groups")
os.environ.pop("WELCOME_HOLDOUT_PCT", None)
names = [store.email_fingerprint(f"h{i}@example.com") for i in range(4000)]


def control_share() -> float:
    return [hosted.welcome_group(p) for p in names].count("control") / len(names)


check("half and half by default", 0.46 < control_share() < 0.54, control_share())
check("the same person, the same group", [hosted.welcome_group(p) for p in names] == [hosted.welcome_group(p) for p in names])
os.environ["WELCOME_HOLDOUT_PCT"] = "20"
check("WELCOME_HOLDOUT_PCT sets it", 0.17 < control_share() < 0.23, control_share())
os.environ["WELCOME_HOLDOUT_PCT"] = "0"
check("0: everyone is sent it", control_share() == 0)
os.environ["WELCOME_HOLDOUT_PCT"] = "100"
check("100: nobody is", control_share() == 1)
os.environ["WELCOME_HOLDOUT_PCT"] = "half"
logging.disable(logging.CRITICAL)
check("a value that isn't a number is the default", 0.46 < control_share() < 0.54)
logging.disable(logging.NOTSET)

reset()
os.environ["WELCOME_HOLDOUT_PCT"] = "100"
kinds = {"plain": {}, "opened the app": {"app_too": True}, "joined in the app": {"client": store.APP_CLIENT_ID},
         "unsubscribed": {"opted_out": True}, "no address": {"address": False}}
used("welcome", 80)
held = {kind: person(2 * HOUR, **how) for kind, how in kinds.items()}
check("control, whatever would have skipped them and with no room left: the group comes first",
      {state(p) for p in held.values()} == {("control", "control")} and len(named("welcome_assigned")) == len(kinds))
used("welcome", 0)
for later in (0, 30 * HOUR, 20 * DAY):
    run(NOW + later)
os.environ["WELCOME_HOLDOUT_PCT"] = "0"
hosted.welcome_assign(NOW, 1)
for later in (0, 30 * HOUR, 20 * DAY):
    run(NOW + later)
check("control never gets it, nor once the split is turned to everyone", not sent and rows("welcome_emails") == 0
      and {state(p) for p in held.values()} == {("control", "control")} and len(named("welcome_assigned")) == len(kinds))
check("and has no skip counted: there was nothing to skip", not named("welcome_email_skipped"))
check("a group can't be written over", store.settle_welcome(held["plain"], NOW, "test", NOW) is False
      and state(held["plain"]) == ("control", "control"))

reset()
moved = person(30 * MIN, address=False)
tok = f"tok{n}-0"
os.environ["WELCOME_HOLDOUT_PCT"] = "100"
store.set_user_email(tok, "later@example.com", "l***@example.com")
hosted.welcome_assign(NOW, 1)
check("an address given afterwards doesn't make them someone new", rows("welcome_people") == 1 and state(moved) == ("test", None))
os.environ["WELCOME_HOLDOUT_PCT"] = "0"

reset()
missed = person(3 * HOUR, assign=False)
just_missed = person(50 * MIN, assign=False)
run()
check("the pass gives a group to whoever a sign-in missed, for an hour", state(just_missed) == ("test", None))
check("someone who came while the test was off is left out of it", state(missed) is None and not sent)

reset()
with store._connect() as conn:
    for grp, outcome in (("email", None), ("holdout", "holdout"), (None, "opened_app")):
        conn.execute("INSERT INTO welcome_people (person, grp, connected_at, assigned_at, outcome) VALUES (?, ?, ?, ?, ?)",
                     (f"old-{grp}", grp, NOW - 2 * HOUR, NOW - HOUR, outcome))
run()
check("rows from the version before belong to no test", not sent and not events and store.welcome_groups() == {})

# WELCOME_HOLDOUT=flag, PostHog's answer stood in for (flags_test.py has the real thing).
reset()
os.environ["WELCOME_HOLDOUT"] = "flag"
hosted.flags.wait, real_variant = (lambda *_: None), hosted.flags.get_variant
hosted.flags.get_variant = lambda *_a, **_k: "test"
flagged = person(2 * HOUR)
hosted.flags.get_variant = lambda *_a, **_k: "control"
turned = person(2 * HOUR)
run()
check("flag: given the email, still gets it after the flag changes; the next person is held back",
      state(flagged) == ("test", "sent") and state(turned) == ("control", "control") and len(sent) == 1)
check("welcome_email_sent carries the group and the variant", [(p["group"], p.get("$feature/welcome-email"))
      for p in named("welcome_email_sent")] == [("test", "test")])
check("one exposure for the one sent and one for the one held", sorted(p["$feature_flag_response"] for p in named("$feature_flag_called"))
      == ["control", "test"])
reset()
os.environ.pop("WELCOME_HOLDOUT_PCT", None)
hosted.flags.get_variant = real_variant  # no key here: PostHog can't be asked
logging.disable(logging.CRITICAL)
unasked = [person(2 * HOUR) for _ in range(40)]
logging.disable(logging.NOTSET)
check("PostHog out of reach: our own split, said to be ours", [state(p)[0] for p in unasked] == [hosted.welcome_group(p) for p in unasked]
      and {p["split"] for p in named("welcome_assigned")} == {"code"} and not named("$feature_flag_called"))
del os.environ["WELCOME_HOLDOUT"]

print("\n== the day's room, at half")
reset()
crowd = [person((23 - i * 21 / 64) * HOUR) for i in range(64)]  # a day like December's: about 64 new people
half = [p for p in crowd if state(p)[0] == "test"]
counts = run()
check("64 new people in a day: about half are sent it, well inside 80", len(sent) == len(half) and 12 <= len(half) <= 52
      and counts["held"] == 0, (len(sent), len(half)))
reset()
rush = [person(2 * HOUR) for _ in range(260)]
used("code", 5)
run()
first = len(sent)
used("welcome", first)
run()
check("260 at once: never more than leaves 20 for sign-in codes", first == 100 - 20 - 5 and not sent, first)
os.environ["WELCOME_HOLDOUT_PCT"] = "0"

print("\n== given as they connect")
reset()
store.set_setting(store.WELCOME_SINCE, str(int(time.time()) - DAY))
threads: list = []
real_thread, real_can = hosted.threading.Thread, support_mail.can_send
support_mail.can_send = lambda: True


class Now:
    """A thread that runs at once, so the test sees what it did."""
    def __init__(self, target, args=(), **_k):
        self.go = lambda: target(*args)

    def start(self):
        threads.append(1)
        self.go()


def sign_in(email: str, app: bool = False) -> str:
    token = store.save_user("s***@example.com", '{"di_token": "x"}', email_hash=store.email_fingerprint(email), email=email)
    provider = hosted.oauth.GarminOAuthProvider()
    if app:
        provider.issue_for_app(token)
    else:
        provider._issue_new(client_id="claude-client", subject=token, scopes=[], resource=None)
    return store.email_fingerprint(email)


hosted.threading.Thread = Now
try:
    off = sign_in("off@example.com")
    check("switched off: nobody is given a group, and no thread is started", state(off) is None and not threads)
    os.environ["WELCOME_EMAILS_ENABLED"] = os.environ["WELCOME_EMAILS_DRY_RUN"] = "on"
    dry = sign_in("dry@example.com")
    check("nor in a dry run", state(dry) is None and not threads)
    del os.environ["WELCOME_EMAILS_DRY_RUN"]
    chat, native = sign_in("chat@example.com"), sign_in("native@example.com", app=True)
    check("on: a new connection and a new app sign-in both have their group at once",
          state(chat) == ("test", None) and state(native) == ("test", None), (state(chat), state(native)))
    hosted.oauth.GarminOAuthProvider()._issue_new(client_id="chatgpt-client", subject=store.tokens_for(chat)[-1], scopes=[], resource=None)
    check("a second app adds nothing", len([e for e in events if e[0] == "welcome_assigned"]) == 2)
    before_threads = len(threads)
    hosted.oauth.GarminOAuthProvider()._issue(client_id="claude-client", subject=store.tokens_for(chat)[-1], scopes=[], resource=None)
    check("a renewal doesn't ask", len(threads) == before_threads)
    real_split = hosted.welcome_split
    hosted.welcome_split = lambda *_a: 1 / 0
    logging.disable(logging.CRITICAL)
    broken = sign_in("broken@example.com")
    logging.disable(logging.NOTSET)
    hosted.welcome_split = real_split
    check("a fault never fails the sign-in", state(broken) is None and store.tokens_for(broken))
finally:
    hosted.threading.Thread, support_mail.can_send = real_thread, real_can
    os.environ.pop("WELCOME_EMAILS_ENABLED", None)
    os.environ.pop("WELCOME_EMAILS_DRY_RUN", None)
store.set_setting(store.WELCOME_SINCE, "1")

# ------------------------------------------------------------------------------------ the flag, a dry run
print("\n== off by default, and the dry run")
reset()
person(2 * HOUR)
check("off by default", hosted.welcome_enabled() is False and hosted.welcome_dry_run() is False)
mailed: list = []
real_can, real_send = support_mail.can_send, support_mail.send_weekly
support_mail.can_send = lambda: True
support_mail.send_weekly = lambda *a, **k: mailed.append((a, k))
try:
    hosted.welcome_email_pass()
    check("with the flag off, a pass sends and records nothing", not mailed and rows("welcome_emails") == 0)
    os.environ["WELCOME_EMAILS_ENABLED"] = "on"
    check("on, WELCOME_EMAILS_ENABLED reads on", hosted.welcome_enabled() is True)
    hosted.welcome_email_once(NOW, spacing=0)
    check("it goes under its own kind, from Bart", len(mailed) == 1 and mailed[0][1]["kind"] == "welcome"
          and mailed[0][1]["sender"] == support_mail.WELCOME_FROM, mailed)
finally:
    support_mail.can_send, support_mail.send_weekly = real_can, real_send
    os.environ.pop("WELCOME_EMAILS_ENABLED", None)
reset()
person(2 * HOUR, assign=False), person(3 * HOUR, assign=False), person(2 * HOUR, opted_out=True, assign=False)
counts = run(dry_run=True)
check("a dry run sends, records and links nothing, and counts what it would do",
      not sent and not events and rows("welcome_people") + rows("welcome_emails") + rows("app_handoffs") == 0
      and counts["would_send"] == 2 and counts["skipped"] == 1, counts)

# ---------------------------------------------------------------------------------------- privacy
print("\n== the events, and nothing private in them or the logs")
reset()
APP["value"] = "ChatGPT"
who = person(2 * HOUR)
logged = io.StringIO()
handler = logging.StreamHandler(logged)
logging.getLogger().addHandler(handler)
logging.getLogger().setLevel(logging.DEBUG)
run()
code = LOGIN.search(sent[0]["text"]).group(1)
person(2 * HOUR, assign=False)
run(dry_run=True)
logging.getLogger().removeHandler(handler)
logging.getLogger().setLevel(logging.WARNING)
APP["value"] = None
pid = hosted.analytics.distinct_id(who)
check("welcome_assigned: the group, the route, the language and the AI app", named("welcome_assigned")
      == [{"group": "test", "route": "password", "lang": "en", "assistant": "chatgpt"}], named("welcome_assigned"))
check("welcome_group is set on the person", profiles[pid] == {"welcome_group": "test"}, profiles.get(pid))
check("welcome_email_sent, once, with the group", [p["group"] for p in named("welcome_email_sent")] == ["test"])
real_key, hosted.analytics.KEY = hosted.analytics.KEY, "phc_test"
hosted.analytics._WELCOME["at"] = None
as_sent = hosted.analytics._payload("app_viewed", who, pid, {"screen": "today"})
hosted.analytics.KEY = real_key
check("and is on their other events, for a breakdown", as_sent["properties"].get("welcome_group") == "test"
      and as_sent["distinct_id"] == pid, as_sent["properties"])
check("but not on anyone else's", "welcome_group" not in hosted.analytics._payload("app_viewed", "nobody", "x", {})["properties"])
opened_events: list[tuple] = []
real_capture = hosted.analytics.capture
hosted.analytics.capture = lambda event, subject=None, props=None, **k: opened_events.append((event, subject))
app_mod._track("app_opened", {}, store.tokens_for(who)[-1])
hosted.analytics.capture = real_capture
check("under the same PostHog person as app_opened", {e[1] if e[0] == "welcome_assigned" else hosted.analytics.distinct_id(e[1])
      for e in events if e[0].startswith("welcome_")} == {pid}
      and opened_events == [("app_opened", who)], opened_events)
check("no address and no link code in an event", "@" not in str(events) and code not in str(events) and "login=" not in str(events))
check("no address and no link code in the logs", "@" not in logged.getvalue() and code not in logged.getvalue()
      and "would get it" in logged.getvalue(), logged.getvalue()[-300:])

print("\n== no address a spam list knows, in either language")
said_by = [welcome.compose(app, "https://x.example/stop", "https://x.example/app", lang=lang, coach=coach, garmin=garmin)
           for lang in welcome.WORDS for app in (*welcome.ASSISTANTS, None) for coach in (True, False) for garmin in (True, False)]
said_by += [welcome.fresh_link_email("https://x.example/app", lang) for lang in welcome.WORDS]
reset()
for lang in welcome.WORDS:
    for provider in ("garmin", "intervals"):
        reader = person(2 * HOUR)
        store.set_language(store.tokens_for(reader)[-1], lang, chosen=True)
        if provider != "garmin":
            store.set_default_provider(store.tokens_for(reader)[-1], provider)
run()
said_by += [(m["subject"], m["text"], m["html"], m["unsub"]) for m in sent]
check("no welcome or fresh-link email says intervals.icu, links included", len(sent) == 4
      and not any("intervals.icu" in part.lower() for parts in said_by for part in parts))

# ------------------------------------------------------------------------------------------ the query
print("\n== looking for new people stays cheap")
reset()
with store._connect() as conn:
    conn.executemany("INSERT INTO users (user_token, email_masked, token_blob, created_at, email_hash, email_enc) VALUES (?,?,?,?,?,?)",
                     [(f"many{i}", "m", b"x" * 2000, NOW - 3 * DAY - i * 600, f"hash{i}", b"e") for i in range(500)])
    asked: list[str] = []
    conn.set_trace_callback(asked.append)
    store.welcome_candidates(NOW - 2 * DAY, NOW - HOUR)
    conn.set_trace_callback(None)
    plan = [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + next(q for q in asked if q.startswith("SELECT COALESCE")))]
check("it reads the index on created_at, never the whole table",
      any("users_created_at" in step for step in plan) and not any(step.startswith("SCAN") for step in plan), plan)

# ------------------------------------------------------------------------------------------ magic link
print("\n== the sign-in link: random, single use, hashed, bound to the person, 3 days")
reset()
owner = person(2 * HOUR)
run()
code = LOGIN.search(sent[0]["text"]).group(1)
token = store.tokens_for(owner)[-1]
with store._connect() as conn:
    kept = conn.execute("SELECT code_hash, subject, expires_at FROM app_handoffs").fetchall()
check("kept only as a hash, never the code itself", len(kept) == 1 and kept[0][0] == store.token_hash(code) and code not in str(kept))
check("bound to the person it was sent to", kept[0][1] == token)
check("good for 72 hours", abs(kept[0][2] - time.time() - 72 * HOUR) < 60, kept[0][2] - time.time())
check("opens Today in the app, tagged, with the code in the fragment only",
      f"http://127.0.0.1:8999/app/?utm_source=welcome_email&utm_medium=email#/today?login={code}&source=welcome_email&link=open"
      in sent[0]["text"], sent[0]["text"])
check("long and random (32 characters)", len(code) >= 32)
check("the first use signs them in", store.redeem_handoff(code) == (token, "success"))
check("the second use doesn't: it's spent", store.redeem_handoff(code) == (token, "used"))
other = hosted.welcome_link(token, "today", "open")
with store._connect() as conn:
    conn.execute("UPDATE app_handoffs SET expires_at = ? WHERE code_hash = ?",
                 (int(time.time()) - 1, store.token_hash(LOGIN.search(other).group(1))))
check("past that it doesn't work", store.redeem_handoff(LOGIN.search(other).group(1)) == (token, "expired"))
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
check("an expired one says so, with the fresh offer", said["result"] == "expired" and said["fresh"] is True and "3 days" in said["error"], said)
status, said = post(app_mod.sign_in_handoff, {"code": expired_code, "source": "fresh_email"})
check("each open of the welcome email's button is welcome_link_clicked, with the group",
      [(p["result"], p["group"]) for p in named("welcome_link_clicked")] == [("used", "test"), ("expired", "test")],
      named("welcome_link_clicked"))
check("an expired fresh link says 24 hours", "24 hours" in said["error"], said)
hosted.OAUTH_PROVIDER, no_provider = hosted.oauth.GarminOAuthProvider(), hosted.OAUTH_PROVIDER
events.clear()
good_code = LOGIN.search(hosted.welcome_link(token, "today", "open")).group(1)
status, said = post(app_mod.sign_in_handoff, {"code": good_code, "source": "welcome_email", "link": "open"})
chat_only = store.new_handoff(token)
post(app_mod.sign_in_handoff, {"code": chat_only, "source": "chat"})
hosted.OAUTH_PROVIDER = no_provider
check("so is the one that signs them in, and a chat's link isn't", status == 200
      and [(p["result"], p["group"]) for p in named("welcome_link_clicked")] == [("success", "test")]
      and {e[1] for e in events if e[0] == "welcome_link_clicked"} == {e[1] for e in events if e[0] == "app_signed_in"},
      (status, said.keys(), named("welcome_link_clicked")))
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
    with store._connect() as conn:
        until = conn.execute("SELECT expires_at FROM app_handoffs WHERE code_hash = ?", (store.token_hash(fresh),)).fetchone()[0]
    check("the fresh one works for 24 hours, and says so", abs(until - time.time() - 24 * HOUR) < 60 and "24 hours" in text)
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

events.clear()
hosted.OAUTH_PROVIDER = hosted.oauth.GarminOAuthProvider()
opens = hosted.welcome_link(token, "today", "open")
status, said = post(app_mod.sign_in_handoff, {"code": LOGIN.search(opens).group(1), "source": "welcome_email", "link": "open"})
check("signing in from it is tagged utm_source welcome_email", status == 200 and named("app_signed_in")
      and all(p.get("utm_source") == "welcome_email" for p in named("app_signed_in") + named("app_magic_link_opened")), events)
check("the app counts it as an email", re.search(r'\["weekly_email", "welcome_email", "fresh_email"\]\.includes\(f\)\) return "email"', APP_JS))

# --------------------------------------------------------------------------------------- weekly email off
print("\n== with the weekly email off, the emails and notices that aren't it carry on")
reset()
stuck = person(2 * HOUR)
mailed = []
real_weekly = hosted.WEEKLY_EMAIL
real_can, real_send = support_mail.can_send, support_mail.send_weekly
real_on, real_first, real_run = hosted.official.on_activities, hosted.first_run_email, hosted.run_arrived
hosted.WEEKLY_EMAIL = False
support_mail.can_send = lambda: True
support_mail.send_weekly = lambda *a, **k: mailed.append(k)
arrived: list = []
hosted.first_run_email = lambda who, acts: arrived.append(("test", who))
hosted.run_arrived = lambda who: arrived.append(("phone", who))
try:
    check("the stuck-connection email still goes", hosted.stuck_connection_email(store.tokens_for(stuck)[-1], time.time(), "Claude", "phone")
          and mailed == [{"kind": "lifecycle"}], mailed)
    hosted.official.on_activities = None
    hosted.watch_activities(hosted._enqueue_activities_arrived)
    hosted.official.on_activities("garmin-1", [{"summaryId": "1"}])
    job = jobs.claim(time.time() + 1)
    every = worker.recurring()
    worker.run_job(job, every)
    check("a run Garmin pushes still reaches the first-run email and the phone", arrived == [("test", "garmin-1"), ("phone", "garmin-1")], arrived)
    check("the worker runs no weekly email, and still sends notifications", "weekly_email" not in every and "notify" in every)
    support_mail.can_send = lambda: False
    hosted.official.on_activities = None
    hosted.watch_activities(hosted._enqueue_activities_arrived)
    check("no way to send email: not wired, as before", hosted.official.on_activities is None)
finally:
    hosted.WEEKLY_EMAIL = real_weekly
    support_mail.can_send, support_mail.send_weekly = real_can, real_send
    hosted.official.on_activities, hosted.first_run_email, hosted.run_arrived = real_on, real_first, real_run
jobs.enqueue("weekly_email", dedupe="weekly_email")
check("its run queued before it was switched off is dropped", jobs.drop_queued("weekly_email") == 1 and jobs.pending("weekly_email") == 0)
wired = (ROOT / "garmin_mcp" / "hosted.py").read_text() + (ROOT / "garmin_mcp" / "worker.py").read_text()
check("the web process, its threads and the worker all wire it the same way, none by the weekly flag",
      wired.count("watch_activities(") == 4 and wired.count("official.on_activities =") == 1)
stop = hosted.unsubscribe_url("https://x", stuck)
check("unsubscribe links already sent still work", store.unsubscribe_signature(stuck) in stop)

# --------------------------------------------------------------------------------------- weekly email
print("\n== the Monday email: where both are on, none in the first 14 days, then only with a plan")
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
link = "https://example.test/app/#/today?login=abc&x=1"
PRE = re.compile(r'<div style="display:none[^"]*">([^<]+)</div>')
HANGUL = re.compile("[가-힣]")
for lang in ("en", "ko"):
    for app in ("Claude", "ChatGPT", "Gemini", "Grok", None, "Other"):
        for coach in (True, False):
            for garmin in (True, False):
                subject, text, page = welcome.compose(app, unsub, link, lang, coach, garmin)
                body, foot = text.split("—")
                others = {a for a in welcome.ASSISTANTS if a != app and a in text + page}
                check(f"{lang}/{app}/{'coach' if coach else 'no coach'}/{'Garmin' if garmin else 'other watch'}",
                      body.count(link) == 1 and page.count(html.escape(link)) == 1 and page.count("<a ") == 2
                      and page.count("<li ") == 3 and body.count("\n- ") == 3
                      and ((app in body) if app in welcome.ASSISTANTS else "Other" not in text) and not others
                      and ("Coach" in body) is coach
                      and ("Garmin" in text + page) is garmin and (not garmin or "Garmin" not in body)
                      and "Bart" in body and unsub in foot and unsub in page
                      and bool(PRE.search(page)) and PRE.search(page).group(1) not in text
                      and not re.search(r"\bPro\b|£|\\$|price|password|비밀번호|app store|google play|weeks|2주", text, re.I)
                      and bool(HANGUL.search(subject + text)) is (lang == "ko"), text)
en, en_page = welcome.compose("Claude", unsub, link)[1:]
check("Bart's words", all(line in en for line in (
    "Kia ora,", "I'm Bart, and I build Daash on my own. Thanks for joining.",
    "You've connected Daash to Claude. That's one part of it. The rest lives in the Daash app, where you can:",
    "- See today's run and your whole week\n- Build or adjust a plan for your next race\n- Ask Coach about your training",
    "The button signs you straight in. It works once, in the next 3 days. After that, sign in at daash.run/app with this email address.",
    "Got feedback, good or bad? Just reply. It comes straight to me.", "Cheers,\nBart")), en)
check("without Coach: sending a workout to the watch", "- Send a workout to your watch" in welcome.compose("Claude", unsub, link, coach=False)[1]
      and "- 워치로 워크아웃 보내기" in welcome.compose("Claude", unsub, link, "ko", coach=False)[1])
check("the Korean says 3 days, once, too, and where to sign in after", all(
    said in welcome.compose("Claude", unsub, link, "ko")[1] for said in ("3일 안에 한 번", "daash.run/app에서")))
check("another watch: its brand, not Garmin", "not made or endorsed by your watch brand." in welcome.compose("Claude", unsub, link, garmin=False)[1]
      and "워치 브랜드가" in welcome.compose("Claude", unsub, link, "ko", garmin=False)[1])
bare = welcome.compose(None, unsub, None)
check("without a link, no button and nothing said about it", "Open the Daash app" not in bare[1] and "button" not in bare[1] and 'href=""' not in bare[2])
check("the html escapes what it shows", "<script>" not in welcome.compose(None, unsub, "x\"><script>")[2])
fresh_s, fresh_t, fresh_h = welcome.fresh_link_email(link)
check("the fresh-link email's button opens the Daash app and says so",
      ">Open the Daash app</a>" in fresh_h and "This opens the Daash app and signs you in." in fresh_t and PRE.search(fresh_h))

print("\n== each person's own")
reset()
hosted.oauth.assistant_for_user = lambda token: "Gemini"
korean, suunto = person(2 * HOUR), person(3 * HOUR)
store.set_language(store.tokens_for(korean)[-1], "ko", chosen=True)
store.set_default_provider(store.tokens_for(suunto)[-1], "suunto")
from garmin_mcp import chat_pilot  # noqa: E402
real_enabled = chat_pilot.enabled_for
chat_pilot.enabled_for = lambda token: token != store.tokens_for(suunto)[-1]
try:
    run()
finally:
    chat_pilot.enabled_for = real_enabled
check("on another watch, with Coach off for them: no Garmin, no Coach", "Garmin" not in sent[0]["text"] + sent[0]["html"]
      and "Send a workout to your watch" in sent[0]["text"] and "connected Daash to Gemini" in sent[0]["text"], sent[0]["text"])
check("in Korean, on a Garmin", "Gemini에 Daash를 연결" in sent[1]["text"] and "Coach에게" in sent[1]["text"]
      and "Garmin이 만들거나" in sent[1]["text"], sent[1]["text"])

# Dec 31: the AI app named is the one they really connected, read from where its sign-in goes.
reset()
hosted.oauth.assistant_for_user = real_assistant
CONNECTED = {"https://claude.ai/api/mcp/auth_callback": "Claude", "https://chatgpt.com/connector/oauth/abc": "ChatGPT",
             "https://gemini.google.com/callback": "Gemini", "https://grok.com/callback": "Grok",
             "https://another.example/callback": "your AI app", "http://localhost:3118/callback": "your AI app"}
connected_with = {}
for i, (goes_to, named) in enumerate(CONNECTED.items()):
    theirs = person(2 * HOUR + i)
    store.save_oauth_client(f"ai-{i}", json.dumps({"redirect_uris": [goes_to]}))
    with store._connect() as conn:
        conn.execute("UPDATE oauth_tokens SET client_id = ? WHERE subject = ?", (f"ai-{i}", store.tokens_for(theirs)[-1]))
    connected_with[theirs] = named
run()
named_in = {store.email_fingerprint(m["to"]): re.search(r"connected Daash to (.+?)\. That", m["text"]).group(1) for m in sent}
check("each email names the AI app that person connected, and no other", named_in == connected_with, named_in)
check("the address it went to has an account to sign in to afterwards", all(store.tokens_for(p) for p in named_in))
hosted.oauth.assistant_for_user = lambda token: APP["value"]

# ---------------------------------------------------------------------------------------- the mailer
print("\n== the mailer")
posted: list[dict] = []
real_request, real_counted = support_mail._request, support_mail._counted
support_mail._request = lambda method, path, body=None, *a, **k: posted.append(body)
support_mail._counted = lambda kind: None
try:
    support_mail.send_weekly("a@example.com", "s", "t", "<p>h</p>", "https://x/stop", kind="welcome",
                             sender=support_mail.WELCOME_FROM, email_key=welcome.KEY)
    support_mail.send_link("a@example.com", "s", "t", "<p>h</p>")
    counted: list[str] = []
    support_mail._counted = counted.append
    said_no = []
    for error in (support_mail.urllib.error.HTTPError("u", 429, "no", {}, None), TimeoutError("late")):
        def fail(*a, error=error, **k):
            raise error
        support_mail._request = fail
        try:
            support_mail.send_weekly("a@example.com", "s", "t", "<p>h</p>", "https://x/stop", kind="welcome")
        except OSError as exc:
            said_no.append(isinstance(exc, support_mail.Unanswered))
finally:
    support_mail._request, support_mail._counted = real_request, real_counted
check("refused is told apart from unanswered, which counts as a send", said_no == [False, True] and counted == ["welcome"], (said_no, counted))
check("the series comes from support@daash.run (replies reach Bart), tagged, with List-Unsubscribe",
      "support@daash.run" in posted[0]["from"] and {"name": "email_key", "value": welcome.KEY} in posted[0]["tags"]
      and "List-Unsubscribe" in posted[0]["headers"], posted[0])
check("a fresh link is transactional, like a code", "hello@daash.run" in posted[1]["from"] and "headers" not in posted[1])

# ---------------------------------------------------------------------------------------- the data it reads
print("\n== what it reads, and forgetting")
reset()
tracked = person(2 * HOUR)
user_token = store.tokens_for(tracked)[-1]
hosted.sent_to_watch(user_token, store.get_user(user_token), "chat_plan", 5, False)
check("create_plan marks the person as having a plan, and a workout on the watch",
      store.has_plan(tracked) and store.has_sent_to_watch(tracked))
run()
store.claim_fresh_link("z" * 32, user_token)
store.forget_usage(user_token, tracked)
with store._connect() as conn:
    left = conn.execute("SELECT COUNT(*) FROM welcome_emails WHERE user_id = ?", (tracked,)).fetchone()[0]
    fresh_left = conn.execute("SELECT COUNT(*) FROM fresh_links WHERE subject = ?", (user_token,)).fetchone()[0]
check("disconnecting deletes what was kept about them", left == 0 and state(tracked) is None and fresh_left == 0 and not store.has_plan(tracked))

print("\nall checks passed" if not failures else f"\n{failures} FAILED")
raise SystemExit(1 if failures else 0)
