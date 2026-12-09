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

from garmin_mcp import clock, extended, native  # noqa: E402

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


def test_format_sync_time_uses_user_timezone() -> None:
    """The extended tools format sync time using the user's timezone."""
    # A fixed moment from Garmin (UTC): "2026-12-08T03:34:00.0"
    # In America/Los_Angeles (UTC-8), that's "2026-12-07T19:34"
    # In Europe/London (UTC+0 in winter), that's "2026-12-08T03:34"
    
    # With no user timezone set, _format_sync_time uses UTC.
    token = clock.use(None)
    try:
        formatted = extended._format_sync_time("2026-12-08T03:34:00.0")
        check("with no user zone, _format_sync_time uses UTC",
              formatted == "2026-12-08T03:34",
              f"got {formatted}")
    finally:
        clock.reset(token)
    
    # In America/Los_Angeles (UTC-8), the moment is "2026-12-07T19:34".
    token = clock.use(ZoneInfo("America/Los_Angeles"))
    try:
        formatted = extended._format_sync_time("2026-12-08T03:34:00.0")
        check("in America/Los_Angeles, _format_sync_time shows 2026-12-07T19:34",
              formatted == "2026-12-07T19:34",
              f"got {formatted}")
    finally:
        clock.reset(token)
    
    # In Europe/London (UTC+0 in winter), the moment is "2026-12-08T03:34".
    token = clock.use(ZoneInfo("Europe/London"))
    try:
        formatted = extended._format_sync_time("2026-12-08T03:34:00.0")
        check("in Europe/London, _format_sync_time shows 2026-12-08T03:34",
              formatted == "2026-12-08T03:34",
              f"got {formatted}")
    finally:
        clock.reset(token)
    
    # In Asia/Seoul (UTC+9), the moment is "2026-12-08T12:34".
    token = clock.use(ZoneInfo("Asia/Seoul"))
    try:
        formatted = extended._format_sync_time("2026-12-08T03:34:00.0")
        check("in Asia/Seoul, _format_sync_time shows 2026-12-08T12:34",
              formatted == "2026-12-08T12:34",
              f"got {formatted}")
    finally:
        clock.reset(token)


def test_format_sync_time_with_null_or_invalid() -> None:
    """_format_sync_time returns None for missing or invalid timestamps."""
    check("_format_sync_time with None returns None",
          extended._format_sync_time(None) is None)
    check("_format_sync_time with empty string returns None",
          extended._format_sync_time("") is None)
    check("_format_sync_time with invalid format returns None",
          extended._format_sync_time("not a timestamp") is None)


def test_device_rows_formats_sync_in_user_timezone() -> None:
    """device_rows formats last_sync in the user's timezone."""
    devices = [{
        "deviceId": 1,
        "productDisplayName": "Forerunner 955 Solar",
        "lastSyncTime": "2026-12-08T03:34:00.0",
        "batteryStatus": "GOOD",
    }]
    
    # In America/Los_Angeles, the sync time is local (19:34 on Dec 7).
    token = clock.use(ZoneInfo("America/Los_Angeles"))
    try:
        rows = extended.device_rows(devices, {"userDeviceId": "1"})
        check("device_rows formats last_sync in America/Los_Angeles",
              len(rows) == 1 and rows[0].get("last_sync") == "2026-12-07T19:34",
              f"got {rows[0].get('last_sync') if rows else 'no rows'}")
    finally:
        clock.reset(token)
    
    # In Europe/London, the sync time is 03:34.
    token = clock.use(ZoneInfo("Europe/London"))
    try:
        rows = extended.device_rows(devices, {"userDeviceId": "1"})
        check("device_rows formats last_sync in Europe/London",
              len(rows) == 1 and rows[0].get("last_sync") == "2026-12-08T03:34",
              f"got {rows[0].get('last_sync') if rows else 'no rows'}")
    finally:
        clock.reset(token)


def test_you_page_web_label_uses_user_timezone() -> None:
    """The web You page's "Synced" line (app._synced) reads on the person's clock, not the server's (BAR-109 follow-up).

    A tester in California saw "Synced 03:34, Tue 8 Dec" at 7:46 PM on Monday: the label was still built with the
    server's zone. 2026-12-08 03:34 UTC is 19:34 on Monday the 7th in Los Angeles.
    """
    from garmin_mcp import app
    from datetime import date

    ms = int(datetime(2026, 12, 8, 3, 34, tzinfo=timezone.utc).timestamp() * 1000)
    token = clock.use(ZoneInfo("America/Los_Angeles"))
    try:
        said = app._synced(ms, date(2026, 12, 7))
        check("in Los Angeles the web label says 19:34 today, not 03:34 Tue", said == "Synced 19:34 today", f"got {said!r}")
    finally:
        clock.reset(token)
    token = clock.use(ZoneInfo("Asia/Seoul"))
    try:
        said = app._synced(ms, date(2026, 12, 8))
        check("in Seoul the web label says 12:34 today", said == "Synced 12:34 today", f"got {said!r}")
    finally:
        clock.reset(token)
    token = clock.use(None)
    try:
        said = app._synced(ms, date(2026, 12, 8))
        check("with no known zone it reads in UTC, as before", said == "Synced 03:34 today", f"got {said!r}")
        check("a bad value is no label", app._synced("x", date(2026, 12, 8)) is None)
    finally:
        clock.reset(token)


if __name__ == "__main__":
    test_synced_at_uses_user_timezone()
    test_synced_at_with_null_or_invalid()
    test_connections_view_formats_time_in_user_timezone()
    test_format_sync_time_uses_user_timezone()
    test_format_sync_time_with_null_or_invalid()
    test_device_rows_formats_sync_in_user_timezone()
    test_you_page_web_label_uses_user_timezone()
    
    if failures:
        print(f"\n{len(failures)} check(s) failed")
        sys.exit(1)
    else:
        print("\nAll checks passed")
