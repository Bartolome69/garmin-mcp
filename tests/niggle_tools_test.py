"""A runner's niggles through the connector's notes tools (niggle_tools.py, Dec 31).

- With the flag off both tools are listed and answer as before, and take no niggle.
- A new one is saved only with a level the runner chose and their yes to the wording, which the answer gives when it is missing.
- Reading, changing, closing and deleting reach that person's records alone; the in-app Coach reads the same ones, and the reverse.
- A stop wins at every level, a lower score doesn't lift it, and a bad morning takes one level off.
- Keep running is neither listed nor taken while its flag is off. Nothing goes to PostHog.

    .venv/bin/python tests/niggle_tools_test.py
"""

from __future__ import annotations

import json
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import anyio  # noqa: E402

from tests import chat_pilot_test as t  # noqa: E402  (its database and demo account)
from tests.coach_tolerance_test import YES, flags  # noqa: E402
from garmin_mcp import chat_pilot, clock, coach_injury, crews, injury_rules, niggle_tools, niggles, official, server, store  # noqa: E402

check = t.check
NEW = {"area": "left knee", "pain": 2, "tolerance": "balanced", "consent": niggles.CONSENT_VERSION}


def save(**niggle):
    return anyio.run(lambda: server.update_coach_notes(niggle=niggle))


def notes():
    return anyio.run(server.get_coach_notes)


def listed() -> dict:
    return {x.name: x for x in anyio.run(server.mcp.list_tools)}


def schema(tool) -> dict:
    return getattr(tool, "input_schema", None) or tool.inputSchema


