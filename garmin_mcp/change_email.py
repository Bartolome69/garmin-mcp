"""Change the email address on someone's Daash account, by hand, on the server.

There is no self-serve route: the address someone signed up with is also the key ("fingerprint",
store.email_fingerprint) that their plan, Coach history, notes, phones, crew and the rest are
filed under. So changing it means rewriting the users rows *and* moving every per-person row from
the old fingerprint to the new one, in one transaction. This does that.

Run it where the database and its key are, on the Fly machine, from a shell there (so it can
ask for the addresses and for a "yes"):

    fly ssh console -a garmin-mcp-1b4387
    python -m garmin_mcp.change_email                 # dry run: what would change, nothing changed
    python -m garmin_mcp.change_email --send-code     # emails a code to the NEW address
    python -m garmin_mcp.change_email --apply --code 123456   # once they send it back from the OLD one

The addresses can also be given as arguments (OLD NEW), but the prompt keeps them out of shell
history. Output never prints a full address, only masked ones (a***@example.com).

Proving it's the same person. A From line can be forged, so a request "from the registered
address" isn't proof. --send-code emails a code to the new address; the person sends it back by
replying, from the old address, in the support thread. Only someone with both inboxes can, and
--apply refuses without that code (it lasts 3 days and fits only this pair of addresses). After
the change, the old address is told, so a change they didn't ask for doesn't go unnoticed.

Garmin. The change never touches anyone's Garmin connection: the stored Garmin session or
Garmin approval stays on the same account, and an address that already has an account is
refused, so no one ends up holding someone else's Garmin. But for someone who connected with
their Garmin email and password, that login IS the account's address: each Garmin sign-in looks
the account up by it. Unless their Garmin login has moved to the new address too, their next
Garmin sign-in would start an empty account under the old one. The dry run says which kind of
account it is, and --apply on a password account needs --garmin-login-changed.

What it does, with --apply:
  1. Refuses unless the old address has an account and the new one doesn't (a second account
     under the new address would merge with this one).
  2. Finds every column, in every table, holding the old fingerprint, by reading the schema at
     run time rather than trusting a list, so a table added later is still covered. Text that only
     mentions it inside something longer (a queued job's payload) is reported and left alone.
  3. Refuses if the new fingerprint already has rows anywhere (left from an earlier account),
     apart from pending sign-in codes and the people-ever count, which it tidies itself.
  4. Copies the database to --backup-dir with SQLite's backup API (safe while the server runs).
  5. In one write transaction: updates email_enc, email_hash and email_masked on the person's
     users rows, moves every row from the old fingerprint to the new one, drops pending sign-in
     codes for both addresses, then checks that the new address finds the account and that every
     row moved. Any failure rolls the whole thing back.
  6. Emails the old address that the change was made.

What it can't move: PostHog keys people by a hash of the fingerprint, so after the change the
person shows up there as someone new. Unsubscribe links in emails already sent stop working
(they're signed with the old fingerprint); the next email carries a working one.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import os
import re
import shutil
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import store
from .session import mask_email

# Rows under a fingerprint that are safe to drop rather than move or refuse over: a pending
# sign-in code (short-lived, sent to whichever address asked) is simply void after the change.
DROP_TABLES = {("email_codes", "email_hash")}
# One row a person, counted for the front page. If the new fingerprint somehow has one (an
# account under the new address that was deleted), the person's own, older row wins.
KEEP_OLD_TABLES = {("people_ever", "person")}
# Text that only mentions a fingerprint inside it (a queued job's JSON payload, say) is reported in
# the dry run and left as it is: rewriting inside free text is a judgement for a person.

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Refused(Exception):
    """Why the change can't go ahead, said plainly."""


