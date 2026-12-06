"""Test workout creation for miles users (Linear BAR-108).

This test verifies that:
1. Pace targets specified in /mi are converted correctly and round-trip accurately
2. Distance steps are sent in meters (Garmin's API requirement)

Note: Garmin Connect is responsible for displaying distances in the user's
preferred unit on their watch. We send meters; Garmin displays miles/km based
on the user's settings.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import workouts  # noqa: E402
from garmin_mcp.domain import workout as rules  # noqa: E402


def test_easy_run_in_miles():
    """Test case from Linear BAR-108: easy run at 11:00-11:30 /mi with 0.5 mi cool-down."""
    # User asks for: easy run at 11:00-11:30 /mi, with 0.5 mi cool-down
    workout_steps = [
        {
            "type": "interval",
            "distance_meters": 8046.72,  # 5 miles
            "pace": ["11:00 /mi", "11:30 /mi"],
        },
        {
            "type": "cooldown",
            "distance_meters": 804.672,  # 0.5 miles
        },
    ]

    # Build the workout
    workout_model, summary, estimated = workouts.build_workout(
        "Easy run", "running", workout_steps
    )

    # Convert to Garmin format
    garmin_json = json.loads(json.dumps(workout_model.to_dict()))
    steps = garmin_json["workoutSegments"][0]["workoutSteps"]

    # Verify interval step pace targets
    interval = steps[0]
    target_one = interval["targetValueOne"]
    target_two = interval["targetValueTwo"]

    # Convert speeds back to pace per mile
    pace_one_km = 1000.0 / target_one  # s/km
    pace_two_km = 1000.0 / target_two  # s/km
    pace_one_mi = pace_one_km * 1.609344 / 60  # min/mi
    pace_two_mi = pace_two_km * 1.609344 / 60  # min/mi

    print(f"Sent to Garmin:")
    print(f"  targetValueOne: {target_one:.4f} m/s → {pace_one_mi:.2f} min/mi")
    print(f"  targetValueTwo: {target_two:.4f} m/s → {pace_two_mi:.2f} min/mi")

    # targetValueOne should be the FASTER speed (displays as faster pace)
    # targetValueTwo should be the SLOWER speed (displays as slower pace)
    # So on the watch, it should show as [pace_one, pace_two] = [fast, slow]

    # Allow small tolerance for rounding
    assert 10.9 <= pace_one_mi <= 11.1, f"Fast pace should be ~11:00/mi, got {pace_one_mi:.2f}"
    assert 11.4 <= pace_two_mi <= 11.6, f"Slow pace should be ~11:30/mi, got {pace_two_mi:.2f}"

    # Verify the pace is in the correct order (fast, slow)
    assert target_one > target_two, "targetValueOne should be the FASTER speed (larger m/s)"

    print(f"✓ Pace targets correct: {pace_one_mi:.2f} to {pace_two_mi:.2f} min/mi")

    # Verify cooldown distance
    cooldown = steps[1]
    cooldown_meters = cooldown["endConditionValue"]
    cooldown_miles = cooldown_meters / 1609.344

    print(f"\nCooldown distance:")
    print(f"  Sent: {cooldown_meters:.2f} meters")
    print(f"  Equivalent: {cooldown_miles:.2f} miles")

    assert abs(cooldown_miles - 0.5) < 0.01, f"Cooldown should be 0.5 miles, got {cooldown_miles:.2f}"

    print(f"✓ Cooldown distance correct: {cooldown_miles:.2f} miles")

    # Verify round-trip
    read_back = rules.from_garmin(garmin_json)
    assert read_back is not None, "Should read back successfully"

    interval_pace = read_back["steps"][0]["pace"]
    fast_str, slow_str = interval_pace

    # Parse back to check
    fast_min, fast_sec = fast_str.split(":")
    fast_total_s = int(fast_min) * 60 + int(fast_sec)
    slow_min, slow_sec = slow_str.split(":")
    slow_total_s = int(slow_min) * 60 + int(slow_sec)

    # Convert to /mi
    fast_mi = fast_total_s * 1.609344 / 60
    slow_mi = slow_total_s * 1.609344 / 60

    print(f"\nRound-trip pace: {fast_mi:.2f} to {slow_mi:.2f} min/mi")

    assert abs(fast_mi - 11.0) < 0.1, f"Fast pace should round-trip to ~11:00/mi, got {fast_mi:.2f}"
    assert abs(slow_mi - 11.5) < 0.1, f"Slow pace should round-trip to ~11:30/mi, got {slow_mi:.2f}"

    print("✓ Round-trip successful!")


def test_threshold_run_in_km():
    """Verify km paces still work correctly after the fix."""
    workout_steps = [
        {
            "type": "interval",
            "distance_meters": 5000,
            "pace": ["4:00", "4:10"],
        },
    ]

    workout_model, _, _ = workouts.build_workout(
        "Threshold", "running", workout_steps
    )

    garmin_json = json.loads(json.dumps(workout_model.to_dict()))
    steps = garmin_json["workoutSegments"][0]["workoutSteps"]

    interval = steps[0]
    target_one = interval["targetValueOne"]
    target_two = interval["targetValueTwo"]

    # Convert back to pace
    pace_one = 1000.0 / target_one
    pace_two = 1000.0 / target_two

    print(f"\nKM pace test:")
    print(f"  Sent: targetValueOne={target_one:.4f} m/s, targetValueTwo={target_two:.4f} m/s")
    print(f"  As pace: {pace_one:.0f}s/km to {pace_two:.0f}s/km")

    # 4:00 = 240s, 4:10 = 250s
    assert 235 <= pace_one <= 245, f"Fast pace should be ~240s/km, got {pace_one:.0f}"
    assert 245 <= pace_two <= 255, f"Slow pace should be ~250s/km, got {pace_two:.0f}"

    # targetValueOne should be faster (larger m/s)
    assert target_one > target_two, "targetValueOne should be the FASTER speed"

    print("✓ KM paces still work correctly")


def test_pace_range_ordering():
    """Verify that pace ranges are always sent in the correct order."""
    test_cases = [
        (["5:00", "5:10"], "5:00-5:10 /km"),
        (["8:30 /mi", "9:00 /mi"], "8:30-9:00 /mi"),
        (["3:45", "4:00"], "3:45-4:00 /km"),
    ]

    for pace_range, description in test_cases:
        workout_steps = [
            {
                "type": "interval",
                "distance_meters": 1000,
                "pace": pace_range,
            },
        ]

        workout_model, _, _ = workouts.build_workout(
            "Test", "running", workout_steps
        )

        garmin_json = json.loads(json.dumps(workout_model.to_dict()))
        step = garmin_json["workoutSegments"][0]["workoutSteps"][0]

        target_one = step["targetValueOne"]
        target_two = step["targetValueTwo"]

        # targetValueOne should ALWAYS be the faster speed (larger m/s value)
        assert target_one > target_two, (
            f"For {description}: targetValueOne ({target_one:.4f} m/s) should be "
            f"greater than targetValueTwo ({target_two:.4f} m/s)"
        )

        print(f"✓ {description}: speeds in correct order")


if __name__ == "__main__":
    try:
        print("="*60)
        print("Testing workout creation for miles users (BAR-108)")
        print("="*60)
        test_easy_run_in_miles()
        print("\n" + "="*60)
        test_threshold_run_in_km()
        print("\n" + "="*60)
        test_pace_range_ordering()
        print("\n" + "="*60)
        print("✅ All tests passed!")
        print("="*60)
    except AssertionError as e:
        print(f"\n❌ Test failed: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
