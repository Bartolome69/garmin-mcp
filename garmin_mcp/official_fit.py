"""The summary figures inside an activity's FIT file, for Garmin's official API.

Garmin's official API sends an activity's summary and its samples, but not
what the watch worked out about the session: time in the person's own heart
rate zones, running dynamics, training effect, power. Those sit in the FIT
file the watch recorded, which Garmin offers for download when the activity
arrives. This reads that file once, keeps the few figures the tools show,
named the way Garmin Connect names them so the tools need no special case,
and lets the file go.
"""

from __future__ import annotations

import io
import logging
import multiprocessing
import threading
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from concurrent.futures.process import BrokenProcessPool
from typing import Any

try:  # Only the hosted server has it; a local install never reads FIT files.
    import fitdecode
except ImportError:  # pragma: no cover
    fitdecode = None

log = logging.getLogger(__name__)

# Enough for a long ride with power; a file past this isn't an activity.
MAX_FILE_BYTES = 25 * 1024 * 1024


# Dec 13: decoding a FIT file is pure CPU, and threads share one interpreter
# lock, so a big file read on a thread slowed every request on a 1 vCPU
# machine. The worker reads files in one child process instead, with a time
# limit per file: a huge or hostile file is stopped, logged, and skipped.
PARSE_TIMEOUT_S = 20
# A fresh child now and then, so nothing a decoder leaks lasts.
PARSES_PER_CHILD = 200

_pool: ProcessPoolExecutor | None = None
_pool_lock = threading.Lock()
_isolated = [False]


def available() -> bool:
    return fitdecode is not None


def isolate(on: bool = True) -> None:
    """Read files in a child process from now on (the worker turns this on)."""
    _isolated[0] = on


def _get_pool() -> ProcessPoolExecutor:
    global _pool
    with _pool_lock:
        if _pool is None:
            # spawn, not fork: the child starts as a small interpreter that imports
            # only this module and fitdecode (about 30 MB), not a copy of the worker.
            _pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"),
                                        max_tasks_per_child=PARSES_PER_CHILD)
        return _pool


def _kill_pool() -> None:
    """Stop the child, whatever it's doing, so the next file gets a fresh one."""
    global _pool
    with _pool_lock:
        pool, _pool = _pool, None
    if pool is None:
        return
    for proc in list((getattr(pool, "_processes", None) or {}).values()):
        try:
            proc.kill()
        except Exception:  # noqa: BLE001 - already gone
            pass
    pool.shutdown(wait=False, cancel_futures=True)


def shutdown() -> None:
    _kill_pool()


def read(data: bytes, timeout: float | None = None, parse: Any = None) -> dict[str, Any]:
    """summary(), in the child process when isolated, given at most `timeout` seconds.

    A file that takes longer is given up on (logged, empty figures) and the child
    is killed, so the next file starts on a fresh one. `parse` is for tests.
    """
    parse = parse or summary
    if not _isolated[0]:
        return parse(data)
    if fitdecode is None or not data:
        return {}
    limit = PARSE_TIMEOUT_S if timeout is None else timeout
    for attempt in (1, 2):
        future = _get_pool().submit(parse, data)
        try:
            return future.result(timeout=limit)
        except FutureTimeout:
            log.warning("FIT file not read: still going after %ss, stopped (%d bytes)", limit, len(data))
            _kill_pool()
            return {}
        except BrokenProcessPool:
            # The child died (killed for memory, say): once more on a fresh one, then give up.
            _kill_pool()
            if attempt == 2:
                log.warning("FIT file not read: the reader stopped (%d bytes)", len(data))
                return {}
    return {}


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def summary(data: bytes) -> dict[str, Any]:
    """The session's figures from FIT bytes, in Garmin Connect's field names. Empty when none."""
    if fitdecode is None or not data:
        return {}
    out: dict[str, Any] = {}
    zone_tops: list[int] = []
    power_tops: list[int] = []
    beats: list[tuple[float, int]] = []  # (seconds, heart rate) from the records
    laps: list[dict[str, float]] = []  # only laps that carry step speed loss
    try:
        reader = fitdecode.FitReader(io.BytesIO(data), check_crc=fitdecode.CrcCheck.WARN,
                                     error_handling=fitdecode.ErrorHandling.WARN)
        for frame in reader:
            if frame.frame_type != fitdecode.FIT_FRAME_DATA:
                continue
            if frame.name == "hr_zone" and frame.has_field("high_bpm"):
                top = _number(frame.get_value("high_bpm"))
                if top is not None:
                    zone_tops.append(int(top))
            elif frame.name == "power_zone" and frame.has_field("high_value"):
                top = _number(frame.get_value("high_value"))
                if top is not None:
                    power_tops.append(int(top))
            elif frame.name == "session":
                out.update(_session(frame))
            elif frame.name == "lap" and len(laps) < MAX_LAPS:
                lap = _lap(frame)
                if lap:
                    laps.append(lap)
            elif frame.name == "record" and frame.has_field("heart_rate") and frame.has_field("timestamp"):
                hr, at = _number(frame.get_value("heart_rate")), frame.get_value("timestamp")
                # A real file's timestamps come back as datetimes; a device's
                # relative ones as plain seconds. Either spaces the records.
                when = at.timestamp() if hasattr(at, "timestamp") else _number(at)
                if hr and when is not None:
                    beats.append((when, int(hr)))
    except Exception as exc:  # noqa: BLE001 - an odd file loses its extras, not the activity
        log.warning("FIT file not read: %s", type(exc).__name__)
        return out
    # A file whose session doesn't say the time in each zone still has the
    # zones and the heart rate second by second: count it here.
    if not any(k.startswith("hrTimeInZone_") for k in out) and zone_tops and len(beats) > 1:
        out.update(_zones_from_records(beats, zone_tops))
    # Zone n's floor is the top of the zone below it. Six entries start with
    # the top of "below zone 1"; five start with the top of zone 1.
    below = 1 if len(zone_tops) >= 6 else 2
    for n in range(1, 6):
        if f"hrTimeInZone_{n}" in out and 0 <= n - below < len(zone_tops):
            out[f"hrZoneLow_{n}"] = zone_tops[n - below]
    if laps:
        out[SPEED_LOSS_LAPS] = laps
    return out


