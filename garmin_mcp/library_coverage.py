"""Where every public method of python-garminconnect goes in Daash (Nov 30).

One row per method of the installed library: an existing Daash tool, one of
the grouped tools for the password route (extended_tools.py), the strict
allow-list behind garmin_query, or skipped with the reason. The table is
rendered to docs/garmin-library-coverage.md by scripts/build-library-coverage.py,
and tests/extended_test.py fails when the library has a method this table
doesn't list, so a library upgrade can't add a method nobody has decided on.
"""

from __future__ import annotations

EXISTING = "existing"
GROUPED = "grouped"
QUERY = "query"
SKIP = "skip"

# method -> (status, where it goes, note)
COVERAGE: dict[str, tuple[str, str, str]] = {}


def _put(status: str, target: str, methods: str, note: str = "") -> None:
    for name in methods.split():
        COVERAGE[name] = (status, target, note)


# ---------------------------------------------------------------- existing tools
_put(EXISTING, "get_activities", "get_activities get_activities_by_date get_last_activity")
_put(EXISTING, "get_activity_details",
     "get_activity get_activity_details get_activity_splits get_activity_hr_in_timezones "
     "get_activity_power_in_timezones get_activity_weather get_activity_exercise_sets get_activity_gear")
_put(EXISTING, "update_activity",
     "get_activity_types set_activity_name set_activity_description set_activity_type "
     "add_gear_to_activity remove_gear_from_activity",
     "the one write tool for a run's name, notes, type and shoes")
_put(EXISTING, "get_sleep_data", "get_sleep_data get_sleep_daily")
_put(EXISTING, "get_daily_summary", "get_stats get_body_battery_events get_stats_and_body",
     "the day's stats, body battery events and stress spells")
_put(EXISTING, "get_readiness", "get_training_readiness get_morning_training_readiness get_hrv_data")
_put(EXISTING, "get_recovery_trends", "get_rhr_daily get_weekly_stress")
_put(EXISTING, "get_fitness",
     "get_heart_rate_zones get_power_zones get_cycling_ftp get_running_tolerance "
     "get_functional_threshold_power_range")
_put(EXISTING, "get_fitness_trends", "get_max_metrics_range")
_put(EXISTING, "get_profile", "get_user_profile get_userprofile_settings get_unit_system get_full_name",
     "read inside the server for weight, units and the account's name; not a tool of its own")
_put(EXISTING, "get_shoes", "get_gear_activities get_gear_defaults",
     "get_shoes keeps working unchanged; get_devices_gear lists all gear beside it")
_put(EXISTING, "list_workouts, get_workout", "get_workouts get_workout_by_id")
_put(EXISTING, "get_session, get_plan",
     "get_scheduled_workouts get_scheduled_workout_by_id get_next_scheduled_workout")
_put(EXISTING, "create_workout, create_strength_workout, create_plan",
     "upload_workout upload_running_workout upload_cycling_workout upload_swimming_workout "
     "upload_hiking_workout upload_walking_workout upload_strength_workout",
     "workouts are written through Daash's own builders, which check them first")
_put(EXISTING, "update_workout", "update_workout")
_put(EXISTING, "schedule_workout", "schedule_workout")
_put(EXISTING, "unschedule_workout", "unschedule_workout")
_put(EXISTING, "delete_workout", "delete_workout", "behind its confirm step")

# ------------------------------------------------------------------ grouped tools
_put(GROUPED, "get_health_metrics",
     "get_hrv_data_range get_body_battery get_stress_data get_spo2_data get_respiration_data get_heart_rates")
_put(GROUPED, "get_training_status", "get_training_status get_endurance_score get_hill_score get_lactate_threshold")
_put(GROUPED, "get_performance", "get_race_predictions get_personal_record get_max_metrics")
_put(GROUPED, "get_body", "get_weigh_ins get_body_composition get_hydration_data")
_put(GROUPED, "get_lifestyle", "get_user_summary", "steps, floors and intensity minutes from each day's summary")
_put(GROUPED, "get_devices_gear", "get_devices get_device_last_used get_gear get_gear_stats")

