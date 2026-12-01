#!/usr/bin/env python3
"""Which AI prompts lead people to Daash: the last 7 and 30 days, as JSON.

For each window: how many heard-from answers, how many named an AI assistant and which, the themes
of what they said they asked it (a prompt can fall under several), and the five most recent prompts.
Reads the server's own database; the prompts have had email addresses and phone numbers stripped
before they were kept (garmin_mcp/heard.py).

    python3 scripts/ai_prompt_report.py                 # JSON on stdout
    python3 scripts/ai_prompt_report.py --out report.json
    python3 scripts/ai_prompt_report.py --db /data/garmin.sqlite3

The daily digest reads the JSON: windows["7d"] and windows["30d"], each with answers, ai_answers,
prompts, by_assistant, themes and recent_prompts.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", help="path to the SQLite file (default: GARMIN_MCP_DB, as the server reads it)")
    parser.add_argument("--out", help="write the JSON to this file instead of stdout")
    parser.add_argument("--now", type=float, help="a Unix time to report as of (for tests)")
    args = parser.parse_args(argv)
    if args.db:
        os.environ["GARMIN_MCP_DB"] = args.db
    from garmin_mcp import heard, store

    result = heard.report(store.heard_from_rows, args.now if args.now is not None else time.time())
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
