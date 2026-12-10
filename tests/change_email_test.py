"""Changing an account's email address by hand (garmin_mcp/change_email.py), on a scratch database.

    python tests/change_email_test.py

Every address here is invented (example.com / example.org).
"""

from __future__ import annotations

import contextlib
import io
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

tmp = Path(tempfile.mkdtemp())
os.environ["GARMIN_MCP_DB"] = str(tmp / "change-email-test.sqlite3")
from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()

from garmin_mcp import change_email, crews, store, support_mail  # noqa: E402

store.DB_PATH = Path(os.environ["GARMIN_MCP_DB"])
mail: list[tuple[str, str, str]] = []
support_mail.send_account_notice = lambda to, subject, text: mail.append((to, subject, text))

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
    if not ok:
        failures.append(name)


OLD = "runner.one@example.com"
NEW = "Runner.One@example.org"  # mixed case on purpose: the fingerprint lowercases
OTHER = "someone.else@example.com"
TAKEN = "already.here@example.com"

fp = store.email_fingerprint
OLD_FP, NEW_FP, OTHER_FP = fp(OLD), fp(NEW), fp(OTHER)
CODE = change_email.change_code(OLD_FP, NEW_FP)
OK = ("--code", CODE, "--garmin-login-changed")  # what a verified password-sign-in change carries


def fresh_db() -> None:
    for suffix in ("", "-wal", "-shm"):
        Path(f"{store.DB_PATH}{suffix}").unlink(missing_ok=True)
    # The person whose address changes: two connected-app rows under one address.
    t1 = store.save_user("r***@example.com", "blob-1", email_hash=OLD_FP, email=OLD)
    t2 = store.save_user("r***@example.com", "blob-2")
    store.set_user_email(t2, OLD, "r***@example.com")
    # Someone else, whose rows must not move.
    t3 = store.save_user("s***@example.com", "blob-3", email_hash=OTHER_FP, email=OTHER)
    now = 1_765_000_000
    with store._connect() as conn:
        for person in (OLD_FP, OTHER_FP):
            conn.execute("INSERT INTO native_plans (person, data, created_at) VALUES (?, '{}', ?)", (person, now))
            conn.execute("INSERT INTO native_prefs (person, data, updated_at) VALUES (?, '{}', ?)", (person, now))
            thread = conn.execute("INSERT INTO chat_threads (person, created_at, updated_at) VALUES (?, ?, ?)",
                                  (person, now, now)).lastrowid
            for role in ("user", "assistant", "user"):
                conn.execute("INSERT INTO chat_messages (thread_id, person, role, status, created_at) "
                             "VALUES (?, ?, ?, 'done', ?)", (thread, person, role, now))
            for _ in range(2):
                conn.execute("INSERT INTO coach_notes (person, text_enc, source, created_at, updated_at) "
                             "VALUES (?, x'00', 'app', ?, ?)", (person, now, now))
            conn.execute("INSERT INTO push_subs (endpoint, owner, p256dh, auth, created_at) VALUES (?, ?, 'k', 'a', ?)",
                         (f"https://push.example.net/{person[:8]}", person, now))
            conn.execute("INSERT INTO welcome_emails (user_id, email_key, sent_at) VALUES (?, 'day1', ?)", (person, now))
            conn.execute("INSERT INTO feedback (person, kind, text_enc, created_at) VALUES (?, 'idea', x'00', ?)",
                         (person, now))
            conn.execute("INSERT INTO usage_weeks (person, week_start, tool_calls) VALUES (?, '2026-12-07', 3)", (person,))
            conn.execute("INSERT INTO race_prompts (member, race, first_seen) VALUES (?, 'r1', ?)", (person, now))
            conn.execute("INSERT INTO notices (kind, key, at) VALUES ('first_workout_hint', ?, ?)", (person, now))
        conn.execute("INSERT INTO friends (email_hash, email_masked, added_at) VALUES (?, 'r***@example.com', ?)",
                     (OLD_FP, now))
        # Pending sign-in codes for both addresses: both are void after the change.
        for h in (OLD_FP, NEW_FP):
            conn.execute("INSERT INTO email_codes (email_hash, code_hash, sent_at, expires_at) VALUES (?, 'x', ?, ?)",
                         (h, now, now + 600))
        # A queued job that only mentions the old fingerprint inside its payload.
        conn.execute("CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, type TEXT, payload TEXT)")
        conn.execute("INSERT INTO jobs (type, payload) VALUES ('x', ?)", (f'{{"person": "{OLD_FP}"}}',))
    with crews._connect() as conn:
        conn.execute("INSERT INTO crews (crew_id, name, code, owner, created_at) VALUES ('c1', 'Crew', 'ABC', ?, ?)",
                     (OLD_FP, now))
        for member, name in ((OLD_FP, "One"), (OTHER_FP, "Else")):
            conn.execute("INSERT INTO crew_members (member, crew_id, name, joined_at) VALUES (?, 'c1', ?, ?)",
                         (member, name, now))
            conn.execute("INSERT INTO crew_runs (member, day, kind) VALUES (?, '2026-12-10', 'easy')", (member,))
    return t1, t2, t3