# -------------------------------------------------------------------- allow-list
_put(QUERY, "garmin_query",
     "get_adhoc_challenges get_available_badge_challenges get_badge_challenges "
     "get_inprogress_virtual_challenges get_non_completed_badge_challenges get_available_badges "
     "get_earned_badges get_in_progress_badges get_blood_pressure get_calories_daily get_device_alarms "
     "get_device_settings get_device_solar_data get_fitnessage_data get_goals get_golf_club_stats "
     "get_golf_scorecard get_golf_shot_data get_golf_summary get_golf_user_stats get_power_zones_for_sport "
     "get_progress_summary_between_dates get_rhr_day get_training_plans get_training_plan_by_id "
     "get_adaptive_training_plan_by_id get_weekly_intensity_minutes get_weekly_steps "
     "get_nutrition_daily_food_log get_nutrition_daily_meals get_nutrition_daily_settings "
     "get_lifestyle_logging_data get_all_day_events get_all_day_stress get_activity_typed_splits "
     "get_activity_split_summaries get_primary_training_device get_activities_fordate count_activities "
     "get_daily_steps get_steps_data get_floors get_intensity_minutes_data",
     "read-only, simple parameters, validated")

# ------------------------------------------------------------------------- skips
_put(SKIP, "-", "login logout resume_login connectapi connectwebproxy download",
     "sign-in and transport: Daash owns sign-in, and a raw request would bypass every check")
_put(SKIP, "-", "query_garmin_graphql", "an arbitrary query can't be put on an allow-list")
_put(SKIP, "-", "request_reload", "asks Garmin to recompute a day: a write, and not for a model to trigger")
_put(SKIP, "-", "download_activity download_health_snapshot download_workout",
     "binary files (FIT, TCX, ZIP): nothing a chat can read")
_put(SKIP, "-",
     "add_body_composition add_hydration_data add_weigh_in add_weigh_in_with_timestamps set_blood_pressure "
     "create_gear create_manual_activity create_manual_activity_from_json set_gear_default "
     "set_activity_exercise_sets import_activity upload_activity push_workout_to_device",
     "writes outside the one write tool each area has, or data Daash has no business adding")
_put(SKIP, "-", "get_daily_weigh_ins", "duplicate: get_body reads weigh-ins for any range, one day included")
_put(SKIP, "-", "delete_activity delete_blood_pressure delete_weigh_in delete_weigh_ins",
     "destructive: an activity or a measurement can't be brought back")
_put(SKIP, "-",
     "get_menstrual_calendar_data get_menstrual_cycle_summary get_menstrual_data_for_date "
     "get_menstrual_last_confirmed get_menstrual_reports get_pregnancy_summary",
     "sensitive health data: needs its own product and privacy decision before it is read")
_put(SKIP, "-",
     "confirm_menstrual_period_start init_menstrual_cycle_setup update_menstrual_calendar "
     "update_menstrual_daily_log update_menstrual_settings",
     "sensitive health data, and writes")


# ------------------------------------------------------------------- the document

_ORDER = (GROUPED, QUERY, EXISTING, SKIP)
_HEADINGS = {
    GROUPED: "Grouped tools (password route only)",
    QUERY: "Behind `garmin_query` (allow-list, read-only)",
    EXISTING: "Already covered by an existing Daash tool",
    SKIP: "Skipped",
}


def render(version: str) -> str:
    """docs/garmin-library-coverage.md, from the table above."""
    counts = {status: sum(1 for v in COVERAGE.values() if v[0] == status) for status in _ORDER}
    lines = [
        "# python-garminconnect coverage",
        "",
        f"Every public method of `garminconnect` {version}, and where it goes in Daash. "
        "Generated by `scripts/build-library-coverage.py` from `garmin_mcp/library_coverage.py`; "
        "`tests/extended_test.py` fails if the library has a method this table doesn't list "
        "or this page is out of date.",
        "",
        f"{len(COVERAGE)} methods: {counts[EXISTING]} already covered by an existing tool, "
        f"{counts[GROUPED]} read by a grouped tool, {counts[QUERY]} reachable only through `garmin_query`, "
        f"{counts[SKIP]} skipped.",
        "",
        "The grouped tools and `garmin_query` are offered only to accounts with a Garmin Connect session "
        "(the password route). They are not listed for accounts read through Garmin's official API, nor on "
        "the address the app directories review. Since Dec 1 they are off by default: only accounts named in "
        "GARMIN_MCP_EXTENDED_USER_IDS are offered them, until GARMIN_MCP_EXTENDED_TOOLS=on.",
    ]
    for status in _ORDER:
        rows = sorted((m, v) for m, v in COVERAGE.items() if v[0] == status)
        lines += ["", f"## {_HEADINGS[status]}", "", "| Method | Where | Note |", "|---|---|---|"]
        lines += [f"| `{m}` | {('`' + v[1] + '`') if v[1] != '-' else '-'} | {v[2]} |" for m, v in rows]
    lines += [
        "",
        "## Not in the library",
        "",
        "`create_course` writes through Garmin's course service directly, because the library has no "
        "course method. It is written and tested but not registered as a tool: it has never been tried "
        "against the live service. See extended_tools.py for how to turn it on.",
        "",
    ]
    return "\n".join(lines)
