"""Signing up, and back in, with a provider alone: a Daash account with no Garmin.

Suunto came first (Dec 15, suunto_signup.py); Intervals.icu follows the same
path (Dec 17, intervals_signup.py), so the path lives here once and each
provider is a ProviderSignup with its own names and words.

It hangs off the same sign-in every door already uses: Claude, ChatGPT and the
Daash app all open /authorize, which shows Daash's Connect page (/connect).
That page offers "Continue with <provider>" beside the Garmin sign-in, and the
provider's page sends the person back to the one redirect it has for Daash,
/app/connect/<name>/callback (provider_routes.oauth_callback), which hands a
sign-up's state to callback() here.

The account is keyed on the provider's own id for the person
(provider_connections.external_id): signing in with the same provider account
again finds the same Daash account. A new one gets users.route and
users.default_provider set to the provider, so its reads come from that
provider. The email comes last, on the Allow page, as after Garmin's own page.

Who sees it (Fly settings, per provider, e.g. SUUNTO_SIGNUP / INTERVALS_SIGNUP):
  <P>_SIGNUP          off (default) | invite | open
  <P>_SIGNUP_INVITE   with invite: a word to share. Opening /connect?<param>=<word>
                      in a browser turns the button on in that browser (a cookie,
                      a year). Changing the word turns old browsers off.
New accounts are only ever made for a browser that may see the button (or with
open); someone who already has an account of that provider can always sign back in.

Events (no names, no usernames, no addresses): <name>_sign_in_started,
<name>_declined, <name>_approved (new, refused), <name>_sign_in_failed (reason),
<name>_invite_opened, <name>_offer_shown, connector_connected with login_route
<name>, consent_answered.

Tied together (Dec 20): before there is an account, a browser has no PostHog id,
so every step of a sign-up (invite, offer, watch list and guide, sign-in started,
approved, failed) goes out under a sign-up id of its own, "su-" and 32 random hex
characters kept in a cookie (FUNNEL_COOKIE), and carries it as signup_id. When the
account is connected, connector_connected carries the same signup_id and one
$identify joins the sign-up id to the account's id, so the steps before belong to
the person. The same $identify puts the account's email on the person's profile, as
Garmin's sign-ins do (Dec 30), and never on an event. The cookie then goes, so a
second sign-up in that browser starts afresh.

Per device (Dec 22): every step also says which watch it is for, as watch: a brand
key from watch_picker.BRANDS, or "not_picked" while the person hasn't said. The pick
is kept in a cookie (PICKED_COOKIE, a day) until the account is connected. Garmin's
own steps (sign_in_shown, sign_in_started, sign_in_failed, sign_in_succeeded,
garmin_sign_in_started, connector_connected) carry the same signup_id and watch
(step_props), as properties only: they keep the PostHog ids they always had. So a
funnel per device groups by signup_id and splits by the last watch that isn't
"not_picked".

The connector a ProviderSignup drives has start_signup(flow) -> url,
signup_flow(state) -> flow | None, finish_signup(state, code) ->
(flow, credentials, external id), revoke(credentials) and, optionally,
after_connect(user_token) for a first fill of data.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import quote

import anyio
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from . import analytics, oauth, store
from .bounded import BoundedDict
from .providers import catalog
from .server import mcp

log = logging.getLogger(__name__)

INVITE_SECONDS = 365 * 86400

# A sign-up's own id until it has an account (Dec 20): see the module notes.
FUNNEL_COOKIE = "daash_signup"
FUNNEL_SECONDS = 30 * 86400
_FUNNEL = re.compile(r"^su-[0-9a-f]{32}$")
# Sign-up ids already connected through Garmin, whose last page can't always clear the cookie
# (it may be streamed): the next sign-up in that browser gets a new one. In memory; a day is plenty.
_SPENT: dict[str, float] = BoundedDict(20000)

# The watch picked for this sign-up, for the events only: it never changes what a page shows
# (that is watch_picker.WATCH_COOKIE's job).
PICKED_COOKIE = "daash_picked"
PICKED_SECONDS = 86400
NOT_PICKED = "not_picked"


def funnel_id(request: Request) -> str:
    """This browser's sign-up id: from its cookie, else made now (and kept by keep_funnel_id)."""
    held = request.cookies.get(FUNNEL_COOKIE, "")
    if _FUNNEL.fullmatch(held) and held not in _SPENT:
        return held
    made = getattr(request.state, "daash_funnel", None)
    if not made:
        made = "su-" + secrets.token_hex(16)
        request.state.daash_funnel = made
    return made


