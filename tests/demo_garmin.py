"""Moved to garmin_mcp/demo/garmin.py (Dec 20), so the server can serve the store
reviewers' demo account. This name stays for the tests and scripts that import it."""

import sys

from garmin_mcp.demo import garmin as _moved

sys.modules[__name__] = _moved
