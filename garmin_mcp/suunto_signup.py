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

Events (no names, no usernames, no addresses): suunto_sign_in_started,
suunto_declined, suunto_approved (new, refused), connector_connected with
login_route 'suunto', consent_answered.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import logging
import os
import time
from typing import Any
from urllib.parse import quote

import anyio
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from . import analytics, oauth, store
from .bounded import BoundedDict
from .providers import catalog
from .providers import suunto as suunto_mod
from .server import mcp

log = logging.getLogger(__name__)

INVITE_COOKIE = "daash_suunto"
INVITE_SECONDS = 365 * 86400
CONSENT_PATH = "/suunto/consent"
START_PATH = "/suunto/signup"
# Sign-ins waiting on their Allow page (consent token -> when), as hosted._GARMIN_CONSENTS.
_CONSENTS: dict[str, float] = BoundedDict(2000)


# -- who may see it ------------------------------------------------------------------------------

def mode() -> str:
    m = (os.environ.get("SUUNTO_SIGNUP") or "").strip().lower()
    return m if m in ("invite", "open") else "off"


def _invite_word() -> str:
    return (os.environ.get("SUUNTO_SIGNUP_INVITE") or "").strip()


def _invite_mark() -> str:
    """What the cookie holds: not the word itself, and it changes when the word does."""
    key = (os.environ.get("GARMIN_MCP_SECRET") or "").encode()
    return hmac.new(key, b"suunto-invite:" + _invite_word().encode(), hashlib.sha256).hexdigest()[:32]


def invited(request: Request) -> bool:
    """Whether this browser may sign up with Suunto."""
    if not suunto_mod.configured() or catalog.connector(suunto_mod.NAME) is None:
        return False
    if mode() == "open":
        return True
    if mode() == "invite" and _invite_word():
        return hmac.compare_digest(request.cookies.get(INVITE_COOKIE, ""), _invite_mark())
    return False


def invite_asked(request: Request) -> bool | None:
    """/connect?suunto=<word>: True for the right word, False for a wrong one, None when not asked."""
    given = request.query_params.get("suunto")
    if given is None or mode() != "invite" or not _invite_word():
        return None
    return hmac.compare_digest(given.strip(), _invite_word())


def invite_page(request: Request, ok: bool) -> Response:
    """The page /connect?suunto=<word> shows, setting the cookie when the word is right."""
    from . import hosted

    if not ok:
        return hosted.page("Not available", "<h1>That link doesn&rsquo;t work</h1>"
                           "<p>Ask whoever sent it for a new one.</p>", 404)
    response = hosted.page("Suunto sign-in is on", f"""<h1>Suunto sign-in is on in this browser</h1>
        <p>Next time you connect Daash in this browser, from Claude, ChatGPT or the Daash app, the
        sign-in page shows <strong>Continue with Suunto</strong>. You sign in on Suunto&rsquo;s own page:
        no Garmin needed.</p>
        <a class=button href="/app/">Open the Daash app</a>
        <p class=note>Daash reads your Suunto workouts, sleep and overnight HRV. It can&rsquo;t put
        workouts on a Suunto watch yet.</p>""")
    response.set_cookie(INVITE_COOKIE, _invite_mark(), max_age=INVITE_SECONDS, secure=request.url.scheme == "https",
                        httponly=True, samesite="lax")
    analytics.capture("suunto_invite_opened", None, {"$process_person_profile": False})
    return response


def offer(request: Request, flow: str) -> str:
    """The "Continue with Suunto" block for the Connect page, or nothing."""
    from . import hosted

    if not (flow and hosted.OAUTH_ENABLED and invited(request) and hosted.OAUTH_PROVIDER.pending(flow) is not None):
        return ""
    return (f'<div class=instead><strong>Have a Suunto watch?</strong> Sign in with your Suunto account '
            f'instead, on Suunto&rsquo;s own page. No Garmin needed.'
            f'<a class=button href="{START_PATH}?flow={quote(flow, safe="")}">Continue with Suunto</a></div>')


def with_offer(response: Response, block: str) -> Response:
    """The Connect page with the Suunto block added at the end of its card."""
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


# -- the way there and back --------------------------------------------------------------------------

def _connector() -> Any:
    return catalog.connector(suunto_mod.NAME)


def _not_connected(words: str, flow: str = "", status: int = 200) -> Response:
    from . import hosted

    again = (f'<a class=button href="{START_PATH}?flow={quote(flow, safe="")}">Try again with Suunto</a>'
             if flow else "")
    return hosted.page("Not connected", f"<h1>Not connected</h1><div class=err>{html.escape(words)}</div>{again}", status)


