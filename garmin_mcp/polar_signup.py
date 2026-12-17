"""Signing up, and back in, with Polar alone: a Daash account with no Garmin (Dec 17).

For people with a Polar watch, directly through Polar AccessLink
(providers/polar.py), not through Intervals.icu. The watch list on the Connect
page (watch_picker.py) sends Polar owners here when this sign-up is on for
their browser; Polar Flow's page sends them back to the one redirect Daash has
there, /app/connect/polar/callback, and provider_routes hands a sign-up's state
to the shared path (provider_signup.py, as Suunto's and Intervals.icu's do).

The account is keyed on Polar's user id (provider_connections.external_id):
signing in with the same Polar account again finds the same Daash account. A
new one gets users.route and users.default_provider 'polar', so its tools read
Polar (server._on_polar). Reads are live, within AccessLink's shared limits, so
nothing is filled ahead.

Who sees it (Fly settings):
  POLAR_SIGNUP          off (default) | invite | open
  POLAR_SIGNUP_INVITE   with invite: a word to share. Opening /connect?polar=<word>
                        turns Polar's sign-in on in that browser.
Polar's own settings (POLAR_CLIENT_ID, _SECRET) must be set.

Events: polar_sign_in_started, polar_declined, polar_approved,
polar_invite_opened, polar_offer_shown, connector_connected with
login_route 'polar', consent_answered.
"""

from __future__ import annotations

from . import store
from .provider_signup import ProviderSignup
from .providers import polar as polar_mod

INVITE_COOKIE = "daash_polar"
CONSENT_PATH = "/polar/consent"
START_PATH = "/polar/signup"

SIGNUP = ProviderSignup(
    name=polar_mod.NAME, label="Polar", env="POLAR_SIGNUP", cookie=INVITE_COOKIE, param="polar",
    start_path=START_PATH, consent_path=CONSENT_PATH, configured=polar_mod.configured,
    save_user=store.save_polar_user,
    reads_html="Polar exercises, sleep and Nightly Recharge",
    allow_reads_html="Polar exercises, sleep and Nightly Recharge",
    cant_html="It can&rsquo;t put workouts on a Polar watch: Polar doesn&rsquo;t let other apps do that.",
    offer_lead_html=("<strong>Have a Polar watch?</strong> Sign in with your Polar account instead, on "
                     "Polar&rsquo;s own page. No Garmin needed."),
    page_html="Polar&rsquo;s own page",
).register()

mode = SIGNUP.mode
invited = SIGNUP.invited
