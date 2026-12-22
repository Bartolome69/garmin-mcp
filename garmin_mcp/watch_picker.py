"""Which watch do you use? The Connect page's first question once another sign-up is on (Dec 17).

While only Garmin's sign-in exists, the Connect page is as it always was. Once
this browser may sign up with Suunto or Intervals.icu (provider_signup.py: an
invite, or open), the page asks for the watch first, so each person takes the
one route that suits it:

    Garmin               -> Garmin's sign-in, as before (/connect?flow=..&watch=garmin)
    Suunto               -> Suunto's own sign-up (direct; never through Intervals.icu)
    Polar                -> Polar's own sign-up when it's on for this browser (polar_signup.py),
                            else the Intervals.icu guide below
    COROS, Wahoo,
    Amazfit, Huawei,
    anything else        -> a short guide (/connect/watch/<brand>): already on
                            Intervals.icu, continue; new to it, make an account,
                            connect the watch's app there, tick "Upload planned
                            workouts", then continue.

A route that isn't on for this browser shows as "Coming soon", with no link.

Dec 21: when the watch is already known, the list is skipped. daash.run's
brand pages open the app with ?device=<brand>, and the app keeps it in the
daash_watch cookie (WATCH_COOKIE); the Connect page then goes straight to
that watch's way in (shortcut), if it's on for this browser, else shows the
list as before. "Choose another device" links carry pick=1, which shows the
list whatever the cookie says.

Dec 22: Garmin first. With no watch named, the Connect page is Garmin's
sign-in with "Use another device (COROS, Wahoo, Polar…)" under it (pick=1).
Garmin and Suunto owners are also turned back at the Intervals.icu callback
(intervals_signup.refuse_new), since a list can be misread.

Dec 22: each Connect button goes by /connect/pick/<brand>, which records
watch_picked (watch, route, picked_from "list") and sends the person straight on
to the same address as before. A watch the app already knew records the same
event with picked_from "app".

English only for now, like the sign-ups behind it.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from urllib.parse import quote

from starlette.requests import Request
from starlette.responses import Response

from . import provider_signup
from .server import mcp

GUIDE_PATH = "/connect/watch/{brand}"
PICK_PATH = "/connect/pick/{brand}"
# The watch this browser said it uses (set by the app from daash.run's ?device=), a brand key.
WATCH_COOKIE = "daash_watch"
# Its value after the app's "Use another device": no watch named, show the list.
SHOW_LIST = "list"


@dataclass(frozen=True)
class Brand:
    key: str
    label: str
    models: str          # a few model names, so people recognise their watch
    route: str           # "garmin", "suunto" or "intervals"
    sends: bool | None   # workouts reach the watch through Intervals.icu: yes, no, or not confirmed
    box: str = ""        # the box in Intervals.icu's Settings, Connections
    direct: str = ""     # a direct sign-up that wins over Intervals.icu when it's on ("polar")


BRANDS = (
    Brand("garmin", "Garmin", "Forerunner, Fenix, Venu, Edge and the rest", "garmin", True),
    Brand("suunto", "Suunto", "Race, Vertical, Run, 9 Peak", "suunto", None),
    Brand("coros", "COROS", "Pace, Apex, Vertix, Dura", "intervals", True, "COROS"),
    Brand("polar", "Polar", "Pacer, Vantage, Grit X, Ignite", "intervals", False, "Polar", direct="polar"),
    Brand("wahoo", "Wahoo", "ELEMNT bike computers and RIVAL", "intervals", True, "Wahoo"),
    Brand("amazfit", "Amazfit", "T-Rex, Balance, Cheetah", "intervals", None, "Zepp"),
    Brand("huawei", "Huawei", "Watch GT and Watch Fit", "intervals", None, "Huawei"),
    Brand("other", "Something else", "Any watch that syncs to Intervals.icu", "intervals", None),
)
BY_KEY = {b.key: b for b in BRANDS}

STYLE = """<style>
.watches { list-style:none; margin:18px 0 0; padding:0; border:1px solid var(--line); border-radius:14px; overflow:hidden }
.watches li { display:flex; align-items:center; gap:12px; padding:12px 14px }
.watches li + li { border-top:1px solid var(--line) }
.watches .who { flex:1; min-width:0 } .watches .who strong { display:block; color:var(--ink) }
.watches .who span { display:block; font-size:.85rem; color:var(--muted) }
.watches a.pick { flex:none; padding:8px 14px; border:1px solid var(--line); border-radius:999px; font-weight:600;
  font-size:.92rem; text-decoration:none; color:var(--ink); background:var(--surface); min-height:40px;
  display:inline-flex; align-items:center }
