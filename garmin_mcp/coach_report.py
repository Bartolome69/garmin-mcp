"""The Coach, for review: this week's questions by category, and the replies people rated thumbs-down.

Reads the Coach's stored conversations (kept 90 days) and decrypts them, so it runs where the database
and its key are: on the Fly machine. It prints people's own words, so run it on your terminal and keep
the output out of anything public (not a CI log, not a ticket).

    fly ssh console -a garmin-mcp-1b4387 -C "python -m garmin_mcp.coach_report"
    fly ssh console -a garmin-mcp-1b4387 -C "python -m garmin_mcp.coach_report --days 14"
    ... --counts      only the counts, no text
    ... --all         every question asked, oldest first, each with the reply it got (--no-replies: questions only)
    ... --person 3fa1c2d9   only that person's (the short code the report prints)

(scripts/coach_feedback_report.py is the same thing, for a checkout; the Fly image carries garmin_mcp/ only.)

Each thumbs-down shows when it was rated, its category and language, the reason word (wrong,
too_generic, too_long, didnt_answer) and note if given, a short code for the person (not their
address), the question and the reply. Categories: see garmin_mcp/coach_topics.py.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import textwrap
import time
from datetime import datetime, timezone

from . import coach_topics, store


def _when(at: int | None) -> str:
    return datetime.fromtimestamp(at or 0, timezone.utc).strftime("%a %d %b %H:%M UTC")


def _who(person: str) -> str:
    return hashlib.sha256(person.encode()).hexdigest()[:8]


def report(days: int = 7, now: float | None = None, counts_only: bool = False, width: int = 100) -> str:
    """The report as text: category counts for the last `days`, then each thumbs-down in that time."""
    at = int(now if now is not None else time.time())
    since = at - days * 86400
    out: list[str] = [f"Coach, last {days} days (to {_when(at)})", ""]
    counts = dict(store.chat_category_counts(since, at + 1))
    total = sum(counts.values())
    out.append(f"Questions by category ({total} in all)")
    ordered = [c for c in coach_topics.CATEGORIES if c in counts] + [c for c in counts if c not in coach_topics.CATEGORIES]
    for name in sorted(ordered, key=lambda c: -counts[c]):
        share = f"{100 * counts[name] / total:.0f}%" if total else "-"
        out.append(f"  {name:<22}{counts[name]:>5}  {share:>4}")
    down = store.chat_thumbs_down(since)
    out += ["", f"Replies rated thumbs-down: {len(down)}"]
    by_reason: dict[str, int] = {}
    for row in down:
        by_reason[row["reason"] or "no reason given"] = by_reason.get(row["reason"] or "no reason given", 0) + 1
    for name, n in sorted(by_reason.items(), key=lambda kv: -kv[1]):
        out.append(f"  {name:<22}{n:>5}")
    if counts_only:
        return "\n".join(out) + "\n"
    wrap = lambda label, text: textwrap.fill(  # noqa: E731
        text or "(none)", width=width, initial_indent=f"  {label:<10}", subsequent_indent=" " * 12)
    for i, row in enumerate(down, 1):
        out += ["", f"--- {i}. rated {_when(row['rated_at'])}  [{row['category'] or 'unclassified'}]  "
                    f"lang {row['lang'] or '?'}  person {_who(row['person'])}  reply id {row['id']}",
                f"  reason    {row['reason'] or 'none given'}",
                wrap("note", row["note"]), wrap("question", row["question"]), wrap("reply", row["reply"])]
    return "\n".join(out) + "\n"


def everything(days: int = 7, now: float | None = None, replies: bool = True, person: str | None = None,
               width: int = 100) -> str:
    """Every question asked in the last `days`, oldest first, grouped by person, with the reply each got.

    Each has when it was asked, its category, how it ended (done, partial for cut off, failed), any
    change it proposed and any thumbs. A person is a short code, never their address.
    """
    at = int(now if now is not None else time.time())
    rows = store.chat_questions(at - days * 86400, at + 1)
    if person:
        rows = [r for r in rows if _who(r["person"]) == person]
    people: dict[str, list[dict]] = {}
    for row in rows:
        people.setdefault(_who(row["person"]), []).append(row)
    cut = sum(1 for r in rows if r["status"] in ("partial", "failed"))
    out = [f"Coach, every question in the last {days} days (to {_when(at)})",
           f"{len(rows)} questions from {len(people)} people; {cut} replies cut off or failed", ""]
    wrap = lambda label, text: textwrap.fill(  # noqa: E731
        text or "(none)", width=width, initial_indent=f"  {label:<10}", subsequent_indent=" " * 12)
    for who, asked in sorted(people.items(), key=lambda kv: -len(kv[1])):
        days_used = len({datetime.fromtimestamp(r["asked_at"], timezone.utc).date() for r in asked})
        out += [f"=== person {who}: {len(asked)} questions over {days_used} day(s)", ""]
        for r in asked:
            marks = [r["category"] or "unclassified", r["status"]]
            if r["starter"]:
                marks.append("starter")
            if r["proposed"]:
                marks.append("proposed " + ", ".join(r["proposed"]))
            if r["feedback"]:
                marks.append("thumbs up" if r["feedback"] > 0 else "thumbs down")
            out.append(f"--- {_when(r['asked_at'])}  [{' | '.join(marks)}]")
            out.append(wrap("question", r["question"]))
            if replies:
                out.append(wrap("reply", r["reply"]))
            out.append("")
    return "\n".join(out) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--days", type=int, default=7, help="how far back (default 7)")
    parser.add_argument("--counts", action="store_true", help="counts only: no questions, replies or notes")
    parser.add_argument("--width", type=int, default=100)
    parser.add_argument("--all", action="store_true", help="every question asked, with the reply it got")
    parser.add_argument("--no-replies", action="store_true", help="with --all: the questions only")
    parser.add_argument("--person", help="with --all: only this person's (the short code the report prints)")
    args = parser.parse_args()
    if args.all:
        sys.stdout.write(everything(args.days, replies=not args.no_replies, person=args.person, width=args.width))
        return 0
    sys.stdout.write(report(args.days, counts_only=args.counts, width=args.width))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