def checks(who: str) -> None:
    person = store.email_fingerprint(who)
    ago = lambda n: (clock.today() - timedelta(days=n)).isoformat()  # noqa: E731

    def clear() -> None:
        for r in store.niggles(person):
            store.delete_niggle(person, r["id"])

    # Off: as it was.
    flags(on=False)
    tools = listed()
    check("flag off: the tool takes what it took", set(schema(tools["update_coach_notes"])["properties"]) == {"note", "line", "forget"}, str(schema(tools["update_coach_notes"])))
    check("flag off: nothing says niggle_rules", "niggle_rules" not in tools["get_coach_notes"].description + tools["update_coach_notes"].description)
    got = notes()
    check("flag off: the answer is what it was", set(got) == {"lines", "max_lines", "max_chars"}, str(got))
    check("flag off: a niggle is refused", "isn't available" in save(**NEW).get("error", "") and store.niggles(person) == [])
    check("flag off: a line still saves", anyio.run(lambda: server.update_coach_notes(note="Runs on Tuesdays")).get("saved") == "Runs on Tuesdays")

    flags(keep=False)
    props = schema(listed()["update_coach_notes"])["properties"]["niggle"]["properties"]
    check("Keep running isn't listed with its flag off", props["tolerance"]["enum"] == ["careful", "balanced"], str(props["tolerance"]))
    got = notes()
    check("nor in the rules", set(got["niggle_rules"]["levels"]) == {"careful", "balanced"} and "Keep running" not in json.dumps(got), str(got))
    refused = save(**{**NEW, "tolerance": "keep_running"})
    check("nor taken", "Choose Careful or Balanced" in refused.get("error", "") and store.niggles(person) == [], str(refused))
    check("nor in the words to show", "Keep running" not in save(area="left knee", pain=2)["show_the_user"])

    flags()
    tools = listed()
    check("on: the tools say so", "niggle_rules" in tools["get_coach_notes"].description and schema(tools["update_coach_notes"])["properties"]["niggle"]["properties"]["tolerance"]["enum"] == list(injury_rules.ORDER))
    check("the in-app Coach's own tool doesn't take one", all("niggle" not in x["parameters"].get("properties", {}) for x in chat_pilot.tool_specs(None)))
    said = json.dumps(notes())
    check("the rules have every limit and the next morning", all(f"up to {n} out of 10" in said for n in (2, 3, 4)) and "worse, takes one level off" in said and "safety floor wins at every level" in said)

    # Consent and choice.
    for name, missing in (("no consent", {"consent": None}), ("an older wording", {"consent": "2025-01-01"}), ("a made-up yes", {"consent": "yes"}), ("no level", {"tolerance": None})):
        got = save(**{**NEW, **missing})
        check(f"{name}: nothing is saved, and the words to show come back", got.get("saved") is False and got["needs"] == "consent" and store.niggles(person) == [], str(got))
    words = got["show_the_user"]
    for part in ("Careful", "Balanced", "Keep running", "2 out of 10", "3 out of 10", "4 out of 10", "getting worse", "physio or doctor", "isn't medical advice", "kept encrypted", "delete it any time", "nothing is saved"):
        check(f"they have: {part}", part in words)

    # Saved, read, by Coach too.
    got = save(**{**NEW, "started_on": ago(2)})
    kept = store.niggles(person)
    check("saved with both", got["saved"] is True and len(kept) == 1 and (kept[0]["area"], kept[0]["pain"], kept[0]["tolerance"], kept[0]["source"], kept[0]["consent_version"])
          == ("left knee", 2, "balanced", "assistant", niggles.CONSENT_VERSION), str(kept))
    nid = kept[0]["id"]
    one = notes()["niggles"][0]
    check("and read back, with what holds", (one["id"], one["holds_now"], one["may_run"], one["pain_limit"], one["started_on"]) == (nid, "balanced", True, 3, ago(2)), str(one))
    state = coach_injury.load(person)
    check("the in-app Coach reads the same one", state.records[0]["id"] == nid and state.judge(["My left knee is a 2"]).level == "balanced")
    check("a second one there is refused", "saved already" in save(**{**NEW, "area": "knee"}).get("error", "") and len(store.niggles(person)) == 1)

    # What isn't valid changes nothing.
    before = store.niggles(person)
    for name, bad in (("a score over ten", {"pain": 11}), ("a score below nought", {"pain": -1}), ("a score that isn't one", {"pain": "bad"}), ("a level that isn't one", {"tolerance": "reckless"}),
                      ("a day to come", {"started_on": (clock.today() + timedelta(days=1)).isoformat()}), ("a flag that isn't one", {"red_flag": "shin splints"}), ("a morning that isn't one", {"next_morning": "ok"}),
                      ("a field that isn't one", {"diagnosis": "runner's knee"}), ("nothing", {}), ("settled in words", {"settled": "no"}), ("a level with a bad score", {"tolerance": "careful", "pain": 12})):
        got = save(id=nid, **bad)
        check(f"refused, and nothing changes: {name}", "error" in got and store.niggles(person) == before, str(got))
        check(f"and the answer doesn't repeat it: {name}", not any(isinstance(v, str) and len(v) > 5 and v in got["error"] for v in bad.values()), str(got))
    check("a note and a niggle at once are refused", "one at a time" in anyio.run(lambda: server.update_coach_notes(note="x", niggle={"id": nid, "pain": 1})).get("error", ""))

    # Another person's.
    other = niggles.create("somebody-else", "right hip", 1, None, "careful", **YES)
    for change in ({"pain": 3}, {"forget": True}, {"resolved": True}):
        got = save(id=other["id"], **change)
        check(f"another person's isn't there: {next(iter(change))}", got.get("error") == "That niggle isn't there." and store.niggles("somebody-else")[0]["pain"] == 1, str(got))
    check("nor listed", len(notes()["niggles"]) == 1)

    # The next morning, and the levels.
    got = save(id=nid, pain=1, next_morning="worse")
    check("a bad morning takes one level off, at 1 out of 10", got["niggle"]["holds_now"] == "careful" and got["niggle"]["tolerance"] == "balanced" and "hadn't settled by the next morning" in got["niggle"]["do"], str(got))
    got = save(id=nid, tolerance="careful")
    check("from Careful it is rest or cross-training", got["niggle"]["holds_now"] == "rest_next_session" and got["niggle"]["may_run"] is False, str(got))
    clear()
    save(**NEW)
    nid = store.niggles(person)[0]["id"]
    got = save(id=nid, tolerance="keep_running")
    check("moving to Keep running shows its words first", got.get("needs") == "consent" and store.niggles(person)[0]["tolerance"] == "balanced", str(got))
    got = save(id=nid, tolerance="keep_running", consent=niggles.CONSENT_VERSION)
    check("then takes it", got["niggle"]["tolerance"] == "keep_running" and got["niggle"]["pain_limit"] == 4, str(got))
    got = save(id=nid, pain=4)
    check("a 4 is inside it", got["niggle"]["holds_now"] == "keep_running" and got["niggle"]["may_run"], str(got))
    got = save(id=nid, tolerance="balanced")
    check("a 4 is over Balanced", "over the limit of Balanced" in got["niggle"]["do"], str(got))

    # The floor.
    for level in injury_rules.ORDER:
        for flag in niggle_tools.RED_FLAGS:
            clear()
            got = save(**{**NEW, "tolerance": level, "pain": 1, "red_flag": flag})
            good = got["niggle"]["holds_now"] == "stop" and got["niggle"]["may_run"] is False and injury_rules.STOP["en"] in got["niggle"]["do"]
            if not good or flag == "swelling":
                check(f"{level}, {flag}: a stop", good, str(got))
        clear()
        got = save(**{**NEW, "tolerance": level, "pain": 6})
        check(f"{level}: so is a 6", got["niggle"]["holds_now"] == "stop", str(got))
        got = save(id=got["niggle"]["id"], pain=1, tolerance="careful")
        check(f"{level}: a lower score and another level don't lift it", got["niggle"]["holds_now"] == "stop", str(got))
        got = save(id=got["niggle"]["id"], settled=True, pain=1)
        check(f"{level}: their saying it has settled does", got["niggle"]["may_run"] is True, str(got))
    check("settled and a red flag together is a stop", save(id=got["niggle"]["id"], settled=True, red_flag="gait")["niggle"]["holds_now"] == "stop")
    clear()
    got = save(area="left knee", pain=2, red_flag="swelling")
    check("a red flag before anything is saved: the stop, no choice and no consent", got["holds_now"] == "stop" and "show_the_user" not in got and injury_rules.STOP["en"] in got["do"], str(got))
    got = save(**{**NEW, "tolerance": "keep_running", "pain": 4, "started_on": ago(10)})
    check("4 out of 10 for over a week is a stop, as in Coach", got["niggle"]["holds_now"] == "stop" and got["niggle"]["why"] == "not_settling", str(got))
    clear()
    got = save(**NEW, under_18=True)
    check("possibly under 18: Careful, and nothing saved", got["saved"] is False and got["holds_now"] == "careful" and store.niggles(person) == [], str(got))

    # Closing and deleting, and one Coach saved.
    made = niggles.create(person, "right calf", 1, None, "careful", **YES)
    check("one Coach saved is here too", [x["area"] for x in notes()["niggles"]] == ["right calf"])
    check("closed", save(id=made["id"], resolved=True) == {"saved": True, "resolved": "right calf"} and notes()["niggles"] == [])
    check("and not changed after that", "gone already" in save(id=made["id"], pain=1).get("error", ""))
    check("deleted", save(id=made["id"], forget=True) == {"saved": True, "forgotten": "right calf"} and "error" in save(id=made["id"], forget=True))
    for text, code in ((save(pain=2), "words"), (save(area="left knee"), "pain")):
        check(f"asks for what is missing: {code}", "error" in text, str(text))
    check("lines still work with it on", anyio.run(lambda: server.update_coach_notes(note="Likes hills")).get("saved") == "Likes hills" and len(notes()["lines"]) == 2)


def main() -> int:
    client = t.TestClient(t.hosted.build_app(), base_url="http://localhost")
    token, _ = t.person(client, "tools@example.com")
    reset, real = official._user.set(token), crews.available
    crews.available = lambda: True
    try:
        checks("tools@example.com")
    finally:
        crews.available = real
        official._user.reset(reset)
    sent = json.dumps(t.SENT).lower()
    for word in ("keep_running", "tolerance", "balanced", "knee", "swelling", "niggle"):
        check(f"PostHog got nothing of it: {word}", word not in sent)
    print(f"\n{len(t.failures)} failed: " + "; ".join(t.failures) if t.failures else "\nall checks passed")
    return 1 if t.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
