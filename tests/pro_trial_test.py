"""Daash Pro's 14-day trial, Goal confidence's teaser, and a subscriber whose watch connection stops (Jan 2).

What has to hold:
- a trial starts the first time someone Pro reaches opens the app, web or native, whichever route they sign in by; it is
  given once, never restarts, and ends on time;
- friends, subscribers and a route taken out of DAASH_PRO_ROUTES have no trial and no card;
- the cards say what was used from our own counts, and nothing that is none;
- the native apps' answers never have a price or a link;
- the teaser gives the gap and the first thing that would help, and nothing else of what's locked; it works with no goal,
  no gap and no history;
- a subscriber whose sign-in has been refused for over 48 hours is told, once counted, and not if it works again.

    .venv/bin/python tests/pro_trial_test.py
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests import pro_test as base  # noqa: E402  (its environment, scripted model, demo Garmin and Stripe helpers)
from garmin_mcp import analytics, goal_confidence, hosted, pro, store, support  # noqa: E402
from garmin_mcp.session import GarminAuthError  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

check, person, posted, send, chat = base.check, base.person, base.posted, base.send, base.chat
WEB, NATIVE, DAY = base.WEB, base.NATIVE, 86400
ROUTES = (None, "official", "intervals", "suunto", "polar")
FOR_SALE = ("£", "4.99", "stripe.com", "http")
ANSWERS = json.loads((Path(base.ROOT) / "tests" / "fixtures" / "confidence.json").read_text())


def props(event: dict) -> dict:
    return {k: v for k, v in event["properties"].items() if not k.startswith("$")}


def trial(pid: str) -> dict | None:
    return store.pro_trial(support.ref_for(pid))


def back(pid: str, seconds: int) -> None:
    """Their trial, and what they sent in it, as if it had started that much earlier."""
    with store._connect() as conn:
        conn.execute("UPDATE pro_trials SET trial_started_at = trial_started_at - ?, trial_ends_at = trial_ends_at - ?, "
                     "started_seen_at = started_seen_at - ?, ending_seen_at = ending_seen_at - ?, ended_seen_at = ended_seen_at - ? WHERE ref = ?",
                     (seconds,) * 5 + (support.ref_for(pid),))
        conn.execute("UPDATE chat_messages SET created_at = created_at - ? WHERE person = ?", (seconds, pid))


def main() -> int:
    client = TestClient(hosted.build_app(), base_url="http://localhost")
    os.environ.pop("DAASH_PRO_TRIAL_DAYS", None)
    answer = {"now": ANSWERS["marathon-330"]}

    async def scored(_today, **_):
        return json.loads(json.dumps(answer["now"]))

    goal_confidence.payload = scored

    def get(path: str, who: dict, extra: dict | None = None) -> dict:
        return client.get(f"/app/api/{path}", headers={**who, **(extra or WEB)}).json()

    def card(who: dict, kind: str, action: str, extra: dict | None = None) -> int:
        return client.post("/app/api/pro/trial", headers={**who, **(extra or WEB)}, json={"card": kind, "action": action}).status_code

    # -- off ---------------------------------------------------------------------------------------
    _, a_pid, ann = person("ann@trial.example")
    check("off: no trial, and nothing said of one", "pro" not in get("today", ann) and get("pro", ann) == {"pro": None} and trial(a_pid) is None)

    # -- it starts on opening the app, whoever they are --------------------------------------------
    os.environ["DAASH_PRO"] = "on"
    check("switching it on starts nobody's: they have to open the app", trial(a_pid) is None)
    base.SENT.clear()
    people = {}
    for route in ROUTES:
        _, pid, who = person(f"{route}@trial.example", route)
        people[route] = pid, who
        said = get("today", who)["pro"]
        check(f"{route or 'password'}: 14 days, everything open", said["status"] == "trial" and said["gates"] == [] and said["trial"]["days_left"] == 14
              and said["trial"]["chip"] == "Pro trial · 14 days left" and said["trial"]["card"]["kind"] == "started" and said["left"] is None, said)
        check("nothing in it says how they signed in", "password" not in json.dumps(said).lower() and "garmin's" not in json.dumps(said).lower(), said)
        row = trial(pid)
        check("the dates are kept", row["trial_ends_at"] - row["trial_started_at"] == 14 * DAY, row)
    began = posted("trial_started")
    check("trial_started once each, under the opaque id, with nothing personal", len(began) == len(ROUTES)
          and all(set(props(e)) == {"platform", "route", "cohort"} for e in began)
          and {e["distinct_id"] for e in began} == {support.ref_for(p) for p, _ in people.values()}, began)
    check("Goal confidence is whole, and Coach is on the daily cap", get("confidence", people["official"][1]).get("actions")
          and chat(client, people["official"][1])["allowance"]["cap"] == 1000)
    check("Today's small offer stays away during it", get("today", people["official"][1])["pro"]["teaser"] is False)

    _, n_pid, nat = person("nat@trial.example", None)
    first = get("v1/confidence", nat, NATIVE)
    check("opening Goal confidence first isn't met with the lock", "locked" not in first and trial(n_pid) is not None)
    _, n_pid, nat = person("nia@trial.example", None)
    phone = get("pro", nat, NATIVE)["pro"]
    check("the native app starts it too", phone["status"] == "trial" and phone["trial"]["card"]["kind"] == "started" and trial(n_pid) is not None, phone)
    check("with no price, plan or link", not {"links", "portal", "plan"} & set(phone) and not any(w in json.dumps(phone) for w in FOR_SALE), phone)

    # -- its cards ---------------------------------------------------------------------------------
    pid, who = people[None]
    row = trial(pid)
    check("an unknown card is refused", card(who, "vip", "seen") == 400 and card(who, "ending", "bought") == 400)
    first = get("today", who)["pro"]["trial"]["card"]
    check("the first is above today's session", first["kind"] == "started" and first["place"] == "above", first)
    card(who, "started", "seen")
    check("it stays for that visit", get("today", who)["pro"]["trial"]["card"]["kind"] == "started")
    i_pid, ivy = people["intervals"]
    card(ivy, "started", "seen", NATIVE)
    back(i_pid, 3600)
    check("and is gone the next one, closed or not, on every device", get("today", ivy)["pro"]["trial"]["card"] is None and get("pro", ivy, NATIVE)["pro"]["trial"]["card"] is None)
    card(who, "started", "closed")
    check("closing the first puts it away on every device", get("today", who)["pro"]["trial"]["card"] is None and get("pro", who, NATIVE)["pro"]["trial"]["card"] is None)
    for i in range(3):
        send(client, who, f"m{i}")
    get("confidence", who), get("confidence", who)
    check("opening Goal confidence counts, and not again a moment later", trial(pid)["confidence_opens"] == 1, trial(pid))
    back(pid, 5 * DAY)
    said = get("you", who)["pro"]
    check("five days in: 9 days left, and no card", said["trial"]["chip"] == "Pro trial · 9 days left" and said["trial"]["card"] is None, said)
    back(pid, 7 * DAY - 60)
    said = get("you", who)["pro"]["trial"]
    check("12 days in less a minute: not yet", said["card"] is None, said)
    back(pid, 120)
    said = get("you", who)["pro"]["trial"]["card"]
    check("on day 12, under the session: it ends in 2 days, with what they've used", said["place"] == "below" and said["title"] == "Your Pro trial ends in 2 days"
          and said["used"] == "So far you've asked Coach 3 times and checked goal confidence once.", said)
    base.SENT.clear()
    card(who, "ending", "seen"), card(who, "ending", "seen", NATIVE)
    seen = posted("trial_reminder_viewed")
    check("trial_reminder_viewed once, however often it is drawn", len(seen) == 1 and set(props(seen[0])) == {"platform", "route", "cohort"}, seen)
    check("it stays while they look at it", get("today", who)["pro"]["trial"]["card"]["kind"] == "ending")
    back(pid, DAY)
    check("and is gone the next day", get("today", who)["pro"]["trial"]["card"] is None and get("today", who)["pro"]["trial"]["chip"] == "Pro trial · 1 day left")
    back(pid, DAY - 180)
    check("still Pro two minutes before the end", get("today", who)["pro"]["status"] == "trial")

    # -- its end ----------------------------------------------------------------------------------
    back(pid, 240)
    said = get("today", who)["pro"]
    check("then it ends, on time", said["status"] == "free" and said["gates"] == ["confidence", "coach", "progress"] and "chip" not in said["trial"], said)
    check("three new messages: what the trial used doesn't count", said["left"] == 3)
    end = said["trial"]["card"]
    check("the last card says what they had, and the prices are there for it", end["title"] == "Your Pro trial has ended. Here's what you had"
          and end["used"] == "You asked Coach 3 times and checked goal confidence once." and said["links"]["yearly"] and said["teaser"] is False, said)
    get("you", who), get("pro", who, NATIVE)
    over = posted("trial_ended")
    check("trial_ended once", len(over) == 1 and set(props(over[0])) == {"platform", "route", "cohort"}, over)
    phone = get("pro", who, NATIVE)["pro"]
    check("the native app has the card with no price or link", phone["trial"]["card"]["kind"] == "ended" and not any(w in json.dumps(phone) for w in FOR_SALE), phone)
    check("under the session too", end["place"] == "below")
    card(who, "ended", "closed")
    card(who, "ending", "closed", NATIVE)
    said = get("today", who)["pro"]
    check("closed: quietly Free", "trial" not in said and said["status"] == "free" and said["teaser"] is True, said)
    for _ in range(2):
        get("today", who), get("pro", who, NATIVE), get("confidence", who), chat(client, who)
    check("it never restarts", trial(pid)["trial_started_at"] < row["trial_started_at"] and not posted("trial_started") and get("confidence", who)["locked"] is True)
    store.forget_usage("gone", pid)
    kept = trial(pid)
    check("nor when the account is deleted and made again: only the dates stay", kept["trial_started_at"] and kept["route"] == "" and kept["confidence_opens"] == 0, kept)
    check("so opening it again is Free", get("today", who)["pro"]["status"] == "free" and not posted("trial_started"))

    quiet, other = people["intervals"]
    back(quiet, 12 * DAY + 60)
    check("nothing used: nothing said of it", get("today", other)["pro"]["trial"]["card"]["used"] is None)
    send(client, other, "one")
    back(quiet, 0)
    check("one count alone is said alone", get("today", other)["pro"]["trial"]["card"]["used"] == "So far you've asked Coach once.")
    coach, suu = people["suunto"]
    back(coach, 14 * DAY)
    check("a watch Goal confidence doesn't work with isn't told it had it", get("today", suu)["pro"]["trial"]["card"]["has"] == ["Coach, up to 30 messages a day", "Progress: long-range trends, records and recaps"])

    # -- who never has one ------------------------------------------------------------------------
    base.SENT.clear()
    _, f_pid, fen = person("fen@trial.example", None)
    held, analytics._friends = analytics._friends, lambda: frozenset({f_pid})
    got = [get(p, fen) for p in ("today", "you", "confidence", "pro")] + [get("pro", fen, NATIVE)]
    check("a friend: no trial, no card, everything open", trial(f_pid) is None and not any(g.get("pro") for g in got) and got[2].get("actions"))
    analytics._friends = held
    _, s_pid, sue = person("sue@trial.example", None)
    base.stripe(client, base.checkout("evt_sue", support.ref_for(s_pid), sub="sub_sue"))
    said = get("today", sue)["pro"]
    check("a subscriber: no trial and no card", said["status"] == "pro" and "trial" not in said and trial(s_pid) is None, said)
    base.stripe(client, base.sub_event("evt_sue_x", "sub_sue", "canceled", created=int(time.time()) + 1, period_end=int(time.time()) - 5, kind="customer.subscription.deleted"))
    check("nor once they have stopped paying", get("today", sue)["pro"]["status"] == "free" and trial(s_pid) is None)
    os.environ["DAASH_PRO_ROUTES"] = "official"
    _, x_pid, xan = person("xan@trial.example", None)
    check("a route taken out: no Pro anywhere, as before it", trial(x_pid) is None and not any(get(p, xan).get("pro") for p in ("today", "you", "pro"))
          and get("confidence", xan).get("actions") and "allowance" not in chat(client, xan))
    os.environ.pop("DAASH_PRO_ROUTES")
    _, p_pid, pat = person("pat@trial.example", "official")
    get("today", pat)
    base.stripe(client, base.checkout("evt_pat", support.ref_for(p_pid), sub="sub_pat"))
    said = get("today", pat)["pro"]
    check("paying during it: Pro, and no more of the trial", said["status"] == "pro" and "trial" not in said, said)
    check("no trial event for any who never had one", {e["distinct_id"] for e in posted("trial_started")} == {support.ref_for(p_pid)})

    # -- the teaser ---------------------------------------------------------------------------------
    os.environ["DAASH_PRO_TRIAL_DAYS"] = "0"
    _, t_pid, tam = person("tam@trial.example", None)
    full = {**ANSWERS["marathon-330"], "actions": ANSWERS["marathon-330"]["actions"][:1] + [{"text": f"Another thing {i}", "why": f"Because {i}"} for i in range(2)]}
    answer["now"] = full
    tease = get("confidence", tam)["teaser"]
    check("their gap in plain words, and the first thing that would help, whole", tease["gap_line"].startswith("You're ") and tease["gap_line"].endswith("off 3:30.")
          and tease["first"]["text"] == full["actions"][0]["text"] and tease["first"]["why"] == (full["actions"][0].get("why") or ""), tease)
    check("the rest: a real heading and a line each", [r["key"] for r in tease["locked"]] == ["actions", "pace", "endurance"]
          and tease["hook"] == "2 more changes would help close your gap." and "Another" not in json.dumps(tease), tease)
    for name, a in ANSWERS.items():
        answer["now"] = a
        for path, headers in (("confidence", WEB), ("v1/confidence", NATIVE)):
            got = get(path, tam, headers)
            if a["state"] != "ok":
                check(f"{name}: no score, nothing locked", "locked" not in got)
                continue
            text, first = json.dumps({k: v for k, v in got.items() if k != "pro"}, ensure_ascii=False), json.dumps(a["actions"][:1], ensure_ascii=False)
            secret = [w for x in a["actions"][1:] for w in (x["text"], x.get("why"))] + [f["line"] for f in a["factors"]] + [
                (a.get(k) or {}).get("line") for k in ("trend", "change", "garmin", "gap")] + [a.get("past_line")]
            out = [w for w in secret if w and w in text and w not in first]
            tease = got["teaser"]
            check(f"{name}, {path}: nothing locked is sent, and the teaser has a line to give", not out and tease["hook"] and tease["locked"]
                  and all(r["title"] and r["hook"] for r in tease["locked"]) and "None" not in json.dumps(tease), (out, tease))
    hooked = {**full, "hooks": {"pace": "Your recent tempos are 9 s/km slower than goal pace, warm-ups included.", "endurance": "Your longest run in 4 weeks is 21 km."}}
    answer["now"] = hooked
    rows = {r["key"]: r["hook"] for r in get("confidence", tam)["teaser"]["locked"]}
    check("a locked row says what is theirs, or else what it covers", rows == {**hooked["hooks"], "actions": "The other changes worth making, in order."}, rows)
    os.environ["DAASH_PRO_TRIAL_DAYS"] = "14"
    check("and they go to nobody any other way", "hooks" not in get("confidence", pat) and "hooks" not in get("v1/confidence", pat, NATIVE)
          and "hooks" not in get("confidence?summary=1", tam))
    os.environ["DAASH_PRO_TRIAL_DAYS"] = "0"
    bare = {**full, "goal": None, "gap": None, "actions": [], "trend": None, "factors": []}
    tease = pro.confidence_teaser(bare)
    check("no goal, no gap and no history: still no error, and the hook is about going faster", tease["gap_line"] is None
          and tease["hook"] == "See what would make your next race faster.", tease)

    said = lambda **more: pro.today_line({"state": "ok", "score": 66, "score_said": "66", "race": {"phrase": "Riverside Marathon"}, **more})  # noqa: E731
    goal = {"goal": {"said": "3:30"}}
    check("Today's line about Pro is about their own goal, and there is none without a score",
          said(**goal, gap={"seconds": 780, "said": "13 minutes"}) == {"title": "You're 13 min off 3:30.", "line": "Pro shows how to close it."}
          and said(**goal, gap={"seconds": -240, "said": "4 minutes"}) == {"title": "You're 4 min inside 3:30.", "line": "Pro shows what would make you faster."}
          and said() == {"title": "You're at 66 of 100 for Riverside Marathon.", "line": "Pro shows what would raise it."}
          and pro.today_line({"state": "no_goal"}) is None, said())

    # -- a subscriber whose watch connection stops ---------------------------------------------------
    now = int(time.time())
    base.SENT.clear()
    w_token, w_pid, wes = person("wes@trial.example", None)
    g_token, g_pid, _ = person("gil@trial.example", None)
    base.stripe(client, base.checkout("evt_wes", support.ref_for(w_pid), sub="sub_wes"))
    hosted.report_lapsed(w_token, source="test"), hosted.report_lapsed(g_token, source="test")
    answers = {"with": GarminAuthError("no")}

    class Session:
        def __init__(self, **_):
            pass

        def run(self, _fn):
            if answers["with"]:
                raise answers["with"]

    def checked(at: int) -> int:
        real, hosted.GarminSession = hosted.GarminSession, Session
        try:
            return hosted.broken_pro_pass(at)
        finally:
            hosted.GarminSession = real

    check("refused, for less than two days: nothing said", checked(now + 47 * 3600) == 0 and "broken" not in get("you", wes)["pro"])
    answers["with"] = TimeoutError("down")
    check("Garmin not answering isn't their sign-in failing", checked(now + 49 * 3600) == 0 and "broken" not in get("you", wes)["pro"])
    answers["with"] = GarminAuthError("no")
    check("still refused after 48 hours: told, and only the subscriber", checked(now + 49 * 3600) == 1 and get("you", wes)["pro"]["broken"] is True)
    check("on the native app too", get("pro", wes, NATIVE)["pro"]["broken"] is True)
    check("and counted once", checked(now + 55 * 3600) == 0)
    broke = posted("pro_connection_broken")
    check("pro_connection_broken under the opaque id, with the plan and nothing personal", len(broke) == 1 and broke[0]["distinct_id"] == support.ref_for(w_pid)
          and props(broke[0]) == {"plan": "monthly", "cohort": "none"}, broke)
    w_token, _, wes = person("wes@trial.example", None)
    check("signing in again clears it", "broken" not in get("you", wes)["pro"])
    hosted._LAPSE_REPORTED.clear()
    hosted.report_lapsed(w_token, source="test")
    answers["with"] = None
    check("one that works again by itself is never told of", checked(now + 99 * 3600) == 0 and (w_token, w_pid) not in store.broken_since(now + 99 * 3600)
          and len(posted("pro_connection_broken")) == 1)
    print()
    print(f"{len(base.failures)} check(s) failed" if base.failures else "all checks passed")
    return 1 if base.failures else 0


if __name__ == "__main__":
    sys.exit(main())