.watches a.pick:hover { background:var(--ground) }
.watches .soon { flex:none; font-size:.85rem; color:var(--muted) }
.guide { margin:14px 0 0; padding-left:22px; line-height:1.55 } .guide li { margin:8px 0 }
.or { margin:26px 0 6px; font-weight:600; color:var(--ink) }
</style>"""


def _signups(request: Request, flow: str) -> dict[str, bool]:
    """Which sign-ups this browser may use for this request, by provider name."""
    from . import provider_signup

    return {name: True for name, _ in provider_signup.offers(request, flow)}


def chosen(request: Request, flow: str) -> str:
    """The watch already picked for this sign-in: ?watch= on the address, else (with a flow, and unless
    the person asked for the list with pick=1) the remembered daash_watch cookie. "" when none."""
    asked = request.query_params.get("watch", "")
    if asked:
        return asked
    if not flow or request.query_params.get("pick"):
        return ""
    kept = request.cookies.get(WATCH_COOKIE, "")
    return kept if kept in BY_KEY or kept == SHOW_LIST else ""


def wanted(request: Request, flow: str, watch: str | None = None) -> bool:
    """Whether the Connect page shows the list of watches: another sign-up is on, and the person asked
    for it (pick=1, "Use another device") or named a watch whose way in isn't on here. Dec 22 (Bart:
    favour Garmin for now): otherwise Garmin's sign-in comes first, with "Use another device" under it."""
    watch = request.query_params.get("watch", "") if watch is None else watch
    if not flow or watch == "garmin" or not _signups(request, flow):
        return False
    return bool(request.query_params.get("pick")) or bool(watch)


def href_for(b: Brand, on: dict[str, bool], flow: str) -> str:
    """Where a watch's way in starts for this browser (an unescaped path), or "" when it isn't on."""
    f = quote(flow, safe="")
    if b.route == "garmin":
        return f"/connect?flow={f}&watch=garmin"
    if b.route == "suunto":
        return f"/suunto/signup?flow={f}" if on.get("suunto") else ""
    if b.direct and on.get(b.direct):
        return f"/{b.direct}/signup?flow={f}"
    return f"/connect/watch/{b.key}?flow={f}" if on.get("intervals") else ""


def picked(request: Request, b: Brand, on: dict[str, bool], where: str) -> None:
    """watch_picked: which watch, the way in it leads to, and where it was picked ("list" or "app")."""
    provider_signup.note_watch(request, b.key)
    route = b.direct if b.direct and on.get(b.direct) else b.route
    provider_signup.funnel_event("watch_picked", request, {"watch": b.key, "route": route, "picked_from": where})


async def pick(request: Request) -> Response:
    """A Connect button on the list: record the watch, then on to its way in. Back to the list if it isn't on."""
    from starlette.responses import RedirectResponse

    from . import hosted

    flow = request.query_params.get("flow", "")
    b = BY_KEY.get(request.path_params.get("brand", ""))
    if b is None or not flow:
        return hosted.page("Not found", "<div class=err>Unknown page.</div>", 404)
    on = _signups(request, flow)
    href = href_for(b, on, flow)
    if not href or not on:
        # Not on here, or the request has run out: the Connect page says which.
        return RedirectResponse(f"/connect?flow={quote(flow, safe='')}&pick=1", status_code=303)
    picked(request, b, on, "list")
    return provider_signup.keep_funnel_id(request, RedirectResponse(href, status_code=303))


def shortcut(request: Request, flow: str, watch: str) -> Response | None:
    """Straight to a known watch's way in (not Garmin, whose sign-in is this page), or None to ask."""
    from starlette.responses import RedirectResponse

    b = BY_KEY.get(watch)
    if b is None or b.route == "garmin":
        return None
    on = _signups(request, flow)
    href = href_for(b, on, flow)
    if not href:
        return None
    picked(request, b, on, "app")
    provider_signup.funnel_event("watch_remembered", request, {"watch": b.key})
    return provider_signup.keep_funnel_id(request, RedirectResponse(href, status_code=303))