def keep_funnel_id(request: Request, response: Response) -> Response:
    """Set the sign-up id's cookie on the response, when this request made one, and the watch's, when picked."""
    picked = getattr(request.state, "daash_picked", None)
    if picked and request.cookies.get(PICKED_COOKIE) != picked and not getattr(request.state, "daash_funnel_spent", False):
        response.set_cookie(PICKED_COOKIE, picked, max_age=PICKED_SECONDS, secure=request.url.scheme == "https",
                            httponly=True, samesite="lax")
    made = getattr(request.state, "daash_funnel", None)
    if made and request.cookies.get(FUNNEL_COOKIE) != made and not getattr(request.state, "daash_funnel_spent", False):
        response.set_cookie(FUNNEL_COOKIE, made, max_age=FUNNEL_SECONDS, secure=request.url.scheme == "https",
                            httponly=True, samesite="lax")
    return response


def held_funnel_id(request: Request | None) -> str | None:
    """The sign-up id this browser already has, without making one."""
    if request is None:
        return None
    held = getattr(request.state, "daash_funnel", None) or request.cookies.get(FUNNEL_COOKIE, "")
    return held if _FUNNEL.fullmatch(held) else None


def note_watch(request: Request, watch: str) -> None:
    """The watch this sign-up is for from here on (anything but a brand key: none named)."""
    from . import watch_picker

    request.state.daash_picked = watch if watch in watch_picker.BY_KEY else ""


def watch_of(request: Request) -> str:
    """The watch picked for this sign-up: a brand key, or "not_picked"."""
    from . import watch_picker

    noted = getattr(request.state, "daash_picked", None)
    picked = request.cookies.get(PICKED_COOKIE, "") if noted is None else noted
    return picked if picked in watch_picker.BY_KEY else NOT_PICKED


def step_props(request: Request | None, watch: str | None = None) -> dict[str, str]:
    """signup_id (when this browser has one) and watch, for a step sent under another id (Garmin's)."""
    signup = held_funnel_id(request)
    named = watch or (watch_of(request) if request is not None else NOT_PICKED)
    return {**({"signup_id": signup} if signup else {}), "watch": named}


def spend(request: Request) -> None:
    """Connected through Garmin: this sign-up id is done with (see _SPENT)."""
    signup = held_funnel_id(request)
    if signup:
        _SPENT[signup] = time.time()


def funnel_event(event: str, request: Request, properties: dict[str, Any] | None = None) -> None:
    """One step of a sign-up, under this browser's sign-up id (no person profile until it connects)."""
    from . import hosted

    signup = funnel_id(request)
    analytics.capture_as(event, signup, hosted._with_source(request, {
        "watch": watch_of(request), **(properties or {}), "signup_id": signup}))


def _code(value: Any, fallback: str) -> str:
    """A short lowercase code for an event (a reason, the provider's error word), or the fallback."""
    return analytics.utm_value(str(value) if value is not None else "") or fallback


