#!/usr/bin/env python3
"""The Coach, for review: this week's questions by category, and the replies rated thumbs-down.

The same as `python -m garmin_mcp.coach_report` (see garmin_mcp/coach_report.py), for a checkout. On the Fly
machine use the module: the image carries garmin_mcp/ only. It prints people's own words: keep the output
out of anything public.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_mcp.coach_report import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
