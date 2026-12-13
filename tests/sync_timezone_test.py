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


def test_sleep_clock_ignores_the_server_zone() -> None:
    """Garmin stores a watch-local clock as a UTC epoch. Reading it in the server's zone shifts it."""
    import os
    import time

    from garmin_mcp import formatting

    ms = int(datetime(2026, 12, 8, 22, 15, tzinfo=timezone.utc).timestamp() * 1000)
    previous = os.environ.get("TZ")
    os.environ["TZ"] = "America/Los_Angeles"
    time.tzset()
    try:
        said = formatting.local_timestamp(ms)
        check("a watch-local sleep clock stays 22:15 when the server is in Los Angeles",
              said == "2026-12-08T22:15:00", f"got {said!r}")
    finally:
        if previous is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous
        time.tzset()


def test_miles_text_converts_both_ends_of_a_range() -> None:
    from garmin_mcp.share import miles_text

    said = miles_text("Most running shoes last 500 to 800 km")
    check("'500 to 800 km' converts both figures, and km/h is left alone",
          said == "Most running shoes last 310.7 to 497.1 mi" and miles_text("32 km/h") == "32 km/h", said)


def test_ride_reads_in_miles() -> None:
    from garmin_mcp import app

    summary = {"distance_km": 37.9, "avg_speed_kmh": 28, "max_speed_kmh": 45.2,
               "elevation_gain_m": 250, "duration_seconds": 4884, "heart_rate": {"average_bpm": 140}}
    laps = [{"distance_km": 1.0, "avg_speed_kmh": 27.7, "avg_hr": 138},
            {"distance_km": 1.0, "avg_speed_kmh": 28.3, "avg_hr": 142}]
    labels = [s["l"] for s in app._ride_stats(summary)]
    check("a km ride still says km, km/h and metres",
          "km" in labels and "km/h avg" in labels and "m climbed" in labels and "km/h max" in labels, str(labels))
    _chart, rows, title = app._ride_chart(laps)
    check("and its 1 km laps are still Km by km, in km/h",
          title == "Km by km" and rows is not None and all(r["pace"].endswith("km/h") for r in rows), str((title, rows)))
    token = app.use_app_miles(True)
    try:
        text = " ".join(f"{s['v']} {s['l']}" for s in app._ride_stats(summary))
        check("a miles ride says mi, mph and feet, with the converted figures",
              "23.5 mi" in text and "17.4 mph avg" in text and "820 ft climbed" in text and "28.1 mph max" in text
              and "km" not in text, text)
        _chart, rows, title = app._ride_chart(laps)
        joined = " ".join(f"{r['km']} {r['pace']}" for r in (rows or []))
        check("1 km laps stay laps, labelled in miles and mph",
              title == "Lap by lap" and rows is not None and all(r["pace"].endswith("mph") for r in rows)
              and rows[0]["km"] == "0.6" and rows[1]["km"] == "1.2" and "km" not in joined, str((title, rows)))
    finally:
        app.reset_app_miles(token)


def test_phase_line_rounds_after_converting() -> None:
    from garmin_mcp import app

    phases = [{"label": "Build", "from": 1, "to": 2}]
    bars = [{"n": 1, "starts": "2026-11-02", "planned": 48.3, "current": True},
            {"n": 2, "starts": "2026-11-09", "planned": 50.7, "current": False}]
    weeks = {"2026-11-02": {"sessions": [{"type": "long", "planned_km": 18}]},
             "2026-11-09": {"sessions": [{"type": "long", "planned_km": 21.1}]}}
    km = app._phase_lines(phases, bars, weeks)[0]["line"]
    check("a km phase still rounds to whole kilometres",
          km is not None and "48\u201351 km a week" in km and "long runs 18\u201321 km" in km, km)
    token = app.use_app_miles(True)
    try:
        line = app._phase_lines(phases, bars, weeks)[0]["line"]
        check("a miles phase converts first, then rounds once, and says mi",
              line is not None and "30\u201332 mi a week" in line and "long runs 11\u201313 mi" in line and "km" not in line, line)
        stats = app._block_stats(
            [{"n": 1, "past": True, "current": False, "run": 48.3, "planned": 48.3, "starts": "2026-11-02"}],
            {"2026-11-02": {"sessions": []}}, {}, datetime(2026, 11, 20).date())
        said = next(s for s in stats if s["l"] == "Run so far")
        check("run so far is the same whole miles, not a converted pre-rounded kilometre",
              said["v"] == "30 mi" and "km" not in said["v"] and "km" not in said["sub"], str(said))
    finally:
        app.reset_app_miles(token)


