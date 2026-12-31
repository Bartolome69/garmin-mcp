"""PostHog's feature flags (flags.py, Dec 30), and who wins between a Fly secret and a flag.

What has to hold:
- with no key, PostHog down, slow, refusing us or out of allowance, every flag is its fallback, at once;
- no request and no tool call ever asks PostHog anything: definitions come on a timer, answers are worked out here;
- DAASH_PRO off, test, pilot and on do what they did whatever the flag says; `flag` is the flag, per person;
- the flag never reaches a sign-in route DAASH_PRO_ROUTES leaves out, nor one whose note isn't set;
- WELCOME_HOLDOUT=flag takes its groups from the flag and nobody moves group afterwards; otherwise our own split;
- each answer that changes what someone gets is one $feature_flag_called under the id their other events use.

A stand-in PostHog runs on this machine, with the real SDK in front of it. Nothing leaves it.

    .venv/bin/python tests/flags_test.py
"""

from __future__ import annotations

import http.server
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"

from tests import pro_test as base  # noqa: E402  (its environment, scripted model and demo Garmin)
from garmin_mcp import analytics, flags, geo, goal_confidence, hosted, pro, store, support  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

check, person, posted, send = base.check, base.person, base.posted, base.send
WEB, NATIVE = base.WEB, base.NATIVE
KEY = "GARMIN_MCP_POSTHOG_FLAGS_KEY"
FRIENDS = 295544
SCORED = {"state": "ok", "race": {"name": "City Marathon"}, "score": 82, "headline": "Fine.", "estimate": {"said": "3:08"},
          "factors": [{"title": "Race pace"}]}


