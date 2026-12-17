"""Signing up, and back in, with Intervals.icu alone: a Daash account with no Garmin (Dec 17).

For people whose watch (COROS, Polar, Wahoo, Suunto and others) syncs to
Intervals.icu. The Connect page offers "Continue with Intervals.icu" beside the
Garmin sign-in; Intervals.icu's page sends the person back to the one redirect
Daash has there, /app/connect/intervals/callback, as Connect under You does,
and provider_routes hands a sign-up's state to the shared path
(provider_signup.py, which Suunto's sign-up uses too).

The account is keyed on the Intervals.icu athlete id
(provider_connections.external_id): signing in with the same Intervals.icu
account again finds the same Daash account. A new one gets users.route and
users.default_provider 'intervals', so its tools read Intervals.icu
(server._on_intervals). Reads are live, within the app's shared budget
(providers/intervals.py), so nothing is filled ahead.

Who sees it (Fly settings):
  INTERVALS_SIGNUP          off (default) | invite | open
  INTERVALS_SIGNUP_INVITE   with invite: a word to share. Opening
                            /connect?intervals=<word> turns the button on in that browser.
  INTERVALS_SIGNUP_TESTERS  emails or athlete ids, comma-separated, let through even when
                            their Intervals.icu is fed by Garmin or Suunto alone (refuse_new),
                            so Daash's own people can test with the watch they have.
Intervals.icu's own settings (INTERVALS_CLIENT_ID, _SECRET) must be set.

Events: intervals_sign_in_started, intervals_declined, intervals_approved,
intervals_invite_opened, intervals_offer_shown, connector_connected with
login_route 'intervals', consent_answered.
"""

from __future__ import annotations

from starlette.requests import Request

from . import store
from .provider_signup import ProviderSignup
from .providers import intervals as intervals_mod

INVITE_COOKIE = "daash_intervals"
CONSENT_PATH = "/intervals/consent"
START_PATH = "/intervals/signup"

SIGNUP = ProviderSignup(
    name=intervals_mod.NAME, label="Intervals.icu", env="INTERVALS_SIGNUP", cookie=INVITE_COOKIE,
    param="intervals", start_path=START_PATH, consent_path=CONSENT_PATH, configured=intervals_mod.configured,
    save_user=store.save_intervals_user,
    reads_html="activities and laps, sleep and HRV from Intervals.icu",
    allow_reads_html=("activities, sleep and HRV from Intervals.icu, and put workouts you plan on your "
                      "Intervals.icu calendar"),
    cant_html=("Workouts you plan go on your Intervals.icu calendar, which sends them on to your watch when "
               "that&rsquo;s turned on there."),
    offer_lead_html=("<strong>Watch syncs to Intervals.icu?</strong> COROS, Polar, Wahoo or another watch: sign "
                     "in with your Intervals.icu account instead, on Intervals.icu&rsquo;s own page. No Garmin "
                     "needed."),
    page_html="Intervals.icu&rsquo;s own page",
    watch_step=lambda creds, user_token: intervals_mod.watch_step_at_signup(creds, user_token),
    refuse_new=lambda creds, request, flow: refuse_new(creds, request, flow),
).register()


def refuse_new(credentials: dict, request: Request, flow: str) -> tuple[str, str, str] | None:
    """A Garmin or Suunto owner signing up through Intervals.icu: sent to that watch's own sign-in.

    Daash reaches both directly, with more (Garmin's runs often reach Intervals.icu's API only as
    placeholders), so a new Daash account isn't made this way for them. Existing accounts and
    anyone with another watch connected too are let through."""
    from urllib.parse import quote

    from . import suunto_signup

    watch = intervals_mod.direct_only(credentials)
    if watch is None:
        return None
    f = quote(flow, safe="")
    if watch == "Garmin":
        return ("Your Intervals.icu account gets its runs from Garmin. Daash connects to Garmin directly, "
                "with more of your data, so sign in with Garmin instead.", "Sign in with Garmin",
                f"/connect?flow={f}&watch=garmin" if flow else "")
    if suunto_signup.SIGNUP.invited(request) and flow:
        return ("Your Intervals.icu account gets its runs from Suunto. Daash connects to Suunto directly, so "
                "sign in with Suunto instead.", "Continue with Suunto", f"/suunto/signup?flow={f}")
    return ("Your Intervals.icu account gets its runs from Suunto. Daash is opening a direct Suunto sign-in, "
            "which works better than going through Intervals.icu. It isn't open to everyone yet.", "", "")
