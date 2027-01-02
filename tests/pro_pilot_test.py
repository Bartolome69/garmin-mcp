"""Daash Pro's app pilot (DAASH_PRO=pilot, Dec 28): who joins, what is locked, and that nobody else notices.

What has to hold:
- people join on opening the web app, only once they've got something out of Daash, only on a sign-in route that can be
  reached, and never more than the cap, however many open it at once;
- on Free, on every platform, Goal confidence is the score and the finish time: the reasons, the gap and what would
  close it never leave the server; and Coach has three messages a day;
- changing the plan is free, whichever way it is asked for, as are the chat connector's tools;
- the native apps have the same Free and teaser, and are told of nothing for sale;
- the offer is monthly or yearly, and every subscriber keeps access in every mode;
- switching DAASH_PRO off ends every lock and teaser at once; a failing check locks nobody out;
- testers can look at each state and nobody else can; events carry feature, route and cohort and nothing personal.

No model is called and nothing reaches Garmin or Stripe.

    .venv/bin/python tests/pro_pilot_test.py
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests import pro_test as base  # noqa: E402  (its environment, scripted model, demo Garmin and Stripe helpers)
from garmin_mcp import analytics, app as app_mod, goal_confidence, hosted, native, pro, store, support  # noqa: E402
from starlette.responses import JSONResponse  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

check, person, posted, send, chat = base.check, base.person, base.posted, base.send, base.chat
WEB, NATIVE = base.WEB, base.NATIVE
DAY = 86400
ROUTES = {"password": None, "official": "official", "intervals": "intervals", "suunto": "suunto", "polar": "polar"}

SCORED = {
    "state": "ok", "race": {"name": "City Marathon", "date_said": "18 Apr", "target": "3:10"}, "score": 82, "score_said": "82",
    "band": "on_track", "band_said": "On track", "headline": "Training supports your 3:10 goal for City Marathon.",
    "honest": "A readiness score, not a chance.", "estimate": {"said": "3:08", "range_said": "3:02-3:13"},
    "garmin": {"line": "Garmin's own prediction is 3:11."}, "gap": None,
    "factors": [{"key": "pace", "title": "Race pace", "tone": "good", "line": "Recent efforts convert to about 3:08.", "score": 86}],
    "next_step": "Run 32 km on Sunday.", "how": "How it works.", "set_target": None, "finish_only": False, "units": "km"}


def switch(**env: str | None) -> None:
    for name, value in env.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def used(person_id: str) -> None:
    """Has had a workout on their watch: the quickest way to be someone the pilot may ask."""
    with store._connect() as conn:
        conn.execute("INSERT OR IGNORE INTO watch_sends (person, first_at) VALUES (?, ?)", (person_id, int(time.time()) - DAY))


def joined(person_id: str) -> bool:
    return store.pro_pilot(support.ref_for(person_id)) is not None


def props(event: dict) -> dict:
    return {k: v for k, v in event["properties"].items() if not k.startswith("$")}


def main() -> int:
    client = TestClient(hosted.build_app(), base_url="http://localhost")

    def get(path: str, who: dict, extra: dict | None = None):
        return client.get(f"/app/api/{path}", headers={**who, **(extra or WEB)})

    def post(path: str, who: dict, body: dict, extra: dict | None = None):
        return client.post(f"/app/api/{path}", headers={**who, **(extra or WEB)}, json=body)

    async def scored(_today, **_kw):
        return json.loads(json.dumps(SCORED))

    goal_confidence.payload = scored
    ran: list[str] = []

    async def edit(day, *_):
        ran.append(day)
        return {"message": "Done.", "date": day}

    app_mod.move = edit  # what a change would do is tested elsewhere: here, only whether it is reached
    app_mod._EDITS.update({k: edit for k in app_mod._EDITS})

    async def not100(day, *_):
        ran.append(day)
        return {"message": "Done.", "watch_said": ""}

    async def built(_body):
        ran.append("build")
        return {"state": "sending"}

    async def op(_body, _today):
        ran.append("op")
        return {"synced": False}, 200

    async def gone(_body):
        ran.append("remove")
        return {"removed": 1, "message": "Removed."}

    app_mod.not_100_apply, app_mod.build_send, native.watch_op, app_mod.remove_running_plan = not100, built, op, gone
    switch(DAASH_PRO=None)

    # -- off, the default -------------------------------------------------------------------------
    _, a_person, ann = person("ann@example.com")
    used(a_person)
    check("off: nobody joins and no screen has a pro object",
          not any("pro" in get(p, ann).json() for p in ("today", "plan", "you", "confidence")) and not joined(a_person))
    switch(DAASH_PRO="on")
    mine = get("today", ann).json().get("pro") or {}
    check("on: everyone has the offer, and nobody joins the pilot", mine.get("status") == "free" and not joined(a_person), mine)
    check("Goal confidence is split and the plan still changes", get("confidence", ann).json().get("locked") is True
          and post("session/2027-01-05/move", ann, {"to": "2027-01-06"}).status_code == 200)
    check("closing Today's teaser is remembered without a place in the pilot", mine["teaser"] is True
          and post("pro/teaser", ann, {}).status_code == 200 and get("today", ann).json()["pro"]["teaser"] is False)

    # -- joining ----------------------------------------------------------------------------------
    switch(DAASH_PRO="pilot")
    base.SENT.clear()
    mine = get("today", ann).json().get("pro") or {}
    check("a workout already on their watch: joins on opening Today", joined(a_person) and mine.get("status") == "free", mine)
    check("with what Pro adds, three messages and Today's teaser", mine["gates"] == ["confidence", "coach", "progress"]
          and mine["left"] == 3 and mine["free"] == 3 and mine["teaser"] is True, mine)
    check("monthly or yearly", mine["links"]["yearly"].startswith("https://buy.stripe.com/test_yearly?")
          and mine["links"]["monthly"].startswith("https://buy.stripe.com/test_monthly?"), mine)
    get("plan", ann), get("you", ann)
    sent = posted("pro_pilot_enrolled")
    check("pro_pilot_enrolled once, under the opaque id, with route, cohort and why", len(sent) == 1
          and sent[0]["distinct_id"] == support.ref_for(a_person)
          and props(sent[0]) == {"route": "official", "cohort": "pilot", "reason": "watch_send"}, sent)

    b_token, b_person, ben = person("ben@example.com")
    get("today", ben), get("plan", ben), chat(client, ben)
    check("a brand-new person doesn't join", not joined(b_person) and "pro" not in get("today", ben).json())
    base.earlier_messages(b_person, 1, days_ago=0)
    get("today", ben)
    check("nor on the day they connected, whatever they did that day", not joined(b_person))
    check("and nothing is locked for them", "locked" not in get("confidence", ben).json()
          and post("session/2027-01-05/skip", ben, {}).status_code == 200)
    now = int(time.time())
    with store._connect() as conn:
        conn.execute("UPDATE people_ever SET first_at = ? WHERE person = ?", (now - 3 * DAY, b_person))
    get("you", ben)
    check("connected on one day, Coach on another: joins", joined(b_person))

    c_token, c_person, _ = person("cat@example.com")
    with store._connect() as conn:
        conn.execute("UPDATE people_ever SET first_at = ? WHERE person = ?", (now - 20 * DAY, c_person))
    check("connected long ago and never used since is not two days", store.got_value(c_token, c_person) is None)
    store.count_usage(c_person, tool_calls=2, now=now - 8 * DAY)
    check("an assistant's tools used in a later week is", store.got_value(c_token, c_person) == "two_days")
    d_token, d_person, _ = person("dan@example.com")

    def renewed(at: int) -> None:
        with store._connect() as conn:
            conn.execute("INSERT INTO oauth_retired (token_hash, client_id, subject, person, reason, retired_at) "
                         "VALUES (?, 'daash-app', ?, ?, 'rotated', ?)", (f"h{at}", d_token, d_person, at))

    renewed(now + 5 * 3600)
    check("the app used twice in one day is not", store.got_value(d_token, d_person) is None)
    renewed(now + 2 * DAY)
    check("the app used on two days is", store.got_value(d_token, d_person) == "two_days")

    # -- every sign-in route ------------------------------------------------------------------------
    people: dict[str, tuple] = {}
    for word, route in ROUTES.items():
        token, pid, who = person(f"{word}@routes.example", route)
        used(pid)
        people[word] = (token, pid, who)
        got = chat(client, who).get("pro") or {}
        want = ["coach", "progress"] if word in ("suunto", "polar") else ["confidence", "coach", "progress"]
        check(f"{word}: joins, and is offered only what works there", joined(pid) and got.get("source") == ("garmin" if route is None else word)
              and got.get("gates") == want, got)
    switch(DAASH_PRO_LINK_MONTHLY=None)
    check("with no way to pay, nobody is locked out", "locked" not in get("confidence", ann).json() and "pro" not in get("today", ann).json())
    switch(DAASH_PRO_LINK_MONTHLY="https://buy.stripe.com/test_monthly")

    # -- a route taken out is as it was before Pro ----------------------------------------------------
    switch(DAASH_PRO="on", DAASH_PRO_ROUTES="official,intervals,suunto,polar")
    _, e_person, eve = person("eve@example.com", None)
    bare = get("confidence", eve).json()
    check("on, a route taken out: Goal confidence whole", bare.get("factors") and not {"locked", "teaser", "pro"} & set(bare), bare)
    check("and no Pro on any screen", not any("pro" in get(p, eve).json() for p in ("today", "plan", "you", "chat", "pro") if get(p, eve).json().get("pro")))
    switch(DAASH_PRO="pilot", DAASH_PRO_ROUTES=None)

    # -- the locks, on the server ---------------------------------------------------------------------
    base.SENT.clear()
    shown = get("confidence", ann).json()
    text = json.dumps({k: v for k, v in shown.items() if k != "pro"})
    check("Goal confidence: the score, band and headline stay", shown["score"] == 82 and shown["band_said"] == "On track"
          and shown["headline"] and shown["locked"] is True, shown)
    check("so does the finish time, without what it's worked out from", shown["estimate"] == SCORED["estimate"], shown)
    check("the factors' findings, Garmin's prediction and next step never leave the server",
          not any(w in text for w in ("3:11", "32 km", "convert")) and shown["factors"] == [], text)
    check("only a heading and a line for what's behind it", [r["title"] for r in shown["teaser"]["locked"]] == ["Race pace"]
          and shown["teaser"]["hook"] == "See what would make your next race faster.", shown["teaser"])
    check("asking the native address from the web app is the same", get("v1/confidence", ann).json().get("locked") is True)
    phone = get("v1/confidence", ann, NATIVE).json()
    check("the native app has the same split, drawable by the app that is out now, and nothing for sale",
          phone["estimate"]["said"] == "3:08" and phone["factors"] == [] and isinstance(phone["how"], str)
          and phone["teaser"] == shown["teaser"] and not {"pro", "next_step", "garmin"} & set(phone) and "£" not in json.dumps(phone), phone)
    summary = get("confidence?summary=1", ann, {**WEB, "X-Daash-Ahead": "1"}).json()
    check("the cards' summary is the same Free part, and not a hit", summary["score"] == 82
          and "next_step" not in summary and len([e for e in posted("pro_paywall_hit")]) == 3, summary)
    hit = posted("pro_paywall_hit")[0]
    check("pro_paywall_hit names the feature, route and cohort, and carries nothing of the answer",
          props(hit) == {"platform": "web", "feature": "confidence", "trigger": "goal_confidence", "route": "official", "cohort": "pilot", "sold": True}, hit)

    async def sparse(_today, **_kw):
        return {**SCORED, "state": "insufficient", "score": None, "estimate": None}

    goal_confidence.payload = sparse
    check("with no score yet, what's missing is said and nothing is locked", "locked" not in get("confidence", ann).json()
          and get("confidence", ann).json().get("next_step"))

    # The rebuilt answer (Dec 29) has its reasons in many more places. Every made-up runner's, as the screens get it.
    answers = json.loads((Path(base.ROOT) / "tests" / "fixtures" / "confidence.json").read_text())
    told, judged = {}, {n: a for n, a in answers.items() if a["state"] == "ok"}
    for name, answer in judged.items():
        e, goal = answer.get("estimate") or {}, (answer.get("goal") or {}).get("said")
        secret = [e.get("from"), (answer.get("gap") or {}).get("line"), answer.get("past_line"),
                  (answer.get("trend") or {}).get("line"), (answer.get("change") or {}).get("line"), (answer.get("garmin") or {}).get("line"),
                  *(w for a in answer["actions"][1:] for w in (a["text"], a.get("why"))), *(f["line"] for f in answer["factors"])]
        left = json.dumps([pro.confidence_locked(answer), pro.confidence_summary(answer)], ensure_ascii=False)
        first = answer["actions"][0] if answer["actions"] else None
        if first and pro.confidence_teaser(answer)["first"] != {"text": first["text"], "why": first.get("why") or ""}:
            told[name] = ["the first thing that would help isn't given whole"]
        secret = [w for w in secret if not (first and w and w in json.dumps(first, ensure_ascii=False))]
        if found := [w for w in secret if w and w != goal and w in left]:
            told[name] = found
    check("and everyone with an estimate still has it", all(pro.confidence_locked(a)["estimate"]["said"] == a["estimate"]["said"]
                                                         for a in judged.values() if a.get("estimate")))
    check(f"the new answer: nothing behind the lock is in what {len(judged)} made-up runners get", len(judged) > 5 and not told, told)
    stretch = {**answers["marathon-330"], "headline": "Your 3:30 goal for London is a stretch from today's 3:41.", "added_later": "a new reason"}

    async def rebuilt(_today, **_kw):
        return dict(stretch)

    async def retargeted(_target, _today):
        return dict(stretch)

    goal_confidence.payload, real_target = rebuilt, goal_confidence.set_target
    goal_confidence.set_target = retargeted
    hits = len(posted("pro_paywall_hit"))
    for where, got in {"the screen": get("confidence", ann), "the native address": get("v1/confidence", ann),
                       "the cards": get("confidence?summary=1", ann), "saving a goal": post("confidence/target", ann, {"target": "3:30"}),
                       "saving one by the native address": post("v1/confidence/target", ann, {"target": "3:30"})}.items():
        check(f"the new answer: {where} says the score and not why", got.status_code == 200 and "stretch" not in got.text
              and "a new reason" not in got.text and got.json()["estimate"]["said"] and "gap" not in got.json() and got.json()["score"] == stretch["score"], (got.status_code, got.text[:300]))
    check("and saving a goal isn't meeting the lock again", len(posted("pro_paywall_hit")) == hits + 2)
    felt: list[str] = []

    async def feel(answer, _why, _today):
        felt.append(answer)
        return {"said": answer}

    real_feel, goal_confidence.save_feel = goal_confidence.save_feel, feel
    codes = [post(path, ann, {"answer": "too_fast"}).status_code for path in ("confidence/feel", "v1/confidence/feel")]
    goal_confidence.save_feel = real_feel
    check("they see the estimate, so they can say if it feels right", codes == [200, 200] and len(felt) == 2, codes)
    goal_confidence.payload, goal_confidence.set_target = scored, real_target

    ran.clear()
    changes = {
        "move": post("session/2027-01-05/move", ann, {"to": "2027-01-06"}),
        "easier": post("session/2027-01-05/easier", ann, {}),
        "skip": post("session/2027-01-05/skip", ann, {}),
        "not feeling 100%": post("not100/2027-01-05", ann, {"choice": "lighter"}),
        "a new plan in place of this one": post("build/send", ann, {"replace": True}),
        "taking a session off by the native address": post("v1/watch/ops", ann, {"kind": "remove", "session_id": "g12"}),
        "sending it to the watch again": post("session/2027-01-05/resend", ann, {}),
        "undoing a change": post("session/2027-01-05/undo", ann, {}),
        "a first or next plan": post("build/send", ann, {}),
        "a new workout from the builder": post("v1/watch/ops", ann, {"kind": "add", "session_id": "web-abc"}),
        "removing the plan": post("plan/remove", ann, {"confirm": "remove"}),
        "a move from the native app": post("v1/watch/ops", ann, {"kind": "remove", "session_id": "g12"}, NATIVE),
    }
    for what, r in changes.items():
        check(f"changing the plan is free: {what}", r.status_code == 200, (r.status_code, r.text[:200]))
    check("every one of those ran", len(ran) == len(changes), ran)
    log = post("strength/sync", ann, {"since": 0, "changes": []})
    check("still free: the strength log", log.status_code == 200 and log.json().get("workouts") == [], (log.status_code, log.text[:200]))
    check("the week and Today still read", get("plan", ann).status_code == 200 and get("today", ann).status_code == 200)
    outside = person("zoe@example.com")[2]
    check("someone outside the pilot: everything as before", "pro" not in get("today", outside).json()
          and "locked" not in get("confidence", outside).json()
          and post("session/2027-01-05/move", outside, {"to": "2027-01-06"}).status_code == 200)

    app_source = "".join((Path(base.ROOT) / "garmin_mcp" / f).read_text() for f in ("app.py", "native.py", "app/app.js"))
    check("nothing in the app gates a change to the plan", "plan_edit" not in app_source)

    # The gates live in the app's routes alone: the chat connector's modules never look at Pro.
    server = (Path(base.ROOT) / "garmin_mcp" / "server.py").read_text()
    check("the MCP tools know nothing of Pro", not re.search(r"import pro\b|\bpro\.\w", server))

    # -- Coach: three a day, from the day they joined ------------------------------------------------------
    _, f_person, fay = person("fay@example.com")
    base.earlier_messages(f_person, 25, days_ago=0)
    used(f_person)
    with store._connect() as conn:   # sent earlier today, before the pilot had them
        conn.execute("UPDATE chat_messages SET created_at = created_at - 5 WHERE person = ?", (f_person,))
    check("what they sent before joining doesn't count", chat(client, fay)["pro"]["left"] == 3)
    codes, lefts = [], []
    for i in range(4):
        codes.append(send(client, fay, f"m{i}").status_code)
        lefts.append(chat(client, fay)["allowance"]["left"])
    check("three go through and the fourth is refused", codes == [200, 200, 200, 402] and lefts == [2, 1, 0, 0], (codes, lefts))
    history = [m for m in chat(client, fay)["messages"] if m["role"] == "user"]
    check("every earlier message stays readable", len(history) == 28, len(history))
    newcomer = person("yan@example.com")[2]
    outsider = [send(client, newcomer, f"o{i}").status_code for i in range(5)]
    check("outside the pilot Coach is as before", outsider == [200] * 5 and "allowance" not in chat(client, newcomer), outsider)
    with store._connect() as conn:
        conn.execute("UPDATE chat_messages SET created_at = created_at - 86400 WHERE person = ?", (f_person,))
        conn.execute("UPDATE pro_pilot SET enrolled_at = enrolled_at - 86400 WHERE ref = ?", (support.ref_for(f_person),))
    check("the next day there are three again", chat(client, fay)["pro"]["left"] == 3 and send(client, fay, "a new day").status_code == 200)

    # -- the teaser ------------------------------------------------------------------------------------
    base.SENT.clear()
    check("closing Today's teaser", post("pro/teaser", ann, {}).status_code == 200 and get("today", ann).json()["pro"]["teaser"] is False)
    gone_ev = posted("pro_teaser_dismissed")
    check("counts pro_teaser_dismissed", gone_ev and props(gone_ev[-1]) == {"feature": "today", "route": "official", "cohort": "pilot"}, gone_ev)
    a_token = people and store.pro_pilot(support.ref_for(a_person))["teaser_dismissed_at"]
    with store._connect() as conn:
        conn.execute("UPDATE pro_pilot SET teaser_dismissed_at = ? WHERE ref = ?", (a_token - 7 * DAY + 60, support.ref_for(a_person)))
    check("still hidden on the seventh day", get("today", ann).json()["pro"]["teaser"] is False)
    with store._connect() as conn:
        conn.execute("UPDATE pro_pilot SET teaser_dismissed_at = ? WHERE ref = ?", (a_token - 7 * DAY - 60, support.ref_for(a_person)))
    check("back after seven", get("today", ann).json()["pro"]["teaser"] is True)

    # -- the apps from the stores ------------------------------------------------------------------------------
    for phone in ("ios", "android"):
        store_app = {**NATIVE, "X-Daash-Platform": phone}
        answers = {p: get(p, ben, store_app) for p in ("chat", "today", "plan", "you", "confidence", "v1/today", "v1/plan", "v1/you", "v1/confidence")}
        answers["a refused message"] = [send(client, ben, f"{phone}{i}", store_app) for i in range(4)][-1]
        sold = {p: w for p, r in answers.items() for w in ("4.99", "49 a year", "test_monthly", "test_yearly", "billing.stripe", "membership") if w in r.text}
        check(f"{phone}: the free version, with no price, plan or link in any answer", not sold and answers["a refused message"].status_code == 402
              and answers["chat"].json()["allowance"]["free"] is True and answers["confidence"].json()["locked"] is True, sold)

    # -- friends --------------------------------------------------------------------------------------------
    _, p_person, pip = person("pip@example.com")
    used(p_person)
    real_friends, analytics._friends = analytics._friends, lambda: frozenset({p_person})
    base.SENT.clear()
    for word in ("pilot", "on"):
        switch(DAASH_PRO=word)
        for headers in (WEB, NATIVE):
            said = chat(client, pip, headers)
            check(f"{word}: a friend has no offer, no limit and nothing locked", not {"pro", "allowance"} & set(said)
                  and "locked" not in get("confidence" if headers is WEB else "v1/confidence", pip, headers).json()
                  and not any("pro" in get(p, pip, headers).json() for p in ("today", "plan", "you")), said)
        check("and a fourth message", [send(client, pip, f"{word}{i}").status_code for i in range(5)] == [200] * 5)
    post("event", pip, {"name": "pro_paywall_viewed", "properties": {"feature": "you"}})
    check("a friend takes no place, and sends none of the pilot's events", not joined(p_person)
          and not [e for e in base.SENT if "paywall" in e["event"] or "limit" in e["event"] or e["event"].startswith("pro_")], base.SENT)
    analytics._friends = real_friends
    switch(DAASH_PRO="pilot")

    # -- the app's events --------------------------------------------------------------------------------
    base.SENT.clear()
    for feature in pro.FEATURES:
        post("event", ann, {"name": "pro_paywall_viewed", "properties": {"feature": feature, "cohort": "none", "route": "x", "text": "hello"}})
    seen = posted("pro_paywall_viewed")
    check("pro_paywall_viewed for each feature, the route and cohort being the server's own",
          sorted(props(e)["feature"] for e in seen) == sorted(pro.FEATURES)
          and all(set(props(e)) == {"feature", "trigger", "platform", "route", "cohort"} and props(e)["cohort"] == "pilot" and props(e)["route"] == "official"
                  for e in seen), seen)
    check("each with its own paywall", {props(e)["feature"]: props(e)["trigger"] for e in seen}
          == {"coach": "coach_limit", "confidence": "goal_confidence", "you": "you_screen", "today": "today_card", **{p: p for p in pro.PROGRESS}})
    post("event", ann, {"name": "pro_paywall_viewed", "properties": {"feature": "you"}}, {**WEB, "X-Daash-Home": "1"})
    check("a browser tab is web, the home screen's app is pwa", [props(e)["platform"] for e in posted("pro_paywall_viewed")[-2:]] == ["web", "pwa"])
    for headers in (NATIVE, {**NATIVE, "X-Daash-Platform": "android"}):
        for name in ("pro_paywall_viewed", "paywall_cta_clicked", "goal_confidence_locked_viewed"):
            post("event", ann, {"name": name, "properties": {"feature": "confidence", "plan": "monthly"}}, headers)
    check("a paywall is never counted from a native app", len(base.SENT) == len(pro.FEATURES) + 1, base.SENT)
    post("event", ann, {"name": "goal_confidence_locked_viewed", "properties": {"feature": "confidence"}})
    check("goal_confidence_locked_viewed", props(posted("goal_confidence_locked_viewed")[-1])["trigger"] == "goal_confidence")
    check("an unknown feature is refused", post("event", ann, {"name": "pro_paywall_viewed", "properties": {"feature": "crew"}}).status_code == 400)
    post("event", outside, {"name": "pro_paywall_viewed", "properties": {"feature": "you"}})
    check("someone outside the pilot sends none", len(posted("pro_paywall_viewed")) == len(pro.FEATURES) + 1)

    # -- paying, cancelling ---------------------------------------------------------------------------------
    base.SENT.clear()
    ref = support.ref_for(a_person)
    tap = {"feature": "confidence", "trigger": "goal_confidence", "platform": "web", "plan": "monthly", "route": "official", "cohort": "pilot"}
    post("event", ann, {"name": "paywall_cta_clicked", "properties": {"feature": "confidence", "plan": "monthly"}})
    check("a tap on the button is paywall_cta_clicked and pro_checkout_started, alike", [props(e) for e in base.SENT] == [tap, tap]
          and {e["event"] for e in base.SENT} == {"paywall_cta_clicked", "pro_checkout_started"}, base.SENT)
    post("event", ann, {"name": "pro_checkout_started", "properties": {"feature": "confidence", "plan": "monthly"}})
    check("a page from before it still counts its checkout", len(posted("pro_checkout_started")) == 2 and len(posted("paywall_cta_clicked")) == 1)
    r = base.stripe(client, base.checkout("evt_pilot", ref, sub="sub_pilot", created=now - 60))
    check("the webhook gives them Pro", r.json().get("outcome") == "pro", r.text)
    paid = props(posted("pro_subscribed")[-1])
    check("pro_subscribed says pilot, and which paywall it came from", paid.get("cohort") == "pilot" and paid.get("trigger") == "goal_confidence", paid)
    steps = ("paywall_cta_clicked", "pro_checkout_started", "pro_subscribed")
    check("every step is the same person", all(posted(n)[0]["distinct_id"] == analytics.distinct_id(a_person) for n in steps))
    mine = get("today", ann).json()["pro"]
    check("the day it renews is there", mine["state"] == "active" and mine["until"], mine)
    check("everything opens: no gates, no teaser", mine["status"] == "pro" and mine["gates"] == [] and mine["teaser"] is False, mine)
    check("Goal confidence is whole, on the native app too", get("confidence", ann).json().get("factors")
          and get("v1/confidence", ann, NATIVE).json().get("factors"))
    event = base.sub_event("evt_ends", "sub_pilot", "active", created=now - 50, period_end=now + 20 * DAY)
    event["data"]["object"]["cancel_at_period_end"] = True
    event["data"]["previous_attributes"] = {"cancel_at_period_end": False}
    base.stripe(client, event)
    changed = posted("pro_status_changed")
    check("cancelling ahead of the month's end is counted then", changed
          and props(changed[-1]) == {"status": "cancel_scheduled", "plan": "monthly", "cohort": "pilot"}, changed)
    mine = get("today", ann).json()["pro"]
    check("and they keep Pro until it ends", mine["status"] == "pro" and mine["state"] == "cancelled" and mine["until"], mine)

    check("subscription_cancelled says it too", props(posted("subscription_cancelled")[-1]) == {"plan": "monthly", "trigger": "goal_confidence",
          "days_since_start": 0, "reason": "asked", "cohort": "pilot"}, posted("subscription_cancelled"))

    _, g_person, gus = person("gus@example.com")
    used(g_person)
    base.stripe(client, base.checkout("evt_year", support.ref_for(g_person), plan_meta="pro_yearly", sub="sub_year"))
    mine = get("you", gus).json().get("pro") or {}
    check("a yearly subscriber keeps yearly and takes no place in the pilot", mine.get("status") == "pro"
          and mine.get("plan") == "yearly" and not joined(g_person), mine)
    stray = [e for e in base.SENT if e["event"].startswith("pro_") and any(
        w in json.dumps(e) for w in ("@example", "sub_", "cus_", "m0", "City Marathon", "3:10", "buy.stripe"))]
    check("no pro_ event has an address, a Stripe id, a race or a message in it", not stray, stray)

    # -- a failing check ---------------------------------------------------------------------------------------
    real = store.pro_pilot

    def broken(_ref):
        raise RuntimeError("database is locked")

    store.pro_pilot = broken
    try:
        check("a failed check locks nobody out", "locked" not in get("confidence", ben).json()
              and post("session/2027-01-05/move", ben, {"to": "2027-01-06"}).status_code == 200
              and send(client, fay, "while it fails").status_code == 200 and get("today", ben).status_code == 200)
    finally:
        store.pro_pilot = real

    # -- the cap, with everyone at once ---------------------------------------------------------------------------
    taken = store.pro_pilot_size()
    switch(DAASH_PRO_PILOT_CAP=str(taken + 5))
    crowd = [person(f"crowd{i}@example.com") for i in range(24)]
    for _, pid, _ in crowd:
        used(pid)
    start = threading.Barrier(len(crowd))

    def open_app(token: str, pid: str) -> None:
        start.wait()
        pro.opened(token, pid)

    threads = [threading.Thread(target=open_app, args=(t, pid)) for t, pid, _ in crowd]
    [t.start() for t in threads], [t.join() for t in threads]
    check("24 people at once for 5 places: exactly 5 join", store.pro_pilot_size() == taken + 5, store.pro_pilot_size() - taken)
    late = next(who for _, pid, who in crowd if not joined(pid))
    check("the rest see nothing of it", "pro" not in get("today", late).json())
    check("those already in stay in", get("today", ben).json()["pro"]["status"] == "free")
    switch(DAASH_PRO_PILOT_CAP=None)
    check("200 places unless said otherwise", pro.pilot_cap() == 200)

    # -- testers ---------------------------------------------------------------------------------------------------
    _, t_person, tia = person("tia@example.com")
    base.earlier_messages(t_person, 12)
    switch(DAASH_PRO="test", DAASH_PRO_TESTERS=analytics.distinct_id(t_person))
    base.SENT.clear()
    mine = get("today", tia).json().get("pro") or {}
    check("test: a tester sees the pilot with no wait, and takes no place", mine.get("status") == "free" and mine.get("preview") == "real"
          and mine["left"] == 3 and not joined(t_person), mine)
    check("test: people in the pilot see none of it", "pro" not in get("today", ben).json() and "locked" not in get("confidence", ben).json())
    check("test: nobody else can switch states", post("pro/preview", ben, {"state": "pro"}).status_code == 404
          and store.pro_preview(support.ref_for(b_person)) is None)
    check("an unknown state is refused", post("pro/preview", tia, {"state": "vip"}).status_code == 404)
    limit = post("pro/preview", tia, {"state": "limit"}).json()["pro"]
    check("limit: Coach's card without sending anything", limit["left"] == 0 and send(client, tia).status_code == 402, limit)
    check("pro: everything open", post("pro/preview", tia, {"state": "pro"}).json()["pro"]["status"] == "pro"
          and get("confidence", tia).json().get("estimate") and send(client, tia).status_code == 200)
    shown = {state: post("pro/preview", tia, {"state": state}).json()["pro"] for state in ("near", "cancelled", "past_due")}
    check("cancelled and a failed payment, each as Pro", all(p["status"] == "pro" and p["until"] for p in shown.values())
          and [p["state"] for p in shown.values()] == ["active", "cancelled", "past_due"], shown)
    post("pro/preview", tia, {"state": "near"})
    check("a day nearly used up", chat(client, tia)["allowance"]["used"] == 28)
    shown = {state: post("pro/preview", tia, {"state": state}).json()["pro"] for state in ("trial_start", "trial", "trial_ending", "trial_ended")}
    cards = {state: (p["trial"]["card"] or {}).get("kind") for state, p in shown.items()}
    check("each part of a trial, with its card and everything open until it ends", [p["status"] for p in shown.values()] == ["trial"] * 3 + ["free"]
          and cards == {"trial_start": "started", "trial": None, "trial_ending": "ending", "trial_ended": "ended"}
          and shown["trial"]["trial"]["chip"] == "Pro trial · 9 days left", shown)
    check("the state from before, an account that can't get Pro, is gone", post("pro/preview", tia, {"state": "unoffered"}).status_code == 404)
    check("and looking at one writes no trial", store.pro_trial(support.ref_for(t_person)) is None)
    post("pro/teaser", tia, {})
    time.sleep(1.1)  # messages are counted by the second
    fresh = post("pro/preview", tia, {"state": "free"}).json()["pro"]
    check("free: messages and the teaser start again", fresh["left"] == 3 and fresh["teaser"] is True
          and get("confidence", tia).json().get("locked") is True, fresh)
    base.stripe(client, base.checkout("evt_tester", support.ref_for(t_person), sub="sub_tester"))
    mine = get("you", tia).json()["pro"]
    check("paying with a test card shows the real subscription", mine["preview"] == "real" and mine["status"] == "pro", mine)
    cohorts = {props(e).get("cohort") for e in base.SENT if e["event"].startswith("pro_")}
    check("every event a tester makes says tester", cohorts == {"tester"}, cohorts)
    switch(DAASH_PRO_LINK_MONTHLY=None)
    check("a tester with no link set is told which setting is missing", get("you", tia).json()["pro"]["unsellable"] == "link")
    switch(DAASH_PRO_LINK_MONTHLY="https://buy.stripe.com/test_monthly", DAASH_PRO_TESTERS=None)

    # -- switched off ------------------------------------------------------------------------------------------------
    switch(DAASH_PRO="pilot")
    check("(ben is locked before the switch)", get("confidence", ben).json().get("locked") is True)
    base.SENT.clear()
    for off in ("off", None):
        switch(DAASH_PRO=off)
        check(f"DAASH_PRO={off or 'unset'}: every lock and teaser is gone", "locked" not in get("confidence", ben).json()
              and not any("pro" in get(p, ben).json() for p in ("today", "plan", "you"))
              and post("session/2027-01-05/move", ben, {"to": "2027-01-06"}).status_code == 200
              and send(client, fay, "after").status_code == 200)
        mine = get("you", ann).json().get("pro") or {}
        check("a subscriber keeps Pro and Manage subscription", mine.get("status") == "pro" and mine.get("portal"), mine)
    check("and no pro_ event is sent", not [e for e in base.SENT if e["event"].startswith("pro_")])

    # -- the account's end ---------------------------------------------------------------------------------------------
    store.forget_usage(b_token, b_person)
    check("deleting the account deletes their place", not joined(b_person))

    print()
    print(f"{len(base.failures)} check(s) failed" if base.failures else "all checks passed")
    return 1 if base.failures else 0


if __name__ == "__main__":
    sys.exit(main())
