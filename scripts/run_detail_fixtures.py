"""The phone app's Run Detail fixtures, from the server's own answers.

tests/run_detail_test.py runs synthetic worlds (tests/fixtures/run_detail/*.json)
through the real run screen route and checks the answers against the checked-in
*.expected.json. This copies those answers into the file the phone app's snapshot
tests and sample data read, so the app draws exactly what the server says and
nothing the app shows is invented in the app.

    python3 scripts/run_detail_fixtures.py          # rewrite the app's fixture
    python3 scripts/run_detail_fixtures.py --check  # CI: fail if it has drifted

Nothing here reads the clock, so --check gives the same answer on any day. Dates are
the worlds' own (Tue 1 Dec 2026 and the days around it); the app moves the sample
week's runs by whole weeks to the phone's current week and takes the "when" line from the
list row that opened them, so its sample data is never a frozen calendar. Everything is
invented: no real person's runs.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "tests" / "fixtures" / "run_detail"
OUT = ROOT / "mobile" / "src" / "features" / "run" / "runDetail.fixture.json"
NAMES = ("sharpener_4x1km", "threshold_3x3km", "easy_run", "missed_session", "no_hr_run",
         # Dec 5: races (the race card): a half with a goal, the same run with none, a 10 km that faded.
         "race_battersea_half", "race_no_goal", "race_blowup")
# The Monday of the week of the 1 Dec sharpener: the day the app counts the sample's days from.
ANCHOR = "2026-11-30"


# "takes" is the Coach's take on each run (run_take.py), which the server sends only with the Coach on.
# The server's answer also carries links to open the run in a chat assistant. The app never reads them
# (its one action is "Ask the coach"), so the sample leaves them out.
NOT_IN_THE_APP = ("assistant", "ask")


def build() -> str:
    cases = {n: {k: v for k, v in json.loads((SOURCE / f"{n}.expected.json").read_text()).items() if k not in NOT_IN_THE_APP}
             for n in NAMES}
    out = {"_generated": "scripts/run_detail_fixtures.py from tests/fixtures/run_detail/*.expected.json: do not edit by hand",
           "_anchor": ANCHOR, "cases": cases, "takes": json.loads((SOURCE / "takes.json").read_text())}
    return json.dumps(out, indent=1, ensure_ascii=False) + "\n"


def main() -> int:
    wanted = build()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text() != wanted:
            print(f"{OUT.relative_to(ROOT)} is out of date: python3 scripts/run_detail_fixtures.py")
            return 1
        print(f"{OUT.relative_to(ROOT)} is up to date")
        return 0
    OUT.write_text(wanted)
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