def _zones_from_records(beats: list[tuple[float, int]], tops: list[int]) -> dict[str, float]:
    """Seconds in zones 1 to 5, each record counting until the next, at most ten seconds."""
    bounds = tops[1:6] if len(tops) >= 6 else tops[:5]  # the top of zones 1..5
    seconds = [0.0] * 6
    for (at, hr), (after, _) in zip(beats, beats[1:]):
        dt = min(max(after - at, 0.0), 10.0)
        zone = next((n + 1 for n, top in enumerate(bounds) if hr <= top), 5)
        if len(tops) >= 6 and hr <= tops[0]:
            zone = 0
        seconds[zone] += dt
    return {f"hrTimeInZone_{n}": round(seconds[n], 1) for n in range(1, 6)}


# Session field -> (Connect name, scale to Connect's unit).
_FIELDS = {
    "total_training_effect": ("aerobicTrainingEffect", 1.0),
    "total_anaerobic_training_effect": ("anaerobicTrainingEffect", 1.0),
    "avg_stance_time": ("avgGroundContactTime", 1.0),           # ms
    "avg_stance_time_balance": ("avgGroundContactBalance", 1.0),  # percent
    "avg_vertical_oscillation": ("avgVerticalOscillation", 0.1),  # mm -> cm
    "avg_vertical_ratio": ("avgVerticalRatio", 1.0),             # percent
    "avg_step_length": ("avgStrideLength", 0.1),                 # mm -> cm
    "avg_power": ("avgPower", 1.0),
    "max_power": ("maxPower", 1.0),
    "normalized_power": ("normPower", 1.0),
    "training_stress_score": ("trainingStressScore", 1.0),
    "intensity_factor": ("intensityFactor", 1.0),
    "total_work": ("totalWork", 1 / 4184),  # joules in the file, kilocalories in Garmin Connect's answer
}


# Dec 31 (BAR-149): step speed loss, how much a runner slows as each foot lands. Garmin's FIT
# profile doesn't list these fields (checked in SDK 21.225.0), so they are read by number, each
# stored as 100 times its value: hundredths of a cm/s, and of a percent of running speed.
# Session 222/223, lap 164/165 and record 146/147 all use that same scale (ExifTool divides
# each by 100 and prints cm/s). The session and lap averages are enough, so the
# second-by-second ones (record 146/147) aren't read.
# Named apart from Garmin Connect's avgStepSpeedLoss, so it's plain which route a figure came by.
SPEED_LOSS, SPEED_LOSS_PCT = "fitStepSpeedLoss", "fitStepSpeedLossPercent"
SPEED_LOSS_LAPS = "fitStepSpeedLossLaps"
_SESSION_SPEED_LOSS = ((222, SPEED_LOSS), (223, SPEED_LOSS_PCT))
_LAP_SPEED_LOSS = ((164, SPEED_LOSS), (165, SPEED_LOSS_PCT))
MAX_LAPS = 500


def _speed_loss(frame: Any, fields: tuple[tuple[int, str], ...]) -> dict[str, float]:
    """A session's or lap's step speed loss; empty when the device didn't record it.

    The fields are undocumented, so anything that can't be a reading is left out:
    FIT's "no value" markers, zero, negatives, lists, and over 100 cm/s or percent.
    """
    found: dict[str, float] = {}
    for number, name in fields:
        raw = _number(frame.get_raw_value(number, fallback=None))
        if raw is not None and 0 < raw <= 10_000:
            found[name] = round(raw / 100, 2)
    return found


def _lap(frame: Any) -> dict[str, float]:
    """A lap's step speed loss with the second it started, to match it to Garmin's own laps."""
    found = _speed_loss(frame, _LAP_SPEED_LOSS)
    if not found:
        return {}
    at = frame.get_value("start_time", fallback=None)
    start = at.timestamp() if hasattr(at, "timestamp") else _number(at)
    return {"at": start, **found} if start is not None else {}


def _session(frame: Any) -> dict[str, Any]:
    found: dict[str, Any] = dict(_speed_loss(frame, _SESSION_SPEED_LOSS))
    for name, (connect, scale) in _FIELDS.items():
        if frame.has_field(name):
            value = _number(frame.get_value(name))
            if value is not None:
                found[connect] = round(value * scale, 2)
    if frame.has_field("time_in_hr_zone"):
        zones = frame.get_value("time_in_hr_zone")
        if isinstance(zones, (list, tuple)):
            # Entry 0 is time below zone 1, which Connect doesn't list.
            for n, secs in enumerate(zones[1:6], start=1):
                value = _number(secs)
                if value is not None:
                    found[f"hrTimeInZone_{n}"] = round(value, 1)
    return found