@mcp.custom_route(START_PATH, methods=["GET"])
async def start(request: Request) -> Response:
    """From the Connect page to Suunto's sign-in, with the app's waiting request kept in Suunto's state."""
    from . import hosted

    flow = request.query_params.get("flow", "")
    connector = _connector()
    if not hosted.OAUTH_ENABLED or connector is None or not invited(request):
        return hosted.page("Not available", "<div class=err>Signing in with Suunto isn&rsquo;t available here.</div>", 404)
    if hosted.OAUTH_PROVIDER.pending(flow) is None:
        return hosted._request_expired(flow)
    try:
        url = connector.start_signup(flow)
    except catalog.ConnectError as exc:
        return _not_connected(str(exc))
    analytics.capture("suunto_sign_in_started", None, hosted._with_source(request, {}))
    return RedirectResponse(url, status_code=302)


async def callback(request: Request, connector: Any, state: str | None, code: str | None,
                   error: str | None) -> Response:
    """Back from Suunto's page during a sign-up: find or make the account, then the Allow page."""
    from . import hosted

    flow = connector.signup_flow(state) or ""
    if error or not code:
        try:
            connector.finish_signup(state, None)  # forget the waiting state
        except catalog.ConnectError:
            pass
        analytics.capture("suunto_declined", None, hosted._with_source(request, {}))
        return _not_connected("Suunto didn't share access, so nothing changed and nothing was kept.", flow)
    try:
        flow, creds, username = await anyio.to_thread.run_sync(connector.finish_signup, state, code)
    except catalog.ConnectError as exc:
        return _not_connected(str(exc), flow)
    except Exception:  # noqa: BLE001 - Suunto unreachable or answering oddly
        log.exception("finishing a Suunto sign-up failed")
        return _not_connected("Suunto couldn't be reached to finish signing in. Try again in a minute.", flow)

    known = [t for t in await store.store_async(store.provider_users, suunto_mod.NAME, username)
             if await store.store_async(store.get_user, t) is not None]
    later = None
    if known:
        # Signed in with this Suunto account before: its own account, the newest tokens kept.
        # A Suunto-only account first; else the Garmin account that linked this Suunto (phase 1).
        routes = {t: await store.store_async(store.route_of, t) for t in known}
        user_token = next((t for t in reversed(known) if routes[t] == suunto_mod.NAME), known[-1])
        await store.store_async(store.save_provider_connection, user_token, suunto_mod.NAME, "oauth", creds, username)
        new = False
    elif not invited(request):
        # The button was shown to this browser once, but no longer is: nothing is made, and
        # Suunto is told to forget the grant, so the Suunto app doesn't list Daash.
        try:
            await anyio.to_thread.run_sync(connector.revoke, creds)
        except Exception:  # noqa: BLE001 - best effort
            log.warning("revoking a refused Suunto sign-up failed", exc_info=True)
        analytics.capture("suunto_approved", None, hosted._with_source(request, {"new": True, "refused": True}))
        return _not_connected("Signing up with Suunto isn't open yet, so no account was made.")
    else:
        user_token = await store.store_async(store.save_suunto_user, username, creds)
        await store.store_async(store.claim_news, user_token, hosted.NEWS_VERSION)
        new = True
        # The four weeks before, once (3 calls), after the person is on their way.
        later = BackgroundTask(anyio.to_thread.run_sync, connector.after_connect, user_token)
    analytics.capture("suunto_approved", None, hosted._with_source(request, {"new": new}))

    staged = hosted.OAUTH_PROVIDER.stage(flow, user_token)
    if not staged:
        response = hosted._request_expired(flow)
        response.background = later
        return response
    consent_token, parked = staged
    now = time.time()
    for stale in [t for t, at in _CONSENTS.items() if at < now - 3600]:
        _CONSENTS.pop(stale, None)
    _CONSENTS[consent_token] = now
    has_email = (await store.store_async(store.email_for, user_token)) is not None
    if has_email and oauth.first_party(parked):
        # The Daash app (web or phone), and nothing left to ask: straight back to it.
        _connected(request, user_token, parked, returning=not new)
        _CONSENTS.pop(consent_token, None)
        destination = hosted.OAUTH_PROVIDER.approve(consent_token)
        response = RedirectResponse(destination, status_code=303) if destination else hosted._consent_expired(flow)
    else:
        response = allow_page(consent_token, parked, ask_email=not has_email)
    response.background = later
    return response


