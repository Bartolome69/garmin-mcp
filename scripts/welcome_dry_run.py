#!/usr/bin/env python3
"""Who the welcome series would write to right now, and with which email. Sends nothing, claims nothing.

    python scripts/welcome_dry_run.py [--db PATH] [--now UNIX_TIME] [--since UNIX_TIME]

Reads the database the server uses (GARMIN_MCP_DB, or --db) and prints one line a email that is due:
the email, a short hash of the person (never an address), how long ago they connected, and why.
--since overrides the "connected before this shipped" cutoff for the run only, to see what the series
would do against today's users as if it had shipped earlier. Reads with a short-lived connection.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", help="the SQLite database (default: GARMIN_MCP_DB)")
    parser.add_argument("--now", type=float, default=None, help="pretend it is this Unix time")
    parser.add_argument("--since", type=float, default=None, help="pretend the series shipped at this Unix time")
    args = parser.parse_args()
    if args.db:
        os.environ["GARMIN_MCP_DB"] = args.db
    os.environ.setdefault("GARMIN_MCP_SECRET", "dry-run-only")

    from garmin_mcp import hosted, store, welcome

    now = args.now if args.now is not None else time.time()
    if args.since is not None:
        store.welcome_since = lambda: int(args.since)  # type: ignore[assignment]
    due = hosted.welcome_due(now)
    why = {e.key: e.why for e in welcome.SERIES}
    for key, person, _token, connected in sorted(due, key=lambda d: (welcome.KEYS.index(d[0]), d[3])):
        print(f"{key:10} {person[:8]}  connected {(now - connected) / 3600:6.1f} h ago  ({why[key]})")
    tally = Counter(key for key, *_ in due)
    print("\n" + (", ".join(f"{tally[k]} {k}" for k in welcome.KEYS if tally[k]) or "nothing is due")
          + f"  (since {int(store.welcome_since())}; the flag is {'on' if hosted.welcome_enabled() else 'off'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