@dataclass
class ProviderSignup:
    """One provider's sign-up path. Words are HTML where they go into pages (already escaped)."""

    name: str                       # provider name: users.route, default_provider, events
    label: str                      # "Suunto", "Intervals.icu"
    env: str                        # "SUUNTO_SIGNUP": the mode; env + "_INVITE": the word
    cookie: str                     # the invite cookie's name
    param: str                      # /connect?<param>=<word>
    start_path: str                 # where "Continue with ..." goes
    consent_path: str               # where the Allow page posts
    configured: Callable[[], bool]  # the provider's own settings are there
    save_user: Callable[[str, dict], str]   # (external id, credentials) -> new user token
    reads_html: str                 # "Suunto workouts, sleep and overnight HRV"
    allow_reads_html: str           # "Suunto workouts, sleep and HRV" (Allow page)
    cant_html: str                  # "It can&rsquo;t put workouts on a Suunto watch yet."
    offer_lead_html: str            # "<strong>Have a Suunto watch?</strong> Sign in with ..."
    page_html: str                  # "Suunto&rsquo;s own page"
    # (credentials, user token) -> a plain-text step for the Allow page, or None. Intervals.icu:
    # the switch that sends planned workouts on to the watch, when it's off.
    watch_step: Callable[[dict, str], str | None] | None = None
    # (credentials, request, flow) -> (words, button label, button href) when a new account
    # shouldn't be made this way (Intervals.icu: a Garmin owner, who has a better route).
    refuse_new: Callable[[dict, Request, str], tuple[str, str, str] | None] | None = None
    _consents: dict[str, float] = field(default_factory=lambda: BoundedDict(2000))

    # -- who may see it ------------------------------------------------------------------------

    def mode(self) -> str:
        m = (os.environ.get(self.env) or "").strip().lower()
        return m if m in ("invite", "open") else "off"

    def _invite_word(self) -> str:
        return (os.environ.get(self.env + "_INVITE") or "").strip()

    def _invite_mark(self) -> str:
        """What the cookie holds: not the word itself, and it changes when the word does."""
        key = (os.environ.get("GARMIN_MCP_SECRET") or "").encode()
        return hmac.new(key, f"{self.name}-invite:".encode() + self._invite_word().encode(),
                        hashlib.sha256).hexdigest()[:32]

    def connector(self) -> Any:
        return catalog.connector(self.name)

    def invited(self, request: Request) -> bool:
        """Whether this browser may sign up with this provider."""
        if not self.configured() or self.connector() is None:
            return False
        if self.mode() == "open":
            return True
        if self.mode() == "invite" and self._invite_word():
            return hmac.compare_digest(request.cookies.get(self.cookie, ""), self._invite_mark())
        return False

    def invite_asked(self, request: Request) -> bool | None:
        """/connect?<param>=<word>: True for the right word, False for a wrong one, None when not asked.

        Open to everyone, any word is right: a link shared while it was invite-only still leads
        to this provider, not to Garmin's sign-in (Dec 22)."""
        given = request.query_params.get(self.param)
        if given is None:
            return None
        if self.mode() == "open" and self.invited(request):
            return True
        if self.mode() != "invite" or not self._invite_word():
            return None
        return hmac.compare_digest(given.strip(), self._invite_word())

    def invite_page(self, request: Request, ok: bool) -> Response:
        """The page /connect?<param>=<word> shows, setting the cookie when the word is right."""
        from . import hosted

        if not ok:
            return hosted.page("Not available", "<h1>That link doesn&rsquo;t work</h1>"
                               "<p>Ask whoever sent it for a new one.</p>", 404)
        label = html.escape(self.label)
        response = hosted.page(f"{self.label} sign-in is on", f"""<h1>{label} sign-in is on in this browser</h1>
        <p>Next time you connect Daash in this browser, from Claude, ChatGPT or the Daash app, tap
        <strong>Use another device</strong> under Garmin&rsquo;s sign-in and pick yours. You sign in on
        {self.page_html}: no Garmin needed.</p>
        <a class=button href="/app/">Open the Daash app</a>
        <p class=note>Daash reads your {self.reads_html}. {self.cant_html}</p>""")
        response.set_cookie(self.cookie, self._invite_mark(), max_age=INVITE_SECONDS,
                            secure=request.url.scheme == "https", httponly=True, samesite="lax")
        funnel_event(f"{self.name}_invite_opened", request)
        return keep_funnel_id(request, response)

    def offer(self, request: Request, flow: str) -> str:
        """The "Continue with ..." block for the Connect page, or nothing."""
        from . import hosted

        if not (flow and hosted.OAUTH_ENABLED and self.invited(request)
                and hosted.OAUTH_PROVIDER.pending(flow) is not None):
            return ""
        return (f'<div class=instead>{self.offer_lead_html}'
                f'<a class=button href="{self.start_path}?flow={quote(flow, safe="")}">'
                f'Continue with {html.escape(self.label)}</a></div>')

    # -- the way there and back ----------------------------------------------------------------

    def _not_connected(self, words: str, flow: str = "", status: int = 200) -> Response:
        from . import hosted

        again = (f'<a class=button href="{self.start_path}?flow={quote(flow, safe="")}">'
                 f'Try again with {html.escape(self.label)}</a>' if flow else "")
        return hosted.page("Not connected", f"<h1>Not connected</h1><div class=err>{html.escape(words)}</div>{again}",
                           status)

    async def start(self, request: Request) -> Response:
        """From the Connect page to the provider's sign-in, with the app's waiting request kept in its state."""
        return keep_funnel_id(request, await self._start(request))

    async def _start(self, request: Request) -> Response:
        from . import hosted

        flow = request.query_params.get("flow", "")
        connector = self.connector()
        if not hosted.OAUTH_ENABLED or connector is None or not self.invited(request):
            return hosted.page("Not available", f"<div class=err>Signing in with {html.escape(self.label)} "
                               "isn&rsquo;t available here.</div>", 404)
        if hosted.OAUTH_PROVIDER.pending(flow) is None:
            return hosted._request_expired(flow)
        try:
            url = connector.start_signup(flow)
        except catalog.ConnectError as exc:
            self.failed(request, "start_" + exc.reason)
            return self._not_connected(str(exc))
        funnel_event(f"{self.name}_sign_in_started", request)
        return RedirectResponse(url, status_code=302)

    def failed(self, request: Request, reason: str, **extra: Any) -> None:
        """<name>_sign_in_failed: the sign-up didn't get through, and a code for why (Dec 20)."""
        funnel_event(f"{self.name}_sign_in_failed", request,
                     {"reason": _code(reason, "error"), **{k: v for k, v in extra.items() if v is not None}})

    async def callback(self, request: Request, connector: Any, state: str | None, code: str | None,
                       error: str | None) -> Response:
        """Back from the provider's page during a sign-up: find or make the account, then the Allow page."""
        return keep_funnel_id(request, await self._callback(request, connector, state, code, error))

    async def _callback(self, request: Request, connector: Any, state: str | None, code: str | None,
                        error: str | None) -> Response:
        from . import hosted

        flow = connector.signup_flow(state) or ""
        if error or not code:
            try:
                connector.finish_signup(state, None)  # forget the waiting state
            except catalog.ConnectError:
                pass
            funnel_event(f"{self.name}_declined", request,
                         {"provider_error": _code(error, "other") if error else "no_code"})
            return self._not_connected(f"{self.label} didn't share access, so nothing changed and nothing was kept.",
                                       flow)
        try:
            flow, creds, external_id = await anyio.to_thread.run_sync(connector.finish_signup, state, code)
        except catalog.ConnectError as exc:
            self.failed(request, exc.reason)
            return self._not_connected(str(exc), flow)
        except Exception as exc:  # noqa: BLE001 - the provider unreachable or answering oddly
            log.exception("finishing a %s sign-up failed", self.name)
            self.failed(request, getattr(exc, "kind", None) or "error", error_type=type(exc).__name__)
            return self._not_connected(f"{self.label} couldn't be reached to finish signing in. "
                                       "Try again in a minute.", flow)

        known = [t for t in await store.store_async(store.provider_users, self.name, external_id)
                 if await store.store_async(store.get_user, t) is not None]
        later = None
        after = getattr(connector, "after_connect", None)
        if known:
            # Signed in with this provider account before: its own account, the newest tokens kept.
            # An account of this provider first; else the Garmin account that linked it.
            routes = {t: await store.store_async(store.route_of, t) for t in known}
            user_token = next((t for t in reversed(known) if routes[t] == self.name), known[-1])
            await store.store_async(store.save_provider_connection, user_token, self.name, "oauth", creds, external_id)
            new = False
        elif not self.invited(request):
            # The button was shown to this browser once, but no longer is: nothing is made, and
            # the provider is told to forget the grant, so its app doesn't list Daash.
            try:
                await anyio.to_thread.run_sync(connector.revoke, creds)
            except Exception:  # noqa: BLE001 - best effort
                log.warning("revoking a refused %s sign-up failed", self.name, exc_info=True)
            funnel_event(f"{self.name}_approved", request, {"new": True, "refused": True})
            return self._not_connected(f"Signing up with {self.label} isn't open yet, so no account was made.")
        elif (refusal := await self._refusal(creds, request, flow)) is not None:
            # A watch with its own, better route into Daash: nothing made, the grant revoked, and
            # the person sent the right way.
            try:
                await anyio.to_thread.run_sync(connector.revoke, creds)
            except Exception:  # noqa: BLE001 - best effort
                log.warning("revoking a steered %s sign-up failed", self.name, exc_info=True)
            funnel_event(f"{self.name}_approved", request, {"new": True, "refused": True, "steered": refusal[1]})
            words, label, href = refusal
            return hosted.page("Use your watch's own sign-in", f"""<h1>There&rsquo;s a better way in</h1>
                <p>{html.escape(words)}</p>
                {f'<a class=button href="{html.escape(href)}">{html.escape(label)}</a>' if href else ''}
                <p class=note>No Daash account was made, and Daash no longer has access to your
                {html.escape(self.label)} account.</p>""")
        else:
            user_token = await store.store_async(self.save_user, external_id, creds)
            await store.store_async(store.claim_news, user_token, hosted.NEWS_VERSION)
            new = True
            if after is not None:
                # The weeks before, once, after the person is on their way.
                later = BackgroundTask(anyio.to_thread.run_sync, after, user_token)
        funnel_event(f"{self.name}_approved", request, {"new": new})

        staged = hosted.OAUTH_PROVIDER.stage(flow, user_token)
        if not staged:
            self.failed(request, "request_expired", new=new)
            response = hosted._request_expired(flow)
            response.background = later
            return response
        consent_token, parked = staged
        now = time.time()
        for stale in [t for t, at in self._consents.items() if at < now - 3600]:
            self._consents.pop(stale, None)
        self._consents[consent_token] = now
        has_email = (await store.store_async(store.email_for, user_token)) is not None
        if has_email and oauth.first_party(parked):
            # The Daash app (web or phone), and nothing left to ask: straight back to it.
            self._connected(request, user_token, parked, returning=not new)
            self._consents.pop(consent_token, None)
            destination = hosted.OAUTH_PROVIDER.approve(consent_token)
            response = RedirectResponse(destination, status_code=303) if destination else hosted._consent_expired(flow)
            _end_funnel(request, response)
        else:
            step = None
            if self.watch_step is not None:
                try:
                    step = await anyio.to_thread.run_sync(self.watch_step, creds, user_token)
                except Exception:  # noqa: BLE001 - the page stands without it
                    log.warning("reading %s watch settings failed", self.name, exc_info=True)
            response = self.allow_page(consent_token, parked, ask_email=not has_email, step=step)
        response.background = later
        return response

    async def _refusal(self, creds: dict, request: Request, flow: str) -> tuple[str, str, str] | None:
        if self.refuse_new is None:
            return None
        try:
            return await anyio.to_thread.run_sync(self.refuse_new, creds, request, flow)
        except Exception:  # noqa: BLE001 - unreadable: let them in rather than shut them out
            log.warning("checking a new %s sign-up's watch failed", self.name, exc_info=True)
            return None

    def allow_page(self, consent_token: str, parked: dict[str, Any], *, ask_email: bool, email: str = "",
                   email_error: str = "", step: str | None = None, heard: str = "") -> Response:
        """The last step: the email (when there's none yet), and for Claude or ChatGPT, Allow by name.

        Everything variable is escaped: the client's name and redirect come from an open registration.
        """
        from . import hosted

        label = html.escape(self.label)
        destination = str(parked["params"].redirect_uri)
        known = oauth.recognised_redirect(destination)
        app = oauth.app_for_redirect(destination) if known else None
        first_party = oauth.first_party(parked)
        email_field = f"""
          <label for=email style="margin-top:4px">Your email</label>
          <input id=email name=email type=email required autocomplete=email value="{html.escape(email)}">
          {f'<div class=err role=alert>{html.escape(email_error)}</div>' if email_error else ''}
          <p class="note hint" style="margin-bottom:16px">To sign back in to the Daash app, a Monday note on your
          training week, and the odd Daash update. Easy to stop.</p>
          {hosted._heard_fields(heard, "e.g. how do I get my running data into ChatGPT")}""" if ask_email else ""
        step_html = (f'<p class=note><strong>One step for your device:</strong> {html.escape(step)}</p>'
                     if step else "")
        form = f"""{step_html}
        <form method=post action={self.consent_path} style="margin-top:8px">
          <input type=hidden name=consent value="{html.escape(consent_token)}">
          {email_field}
          <button name=decision value=allow>{"Continue" if first_party else "Allow"}</button>
          <button name=decision value=deny class=secondary formnovalidate>Cancel</button>
        </form>{hosted._ASK_SKIP_SCRIPT if ask_email else ""}"""
        if first_party:
            title, body = f"Connected to {self.label}", f"""
        <h1>Connected to {label}</h1>
        <p class=secure>{hosted._TICK}<span>{label} approved. One last thing before you go back to the Daash app.</span></p>
        {form}"""
        elif app in ("Claude", "ChatGPT", "Gemini", "Grok"):
            host = html.escape(oauth_host(destination))
            title, body = f"Connect Daash to {app}?", f"""
        <h1>Connect Daash to {html.escape(app)}?</h1>
        <p class=secure>{hosted._TICK}<span>{label} approved. {html.escape(app)} can read your {self.allow_reads_html}
        through Daash.</span></p>
        <p class=note>{html.escape(app)} is an AI assistant, made by {html.escape(oauth.MAKERS[app])}. Daash never
        uses your data to train AI.</p>
        {form}
        <p class=note style="margin-top:8px">Access goes back to {host} only.</p>"""
        else:
            name = parked.get("client_name") or parked["client_id"]
            warning = "" if known else ("<div class=err><strong>This is not an app we recognise.</strong> If you did "
                                        "not just try to connect it yourself, press Cancel.</div>")
            title, body = "Allow access?", f"""
        <h1>Allow access?</h1>
        <p><strong>{html.escape(str(name))}</strong> is asking to read your {label} data through Daash.</p>
        {warning}
        <p class=note>It will be sent to:</p>
        <div class=url>{html.escape(destination)}</div>
        {form}"""
        response = hosted.page(title, body)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        return response

    async def consent(self, request: Request) -> Response:
        """Act on the Allow page. The unguessable one-use consent token is the proof."""
        from . import hosted

        if not hosted.OAUTH_ENABLED:
            return hosted.page("Not found", "<div class=err>Unknown page.</div>", 404)
        form = await request.form()
        consent_token = str(form.get("consent", ""))
        allow = str(form.get("decision", "")) == "allow"
        staged = hosted.OAUTH_PROVIDER.staged(consent_token) if consent_token in self._consents else None
        analytics.capture("consent_answered", None, hosted._with_source(request, {
            "decision": "allow" if allow else "deny", "login_route": self.name, "expired": staged is None}))
        if staged is None:
            return hosted._consent_expired()
        subject, parked = staged
        heard, where = hosted._heard_from(form)
        prompt = hosted._heard_prompt(form, heard, subject)
        if allow:
            returning = True
            if (await store.store_async(store.email_for, subject)) is None:
                email = str(form.get("email", "")).strip()
                if not hosted._EMAIL_RE.fullmatch(email) or len(email) > 254:
                    return self.allow_page(consent_token, parked, ask_email=True, email=email, heard=heard,
                                           email_error="That doesn't look like an email address.")
                fingerprint = store.email_fingerprint(email)
                if [t for t in await store.store_async(store.tokens_for, fingerprint) if t != subject]:
                    # Joining another Daash account to this one isn't built: say so, keep both apart.
                    return self.allow_page(consent_token, parked, ask_email=True, email=email, heard=heard, email_error=(
                        f"That email already has a Daash account, signed in with Garmin. Use another email here, "
                        f"or sign in to that account and connect {self.label} under You."))
                await store.store_async(store.set_user_email, subject, email, hosted.mask_email(email) or "hidden")
                returning = False
            self._connected(request, subject, parked, returning=returning)
            self._consents.pop(consent_token, None)
            destination = hosted.OAUTH_PROVIDER.approve(consent_token)
            if destination and heard:
                # Dec 22: new accounts are asked how they heard about Daash, as Garmin's Allow page asks.
                person = await store.store_async(store.email_hash_for, subject)
                analytics.capture("heard_from", person or subject, hosted._with_source(request, {
                    **hosted._heard_event(heard, where, prompt), **step_props(request),
                    "account_provider": self.name}))
                await store.store_async(hosted._record_heard, person or subject, heard, where, prompt)
        else:
            self._consents.pop(consent_token, None)
            destination = hosted.OAUTH_PROVIDER.deny(consent_token)
        response = RedirectResponse(destination, status_code=303) if destination else hosted._consent_expired()
        if allow:
            _end_funnel(request, response)
        return response

    def _connected(self, request: Request, user_token: str, parked: dict[str, Any], *, returning: bool) -> None:
        """connector_connected, for someone who came in with this provider."""
        from . import hosted

        user = store.get_user(user_token)
        destination = str(parked["params"].redirect_uri)
        app = (oauth.app_named(oauth.app_for_redirect(destination), parked.get("client_name"))
               if oauth.recognised_redirect(destination) else None)
        # Dec 20: the sign-up's steps so far are this person's. The account's id is the one its
        # later events use (the email fingerprint, else the token), and the one $identify joins
        # the sign-up id to it. The same $identify sets the account's email on the profile (Dec 30:
        # until then these profiles had none), as Garmin's sign-ins do; the event never carries it.
        signup = held_funnel_id(request)
        analytics.capture("connector_connected", (user.email_hash if user else None) or user_token,
                          hosted._with_source(request, {
                              "via": "oauth", "route": self.name, "login_route": self.name, "returning": returning,
                              "reconnect": returning, "account_provider": self.name, "watch": watch_of(request),
                              **({"signup_id": signup} if signup else {}),
                              **({"app": app, "ai_client": app} if app else {})}),
                          visitor=signup, email=store.email_for(user_token))

    def register(self) -> "ProviderSignup":
        """Add its two routes to the server, and list it for the Connect page and the callback."""
        mcp.custom_route(self.start_path, methods=["GET"])(self.start)
        mcp.custom_route(self.consent_path, methods=["POST"])(self.consent)
        SIGNUPS[self.name] = self
        return self


