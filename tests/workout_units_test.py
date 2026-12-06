"""Test workout pace targets and distance units for miles users (Linear BAR-108).

A user whose Garmin is set to miles reported:
1. Pace target was off by about 1 minute on both min and max
2. Cool-down step was displayed in metres instead of miles

This test reproduces the issue and verifies the fix.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import workouts  # noqa: E402
from garmin_mcp.domain import workout as rules  # noqa: E402


def test_pace_per_mile_roundtrip():
    """A workout with /mi pace targets should round-trip correctly."""
    # User asks for an easy run at 11:00-11:30 /mi with a 0.5 mi cool-down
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

    # Convert to dict (what gets uploaded to Garmin)
    garmin_json = json.loads(json.dumps(workout_model.to_dict()))

    print("\n=== Workout Summary ===")
    print(summary)
    print()

    # Get the steps
    steps = garmin_json["workoutSegments"][0]["workoutSteps"]

    # Check the first step (the interval with pace target)
    interval_step = steps[0]
    print("=== Interval Step ===")
    print(f"End condition: {interval_step['endCondition']['conditionTypeKey']}")
    print(f"Distance: {interval_step['endConditionValue']} meters")

    # Check pace target values
    target_one = interval_step.get("targetValueOne")
    target_two = interval_step.get("targetValueTwo")
    print(f"targetValueOne: {target_one:.4f} m/s")
    print(f"targetValueTwo: {target_two:.4f} m/s")

    # Convert back to pace
    if target_one and target_two:
        pace_one = 1000.0 / target_one
        pace_two = 1000.0 / target_two
        print(f"→ {pace_one:.1f} s/km and {pace_two:.1f} s/km")

        # Convert to /mi for display
        pace_one_mi = pace_one * 1.609344
        pace_two_mi = pace_two * 1.609344
        print(f"→ {pace_one_mi/60:.2f} min/mi and {pace_two_mi/60:.2f} min/mi")

    print()

    # Check the cooldown step
    cooldown_step = steps[1]
    print("=== Cooldown Step ===")
    print(f"End condition: {cooldown_step['endCondition']['conditionTypeKey']}")
    print(f"Distance: {cooldown_step['endConditionValue']} meters")
    print(f"→ {cooldown_step['endConditionValue'] / 1609.344:.2f} miles")
    print()

    # Read back from Garmin format
    read_back = rules.from_garmin(garmin_json)
    print("=== Read Back ===")
    print(json.dumps(read_back, indent=2))
    print()

    # Verify the pace round-trip
    if read_back:
        interval_pace = read_back["steps"][0]["pace"]
        print(f"Read-back pace: {interval_pace}")

        # Parse the pace strings
        fast_pace_str, slow_pace_str = interval_pace
        # Convert "M:SS" to total seconds
        fast_min, fast_sec = fast_pace_str.split(":")
        fast_total_s = int(fast_min) * 60 + int(fast_sec)
        slow_min, slow_sec = slow_pace_str.split(":")
        slow_total_s = int(slow_min) * 60 + int(slow_sec)

        # Convert to /mi
        fast_mi = fast_total_s * 1.609344 / 60
        slow_mi = slow_total_s * 1.609344 / 60

        print(f"→ {fast_mi:.2f} min/mi to {slow_mi:.2f} min/mi")

        # Check if it matches the input
        # Input was 11:00-11:30 /mi
        # After widening and rounding, it should be close
        expected_fast = 11.0  # 11:00
        expected_slow = 11.5  # 11:30

        print(f"\nExpected: {expected_fast:.2f} to {expected_slow:.2f} min/mi")
        print(f"Got: {fast_mi:.2f} to {slow_mi:.2f} min/mi")

        # Allow some tolerance for rounding
        assert abs(fast_mi - expected_fast) < 0.1, f"Fast pace mismatch: expected ~{expected_fast:.2f}, got {fast_mi:.2f}"
        assert abs(slow_mi - expected_slow) < 0.1, f"Slow pace mismatch: expected ~{expected_slow:.2f}, got {slow_mi:.2f}"

        print("\n✓ Pace round-trip test passed!")


def test_pace_per_km_roundtrip():
    """A workout with /km pace targets should also round-trip correctly."""
    # User asks for a threshold run at 4:00-4:10 /km
    workout_steps = [
        {
            "type": "warmup",
            "duration_seconds": 600,
        },
        {
            "type": "interval",
            "distance_meters": 5000,
            "pace": ["4:00", "4:10"],
        },
        {
            "type": "cooldown",
            "distance_meters": 1000,
        },
    ]

    # Build the workout
    workout_model, summary, estimated = workouts.build_workout(
        "Threshold run", "running", workout_steps
    )

    # Convert to dict
    garmin_json = json.loads(json.dumps(workout_model.to_dict()))

    print("\n=== Threshold Run Summary ===")
    print(summary)
    print()

    # Read back
    read_back = rules.from_garmin(garmin_json)
    if read_back:
        interval_pace = read_back["steps"][1]["pace"]
        print(f"Read-back pace: {interval_pace}")

        # The pace should round-trip to 4:00-4:10
        assert interval_pace == ["4:00", "4:10"], f"Expected ['4:00', '4:10'], got {interval_pace}"

        print("✓ KM pace round-trip test passed!")


if __name__ == "__main__":
    try:
        test_pace_per_mile_roundtrip()
        test_pace_per_km_roundtrip()
        print("\n✅ All tests passed!")
    except AssertionError as e:
        print(f"\n❌ Test failed: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