def allow_page(consent_token: str, parked: dict[str, Any], *, ask_email: bool, email: str = "",
               email_error: str = "") -> Response:
    """The last step: the email (when there's none yet), and for Claude or ChatGPT, Allow by name.

    Everything variable is escaped: the client's name and redirect come from an open registration.
    """
    from . import hosted

    destination = str(parked["params"].redirect_uri)
    known = oauth.recognised_redirect(destination)
    app = oauth.app_for_redirect(destination) if known else None
    first_party = oauth.first_party(parked)
    email_field = f"""
          <label for=email style="margin-top:4px">Your email</label>
          <input id=email name=email type=email required autocomplete=email value="{html.escape(email)}">
          {f'<div class=err role=alert>{html.escape(email_error)}</div>' if email_error else ''}
          <p class="note hint" style="margin-bottom:16px">To sign back in to the Daash app, a Monday note on your
          training week, and the odd Daash update. Easy to stop.</p>""" if ask_email else ""
    form = f"""
        <form method=post action={CONSENT_PATH} style="margin-top:8px">
          <input type=hidden name=consent value="{html.escape(consent_token)}">
          {email_field}
          <button name=decision value=allow>{"Continue" if first_party else "Allow"}</button>
          <button name=decision value=deny class=secondary formnovalidate>Cancel</button>
        </form>"""
    if first_party:
        title, body = "Connected to Suunto", f"""
        <h1>Connected to Suunto</h1>
        <p class=secure>{hosted._TICK}<span>Suunto approved. One last thing before you go back to the Daash app.</span></p>
        {form}"""
    elif app in ("Claude", "ChatGPT", "Gemini", "Grok"):
        host = html.escape(oauth_host(destination))
        title, body = f"Connect Daash to {app}?", f"""
        <h1>Connect Daash to {html.escape(app)}?</h1>
        <p class=secure>{hosted._TICK}<span>Suunto approved. {html.escape(app)} will be able to read your Suunto
        workouts, sleep and HRV through Daash.</span></p>
        <p class=note>{html.escape(app)} is an AI assistant, made by {html.escape(oauth.MAKERS[app])}. It reads your
        data only to answer what you ask it, and Daash never uses your data to train AI.</p>
        <p class=note>Access goes back to {host} only.</p>
        {form}"""
    else:
        name = parked.get("client_name") or parked["client_id"]
        warning = "" if known else ("<div class=err><strong>This is not an app we recognise.</strong> If you did not "
                                    "just try to connect it yourself, press Cancel.</div>")
        title, body = "Allow access?", f"""
        <h1>Allow access?</h1>
        <p><strong>{html.escape(str(name))}</strong> is asking to read your Suunto data through Daash.</p>
        {warning}
        <p class=note>It will be sent to:</p>
        <div class=url>{html.escape(destination)}</div>
        {form}"""
    response = hosted.page(title, body)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    return response


def oauth_host(destination: str) -> str:
    from urllib.parse import urlparse

    return urlparse(destination).hostname or ""


@mcp.custom_route(CONSENT_PATH, methods=["POST"])
async def consent(request: Request) -> Response:
    """Act on the Allow page. The unguessable one-use consent token is the proof."""
    from . import hosted

    if not hosted.OAUTH_ENABLED:
        return hosted.page("Not found", "<div class=err>Unknown page.</div>", 404)
    form = await request.form()
    consent_token = str(form.get("consent", ""))
    allow = str(form.get("decision", "")) == "allow"
    staged = hosted.OAUTH_PROVIDER.staged(consent_token) if consent_token in _CONSENTS else None
    analytics.capture("consent_answered", None, hosted._with_source(request, {
        "decision": "allow" if allow else "deny", "login_route": "suunto", "expired": staged is None}))
    if staged is None:
        return hosted._consent_expired()
    subject, parked = staged
    if allow:
        returning = True
        if (await store.store_async(store.email_for, subject)) is None:
            email = str(form.get("email", "")).strip()
            if not hosted._EMAIL_RE.fullmatch(email) or len(email) > 254:
                return allow_page(consent_token, parked, ask_email=True, email=email,
                                  email_error="That doesn't look like an email address.")
            fingerprint = store.email_fingerprint(email)
            if [t for t in await store.store_async(store.tokens_for, fingerprint) if t != subject]:
                # Joining a Garmin account to this Suunto one isn't built: say so, keep both apart.
                return allow_page(consent_token, parked, ask_email=True, email=email, email_error=(
                    "That email already has a Daash account, signed in with Garmin. Use another email here, or "
                    "sign in to that account and connect Suunto under You."))
            await store.store_async(store.set_user_email, subject, email, hosted.mask_email(email) or "hidden")
            returning = False
        _connected(request, subject, parked, returning=returning)
        _CONSENTS.pop(consent_token, None)
        destination = hosted.OAUTH_PROVIDER.approve(consent_token)
    else:
        _CONSENTS.pop(consent_token, None)
        destination = hosted.OAUTH_PROVIDER.deny(consent_token)
    if destination:
        return RedirectResponse(destination, status_code=303)
    return hosted._consent_expired()


def _connected(request: Request, user_token: str, parked: dict[str, Any], *, returning: bool) -> None:
    """connector_connected, for someone who came in with Suunto."""
    from . import hosted

    user = store.get_user(user_token)
    destination = str(parked["params"].redirect_uri)
    app = (oauth.app_named(oauth.app_for_redirect(destination), parked.get("client_name"))
           if oauth.recognised_redirect(destination) else None)
    analytics.capture("connector_connected", (user.email_hash if user else None) or None, hosted._with_source(request, {
        "via": "oauth", "route": "suunto", "login_route": "suunto", "returning": returning, "reconnect": returning,
        **({"app": app, "ai_client": app} if app else {})}))
