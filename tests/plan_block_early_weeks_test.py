"""The Block chart in week 5 or later of a plan (Dec 7).

The calendar answer reaches three weeks back, so from week 5 a block's first weeks were not in it.
For a plan that ends inside the calendar's reach ahead (most plans), nothing read them again, and the
Block chart drew them empty: no bar, nothing planned, nothing run. The plan is now read whole when its
start is further back than the calendar holds.

The athlete is the marketing screenshots' one (scripts/marketing-shots/athlete.py): a single 16-week
block seen from its week 5, which is where this was found.

    .venv/bin/python tests/plan_block_early_weeks_test.py     (needs time-machine)
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from datetime import timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "marketing-shots"))
os.environ["GARMIN_MCP_DB"] = tempfile.mktemp(suffix=".sqlite3")
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

import time_machine  # noqa: E402

import athlete  # noqa: E402

time_machine.travel(athlete.NOW.replace(tzinfo=timezone.utc), tick=True).start()

from garmin_mcp import app, session as session_mod  # noqa: E402

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  ({str(detail)[:300]})" if not ok and detail else ""))
    if not ok:
        FAILURES.append(name)


def main() -> None:
    client = athlete.MarketingGarmin()
    session_mod.build_client = lambda **_: client
    session_mod.session.reset()
    plan = asyncio.run(app.plan_payload())
    bars = list((plan.get("block") or {}).get("bars") or [])
    check("the chart has a bar for each of the block's 16 weeks", len(bars) == athlete.WEEKS, len(bars))
    past = [b for b in bars if b["n"] < athlete.THIS_WEEK]
    check("in week 5, all four weeks already run show what was planned and what was run, the first one too",
          len(past) == 4 and all(b.get("planned") and b.get("run") for b in past),
          [(b["n"], b.get("planned"), b.get("run")) for b in bars[:5]])
    stats = {s.get("l"): s.get("v") for s in (plan.get("block") or {}).get("stats") or []}
    total = round(sum(b["run"] for b in bars))
    check("and 'Run so far' adds up to the bars", str(total) in str(stats.get("Run so far")), (total, stats.get("Run so far")))
    week = plan.get("week") or {}
    check("this week is still the calendar's own: week 5, with today in it",
          "Week 5" in str(week.get("title")) and any(d.get("today") for d in week.get("days") or []), week.get("title"))
    print("all checks passed" if not FAILURES else f"FAILED {len(FAILURES)}")
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