def _subtitle(b: Brand, on: dict[str, bool] | None = None) -> str:
    if b.direct and (on or {}).get(b.direct):
        return f"{b.models}. Daash reads; can&rsquo;t send workouts"
    if b.route != "intervals" or b.key == "other":
        return b.models
    if b.sends is False:
        return f"{b.models}. Through Intervals.icu; Daash reads, can&rsquo;t send workouts"
    return f"{b.models}. Through Intervals.icu"


def picker(request: Request, flow: str) -> Response:
    """The list: every watch, its route, and a link when that route is on for this browser."""
    from . import hosted

    on = _signups(request, flow)
    rows = []
    for b in BRANDS:
        href = html.escape(f"/connect/pick/{b.key}?flow={quote(flow, safe='')}") if href_for(b, on, flow) else ""
        action = (f'<a class=pick href="{href}" aria-label="Connect {html.escape(b.label)}">Connect</a>' if href
                  else "<span class=soon>Coming soon</span>")
        rows.append(f"<li><div class=who><strong>{html.escape(b.label)}</strong><span>{_subtitle(b, on)}</span></div>"
                    f"{action}</li>")
    provider_signup.funnel_event("watch_picker_shown", request, {"routes": sorted(on)})
    return hosted.page("Which device do you use?", f"""{STYLE}
        <h1>Which device do you use?</h1>
        <p>Daash reads your runs from where your watch or bike computer keeps them. Pick yours and we&rsquo;ll
        take you the right way in.</p>
        <ul class=watches>{''.join(rows)}</ul>
        <p class=fine>Apple Watch isn&rsquo;t supported yet.</p>""")


async def guide(request: Request) -> Response:
    """For a watch that reaches Daash through Intervals.icu: continue, or set Intervals.icu up first."""
    from . import hosted, intervals_signup

    flow = request.query_params.get("flow", "")
    b = BY_KEY.get(request.path_params.get("brand", ""))
    if b is None or b.route != "intervals" or not flow or not intervals_signup.SIGNUP.invited(request):
        return hosted.page("Not found", "<div class=err>Unknown page.</div>", 404)
    f = quote(flow, safe="")
    name = html.escape(b.label if b.key != "other" else "watch")
    reach = f"{name} watches" if b.key != "other" else "your watch"
    connect = (f"In Intervals.icu, open <strong>Settings</strong>, then <strong>Connections</strong>, and connect "
               f"<strong>{html.escape(b.box)}</strong>." if b.box else
               "In Intervals.icu, open <strong>Settings</strong>, then <strong>Connections</strong>, and connect "
               "your watch&rsquo;s own app.")
    if b.sends is False:
        tick = ("<li>Polar watches can&rsquo;t take workouts from Intervals.icu, so Daash reads your runs and "
                "sleep and writes your sessions out for you.</li>")
    else:
        where = f"the {html.escape(b.box)} box" if b.box else "the same box"
        tick = (f"<li>In {where}, tick <strong>Upload planned workouts</strong>, so the workouts Daash plans "
                "reach your watch.</li>")
    provider_signup.note_watch(request, b.key)
    provider_signup.funnel_event("watch_guide_shown", request, {"watch": b.key})
    return provider_signup.keep_funnel_id(request, hosted.page(f"Connect your {b.label}", f"""{STYLE}
        <h1>Connect your {name} through Intervals.icu</h1>
        <p>Daash reaches {reach} through Intervals.icu, a free training site. Your watch sends its runs
        there, and Daash reads them.</p>
        <p class=or>Already use Intervals.icu with your {name}? Go straight to the button below.</p>
        <p class=or>New to Intervals.icu? About five minutes first:</p>
        <ol class=guide>
          <li>Make a free account at <a href="https://intervals.icu" target=_blank rel=noopener>intervals.icu</a>.</li>
          <li>{connect}</li>
          {tick}
          <li>Come back to this page (leave it open) and tap <strong>Continue with Intervals.icu</strong>.</li>
        </ol>
        <p class=note>Connect your {name}&rsquo;s own app, not Strava: Intervals.icu can&rsquo;t pass on runs it
        got from Strava. New runs arrive as your watch syncs.</p>
        <a class=button href="/intervals/signup?flow={f}">Continue with Intervals.icu</a>
        <p class=foot><a href="/connect?flow={f}&amp;pick=1">Choose another device</a></p>"""))


mcp.custom_route(GUIDE_PATH, methods=["GET"])(guide)
mcp.custom_route(PICK_PATH, methods=["GET"])(pick)