def dump() -> str:
    conn = sqlite3.connect(store.DB_PATH)
    try:
        return "\n".join(conn.iterdump())
    finally:
        conn.close()


def run(*argv: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = change_email.main(list(argv))
    return code, out.getvalue() + err.getvalue()


def count(table: str, column: str, value: str) -> int:
    conn = sqlite3.connect(store.DB_PATH)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {column} = ?", (value,)).fetchone()[0]
    finally:
        conn.close()


print("dry run")
t1, t2, t3 = fresh_db()
before = dump()
code, out = run(OLD, NEW)
check("a dry run succeeds", code == 0, out)
check("and changes nothing", dump() == before)
check("it never prints a full address", OLD not in out and NEW not in out and OLD.lower() not in out.lower()
      and NEW.lower() not in out.lower(), out)
check("it prints masked ones", "r*********@example.com" in out and "R*********@example.org" in out, out)
for table in ("native_plans.person", "chat_messages.person", "coach_notes.person", "push_subs.owner",
              "crew_members.member", "crews.owner", "friends.email_hash", "users.email_hash"):
    check(f"it counts {table}", table in out, out)
check("two account rows", "account rows (users): 2" in out, out)
check("chat messages counted", "chat_messages.person: 3" in out, out)
check("the job payload is reported, not moved", "jobs.payload: 1 mention" in out, out)
check("the other person's rows aren't counted", "native_plans.person: 1" in out, out)
check("no backup on a dry run", not (tmp / "backups").exists())
check("no email on a dry run", mail == [])
check("it says these sign in to Garmin with a password", "Garmin email and password (2)" in out
      and "--garmin-login-changed" in out, out)

print("the code to the new address")
code, out = run(OLD, NEW, "--send-code")
check("--send-code succeeds and changes nothing", code == 0 and dump() == before, out)
check("one email, to the new address", len(mail) == 1 and mail[0][0] == NEW, str([m[0] for m in mail]))
check("carrying the code", mail and CODE[:3] + " " + CODE[3:] in mail[0][1] + mail[0][2])
check("and telling them to reply from the old address", mail and "ADDRESS YOUR ACCOUNT HAS NOW" in mail[0][2])
check("output names the addresses masked only", NEW not in out and OLD not in out, out)
check("the code fits only this pair", change_email.change_code(OLD_FP, OTHER_FP) != CODE
      and change_email.change_code(OTHER_FP, NEW_FP) != CODE)
check("it lasts three days", change_email.code_ok(change_email.make_plan(store._connect(), OLD, NEW),
      change_email.change_code(OLD_FP, NEW_FP, int(__import__("time").time() // 86400) - 2))
      and not change_email.code_ok(change_email.make_plan(store._connect(), OLD, NEW),
      change_email.change_code(OLD_FP, NEW_FP, int(__import__("time").time() // 86400) - 3)))
mail.clear()

print("apply needs the code, and the Garmin login check")
for args, words in ((("--apply", "--yes", "--garmin-login-changed"), "--code"),
                    (("--apply", "--yes", "--garmin-login-changed", "--code", "000000" if CODE != "000000" else "111111"),
                     "--code"),
                    (("--apply", "--yes", "--code", CODE), "--garmin-login-changed"),
                    (("--apply", "--send-code"), "Send the code first")):
    code, out = run(OLD, NEW, *args)
    check(f"refused without: {words}", code in (1, 2) and words in out and dump() == before, out)
check("no backup, no email", not (tmp / "backups").exists() and mail == [])

print("apply")
backups = tmp / "bk"
code, out = run(OLD, NEW, "--apply", "--yes", *OK, "--backup-dir", str(backups))
check("apply succeeds", code == 0, out)
check("the old address is told", [m[0] for m in mail] == [OLD] and "R*********@example.org" in mail[0][2]
      and NEW not in mail[0][2], str(mail))
check("it says the post-check passed", "Post-check passed" in out, out)
check("output still has no full address", OLD.lower() not in out.lower() and NEW.lower() not in out.lower(), out)
made = list(backups.glob("*.sqlite3"))
check("a backup was made first", len(made) == 1, str(made))
if made:
    b = sqlite3.connect(made[0])
    check("the backup holds the old state",
          b.execute("SELECT COUNT(*) FROM users WHERE email_hash = ?", (OLD_FP,)).fetchone()[0] == 2)
    b.close()
check("the new address finds both account rows", sorted(store.tokens_for(NEW_FP)) == sorted([t1, t2]),
      str(store.tokens_for(NEW_FP)))
check("the old address finds nothing", store.tokens_for(OLD_FP) == [])
check("the new address is stored encrypted", {store._cipher().decrypt(e).decode() for (e,) in
      sqlite3.connect(store.DB_PATH).execute("SELECT email_enc FROM users WHERE email_hash = ?", (NEW_FP,))} == {NEW})
check("and masked", {store.get_user(t).email_masked for t in (t1, t2)} == {"R*********@example.org"})
check("sign-in code lookups key on the new fingerprint", store.email_hash_for(t1) == NEW_FP)
for table, column, n in (("native_plans", "person", 1), ("native_prefs", "person", 1), ("chat_threads", "person", 1),
                         ("chat_messages", "person", 3), ("coach_notes", "person", 2), ("push_subs", "owner", 1),
                         ("welcome_emails", "user_id", 1), ("feedback", "person", 1), ("usage_weeks", "person", 1),
                         ("race_prompts", "member", 1), ("notices", "key", 1), ("friends", "email_hash", 1),
                         ("crews", "owner", 1), ("crew_members", "member", 1), ("crew_runs", "member", 1),
                         ("people_ever", "person", 1)):
    check(f"{table} moved", count(table, column, NEW_FP) == n and count(table, column, OLD_FP) == 0,
          f"new {count(table, column, NEW_FP)}, old {count(table, column, OLD_FP)}")
check("the friends row is re-masked", sqlite3.connect(store.DB_PATH).execute(
    "SELECT email_masked FROM friends").fetchone()[0] == "R*********@example.org")
check("pending sign-in codes for both addresses are gone",
      count("email_codes", "email_hash", OLD_FP) == 0 and count("email_codes", "email_hash", NEW_FP) == 0)
check("the other person is untouched", store.tokens_for(OTHER_FP) == [t3]
      and count("chat_messages", "person", OTHER_FP) == 3 and count("native_plans", "person", OTHER_FP) == 1
      and count("crew_members", "member", OTHER_FP) == 1)
check("the Coach reads the history under the new key",
      count("chat_threads", "person", store.email_hash_for(t2)) == 1)
code, out = run(OLD, NEW)
check("running it again stops: the old address has no account now", code == 1 and "No account" in out, out)

print("collision")
fresh_db()
taken = store.save_user("a***@example.com", "blob-4", email_hash=fp(TAKEN), email=TAKEN)
before = dump()
code, out = run(OLD, TAKEN, "--apply", "--yes", "--code", change_email.change_code(OLD_FP, fp(TAKEN)),
                "--garmin-login-changed", "--backup-dir", str(tmp / "bk2"))
check("refuses when the new address has an account", code == 1 and "already belongs" in out, out)
check("changes nothing", dump() == before)
check("makes no backup", not (tmp / "bk2").exists())
code, out = run(OLD, TAKEN.upper())
check("case doesn't get round it", code == 1 and "already belongs" in out, out)

print("leftover rows under the new address")
fresh_db()
with store._connect() as conn:
    conn.execute("INSERT INTO usage_weeks (person, week_start, tool_calls) VALUES (?, '2026-11-30', 1)", (NEW_FP,))
before = dump()
code, out = run(OLD, NEW, "--apply", "--yes", *OK, "--backup-dir", str(tmp / "bk3"))
check("refuses, naming the table", code == 1 and "usage_weeks.person" in out, out)
check("changes nothing", dump() == before)

print("a people_ever row under the new address")
fresh_db()
with store._connect() as conn:
    conn.execute("INSERT INTO people_ever (person, first_at) VALUES (?, 1)", (NEW_FP,))
code, out = run(OLD, NEW, "--apply", "--yes", *OK, "--backup-dir", str(tmp / "bk4"))
check("goes ahead: the person's own row wins", code == 0, out)
check("one people_ever row, the person's own",
      count("people_ever", "person", NEW_FP) == 1 and sqlite3.connect(store.DB_PATH).execute(
          "SELECT first_at FROM people_ever WHERE person = ?", (NEW_FP,)).fetchone()[0] != 1)

print("refusals")
fresh_db()
before = dump()
for args, words in (((OTHER.replace("else", "nobody"), NEW), "No account"),
                    ((OLD, OLD.upper()), "same"),
                    ((OLD, "not-an-address"), "doesn't look like")):
    code, out = run(*args)
    check(f"refuses: {words}", code == 1 and words in out, out)
check("none of them changed anything", dump() == before)

print("a failed post-check rolls everything back")
fresh_db()
before = dump()
real = change_email._post_check


def broken(conn, plan, new):
    raise change_email.Refused("Post-check failed, nothing was changed: test")


change_email._post_check = broken
code, out = run(OLD, NEW, "--apply", "--yes", *OK, "--backup-dir", str(tmp / "bk5"))
change_email._post_check = real
check("it stops", code == 1 and "Post-check failed" in out, out)
check("and the database is as it was", dump() == before)

print("apply without --yes and no terminal")
code, out = run(OLD, NEW, "--apply", *OK)
check("refuses to apply unconfirmed", code == 2 and "--yes" in out, out)
check("still unchanged", dump() == before)

print("an account approved on Garmin's page")
fresh_db()
with store._connect() as conn:
    conn.execute("UPDATE users SET route = 'official' WHERE email_hash = ?", (OLD_FP,))
code, out = run(OLD, NEW)
check("the dry run says so, with no password warning", "approved on Garmin's page (2)" in out
      and "--garmin-login-changed" not in out.split("Dry run")[0], out)
code, out = run(OLD, NEW, "--apply", "--yes", "--code", CODE, "--backup-dir", str(tmp / "bk6"))
check("applies with the code alone", code == 0 and sorted(store.tokens_for(NEW_FP)) != [], out)

print()
if failures:
    print(f"{len(failures)} failed: {failures}")
    sys.exit(1)
print("all passed")
