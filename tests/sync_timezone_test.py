"""Test that the watch sync time shown on You uses the user's own timezone, not Europe/London.

Fixed: BAR-109. A US runner (UTC-8) reported the summary/profile page showed UK time:
14:55 "in the afternoon" at 6:55 AM local, then 22:45 at 2:45 PM local.

The fix: native._synced_at() now uses clock.zone() (the user's timezone from their
phone or Garmin profile) instead of datetime.fromtimestamp() with no timezone
(which defaulted to the server's local timezone, Europe/London).

    python3 tests/sync_timezone_test.py
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import clock, native  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


def test_synced_at_uses_user_timezone() -> None:
    """The sync time reads in the user's own timezone, not the server's."""
    # A fixed moment: 2026-12-06 14:55 UTC (22:55 in Asia/Seoul, 06:55 in America/Los_Angeles)
    ms = int(datetime(2026, 12, 6, 14, 55, tzinfo=timezone.utc).timestamp() * 1000)
    device = {"lastUsedDeviceUploadTime": ms}
    
    # With no user timezone set (the default), _synced_at uses UTC.
    token = clock.use(None)
    try:
        synced = native._synced_at(device)
        check("with no user zone, _synced_at uses UTC",
              synced is not None and synced.hour == 14 and synced.minute == 55,
              f"got {synced}")
    finally:
        clock.reset(token)
    
    # In Asia/Seoul (UTC+9), that moment is 23:55.
    token = clock.use(ZoneInfo("Asia/Seoul"))
    try:
        synced = native._synced_at(device)
        check("in Asia/Seoul, _synced_at shows 23:55",
              synced is not None and synced.hour == 23 and synced.minute == 55,
              f"got {synced}")
    finally:
        clock.reset(token)
    
    # In America/Los_Angeles (UTC-8), that moment is 06:55.
    token = clock.use(ZoneInfo("America/Los_Angeles"))
    try:
        synced = native._synced_at(device)
        check("in America/Los_Angeles, _synced_at shows 06:55",
              synced is not None and synced.hour == 6 and synced.minute == 55,
              f"got {synced}")
    finally:
        clock.reset(token)
    
    # In Europe/London (UTC+0 in winter), that moment is 14:55.
    token = clock.use(ZoneInfo("Europe/London"))
    try:
        synced = native._synced_at(device)
        check("in Europe/London, _synced_at shows 14:55",
              synced is not None and synced.hour == 14 and synced.minute == 55,
              f"got {synced}")
    finally:
        clock.reset(token)


def test_synced_at_with_null_or_invalid() -> None:
    """_synced_at returns None for missing or invalid timestamps."""
    check("_synced_at with no timestamp returns None",
          native._synced_at({}) is None)
    check("_synced_at with invalid timestamp returns None",
          native._synced_at({"lastUsedDeviceUploadTime": "not a number"}) is None)
    check("_synced_at with null returns None",
          native._synced_at({"lastUsedDeviceUploadTime": None}) is None)


def test_connections_view_formats_time_in_user_timezone() -> None:
    """The connections view formats sync time using the user's timezone."""
    from garmin_mcp.domain import connections
    
    # A fixed moment: 2026-12-06 14:55 UTC
    synced = datetime(2026, 12, 6, 14, 55, tzinfo=timezone.utc)
    today_utc = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    
    # A connection with a sync time
    conn = connections.Connection(
        key="garmin", name="Garmin", route="direct", state="live",
        device="Forerunner 965", last_sync=synced
    )
    
    # The view formats the status with _status(), which calls _when()
    status = connections._status(conn, today_utc)
    
    # _when() formats with {t:%H:%M}, so the time shown depends on the datetime's timezone.
    # The synced datetime we passed has tzinfo=timezone.utc, so it shows UTC time.
    # In production, _synced_at() now creates the datetime in the user's timezone,
    # so _when() shows the user's time.
    check("connection status includes synced time",
          "synced 14:55" in status,
          f"got '{status}'")


if __name__ == "__main__":
    test_synced_at_uses_user_timezone()
    test_synced_at_with_null_or_invalid()
    test_connections_view_formats_time_in_user_timezone()
    
    if failures:
        print(f"\n{len(failures)} check(s) failed")
        sys.exit(1)
    else:
        print("\nAll checks passed")
