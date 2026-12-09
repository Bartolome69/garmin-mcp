"""Change the email address on someone's Daash account, by hand, on the server.

There is no self-serve route: the address someone signed up with is also the key ("fingerprint",
store.email_fingerprint) that their plan, Coach history, notes, phones, crew and the rest are
filed under. So changing it means rewriting the users rows *and* moving every per-person row from
the old fingerprint to the new one, in one transaction. This does that.

Run it where the database and its key are, on the Fly machine, from a shell there (so it can
ask for the addresses and for a "yes"). A dry run is the default:

    fly ssh console -a garmin-mcp-1b4387
    python -m garmin_mcp.change_email            # asks for both addresses, prints what would change
    python -m garmin_mcp.change_email --apply    # the same, then a backup, a "yes", and the change

The addresses can also be given as arguments (OLD NEW), but the prompt keeps them out of shell
history. Output never prints a full address, only masked ones (a***@example.com).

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

What it can't move: PostHog keys people by a hash of the fingerprint, so after the change the
person shows up there as someone new. Unsubscribe links in emails already sent stop working
(they're signed with the old fingerprint); the next email carries a working one.
"""

from __future__ import annotations

import argparse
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
    # (table, column) -> rows holding the old fingerprint
    moves: dict[tuple[str, str], int] = field(default_factory=dict)
    # (table, column) -> rows already holding the new fingerprint
    already_new: dict[tuple[str, str], int] = field(default_factory=dict)
    # (table, column) -> rows that mention the old fingerprint inside a longer text
    embedded: dict[tuple[str, str], int] = field(default_factory=dict)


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
    plan = Plan(mask_email(old) or "?", mask_email(new) or "?", old_fp, new_fp, tokens)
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


def describe(plan: Plan) -> str:
    lines = [f"Change {plan.old_masked} -> {plan.new_masked}",
             f"  account rows (users): {len(plan.tokens)}"]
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
    parser.add_argument("--apply", action="store_true", help="make the change (after a backup); without it, a dry run")
    parser.add_argument("--backup-dir", default=None,
                        help="where the backup goes (default: a backups folder beside the database)")
    parser.add_argument("--yes", action="store_true", help="with --apply, don't ask to confirm")
    args = parser.parse_args(argv)

    old = args.old or _read("Old address (the account's now): ")
    new = args.new or _read("New address: ")
    db_path = Path(store.DB_PATH)
    if not db_path.exists():
        print(f"No database at {db_path}.", file=sys.stderr)
        return 2
    conn = store._connect()  # makes any missing tables, as the server would
    try:
        plan = make_plan(conn, old, new)
        print(describe(plan))
        if not args.apply:
            print("\nDry run: nothing changed. Run again with --apply to make the change.")
            return 0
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
        return 0
    except Refused as why:
        print(f"Stopped: {why}", file=sys.stderr)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
