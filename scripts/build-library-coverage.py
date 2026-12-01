#!/usr/bin/env python3
"""Write docs/garmin-library-coverage.md from garmin_mcp/library_coverage.py.

Run: .venv/bin/python scripts/build-library-coverage.py
"""

import sys
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import library_coverage  # noqa: E402

target = ROOT / "docs" / "garmin-library-coverage.md"
target.write_text(library_coverage.render(version("garminconnect")))
print(f"wrote {target.relative_to(ROOT)}")