class Lines(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.said: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.said.append(record.getMessage())


class PostHog(http.server.BaseHTTPRequestHandler):
    """/flags/definitions as PostHog answers it, and a count of everything else it's asked."""
    definitions: dict = {}
    asked: list[str] = []
    status, delay = 200, 0.0

    def do_GET(self) -> None:
        PostHog.asked.append(f"{self.command} {self.path.split('?')[0]}")
        time.sleep(PostHog.delay)
        body = json.dumps(PostHog.definitions).encode()
        try:
            self.send_response(PostHog.status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass  # the test moved on

    do_POST = do_GET

    def log_message(self, *a) -> None:
        pass


def on_for(prop: str, *values, share: int = 100) -> dict:
    return {"properties": [{"key": prop, "type": "person", "operator": "exact", "value": list(values)}], "rollout_percentage": share}


def in_cohort(number: int) -> dict:
    return {"properties": [{"key": "id", "type": "cohort", "value": number}], "rollout_percentage": 100}


EVERYONE, NOBODY = {"properties": [], "rollout_percentage": 100}, {"properties": [], "rollout_percentage": 0}


def flag(key: str, *groups: dict, variants: dict | None = None, **more) -> dict:
    filters: dict = {"groups": list(groups)}
    if variants:
        filters["multivariate"] = {"variants": [{"key": k, "rollout_percentage": v} for k, v in variants.items()]}
    return {"id": 1, "key": key, "active": True, "version": 1, "filters": filters, **more}


def define(*found: dict) -> None:
    """PostHog now has these flags, and this process has just downloaded them."""
    PostHog.definitions = {"flags": list(found), "group_type_mapping": {}, "cohorts": {str(FRIENDS): {"type": "OR", "values": [
        {"type": "AND", "values": [{"key": "friend", "type": "person", "value": [True], "negation": False, "operator": "exact"}]}]}}}
    fresh()
    flags.wait(10)


def fresh() -> None:
    """As after a restart."""
    if flags._client is not None and flags._client.poller:
        flags._client.poller.stopped.set()
    flags._started, flags._client = False, None
    flags._tried.clear(), flags._answers.clear(), flags._exposed.clear(), flags._said.clear()


def switch(**env: str | None) -> None:
    for name, value in env.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def quick(name: str, ask, want, within: float = 0.25) -> None:
    began = time.monotonic()
    got = ask()
    took = time.monotonic() - began
    check(f"{name}: the fallback, at once", got == want and took < within, (got, round(took, 3)))


def both() -> tuple:
    return (flags.is_enabled("daash-pro", "abc"), flags.is_enabled("daash-pro", "abc", default=True),
            flags.get_variant("welcome-email", "abc"), flags.get_variant("welcome-email", "abc", default="x"))


FALLBACKS = (False, True, None, "x")


def the_client(lines: Lines, url: str) -> None:
    print("\n== the flag client")
    switch(**{KEY: None})
    fresh()
    quick("no key", both, FALLBACKS)
    [both() for _ in range(5)]
    check("no key: said once, and nothing asked of PostHog", sum(KEY in s for s in lines.said) == 1 and not PostHog.asked, lines.said)

    switch(**{KEY: "phs_test_secret"})
    analytics.HOST = "http://127.0.0.1:9"  # nothing listens there
    fresh()
    quick("PostHog unreachable", both, FALLBACKS)
    flags.wait(10)
    quick("PostHog unreachable, once tried", both, FALLBACKS)

    analytics.HOST = url
    PostHog.definitions, PostHog.delay = {"flags": [flag("daash-pro", EVERYONE)], "cohorts": {}}, 3.0
    fresh()
    quick("PostHog slow", both, FALLBACKS)
    began = time.monotonic()
    flags.wait(0.2)
    check("and a background job waits no longer than it said", time.monotonic() - began < 0.6)
    PostHog.delay = 0.0
    flags._tried.wait(10)
    for status, why in ((401, "the key refused"), (402, "the allowance used up"), (500, "PostHog failing")):
        PostHog.status = status
        fresh()
        flags.wait(10)
        quick(why, both, FALLBACKS)
    PostHog.status = 200

    real = flags._make_client

    def broken():
        raise RuntimeError("no SDK")

    flags._make_client = broken
    fresh()
    flags.wait(10)
    quick("an SDK that won't start", both, FALLBACKS)
    flags._make_client = real

    print("\n== what is decided here")
    define(flag("daash-pro", in_cohort(FRIENDS), on_for("route", "suunto")), flag("static", in_cohort(9)), flag("place", on_for("country", "GB")),
           flag("either", in_cohort(9), on_for("route", "polar")), flag("same", EVERYONE, ensure_experience_continuity=True),
           flag("off", EVERYONE, active=False), flag("exp", EVERYONE, variants={"control": 100, "test": 0}),
           flag("split", EVERYONE, variants={"control": 20, "test": 80}))
    told = {"route": "official", "friend": False}
    check("the friends cohort", flags.is_enabled("daash-pro", "a", {**told, "friend": True}) and not flags.is_enabled("daash-pro", "a", told))
    check("a sign-in route", flags.is_enabled("daash-pro", "a", {**told, "route": "suunto"}))
    check("a flag switched off is off, not undecided", flags.decide("off", "a", told) is False)
    for name in ("static", "place", "same", "nowhere"):
        check(f"{name}: can't be decided here, so the fallback", flags.decide(name, "a", told) is None and flags.is_enabled(name, "a", told, default=True))
    check("a country, once it's known", flags.is_enabled("place", "a", {**told, "country": "GB"}) and not flags.is_enabled("place", "a", {**told, "country": "FR"}))
    # A static cohort sends the whole flag back undecided, whatever its other conditions say.
    check("a static cohort beside another condition is never an error", flags.decide("either", "a", {**told, "route": "polar"}) in (None, True))
    check("an experiment's control counts as off, its test as on", not flags.is_enabled("exp", "a") and flags.get_variant("exp", "a") == "control"
          and flags.is_on("test") and not flags.is_on("holdout-3"))
    names = [flags.get_variant("split", f"p{i}") for i in range(2000)]
    check("a 20/80 split splits so", 0.17 < names.count("control") / 2000 < 0.23, names.count("control"))
    check("all of that was the one download", PostHog.asked[-1] == "GET /flags/definitions" and "POST /flags/" not in PostHog.asked, PostHog.asked)

    class Counted:
        feature_flags, calls = [], 0

        def evaluate_flags(self, *a, **k):
            Counted.calls += 1
            check("asked to decide here only", k["only_evaluate_locally"] is True)
            raise RuntimeError("anything at all")

    held, flags._client = flags._client, Counted()
    flags._answers.clear()
    quick("an error inside the SDK", lambda: flags.is_enabled("daash-pro", "a", told), False)
    flags._client = held
    before = held.evaluate_flags
    asked = []
    held.evaluate_flags = lambda *a, **k: asked.append(1) or before(*a, **k)
    [flags.is_enabled("daash-pro", "again", told) for _ in range(50)]
    check("an answer is remembered for a moment", len(asked) == 1, len(asked))
    flags.is_enabled("daash-pro", "again", {**told, "friend": True})
    check("but not across a change in what we know", len(asked) == 2)
    del held.evaluate_flags


def the_matrix(client: TestClient) -> None:
    print("\n== DAASH_PRO x the flag x the route")

    def offered(who: dict, headers: dict = WEB) -> tuple[bool, bool, bool]:
        """(a pro object on Today, Goal confidence locked, a plan change refused: that never is, Dec 31)"""
        today = client.get("/app/api/today", headers={**who, **headers}).json()
        conf = client.get("/app/api/confidence", headers={**who, **headers}).json()
        moved = client.post("/app/api/session/2027-01-05/skip", headers={**who, **headers}, json={})
        return "pro" in today, conf.get("locked") is True, moved.status_code == 402

    nothing, whole = (False, False, False), (True, True, False)
    want = {("off", True): nothing, ("off", False): nothing, ("test", True): nothing, ("test", False): nothing,
            ("on", True): whole, ("on", False): whole, ("flag", True): whole, ("flag", False): nothing}
    for (mode, answer), allowed in want.items():
        define(flag("daash-pro", EVERYONE if answer else NOBODY))
        for route, listed in (("official", True), ("intervals", True), (None, False)):
            switch(DAASH_PRO=mode)
            _, _, who = person(f"{mode}-{answer}-{route}@example.com", route)
            got = offered(who)
            check(f"DAASH_PRO={mode}, flag {answer}, {route or 'a route not listed'}: {'offered' if listed and allowed[0] else 'nothing'}",
                  got == (allowed if listed else nothing), got)

    define(flag("daash-pro", EVERYONE))
    switch(DAASH_PRO="flag", DAASH_PRO_ROUTES="suunto")
    _, _, left_out = person("left-out@example.com", "official")
    check("DAASH_PRO_ROUTES narrows who the flag can reach", offered(left_out) == nothing)
    switch(DAASH_PRO_ROUTES="official,password")
    _, _, unlisted = person("password@example.com", None)
    check("an account whose note isn't set isn't offered Pro, even when listed", offered(unlisted) == nothing
          and [send(client, unlisted, f"m{i}").status_code for i in range(5)] == [200] * 5)
    switch(DAASH_PRO_PRIVATE_NOTE="A note.")
    _, _, told = person("told@example.com", None)
    check("with the note set, the flag can choose it", offered(told) == whole)
    define(flag("daash-pro", NOBODY))
    check("or not", offered(told) == nothing)
    define(flag("daash-pro", {"properties": [{"key": "friend", "value": ["true"], "operator": "is_not", "type": "person"}], "rollout_percentage": 100}))
    _, pal, buddy = person("buddy@example.com", None)
    check("the flag for everyone but friends: offered", offered(told) == whole)
    friends, analytics._friends = analytics._friends, lambda: frozenset({pal})
    check("and a friend isn't", offered(buddy) == nothing)
    define(flag("daash-pro", EVERYONE))
    check("nor with the flag on for everyone", offered(buddy) == nothing)
    analytics._friends = friends
    switch(DAASH_PRO_ROUTES=None)
    check("and with the note but not listed, nothing", offered(told) == nothing)
    switch(DAASH_PRO_PRIVATE_NOTE=None)

    print("\n== one person, in and out of the flag")
    _, a_person, ann = person("ann@example.com")
    base.earlier_messages(a_person, 20)
    base.SENT.clear()
    _, _, bea = person("bea@example.com")  # not ann: a message in the second she joins would count as one of her three
    check("Coach is open until they open the web app", [send(client, bea, f"m{i}").status_code for i in range(5)] == [200] * 5)
    check("the native app is offered nothing", offered(ann, NATIVE) == nothing and store.pro_flag(support.ref_for(a_person)) is None)
    check("the web app: what the pilot offers", offered(ann) == whole)
    seen = client.get("/app/api/today", headers={**ann, **WEB}).json()["pro"]
    check("in the shape the app reads", seen["status"] == "free" and seen["gates"] == ["confidence", "coach"]
          and seen["left"] == 3 and seen["free"] == 3, seen)
    check("none of the pilot's places taken", store.pro_pilot_size() == 0)
    check("three Coach messages, then the card", [send(client, ann, f"m{i}").status_code for i in range(4)] == [200, 200, 200, 402])
    client.post("/app/api/event", headers={**ann, **WEB}, json={"name": "pro_paywall_viewed", "properties": {"feature": "coach"}})
    shown = posted("$feature_flag_called")
    check("one exposure, under the id their events use", len(shown) == 1 and shown[0]["distinct_id"] == analytics.distinct_id(a_person)
          and {k: v for k, v in shown[0]["properties"].items() if k not in ("$process_person_profile", "$lib")}
          == {"$feature_flag": "daash-pro", "$feature_flag_response": True, "$feature/daash-pro": True, "locally_evaluated": True}, shown)
    for name in ("pro_paywall_hit", "pro_paywall_viewed"):
        met = posted(name)
        check(f"{name} carries the flag", met and all(e["properties"].get("$feature/daash-pro") is True and e["properties"]["cohort"] == "flag" for e in met), met)
    define(flag("daash-pro", NOBODY))
    check("the flag turned off: everything open, though they had joined", offered(ann) == nothing and send(client, ann).status_code == 200)
    off = [e["properties"]["$feature_flag_response"] for e in posted("$feature_flag_called")]
    check("which is an exposure of its own", off == [True, False], off)
    define()
    check("the flag deleted: everything open", offered(ann) == nothing)
    check("and a fallback is no exposure", len(posted("$feature_flag_called")) == 2)
    define(flag("daash-pro", EVERYONE))
    check("back on: their free messages don't start again", offered(ann) == whole and send(client, ann).status_code == 402)
    switch(DAASH_PRO="off")
    check("DAASH_PRO=off is the kill switch", offered(ann) == nothing and send(client, ann).status_code == 200)
    switch(DAASH_PRO="flag")
    PostHog.status = 500
    fresh()
    check("restarted with PostHog down: nobody offered or locked out", offered(ann) == nothing and send(client, ann).status_code == 200)
    PostHog.status = 200

    define(flag("daash-pro", NOBODY))
    store.save_pro_subscription(support.ref_for(a_person), plan="monthly", status="active", subscription="sub_1", customer="cus_1",
                                price=None, current_period_end=None, updated_at=int(time.time()))
    check("a subscriber keeps Pro with the flag off", client.get("/app/api/today", headers={**ann, **WEB}).json()["pro"]["status"] == "pro")

    _, f_person, fay = person("fay@example.com")
    define(flag("daash-pro", in_cohort(FRIENDS)))
    check("the friends cohort: not a friend", offered(fay) == nothing)
    friends, analytics._friends = analytics._friends, lambda: frozenset({f_person})
    check("the friends cohort: a friend keeps full access all the same", offered(fay) == nothing)
    analytics._friends = friends
    define(flag("daash-pro", {"properties": on_for("platform", "pwa")["properties"] + on_for("country", "GB")["properties"], "rollout_percentage": 100}))
    where, geo.country = geo.country, lambda _address: "GB"
    check("the platform and country of the app's own request", offered(fay) == whole)
    geo.country = where

    print("\n== the network")
    define(flag("daash-pro", EVERYONE))
    PostHog.asked.clear()
    offered(ann), offered(fay), [send(client, fay, f"n{i}") for i in range(3)]
    tools = client.post("/app/api/event", headers={**ann, **WEB}, json={"name": "pro_paywall_viewed", "properties": {"feature": "you"}})
    check("a dozen requests with the flag on ask PostHog nothing", tools.status_code == 200 and PostHog.asked == [], PostHog.asked)
    token, pid, _ = person("gone@example.com")
    pro.opened(token, pid)
    had = store.pro_flag(support.ref_for(pid))
    store.forget_usage(token, pid)
    check("deleting the account deletes the row", had and store.pro_flag(support.ref_for(pid)) is None)
    switch(DAASH_PRO=None)


def the_welcome() -> None:
    print("\n== the welcome email's groups")
    now = time.time()
    names = [f"w{i}" for i in range(60)]

    def groups(who: list[str]) -> dict[str, tuple]:
        with store._connect() as conn:
            rows = conn.execute("SELECT person, grp, variant FROM welcome_people").fetchall()
        return {r[0]: (r[1], r[2]) for r in rows if r[0] in who}

    def arrive(who: list[str]) -> None:
        hosted.welcome_new = lambda *_a, **_k: [(p, p, int(now) - 7200, None) for p in who if not groups([p])]
        hosted.welcome_assign(now, now - 86400)

    real, code = hosted.welcome_new, {p: hosted.welcome_group(p, now, now - 86400) for p in names}
    define(flag("welcome-email", EVERYONE, variants={"control": 100, "test": 0}))
    for value in (None, "", "code", "on"):
        switch(WELCOME_HOLDOUT=value)
        check(f"WELCOME_HOLDOUT={value}: our own split, whatever the flag says",
              all(hosted.welcome_split(p, p, now, now - 86400) == (code[p], None) for p in names))
    switch(WELCOME_HOLDOUT="flag")
    base.SENT.clear()
    arrive(names[:20])
    check("flag: control is held back", set(groups(names[:20]).values()) == {("holdout", "control")}, groups(names[:20]))
    shown = posted("$feature_flag_called")
    check("one exposure each, with the variant", len(shown) == 20 and {e["properties"]["$feature_flag_response"] for e in shown} == {"control"}
          and {e["distinct_id"] for e in shown} == {analytics.distinct_id(p) for p in names[:20]}, len(shown))
    given = posted("welcome_assigned")
    check("welcome_assigned says who chose", {(e["properties"]["split"], e["properties"].get("$feature/welcome-email")) for e in given} == {("flag", "control")})
    define(flag("welcome-email", EVERYONE, variants={"control": 0, "test": 100}))
    arrive(names[:40])
    check("the flag changed mid-test: nobody moves, the next people get the new answer",
          set(groups(names[:20]).values()) == {("holdout", "control")} and set(groups(names[20:40]).values()) == {("email", "test")})
    check("and nobody is given a second group", not store.settle_welcome(names[0], int(now), "email", None, now, "test")
          and store.welcome_variant(names[0]) == "control")
    base.SENT.clear()
    define(flag("welcome-email", NOBODY, variants={"control": 50, "test": 50}))
    check("not in the flag's release: our own split", all(hosted.welcome_split(p, p, now, now - 86400) == (code[p], None) for p in names))
    PostHog.status = 500
    fresh()
    arrive(names)
    check("PostHog down: our own split, kept as ours", all(groups([p])[p] == (code[p], None) for p in names[40:]))
    check("with no exposure", not posted("$feature_flag_called"))
    PostHog.status = 200
    switch(WELCOME_HOLDOUT=None)
    hosted.welcome_new = real


def main() -> int:
    lines = Lines()
    logging.getLogger("garmin_mcp.flags").addHandler(lines)
    logging.getLogger("posthog").setLevel(logging.CRITICAL)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), PostHog)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    async def scored(_today):
        return json.loads(json.dumps(SCORED))

    goal_confidence.payload = scored
    from garmin_mcp import app as app_mod

    async def edit(day, *_):
        return {"message": "Done.", "date": day}

    app_mod._EDITS.update({k: edit for k in app_mod._EDITS})
    client = TestClient(hosted.build_app(), base_url="http://localhost")
    before = PostHog.asked.copy()
    switch(DAASH_PRO="pilot")
    _, _, who = person("quiet@example.com")
    client.get("/app/api/today", headers={**who, **WEB})
    check("with no switch set to flag, the SDK isn't even started", not flags._started and PostHog.asked == before)
    the_client(lines, f"http://127.0.0.1:{server.server_port}")
    the_matrix(client)
    the_welcome()
    print("\n" + (f"{len(base.failures)} FAILED: " + "; ".join(base.failures) if base.failures else "all passed"))
    return 1 if base.failures else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)  # the SDK's timers are daemons, and the stand-in's
