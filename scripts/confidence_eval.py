"""What Goal confidence says to a set of made-up runners, and, with a file, how close it came to real races.

    python scripts/confidence_eval.py                     every persona, readable
    python scripts/confidence_eval.py --persona taper     one of them
    python scripts/confidence_eval.py --markdown          the report and the benchmark table, for a pull request
    python scripts/confidence_eval.py --table             the benchmark table with its sources
    python scripts/confidence_eval.py --fixtures          write tests/fixtures/confidence.json, what the apps' tests draw
    python scripts/confidence_eval.py --backtest FILE [--max-hr BPM]     score past races as of 2, 4, 8 and 12 weeks before them

FILE is a JSON list of activities as Garmin or Intervals.icu gives them (or {"activities": [...]}). It is read here
and goes nowhere else. Without a file, or when it isn't there, the backtest prints nothing. Never commit one.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from confidence_personas import DRAWN, Persona, personas, screen_answer  # noqa: E402
from garmin_mcp import confidence_benchmarks, plan_builder, share  # noqa: E402
from garmin_mcp.goal_confidence import assess, clean_runs, finish_time, runs_from_raw  # noqa: E402

BACK = (2, 4, 8, 12)


def answer_of(p: Persona) -> dict:
    got = assess(**p.inputs())
    return share.miles_json(got) if p.miles else got


def lines_of(p: Persona) -> list[str]:
    got = answer_of(p)
    race = got["race"] or {}
    out = [f"{p.name}: {p.about}"]
    if race:
        out.append(f"  {race['name']}, {race['distance']}, target {race['target_text'] or 'none'} ({got['goal']['status']}), {race['weeks_said']}")
    out.append(f"  {got['band_said']}" + (f" ({got['score']})" if got["score"] is not None else "") + f". {got['headline']}")
    if got["estimate"]:
        e = got["estimate"]
        out.append(f"  Estimate {e['said']} (range {e['range_said']})" + (f". {got['gap']['line']}" if got["gap"] else "") + f" {e['from']}.")
    if got["result"]:
        out.append(f"  {got['result']['line']}")
    for note in dict.fromkeys([(got["goal"] or {}).get("note"), got["set_target"], got["data_note"], got["past_line"]]):
        if note:
            out.append(f"  {note}")
    out += [f"  {i}. {a['text']} {a['why']}".rstrip() for i, a in enumerate(got["actions"], 1)]
    out += [f"    {f['title']}: {f['label']} ({f['score']}). {f['line']}" for f in got["factors"]]
    if got["typical"]:
        out.append(f"    {got['typical']['line']}")
    return out


def table() -> str:
    rows = confidence_benchmarks.table_rows()
    out = ["| Distance | Finish | Km a week | Longest run, km | Source | Why |", "|---|---|---|---|---|---|"]
    out += [f"| {r['distance']} | {r['finish']} | {r['week']} | {r['long']} | {r['source']} | {r['note']} |" for r in rows]
    out += ["", *(f"- [{s['title']}]({s['url']}): {s['what']}" for s in confidence_benchmarks.SOURCES.values())]
    return "\n".join(out)


FIXTURES = ROOT / "tests" / "fixtures" / "confidence.json"


def fixtures() -> str:
    found = personas()
    return json.dumps({name: screen_answer(found[name]) for name in DRAWN}, ensure_ascii=False, indent=1) + "\n"


def backtest(path: str | None, max_hr: float | None = None) -> list[str]:
    """Each past race near a standard distance, estimated from only what came before it."""
    if not path or not Path(path).is_file():
        return []
    data = json.loads(Path(path).read_text())
    rows = data.get("activities") if isinstance(data, dict) else data
    runs = clean_runs(runs_from_raw(rows))
    races = [r for r in runs if r["race"] and any(abs(r["km"] - km) <= 0.03 * km for km in plan_builder.DISTANCES.values())]
    out, off = [], []
    for race in races:
        km = min(plan_builder.DISTANCES.values(), key=lambda d: abs(d - race["km"]))
        for weeks in BACK:
            day = race["date"] - timedelta(weeks=weeks)
            got = assess(today=day, race={"name": "Race", "date": race["date"].isoformat(), "km": km, "target_seconds": int(race["seconds"])},
                         activities=[r for r in runs if r["date"] <= day], max_hr=max_hr)
            e = got["estimate"]
            if not e:
                out.append(f"{km:g} km, {weeks:>2} weeks before: ran {finish_time(race['seconds'])}, {got['band_said'].lower()}")
                continue
            miss = e["seconds"] / race["seconds"] - 1
            off.append((weeks, miss, e["low"] <= race["seconds"] <= e["high"]))
            out.append(f"{km:g} km, {weeks:>2} weeks before: ran {finish_time(race['seconds'])}, estimated {e['said']} "
                       f"({e['range_said']}), {miss:+.1%}, score {got['score']}")
    for weeks in BACK:
        some = [(m, inside) for w, m, inside in off if w == weeks]
        if some:
            out.append(f"{weeks:>2} weeks before, {len(some)} races: off by {sum(abs(m) for m, _ in some) / len(some):.1%} on average, "
                       f"leaning {sum(m for m, _ in some) / len(some):+.1%}, inside the range {sum(i for _, i in some)} of {len(some)}")
    return out


def main() -> int:
    ask = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ask.add_argument("--persona")
    ask.add_argument("--table", action="store_true")
    ask.add_argument("--markdown", action="store_true")
    ask.add_argument("--backtest", metavar="FILE", nargs="?", const="")
    ask.add_argument("--fixtures", action="store_true")
    ask.add_argument("--max-hr", type=float, help="the maximum heart rate the watch is set to, for --backtest")
    a = ask.parse_args()
    if a.fixtures:
        FIXTURES.write_text(fixtures())
        return 0
    if a.backtest is not None:
        print("\n".join(backtest(a.backtest, a.max_hr)), end="\n" if a.backtest and Path(a.backtest).is_file() else "")
        return 0
    if a.table:
        print(table())
        return 0
    found = personas()
    if a.persona and a.persona not in found:
        print(f"No persona {a.persona!r}. There are: {', '.join(found)}")
        return 2
    report = "\n\n".join("\n".join(lines_of(p)) for p in found.values() if a.persona in (None, p.name))
    print(f"{table()}\n\n```\n{report}\n```" if a.markdown else report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