@dataclass
class Plan:
    old_masked: str
    new_masked: str
    old_fp: str
    new_fp: str
    tokens: list[str]
    # How each account row connects Garmin: "password" (a Garmin Connect sign-in, whose login is the
    # account's address) or "approval" (approved on Garmin's own page; the address was asked separately).
    routes: list[str] = field(default_factory=list)
    # (table, column) -> rows holding the old fingerprint
    moves: dict[tuple[str, str], int] = field(default_factory=dict)
    # (table, column) -> rows already holding the new fingerprint
    already_new: dict[tuple[str, str], int] = field(default_factory=dict)
    # (table, column) -> rows that mention the old fingerprint inside a longer text
    embedded: dict[tuple[str, str], int] = field(default_factory=dict)

    @property
    def password_route(self) -> bool:
        return "password" in self.routes


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _key_columns(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """Every table's text-like columns: the ones that could hold a fingerprint."""
    out: dict[str, list[str]] = {}
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    for table in tables:
        columns = [column for _, column, kind, *_ in conn.execute(f"PRAGMA table_info({_q(table)})")
                   if not (kind or "").strip() or any(w in kind.upper() for w in ("TEXT", "CHAR", "CLOB"))]
        if columns:
            out[table] = columns
    return out


def _counts(conn: sqlite3.Connection, old_fp: str, new_fp: str) -> dict[tuple[str, str], tuple[int, int, int]]:
    """(table, column) -> (rows equal to the old fingerprint, equal to the new one, mentioning the old
    one inside longer text). One pass over each table, so even the big ones cost a single scan."""
    out = {}
    for table, columns in _key_columns(conn).items():
        parts, args = [], []
        for column in columns:
            c = _q(column)
            parts += [f"COALESCE(SUM({c} = ?), 0)", f"COALESCE(SUM({c} = ?), 0)",
                      f"COALESCE(SUM({c} != ? AND instr({c}, ?) > 0), 0)"]
            args += [old_fp, new_fp, old_fp, old_fp]
        row = conn.execute(f"SELECT {', '.join(parts)} FROM {_q(table)}", args).fetchone()
        for i, column in enumerate(columns):
            old, new, inside = row[3 * i:3 * i + 3]
            if old or new or inside:
                out[(table, column)] = (old, new, inside)
    return out


def _count(conn: sqlite3.Connection, table: str, column: str, value: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {_q(table)} WHERE {_q(column)} = ?", (value,)).fetchone()[0]


def _scan(conn: sqlite3.Connection, plan: Plan) -> None:
    plan.moves.clear()
    plan.already_new.clear()
    plan.embedded.clear()
    for key, (old, new, inside) in _counts(conn, plan.old_fp, plan.new_fp).items():
        if old:
            plan.moves[key] = old
        if new:
            plan.already_new[key] = new
        if inside:
            plan.embedded[key] = inside


def _check_addresses(old: str, new: str) -> tuple[str, str]:
    old, new = old.strip(), new.strip()
    for label, address in (("old", old), ("new", new)):
        if not EMAIL_RE.match(address):
            raise Refused(f"The {label} address doesn't look like an email address.")
    if old.lower() == new.lower():
        raise Refused("The two addresses are the same (case aside), so there's nothing to change.")
    return old, new


def make_plan(conn: sqlite3.Connection, old: str, new: str) -> Plan:
    """What the change would do, without changing anything. Raises Refused when it can't go ahead."""
    old, new = _check_addresses(old, new)
    old_fp, new_fp = store.email_fingerprint(old), store.email_fingerprint(new)
    tokens = [r[0] for r in conn.execute(
        "SELECT user_token FROM users WHERE email_hash = ? ORDER BY created_at", (old_fp,))]
    routes = ["approval" if r[0] == "official" else "password" for r in conn.execute(
        "SELECT route FROM users WHERE email_hash = ? ORDER BY created_at", (old_fp,))]
    plan = Plan(mask_email(old) or "?", mask_email(new) or "?", old_fp, new_fp, tokens, routes)
    if not tokens:
        raise Refused(f"No account has the address {plan.old_masked}.")
    if conn.execute("SELECT 1 FROM users WHERE email_hash = ? LIMIT 1", (new_fp,)).fetchone():
        raise Refused(f"{plan.new_masked} already belongs to another Daash account. Changing to it would "
                      "merge two people's data, so this stops here. Sort that out by hand first.")
    _scan(conn, plan)
    blocking = {k: n for k, n in plan.already_new.items() if k not in DROP_TABLES | KEEP_OLD_TABLES}
    if blocking:
        where = ", ".join(f"{t}.{c} ({n})" for (t, c), n in sorted(blocking.items()))
        raise Refused(f"There are already rows under {plan.new_masked} with no account behind them, left "
                      f"from an earlier account: {where}. Moving this person's rows in would mix the two, "
                      "so this stops here. Look at those rows first.")
    return plan


def _route_words(plan: Plan) -> list[str]:
    words = {"password": "Garmin email and password", "approval": "approved on Garmin's page"}
    return [f"{words[r]} ({plan.routes.count(r)})" for r in ("password", "approval") if r in plan.routes]


# -- proving both addresses belong to the person asking -----------------------------------------
# A From line can be forged, so an email "from the registered address" proves nothing alone. The
# tool emails a code to the NEW address (--send-code); the person sends it back by replying, from
# the OLD address, to support's reply in the same thread. Only someone holding both inboxes can do
# that, and --apply needs the code. The code is an HMAC of the two fingerprints and the day, so
# nothing is stored, it fits only this change, and it lasts until the end of the third day.
CODE_DAYS = 3


def change_code(old_fp: str, new_fp: str, day: int | None = None) -> str:
    day = int(time.time() // 86400) if day is None else day
    key = os.environ.get("GARMIN_MCP_SECRET", "").encode()
    digest = hmac.new(key, f"email-change:{old_fp}:{new_fp}:{day}".encode(), hashlib.sha256).hexdigest()
    return f"{int(digest, 16) % 10**6:06d}"


def code_ok(plan: Plan, code: str) -> bool:
    code = re.sub(r"\D", "", code or "")
    today = int(time.time() // 86400)
    return len(code) == 6 and any(hmac.compare_digest(code, change_code(plan.old_fp, plan.new_fp, today - d))
                                  for d in range(CODE_DAYS))


def send_code(plan: Plan, new: str) -> None:
    from . import support_mail
    code = change_code(plan.old_fp, plan.new_fp)
    support_mail.send_account_notice(new.strip(), f"Your Daash code: {code[:3]} {code[3:]}", (
        f"Your code is {code[:3]} {code[3:]}\n\n"
        "You asked Daash support to move your account to this email address. To finish, reply to "
        "support's email about it FROM THE ADDRESS YOUR ACCOUNT HAS NOW, with this code in the reply.\n\n"
        "If you didn't ask for this, ignore this email and nothing changes.\n"))


def notify_old(plan: Plan, old: str) -> bool:
    from . import support_mail
    try:
        support_mail.send_account_notice(old.strip(), "The email on your Daash account has changed", (
            f"The email address on your Daash account is now {plan.new_masked}, as you asked. "
            f"From now on, sign in to Daash with that address.\n\n"
            "If you didn't ask for this, reply to this email straight away.\n"))
        return True
    except OSError:
        return False


def describe(plan: Plan) -> str:
    lines = [f"Change {plan.old_masked} -> {plan.new_masked}",
             f"  account rows (users): {len(plan.tokens)}",
             f"  how they connect Garmin: {', '.join(_route_words(plan))}"]
    if plan.password_route:
        lines.append("  ! Garmin password sign-in: their Garmin login IS this address. Change it only if their Garmin")
        lines.append("    login is now the new address too, or their next Garmin sign-in starts an empty account")
        lines.append("    under the old one. --apply needs --garmin-login-changed for this.")
    lines.append("  rows to move from the old address to the new one:")
    for (table, column), n in sorted(plan.moves.items()):
        what = "drop (pending sign-in code)" if (table, column) in DROP_TABLES else "move"
        lines.append(f"    {table}.{column}: {n}  {what}")
    for (table, column), n in sorted(plan.already_new.items()):
        if (table, column) in DROP_TABLES:
            lines.append(f"    {table}.{column}: {n} under the new address  drop (pending sign-in code)")
        else:
            lines.append(f"    {table}.{column}: {n} under the new address  drop, the person's own row wins")
    for (table, column), n in sorted(plan.embedded.items()):
        lines.append(f"    {table}.{column}: {n} mention the old address inside their text  left as they are")
    return "\n".join(lines)


def backup(db_path: Path, backup_dir: Path) -> Path:
    """A consistent copy of the database, taken with SQLite's backup API (fine while the server writes)."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    size = db_path.stat().st_size + sum(
        p.stat().st_size for p in (Path(f"{db_path}-wal"),) if p.exists())
    free = shutil.disk_usage(backup_dir).free
    if free < size * 1.2 + 50 * 1024 * 1024:
        raise Refused(f"Not enough free space in {backup_dir} for a backup ({size // 2**20} MB needed, "
                      f"{free // 2**20} MB free). Point --backup-dir somewhere with room.")
    target = backup_dir / f"{db_path.stem}-before-email-change-{time.strftime('%Y%m%d-%H%M%S')}.sqlite3"
    src = sqlite3.connect(db_path, timeout=store.BUSY_WAIT)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    os.chmod(target, 0o600)
    return target


def apply(conn: sqlite3.Connection, old: str, new: str) -> Plan:
    """Make the change in one transaction, with its post-check inside it. Returns what was done."""
    old, new = old.strip(), new.strip()
    saved_isolation = conn.isolation_level
    conn.isolation_level = None  # we manage the transaction ourselves
    conn.execute("BEGIN IMMEDIATE")  # no other writer between the scan and the commit
    try:
        plan = make_plan(conn, old, new)  # again, under the lock: nothing changed since the dry run
        cipher = store._cipher()
        conn.execute(
            "UPDATE users SET email_hash = ?, email_enc = ?, email_masked = ? WHERE email_hash = ?",
            (plan.new_fp, cipher.encrypt(new.encode()), plan.new_masked, plan.old_fp),
        )
        for (table, column), _ in plan.already_new.items():
            # Only the tidy-ups make_plan allowed through: codes and the people-ever row.
            conn.execute(f"DELETE FROM {_q(table)} WHERE {_q(column)} = ?", (plan.new_fp,))
        for (table, column), _ in plan.moves.items():
            if (table, column) == ("users", "email_hash"):
                continue  # done above
            if (table, column) in DROP_TABLES:
                conn.execute(f"DELETE FROM {_q(table)} WHERE {_q(column)} = ?", (plan.old_fp,))
            elif table == "friends":
                conn.execute("UPDATE friends SET email_hash = ?, email_masked = ? WHERE email_hash = ?",
                             (plan.new_fp, plan.new_masked, plan.old_fp))
            else:
                conn.execute(f"UPDATE {_q(table)} SET {_q(column)} = ? WHERE {_q(column)} = ?",
                             (plan.new_fp, plan.old_fp))
        _post_check(conn, plan, new)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.isolation_level = saved_isolation  # the connection may be a thread's shared one (store._connect)
    return plan


def _post_check(conn: sqlite3.Connection, plan: Plan, new: str) -> None:
    """Inside the transaction: the new address finds the account and everything moved."""
    problems = []
    tokens = [r[0] for r in conn.execute(
        "SELECT user_token FROM users WHERE email_hash = ? ORDER BY created_at", (plan.new_fp,))]
    if sorted(tokens) != sorted(plan.tokens):
        problems.append("the new address doesn't find the same account rows")
    cipher = store._cipher()
    for (enc, masked) in conn.execute("SELECT email_enc, email_masked FROM users WHERE email_hash = ?",
                                      (plan.new_fp,)):
        if cipher.decrypt(enc).decode() != new or masked != plan.new_masked:
            problems.append("a users row doesn't hold the new address")
            break
    after = _counts(conn, plan.old_fp, plan.new_fp)
    for (table, column), (old, new, _) in after.items():
        if old:
            problems.append(f"{table}.{column} still has rows under the old address")
    for (table, column), n in plan.moves.items():
        if (table, column) in DROP_TABLES:
            continue
        if after.get((table, column), (0, 0, 0))[1] != n:
            problems.append(f"{table}.{column} doesn't have all {n} rows under the new address")
    if problems:
        raise Refused("Post-check failed, nothing was changed: " + "; ".join(problems))


def verify(conn: sqlite3.Connection, new: str) -> str:
    """After the commit, read back what sign-in, the plan and the Coach would see under the new address."""
    fp = store.email_fingerprint(new)
    tokens = [r[0] for r in conn.execute("SELECT user_token FROM users WHERE email_hash = ?", (fp,))]

    def n(table: str, column: str = "person") -> int:
        try:
            return _count(conn, table, column, fp)
        except sqlite3.OperationalError:
            return 0  # table not made yet on this database

    return (f"  sign-in by the new address finds {len(tokens)} account row(s); "
            f"plan rows: {n('native_plans')}, Coach threads: {n('chat_threads')}, "
            f"Coach messages: {n('chat_messages')}, Coach notes: {n('coach_notes')}, "
            f"phones: {n('push_subs', 'owner')}")


def _read(prompt: str) -> str:
    return input(prompt) if sys.stdin.isatty() else sys.stdin.readline()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m garmin_mcp.change_email",
                                     description="Change the email address on a Daash account (dry run unless --apply).")
    parser.add_argument("old", nargs="?", help="the address the account has now (asked for if left out)")
    parser.add_argument("new", nargs="?", help="the address it should have (asked for if left out)")
    parser.add_argument("--send-code", action="store_true",
                        help="email a code to the new address, for the person to send back from the old one")
    parser.add_argument("--apply", action="store_true", help="make the change (after a backup); without it, a dry run")
    parser.add_argument("--code", default="", help="with --apply: the code the person sent back from the old address")
    parser.add_argument("--garmin-login-changed", action="store_true",
                        help="with --apply, for a Garmin password sign-in: they've confirmed their Garmin login "
                             "is now the new address")
    parser.add_argument("--backup-dir", default=None,
                        help="where the backup goes (default: a backups folder beside the database)")
    parser.add_argument("--yes", action="store_true", help="with --apply, don't ask to confirm")
    args = parser.parse_args(argv)
    if args.send_code and args.apply:
        print("Send the code first, and apply once it comes back.", file=sys.stderr)
        return 2

    old = args.old or _read("Old address (the account's now): ")
    new = args.new or _read("New address: ")
    db_path = Path(store.DB_PATH)
    if not db_path.exists():
        print(f"No database at {db_path}.", file=sys.stderr)
        return 2
    conn = store.open_connection()  # its own connection (it closes it); makes any missing tables
    try:
        plan = make_plan(conn, old, new)
        print(describe(plan))
        if args.send_code:
            try:
                send_code(plan, new)
            except OSError:
                raise Refused("The code email couldn't be sent. Try again in a minute.") from None
            print(f"\nCode sent to {plan.new_masked}. Ask them to send it back by replying FROM {plan.old_masked} "
                  f"in the support thread. It works for {CODE_DAYS} days. Nothing else changed.")
            return 0
        if not args.apply:
            print("\nDry run: nothing changed. Next: --send-code, then --apply --code CODE once they send it back "
                  "from the old address.")
            return 0
        if not code_ok(plan, args.code):
            raise Refused("--apply needs --code with the code sent to the new address, sent back from the old one "
                          "(missing, wrong or older than " + str(CODE_DAYS) + " days). Nothing changed.")
        if plan.password_route and not args.garmin_login_changed:
            raise Refused("This account signs in to Garmin with its email and password. Confirm with them that "
                          "their Garmin login is now the new address, then add --garmin-login-changed. Nothing changed.")
        if not args.yes:
            if not sys.stdin.isatty():
                print("Refusing to apply without a terminal to confirm on; pass --yes.", file=sys.stderr)
                return 2
            if input(f"\nChange {plan.old_masked} to {plan.new_masked}? Type yes: ").strip().lower() != "yes":
                print("Nothing changed.")
                return 1
        where = backup(db_path, Path(args.backup_dir) if args.backup_dir else db_path.parent / "backups")
        print(f"Backup: {where}")
        apply(conn, old, new)
        print("Done. Post-check passed.")
        print(verify(conn, new))
        if notify_old(plan, old):
            print(f"  told {plan.old_masked} the address changed")
        else:
            print(f"  ! couldn't email {plan.old_masked} that it changed: tell them from support")
        return 0
    except Refused as why:
        print(f"Stopped: {why}", file=sys.stderr)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