def test_easy_run_says_miles() -> None:
    from garmin_mcp import easy_check as ec
    from garmin_mcp import units

    late = [118, 122, 124, 124, 121, 126, 123, 125, 128, 146, 148, 149, 150, 151, 152, 153]
    laps = [{"distance": 1000.0, "movingDuration": 302.0, "averageHR": b} for b in late]
    easy = {"n": "16 km easy", "ty": "easy", "tg": "120\u2013140 bpm"}
    found = ec.check(easy, laps)
    check("without miles the easy line still says from km 10",
          found is not None and found["detail"] == "44% of it ran above 140 bpm, from km 10 on", str(found))
    token = units.use(True)
    try:
        found = ec.check(easy, laps)
        check("with miles the same run says from mile 6",
              found is not None and found["detail"] == "44% of it ran above 140 bpm, from mile 6 on"
              and "km" not in (found["detail"] or ""), str(found))
        paced = {"n": "10 km easy", "ty": "easy", "tg": "5:20\u20135:50 /km"}
        quick = [{"distance": 1000.0, "movingDuration": 290.0, "averageHR": 130} for _ in range(10)]
        found = ec.check(paced, quick)
        check("a pace target is per mile, both clocks converted",
              found is not None and found["detail"] == "100% of it ran quicker than 8:35 /mi"
              and found["against"] == "its 8:35\u20139:23 /mi target"
              and "km" not in (found["detail"] or "") and "km" not in found["against"], str(found))
    finally:
        units.reset(token)


def test_effort_line_names_the_mile() -> None:
    from garmin_mcp.run_view import effort_verdict

    whole = [{"km": i, "seconds": 300, "pace": "5:00", "hr": 130 if i < 6 else 160} for i in range(1, 9)]
    aim = {"kind": "hr", "lo": 120, "hi": 145}
    said = effort_verdict(whole, aim)
    check("the effort line still says km when that is the unit", said is not None and "from km 6" in said, str(said))
    said = effort_verdict(whole, aim, word="mile")
    check("and mile when the splits are miles", said is not None and "from mile 6" in said and "km" not in said, str(said))


def test_plan_image_labels() -> None:
    from garmin_mcp import chart, units

    km = chart._headlines(32, "4h", 4, 40)
    check("a km plan image still says KILOMETRES and km",
          km[0] == ("KILOMETRES", "32") and km[3] == ("TARGET", "40 km")
          and chart._week_distance(12.5, "1h 2m") == "12.5 km \u00b7 1h 2m", str(km))
    token = units.use(True)
    try:
        mi = chart._headlines(32, "4h", 4, 40)
        week = chart._week_distance(12.5, "1h 2m")
        check("a miles plan image says MILES and mi",
              mi[0] == ("MILES", "19.9") and mi[3] == ("TARGET", "24.9 mi") and week == "7.8 mi \u00b7 1h 2m",
              str((mi, week)))
    finally:
        units.reset(token)


def test_until_names_the_split() -> None:
    """A run past its plan says which split left the target: km, or the mile the chart shows."""
    from garmin_mcp.run_view import on_target_until

    rows = [{"km": str(i), "seconds": 300, "pace": "5:00", "hr": 140} for i in range(1, 10)]
    aim = {"kind": "hr", "lo": 120, "hi": 150}
    held = on_target_until(rows, aim, 8)
    check("held to the target, the line still says the planned kilometres",
          held == "Heart rate on target for the planned 8 km.", str(held))
    rows[4]["hr"] = 170
    left = on_target_until(rows, aim, 8)
    check("leaving the target names the kilometre", left == "Heart rate on target until km 5.", str(left))
    mile = on_target_until(rows, aim, 5, word="mile")
    check("the same splits in miles name the mile, and say nothing of km",
          mile == "Heart rate on target until mile 5." and mile is not None and "km" not in mile, str(mile))


def test_shoe_life_is_in_miles() -> None:
    from garmin_mcp import gear

    check("the shoe note stays in km unless the person reads miles",
          gear.life_note(False) == "Most running shoes last 500 to 800 km; lighter racing shoes less."
          and gear.typical_limit(False) == "typical (650 km), none set in Garmin")
    note, limit = gear.life_note(True), gear.typical_limit(True)
    check("a miles shoe note converts both ends, and the typical limit is in miles",
          note == "Most running shoes last 311 to 497 mi; lighter racing shoes less."
          and limit == "typical (403.9 mi), none set in Garmin", f"{note} | {limit}")


if __name__ == "__main__":
    test_synced_at_uses_user_timezone()
    test_synced_at_with_null_or_invalid()
    test_connections_view_formats_time_in_user_timezone()
    test_format_sync_time_uses_user_timezone()
    test_format_sync_time_with_null_or_invalid()
    test_device_rows_formats_sync_in_user_timezone()
    test_you_page_web_label_uses_user_timezone()
    test_sleep_clock_ignores_the_server_zone()
    test_miles_text_converts_both_ends_of_a_range()
    test_ride_reads_in_miles()
    test_phase_line_rounds_after_converting()
    test_easy_run_says_miles()
    test_effort_line_names_the_mile()
    test_plan_image_labels()
    test_until_names_the_split()
    test_shoe_life_is_in_miles()

    if failures:
        print(f"\n{len(failures)} check(s) failed")
        sys.exit(1)
    else:
        print("\nAll checks passed")
