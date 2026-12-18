"""Signing up, and back in, with Suunto alone: a Daash account with no Garmin (phase 2).

Phase 1 (providers/suunto.py) linked Suunto to an account that signs in with
Garmin. This is for someone with only a Suunto watch. It hangs off the same
sign-in every door already uses: Claude, ChatGPT and the Daash app all open
/authorize, which shows Daash's Connect page (/connect). That page offers
"Continue with Suunto" beside the Garmin sign-in, and Suunto's page sends the
person back to the one redirect Suunto has for Daash,
/app/connect/suunto/callback, which hands a sign-up's state to callback() here.

The account is keyed on the Suunto username (provider_connections.external_id,
which webhooks already name people by): signing in with the same Suunto account
again finds the same Daash account. A new one gets users.route 'suunto' and
users.default_provider 'suunto', so its reads come from what Suunto has sent
(server._on_suunto), and the four weeks before are filled once (3 calls). The
email comes last, on the Allow page, as after Garmin's own page.

Who sees it (Fly settings):
  SUUNTO_SIGNUP          off (default) | invite | open
  SUUNTO_SIGNUP_INVITE   with invite: a word to share. Opening /connect?suunto=<word>
                         in a browser turns "Continue with Suunto" on in that browser
                         (a cookie, a year). Changing the word turns old browsers off.
New accounts are only ever made for a browser that may see the button (or with
open); someone who already has a Suunto-only account can always sign back in.
Suunto's own settings (SUUNTO_CLIENT_ID, _SECRET, _SUBSCRIPTION_KEY) must be set.

The path itself is provider_signup.py (shared with Intervals.icu since Dec 17);
this module is Suunto's names and words for it.

Events (no names, no usernames, no addresses): suunto_sign_in_started,
suunto_declined, suunto_approved (new, refused), connector_connected with
login_route 'suunto', consent_answered.
"""

from __future__ import annotations

from . import store
from .provider_signup import ProviderSignup
from .providers import suunto as suunto_mod

INVITE_COOKIE = "daash_suunto"
CONSENT_PATH = "/suunto/consent"
START_PATH = "/suunto/signup"

SIGNUP = ProviderSignup(
    name=suunto_mod.NAME, label="Suunto", env="SUUNTO_SIGNUP", cookie=INVITE_COOKIE, param="suunto",
    start_path=START_PATH, consent_path=CONSENT_PATH, configured=suunto_mod.configured,
    save_user=store.save_suunto_user,
    reads_html="Suunto workouts, sleep and overnight HRV",
    allow_reads_html="Suunto workouts, sleep and HRV",
    cant_html="It can&rsquo;t put workouts on a Suunto watch yet.",
    offer_lead_html=("<strong>Have a Suunto watch?</strong> Sign in with your Suunto account instead, on "
                     "Suunto&rsquo;s own page. No Garmin needed."),
    page_html="Suunto&rsquo;s own page",
).register()

mode = SIGNUP.mode
invited = SIGNUP.invited
invite_asked = SIGNUP.invite_asked
invite_page = SIGNUP.invite_page
offer = SIGNUP.offer
callback = SIGNUP.callback
allow_page = SIGNUP.allow_page
