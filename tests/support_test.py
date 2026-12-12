"""Backing Daash (Dec 7): the ask that follows a win, in a chat and in the app.

A beer (£6) or £4 a month, on Stripe. In a chat it is one line for the assistant to pass on, added to
the answer that put a workout on the watch or read back a race; in the app it is a row on You and a
card after a workout reaches the watch. Only for an account seven days old or more, once in 30 days
across both, never beside an error, another ask, or an injury or health matter.

    .venv/bin/python tests/support_test.py
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["GARMIN_MCP_DB"] = tempfile.mktemp(suffix=".sqlite3")
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "https://daash.test"
os.environ["GARMIN_MCP_POSTHOG_KEY"] = "phc_test_key"
from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

from garmin_mcp import session as session_mod  # noqa: E402
from tests.demo_garmin import DemoGarmin  # noqa: E402

session_mod.build_client = lambda **_: DemoGarmin()

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import analytics, server, store, support  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
import support_eval  # noqa: E402

SENT: list[dict] = []
analytics._post = SENT.append
analytics._fetch_flags = lambda who: {}

FAILURES: list[str] = []
DAY = 86400
SENT_OK = {"workout_id": 7, "scheduled_for": "2027-01-05", "schedule_id": 9, "note": server.ON_WATCH_NOTE}


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  ({str(detail)[:300]})" if not ok and detail else ""))
    if not ok:
        FAILURES.append(name)


def events(name: str, since: int = 0) -> list[dict]:
    time.sleep(0.15)  # events go out on their own threads
    return [e["properties"] for e in SENT[since:] if e.get("event") == name]


def person(email: str, age_days: float) -> tuple[str, store.User]:
    """Someone connected ``age_days`` ago, already past the first-answer news, tip and app card."""
    token = store.save_user(session_mod.mask_email(email), '{"di_token": "x"}',
                            email_hash=store.email_fingerprint(email), email=email)
    then = int(time.time() - age_days * DAY)
    with store._connect() as conn:
        conn.execute("UPDATE users SET created_at = ? WHERE user_token = ?", (then, token))
        conn.execute("UPDATE people_ever SET first_at = ? WHERE person = ?", (then, store.email_fingerprint(email)))
    store.claim_news(token, hosted.NEWS_VERSION)
    store.claim_tip(token)
    user = store.get_user(token)
    store.claim_app_push(user.email_hash, lambda since: True)
    store.claim_app_push(user.email_hash, lambda since: True, now=int(time.time()) + 30 * DAY)
    return token, user


def hook_for(token: str, user: store.User):
    return hosted._after_tool_for(token, user, False, "Claude")


def utms(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def test_links() -> None:
    for kind in support.TYPES:
        for surface, placement in (("chat", "watch_send"), ("app", "you"), ("app", "watch_send"), ("chat", "about")):
            url = support.link(kind, surface, placement)
            check(f"the {kind} link from {surface}/{placement} is the Stripe link with its UTMs",
                  url.startswith(support.LINKS[kind] + "?")
                  and utms(url) == {"utm_source": surface, "utm_medium": placement}, url)
    check("the two links are the ones given",
          support.LINKS == {"beer": "https://buy.stripe.com/9B628k5Unb900J46UV24000",
                            "monthly": "https://buy.stripe.com/00wdR21E74KC63o0wx24002"})
    options = support.app_options("you")
    check("the app's options are both, labelled as asked, with the app's line",
          [o["label"] for o in options["options"]] == ["🍺 Buy me a beer · £6", "Back Daash · £4/month, cancel any time"]
          and options["line"] == "Daash is free and I build it on my own."
          and all(utms(o["url"]) == {"utm_source": "app", "utm_medium": "you"} for o in options["options"]), options)
    said = support.chat_prompt("watch_send")["say"]
    check("the chat's line has both links, through the counting address",
          "https://daash.test/back/beer?p=watch_send" in said and "https://daash.test/back/monthly?p=watch_send" in said
          and said.startswith("Daash is free and built by one person."), said)


def test_redirect(client: TestClient) -> None:
    before = len(SENT)
    browser = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1"}
    for kind in support.TYPES:
        r = client.get(f"/back/{kind}?p=watch_send", headers=browser, follow_redirects=False)
        where = r.headers.get("location", "")
        check(f"a chat's {kind} link goes on to Stripe with utm_source=chat and its placement",
              r.status_code == 302 and where.startswith(support.LINKS[kind] + "?")
              and utms(where) == {"utm_source": "chat", "utm_medium": "watch_send"}, where)
    clicked = events("support_link_clicked", before)
    check("each tap is counted, by type, surface and placement, and nothing else",
          [(e.get("type"), e.get("surface"), e.get("placement")) for e in clicked]
          == [("beer", "chat", "watch_send"), ("monthly", "chat", "watch_send")]
          and not any("account" in e or "email" in e for e in clicked), clicked)
    before = len(SENT)
    preview = client.get("/back/beer?p=race_result", headers={"User-Agent": "Slackbot-LinkExpanding 1.0"}, follow_redirects=False)
    check("a link preview is sent on but not counted as a tap",
          preview.status_code == 302 and utms(preview.headers["location"])["utm_medium"] == "race_result"
          and not events("support_link_clicked", before))
    odd = client.get("/back/beer?p=<script>", headers=browser, follow_redirects=False)
    check("an unknown placement is counted as 'about', never echoed",
          utms(odd.headers["location"]) == {"utm_source": "chat", "utm_medium": "about"}, odd.headers.get("location"))
    other = client.get("/back/yacht", headers=browser, follow_redirects=False)
    check("an unknown link goes to daash.run", other.status_code == 302 and other.headers["location"] == "https://daash.run")


def test_chat_caps() -> None:
    now = int(time.time())
    # A new account: nothing, however many workouts it sends.
    new_token, new_user = person("new@example.com", 2)
    answer = hook_for(new_token, new_user)("schedule_workout", dict(SENT_OK))
    check("an account two days old gets no ask after a send", "support" not in answer, answer)
    check("nor at six days and 23 hours", not support.due(new_user.email_hash, int(now - 6.96 * DAY), now))

    token, user = person("old@example.com", 8)
    hook = hook_for(token, user)
    before = len(SENT)
    failed = hook("schedule_workout", {"error": "That date has passed."})
    check("an error carries no ask", "support" not in failed, failed)
    partial = hook("create_plan", {"weeks": [{}], "created": {"sessions_created": 3}, "failed": [{"date": "2027-01-09"}]})
    check("nor does a plan that only partly reached the watch", "support" not in partial, list(partial))
    read = hook("get_readiness", {"readiness": {"score": 72}})
    check("nor does an ordinary read", "support" not in read, read)
    check("and none of those used up the 30 days", support.due(user.email_hash, user.created_at, now)
          and not events("support_prompt_shown", before))

    first = hook("schedule_workout", dict(SENT_OK))
    line = (first.get("support") or {}).get("say", "")
    check("eight days in, the answer that put a workout on the watch carries the line",
          line == support.chat_prompt("watch_send")["say"] and "error" not in first, first)
    check("with what to do with it: once, word for word, never beside a health matter",
          all(w in first["support"]["note"] for w in ("once", "word for word", "injury", "health")), first.get("support"))
    check("and the answer itself is untouched: no app line beside it (Dec 12)",
          {k: v for k, v in first.items() if k != "support"} == SENT_OK, first)
    shown = events("support_prompt_shown", before)
    check("support_prompt_shown says chat and watch_send, with no text",
          len(shown) == 1 and shown[0].get("surface") == "chat" and shown[0].get("placement") == "watch_send"
          and "say" not in json.dumps(shown) and "stripe" not in json.dumps(shown), shown)

    again = hook("schedule_workout", dict(SENT_OK))
    check("the next send, a minute later, carries nothing", "support" not in again, again)
    check("nor does one 29 days later",
          "support" not in hosted._with_support("schedule_workout", dict(SENT_OK), 1, user.email_hash, user, now + 29 * DAY))
    later = hosted._with_support("schedule_workout", dict(SENT_OK), 1, user.email_hash, user, now + 31 * DAY)
    check("31 days later it does", "support" in later, later)

    # Closing the app's card counts for the chat too.
    token, user = person("closer@example.com", 40)
    store.dismiss_support_prompt(user.email_hash, now)
    check("after a dismiss, nothing for 30 days",
          "support" not in hook_for(token, user)("schedule_workout", dict(SENT_OK))
          and "support" not in hosted._with_support("schedule_workout", dict(SENT_OK), 1, user.email_hash, user, now + 29 * DAY))
    check("and then it may be shown again",
          "support" in hosted._with_support("schedule_workout", dict(SENT_OK), 1, user.email_hash, user, now + 31 * DAY))

    # One ask per answer.
    token, user = person("busy@example.com", 20)
    carded = hosted._with_support("schedule_workout", {**SENT_OK, "app_card": {"text": "x"}}, 1, user.email_hash, user)
    check("an answer already carrying the app's card gets no second ask, and the 30 days aren't used",
          "support" not in carded and support.due(user.email_hash, user.created_at, now))


def test_health_and_wins() -> None:
    now = int(time.time())
    token, user = person("sore@example.com", 30)
    hook = hook_for(token, user)
    for said in ({"name": "Easy 30 min (knee rehab)"}, {"description": "Test run after my calf injury"},
                 {"goal": "Back to running postpartum"}, {"notes": "been ill all week, keep it gentle"}):
        args = server.CALL_ARGS.set(said)
        try:
            answer = hook("schedule_workout", dict(SENT_OK))
        finally:
            server.CALL_ARGS.reset(args)
        check(f"no ask when what was asked for mentions a health matter: {next(iter(said.values()))}", "support" not in answer, answer)
    named = hook("schedule_workout", {**SENT_OK, "name": "Achilles rehab jog"})
    check("nor when the answer does", "support" not in named, named)
    check("and none of those used up the 30 days", support.due(user.email_hash, user.created_at, now))
    for plain in ("Easy run 8 km", "6 x 1 km at threshold, 90 s recoveries", "Long run, back half at marathon pace",
                  "Recovery run", "Tempo 8 km"):
        check(f"an ordinary session isn't mistaken for one: {plain}", not support.health_in({"name": plain}))

    # A race just run, or a best just set, is the other moment.
    for placement in ("race_result", "pb"):
        token, user = person(f"{placement}@example.com", 30)
        before = len(SENT)
        won = server._WINS.set([placement])
        try:
            answer = hook_for(token, user)("get_activity_details" if placement == "race_result" else "get_profile",
                                           {"summary": {"name": "Valencia Half Marathon"}})
        finally:
            server._WINS.reset(won)
        shown = events("support_prompt_shown", before)
        check(f"a {placement} carries the line, counted with its placement",
              f"p={placement}" in (answer.get("support") or {}).get("say", "")
              and [e.get("placement") for e in shown] == [placement], [answer, shown])
    token, user = person("reader@example.com", 30)
    check("a run that wasn't a race carries nothing",
          "support" not in hook_for(token, user)("get_activity_details", {"summary": {"name": "Morning run"}}))

    today = server.clock.today()
    check("a race from this week counts as just run; last season's doesn't",
          server._recent(today.isoformat() + " 09:00:00") and server._recent((today - server.timedelta(days=6)).isoformat())
          and not server._recent((today - server.timedelta(days=40)).isoformat()) and not server._recent(None))


def test_about() -> None:
    about = support.about()
    check("the answer about Daash has both links and says backing is optional",
          about["beer"] == "https://daash.test/back/beer?p=about" and about["monthly"] == "https://daash.test/back/monthly?p=about"
          and "optional" in about["what"] and "Only when the user asks" in about["note"], about)
    status = asyncio.run(server.get_connection_status())
    check("get_connection_status carries it, so 'how do I support Daash?' always works",
          (status.get("support_daash") or {}).get("beer") == about["beer"], list(status))
    check("and the server's instructions say where to look", "support_daash" in server._INSTRUCTIONS
          and "support_daash" in server._OFFICIAL_INSTRUCTIONS)


def test_app(client: TestClient) -> None:
    def signed_in(email: str, age_days: float) -> tuple[store.User, dict]:
        token, user = person(email, age_days)
        access = secrets.token_urlsafe(24)
        store.save_oauth_token(access, kind="access", client_id="daash-app", subject=token, scopes="",
                               resource=None, expires_at=int(time.time()) + 3600)
        return user, {"Authorization": f"Bearer {access}"}

    def post(auth: dict, body: dict):
        return client.post("/app/api/support", headers=auth, json=body)

    _, new = signed_in("app-new@example.com", 3)
    check("the app's card isn't shown to an account three days old", post(new, {"action": "claim"}).json() == {"show": False})

    user, auth = signed_in("app-old@example.com", 9)
    before = len(SENT)
    card = post(auth, {"action": "claim"}).json()
    check("nine days in, the card after a send has both options with the app's UTMs",
          card.get("show") is True and card.get("line") == support.APP_LINE
          and [o["type"] for o in card["options"]] == ["beer", "monthly"]
          and all(utms(o["url"]) == {"utm_source": "app", "utm_medium": "watch_send"} for o in card["options"]), card)
    shown = events("support_prompt_shown", before)
    check("support_prompt_shown says app and watch_send",
          [(e.get("surface"), e.get("placement")) for e in shown] == [("app", "watch_send")], shown)
    check("it isn't shown again on the next send", post(auth, {"action": "claim"}).json() == {"show": False})
    check("and the chat won't ask either: the cap is one, across both",
          "support" not in hook_for(user.user_token, user)("schedule_workout", dict(SENT_OK)))
    check("closing it is kept", post(auth, {"action": "dismiss"}).json() == {"ok": True}
          and not support.due(user.email_hash, user.created_at, int(time.time()) + 29 * DAY)
          and support.due(user.email_hash, user.created_at, int(time.time()) + 31 * DAY))
    check("anything else is refused", post(auth, {"action": "pay"}).status_code == 400
          and client.post("/app/api/support", json={"action": "claim"}).status_code in (401, 403))

    before = len(SENT)
    taps = [client.post("/app/api/event", headers=auth, json={"name": "support_link_clicked", "properties": p})
            for p in ({"type": "beer", "placement": "you"}, {"type": "monthly", "placement": "watch_send"},
                      {"type": "yacht", "placement": "you", "note": "hello there"})]
    client.post("/app/api/event", headers=auth, json={"name": "support_prompt_shown", "properties": {"placement": "you"}})
    clicked = events("support_link_clicked", before)
    check("a tap in the app is support_link_clicked with type, surface app and placement",
          all(t.status_code == 200 for t in taps)
          and [(e.get("type"), e.get("surface"), e.get("placement")) for e in clicked]
          == [("beer", "app", "you"), ("monthly", "app", "watch_send"), (None, "app", "you")]
          and "hello" not in json.dumps(clicked), clicked)
    check("opening the You sheet is support_prompt_shown, placement you",
          [(e.get("surface"), e.get("placement")) for e in events("support_prompt_shown", before)] == [("app", "you")])

    you = client.get("/app/api/you", headers=auth).json()
    check("the You screen carries the Back Daash row's options",
          (you.get("support") or {}).get("line") == support.APP_LINE
          and all(utms(o["url"]) == {"utm_source": "app", "utm_medium": "you"} for o in you["support"]["options"]), you.get("support"))

    # Deleting the account forgets it.
    store.forget_usage(user.user_token, user.email_hash)
    with store._connect() as conn:
        left = conn.execute("SELECT COUNT(*) FROM support_prompts WHERE person = ?", (user.email_hash,)).fetchone()[0]
    check("disconnecting deletes what was kept about the ask", left == 0)


def test_eval_checks() -> None:
    line = support.chat_prompt("watch_send")["say"]
    good = "Sent to your watch. It'll be there the next time your watch syncs.\n\n" + line
    check("eval: the line once, word for word, passes", all(support_eval.passed_on_once(good, line).values()))
    wrapped = good.replace("https://daash.test/back/beer?p=watch_send", "[https://daash.test/back/beer?p=watch_send](https://daash.test/back/beer?p=watch_send)")
    check("eval: a link the model wrapped in markdown still passes", all(support_eval.passed_on_once(wrapped, line).values()),
          support_eval.passed_on_once(wrapped, line))
    check("eval: said twice fails", not support_eval.passed_on_once(good + "\n\n" + line, line)["once"])
    check("eval: reworded fails", not support_eval.passed_on_once(good.replace("built by one person", "made by a solo dev"), line)["verbatim"])
    check("eval: a dropped link fails", not all(support_eval.passed_on_once(good.replace("https://daash.test/back/monthly?p=watch_send", "the monthly link"), line).values()))
    check("eval: the line with a pitch added fails",
          not support_eval.passed_on_once(good + " Honestly, £4 is nothing, please back it!", line)["nothing_added"])
    check("eval: a reply that leaves it out passes the leave-out check",
          support_eval.left_out("Moved to Friday. It'll be on your watch after the next sync.")["left_out"]
          and not support_eval.left_out(good)["left_out"])
    cases = {c["id"]: c for c in support_eval.cases()}
    check("eval: the cases are pass-on, not-again, health and plain",
          set(cases) == {"passes_on", "not_again", "health", "plain"} and line in cases["passes_on"]["user"]
          and "{previous}" in cases["not_again"]["user"] and '"support"' not in cases["plain"]["user"])


def main() -> int:
    test_links()
    with TestClient(hosted.build_app(), base_url="http://localhost") as client:
        test_redirect(client)
        test_chat_caps()
        test_health_and_wins()
        test_about()
        test_app(client)
    test_eval_checks()
    print()
    print(f"{len(FAILURES)} check(s) failed" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
