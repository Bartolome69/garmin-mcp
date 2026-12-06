"""Investigate the pace target bug in detail.

Trace through exactly what happens when converting /mi paces to Garmin format.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from garmin_mcp import workouts  # noqa: E402
from garmin_mcp.domain import workout as rules  # noqa: E402


def trace_pace_conversion(pace_input):
    """Trace a pace value through all conversions."""
    print(f"\n=== Tracing pace: {pace_input} ===")

    # Step 1: Parse pace
    parsed = workouts.parse_pace(pace_input)
    print(f"1. parse_pace('{pace_input}') → {parsed:.4f} s/km")

    # Step 2: widen (if needed)
    fast, slow = parsed, parsed
    widened = rules.widen(fast, slow)
    print(f"2. widen({fast:.4f}, {slow:.4f}) → {widened} s/km")

    # Step 3: Convert to speeds
    slow_speed = 1000.0 / widened[1]
    fast_speed = 1000.0 / widened[0]
    print(f"3. Convert to speeds:")
    print(f"   - Slow speed: 1000/{widened[1]} = {slow_speed:.4f} m/s")
    print(f"   - Fast speed: 1000/{widened[0]} = {fast_speed:.4f} m/s")

    # Step 4: What goes to Garmin
    print(f"4. Send to Garmin:")
    print(f"   - targetValueOne: {slow_speed:.4f} m/s (slower speed)")
    print(f"   - targetValueTwo: {fast_speed:.4f} m/s (faster speed)")

    # Step 5: Read back from Garmin
    read_fast_pace = 1000.0 / fast_speed
    read_slow_pace = 1000.0 / slow_speed
    print(f"5. Read back from Garmin:")
    print(f"   - 1000/{fast_speed:.4f} = {read_fast_pace:.4f} s/km")
    print(f"   - 1000/{slow_speed:.4f} = {read_slow_pace:.4f} s/km")
    print(f"   - Sorted: [{min(read_fast_pace, read_slow_pace):.4f}, {max(read_fast_pace, read_slow_pace):.4f}] s/km")

    # Step 6: Format as MM:SS
    def format_pace(s):
        m, sec = divmod(int(round(s)), 60)
        return f"{m}:{sec:02d}"

    fast_str = format_pace(read_fast_pace)
    slow_str = format_pace(read_slow_pace)
    print(f"6. Format as strings: ['{fast_str}', '{slow_str}']")

    # Step 7: Convert back to /mi for display
    fast_mi = read_fast_pace * 1.609344 / 60
    slow_mi = read_slow_pace * 1.609344 / 60
    print(f"7. Convert to /mi for display: [{fast_mi:.2f}, {slow_mi:.2f}] min/mi")

    return read_fast_pace, read_slow_pace


def investigate_swapped_values():
    """What if targetValueOne and targetValueTwo are REVERSED?"""
    print("\n" + "="*60)
    print("HYPOTHESIS: What if Garmin expects targetValueOne to be the FASTER speed?")
    print("="*60)

    pace_input = ["11:00 /mi", "11:30 /mi"]
    print(f"\nInput: {pace_input}")

    # Parse both values
    fast_pace_mi = 11.0 * 60  # 660 seconds
    slow_pace_mi = 11.5 * 60  # 690 seconds

    # Convert to /km
    fast_pace_km = fast_pace_mi / 1.609344
    slow_pace_km = slow_pace_mi / 1.609344
    print(f"In /km: {fast_pace_km:.4f} to {slow_pace_km:.4f} s/km")

    # After widening (assuming it doesn't change much)
    fast_pace_km_widened = round(fast_pace_km)
    slow_pace_km_widened = round(slow_pace_km)
    print(f"After widening: {fast_pace_km_widened} to {slow_pace_km_widened} s/km")

    # Convert to speeds
    fast_speed = 1000.0 / fast_pace_km_widened
    slow_speed = 1000.0 / slow_pace_km_widened
    print(f"As speeds: {slow_speed:.4f} (slow) to {fast_speed:.4f} (fast) m/s")

    # CURRENT code: targetValueOne = slow, targetValueTwo = fast
    print(f"\nCURRENT code sends:")
    print(f"  targetValueOne = {slow_speed:.4f} m/s (slower)")
    print(f"  targetValueTwo = {fast_speed:.4f} m/s (faster)")

    # If Garmin DISPLAYS them as [targetValueOne, targetValueTwo]
    print(f"\nIf Garmin displays as [targetValueOne, targetValueTwo]:")
    display_pace_1 = 1000.0 / slow_speed
    display_pace_2 = 1000.0 / fast_speed
    print(f"  Watch shows: {display_pace_1:.0f} to {display_pace_2:.0f} s/km")
    display_mi_1 = display_pace_1 * 1.609344 / 60
    display_mi_2 = display_pace_2 * 1.609344 / 60
    print(f"  Which is: {display_mi_1:.2f} to {display_mi_2:.2f} min/mi")
    print(f"  Expected: {fast_pace_mi/60:.2f} to {slow_pace_mi/60:.2f} min/mi")
    print(f"  Difference: {abs(display_mi_1 - fast_pace_mi/60):.2f} and {abs(display_mi_2 - slow_pace_mi/60):.2f} minutes")

    # If Garmin DISPLAYS them SWAPPED
    print(f"\nIf Garmin displays as [targetValueTwo, targetValueOne] (SWAPPED):")
    print(f"  Watch shows: {display_pace_2:.0f} to {display_pace_1:.0f} s/km")
    print(f"  Which is: {display_mi_2:.2f} to {display_mi_1:.2f} min/mi")
    print(f"  Expected: {fast_pace_mi/60:.2f} to {slow_pace_mi/60:.2f} min/mi")
    print(f"  Difference: {abs(display_mi_2 - fast_pace_mi/60):.2f} and {abs(display_mi_1 - slow_pace_mi/60):.2f} minutes")

    # What if we SWAP the values when sending?
    print(f"\n\nHYPOTHESIS TEST: What if we send them SWAPPED?")
    print(f"  targetValueOne = {fast_speed:.4f} m/s (FASTER - swapped)")
    print(f"  targetValueTwo = {slow_speed:.4f} m/s (SLOWER - swapped)")
    print(f"\nIf Garmin displays as [targetValueOne, targetValueTwo]:")
    print(f"  Watch shows: {display_pace_2:.0f} to {display_pace_1:.0f} s/km")
    print(f"  Which is: {display_mi_2:.2f} to {display_mi_1:.2f} min/mi")
    print(f"  Expected: {fast_pace_mi/60:.2f} to {slow_pace_mi/60:.2f} min/mi")
    print(f"  → CORRECT!")


if __name__ == "__main__":
    # Trace individual conversions
    trace_pace_conversion("11:00 /mi")
    trace_pace_conversion("11:30 /mi")
    trace_pace_conversion("4:30")

    # Investigate the swap hypothesis
    investigate_swapped_values()
