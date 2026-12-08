"""Weekly load, the target band and the forward projection (build prompt, sections 5.5 and 6).

A session's load is Garmin's training load where Garmin gave one, otherwise its
duration times an intensity factor for its type. The target band is 10% either
side of the plan's intended load for that week: the plan of record, as it was
made, not the plan as it stands after changes. Weeks already run show what was
done; the next five show what's planned.

"Trim week N" is only ever about a change the runner made: a week is flagged
when it was edited and its sessions, as they now stand, add up to more than its
band. A plan nobody changed sits inside its own band by construction, however
fast or slow its runs were recorded, so it never warns about itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, Mapping

from .config import DEFAULT, DomainConfig
from .model import Session, monday


def session_load(s: Session, cfg: DomainConfig = DEFAULT) -> float:
    if s.load is not None:
        return float(s.load)
    minutes = s.minutes
    if minutes is None and s.distance_km is not None:
        minutes = s.distance_km * cfg.load.est_min_per_km
    factor = cfg.load.intensity.get(s.type, cfg.load.intensity["other"])
    return round((minutes or 0) * factor, 1)


def weekly_loads(sessions: Iterable[Session], cfg: DomainConfig = DEFAULT) -> dict[date, float]:
    out: dict[date, float] = {}
    for s in sessions:
        out[monday(s.date)] = round(out.get(monday(s.date), 0.0) + session_load(s, cfg), 1)
    return out


def band(intended: float, cfg: DomainConfig = DEFAULT) -> tuple[float, float]:
    pct = cfg.load.band_pct / 100
    return round(intended * (1 - pct), 1), round(intended * (1 + pct), 1)


@dataclass(frozen=True)
class LoadWeek:
    starts: date
    number: int | None          # the plan's week number, for "Trim week N"
    load: float
    intended: float | None
    low: float | None
    high: float | None
    state: str                  # done | current | planned
    over: bool                  # edited, not done, and its sessions as they stand are above the band
    trim: str | None            # "Trim week 6", only with `over`
    edited: bool = False        # the runner changed this week (a move, a swap, a new or stepped session)


def chart(*, today: date, done: Iterable[Session], planned: Iterable[Session],
          intended: Mapping[date, float], numbers: Mapping[date, int] | None = None,
          edited: Iterable[date] = (), standing: Iterable[Session] | None = None,
          weeks_back: int = 4, cfg: DomainConfig = DEFAULT) -> list[LoadWeek]:
    """Weeks from `weeks_back` ago through the next five.

    done       what was recorded
    planned    what is still to run
    intended   each week's load in the plan of record: the band is drawn round it
    edited     the Mondays of weeks the runner changed
    standing   each week's sessions as they now stand, at their planned values, run or
               not (default: `planned`). An edited week is over when these pass its band.

    The current week's bar is what's recorded plus what's still planned from today on.
    Once a run is recorded today, today's planned session is that run: it isn't counted twice.
    """
    this = monday(today)
    done_list = list(done)
    done_load = weekly_loads(done_list, cfg)
    ran_today = any(s.date == today for s in done_list)
    planned_list = list(planned)
    ahead = weekly_loads([s for s in planned_list if s.date > today or (s.date == today and not ran_today)], cfg)
    stands = weekly_loads(planned_list if standing is None else standing, cfg)
    changed = {monday(d) for d in edited}
    rows = []
    for i in range(-weeks_back, cfg.load.weeks_ahead + 1):
        start = this + timedelta(weeks=i)
        state = "done" if i < 0 else "current" if i == 0 else "planned"
        load = done_load.get(start, 0.0) if i < 0 else ahead.get(start, 0.0) + (done_load.get(start, 0.0) if i == 0 else 0)
        goal = intended.get(start)
        lo, hi = band(goal, cfg) if goal is not None else (None, None)
        was_edited = start in changed
        over = bool(was_edited and state != "done" and hi is not None and stands.get(start, 0.0) > hi)
        number = (numbers or {}).get(start)
        rows.append(LoadWeek(start, number, round(load, 1), goal, lo, hi, state, over,
                             f"Trim week {number}" if over and number else None, was_edited))
    return rows