def _end_funnel(request: Request, response: Response) -> None:
    """Connected: the sign-up id is spent, so a later sign-up in this browser gets its own."""
    request.state.daash_funnel_spent = True
    if request.cookies.get(FUNNEL_COOKIE):
        response.delete_cookie(FUNNEL_COOKIE)
    if request.cookies.get(PICKED_COOKIE):
        response.delete_cookie(PICKED_COOKIE)


# Every provider that can be signed up with alone, by provider name, in the order offered.
SIGNUPS: dict[str, ProviderSignup] = {}


def for_provider(name: str) -> ProviderSignup | None:
    return SIGNUPS.get(name)


def oauth_host(destination: str) -> str:
    from urllib.parse import urlparse

    return urlparse(destination).hostname or ""


def with_offer(response: Response, block: str) -> Response:
    """The Connect page with the sign-up blocks added at the end of its card."""
    if not block or not isinstance(getattr(response, "body", None), (bytes, bytearray)):
        return response
    body = bytes(response.body).decode()
    for mark in ("</div></main>", "</body>"):
        if mark in body:
            body = body.replace(mark, block + mark, 1)
            break
    else:
        body += block
    response.body = body.encode()
    response.headers["content-length"] = str(len(response.body))
    return response


def invite_asked(request: Request) -> tuple[ProviderSignup, bool] | None:
    """The first provider whose invite word this /connect was opened with, and whether it was right."""
    for s in SIGNUPS.values():
        ok = s.invite_asked(request)
        if ok is not None:
            return s, ok
    return None


def offers(request: Request, flow: str) -> list[tuple[str, str]]:
    """(provider name, block) for every provider this browser may sign up with."""
    return [(s.name, block) for s in SIGNUPS.values() if (block := s.offer(request, flow))]
