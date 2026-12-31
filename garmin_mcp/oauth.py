"""OAuth 2.1 for the hosted server, so the credential leaves the URL.

The first hosted design made the connector URL itself the credential. It worked,
and for a handful of friends it was a fair trade, but it has no way to expire or
revoke one client without revoking them all, and the secret travels somewhere it
is easy to leak: browser history, access logs, referrer headers, a screenshot.

Here the URL is public — everyone shares `/mcp` — and the credential is a bearer
token in an Authorization header. The MCP SDK implements the protocol itself
(`/authorize`, `/token`, `/register`, `/revoke` and the metadata documents); this
supplies the storage behind it and the one piece that is ours: the authorization
step is the existing Garmin sign-in.

The flow:

    Claude -> /authorize  ->  we park the request, redirect to our sign-in page
    person signs in to Garmin (and MFA, as before)
    we mint a one-use code and send them back to Claude
    Claude -> /token      ->  access token + refresh token, bound to that person

`subject` on every token is the user_token that owns the Garmin session, which
is what the request binding resolves back to.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from typing import Any
from urllib.parse import urlencode

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from . import analytics, store
from .bounded import BoundedDict

# How long an issued code lives before the app collects it: seconds, in practice.
CODE_TTL = 600
# How long a request from Claude or ChatGPT waits for the person to sign in to
# Garmin and press Allow. Nov 14: ten minutes wasn't enough. A wrong password,
# then checking it on connect.garmin.com, or waiting for a code by email, ran
# past it, and the sign-in that followed ended on "expired": 8 of the 10
# connections with no app behind them were redone from the start in ChatGPT
# or Claude. Half an hour covers that, and the request is still one use only.
# Dec 20: an hour. Half an hour still ran out on people who left to reset their
# Garmin password and came back to a timed-out page. The stores below stay
# capped by count (BoundedDict), so a longer life can't grow them past that.
PENDING_TTL = 3600
# Which app an expired request was for, so the page can say where to start
# again ("in ChatGPT", not "in Claude"). The app's name only, for a day.
FLOW_APP_TTL = 86400
ACCESS_TTL = 3600
# A year, counted from the last renewal rather than from sign-in: every refresh
# issues a new token with a new year. Connecting is meant to be done once, so a
# break for injury or an off-season must not end it. Only a connection nobody
# has touched in a year lapses, and Disconnect or a fresh sign-in still ends
# one immediately.
REFRESH_TTL = 60 * 60 * 24 * 365
# How long a refresh token still works after it has been exchanged. Claude can
# send the same refresh twice, from two requests that both found the access
# token expired, or retry one whose answer it never received. With no grace
# the second exchange fails and Claude reports the connection as expired,
# which only signing in again fixes. Two minutes covers that and keeps a
# stolen token worth no more than it was.
REFRESH_REUSE_GRACE = store.ROTATION_GRACE

# Authorization requests waiting for someone to finish signing in. In memory on
# purpose: a restart just means starting the sign-in again, and nothing here
# outlives the attempt.
_PENDING_AUTH: dict[str, dict[str, Any]] = BoundedDict(20000)

# Sign-ins that succeeded and are waiting for the person to approve the client
# on the consent page. Separate from _PENDING_AUTH because the Garmin session
# already exists by this point; only the handover to the client is outstanding.
_AWAITING_CONSENT: dict[str, dict[str, Any]] = BoundedDict(20000)

# flow -> (app name, when): outlives the request itself; see FLOW_APP_TTL.
_FLOW_APPS: dict[str, tuple[str, float]] = BoundedDict(20000)

# flow -> when, for the Daash app's sign-ins that go back to the phone app
# rather than the web app (Dec 20). Both are "Daash app" in _FLOW_APPS; this
# is how a timed-out page knows to send the person back to the phone. Same
# life and the same ceiling as _FLOW_APPS, a float per entry.
_NATIVE_FLOWS: dict[str, float] = BoundedDict(20000)

# Where a code may be sent without comment. Anything else still works, because
# refusing an unrecognised client would break ChatGPT and whatever comes next,
# but the consent page says loudly where it is going.
CLAUDE_CALLBACK = "https://claude.ai/api/mcp/auth_callback"
# ChatGPT sends each person's connection back to its own address: this fixed
# part, then an ID for that one connector (seen Oct 14: .../oauth/FEJSMEKkIk6j).
# Matched exactly apart from the ID, so no other path on chatgpt.com counts.
CHATGPT_CALLBACK = re.compile(r"https://chatgpt\.com/connector/oauth/[A-Za-z0-9_-]{1,64}")
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
# Gemini (gemini.google.com custom apps) and Grok (grok.com/connectors), Nov 13:
# their exact callback paths aren't published, so a return address on that
# host over https, with no query or fragment to carry the code on elsewhere,
# counts as theirs. Claude and ChatGPT keep their exact shapes above.
FIRST_PARTY_HOSTS = {"gemini.google.com": "Gemini", "grok.com": "Grok"}
# Who makes each assistant, as the page before Allow says it.
MAKERS = {"Claude": "Anthropic", "ChatGPT": "OpenAI", "Gemini": "Google", "Gemini CLI": "Google", "Grok": "xAI"}


def _extra_redirects() -> set[str]:
    raw = os.environ.get("GARMIN_MCP_ALLOWED_REDIRECTS", "")
    return {u.strip() for u in raw.split(",") if u.strip()}


def strict_redirects() -> bool:
    """Refuse unrecognised redirect targets outright rather than warning.

    Off by default: the set of legitimate MCP clients is still growing, and a
    hard list would lock out ChatGPT before anyone noticed. Worth turning on
    once the clients in use here are known.
    """
    return os.environ.get("GARMIN_MCP_STRICT_REDIRECTS", "").strip() == "1"


def app_callback() -> str | None:
    """Where the companion app at /app collects its sign-in, on this server."""
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    return f"{base}/app/callback" if base else None


# The companion app's client id. Registration hands out random ids, so no
# one else can register this one: a sign-in for it, sent to the app's own
# callback, is Daash signing in to Daash and needs no consent screen.
APP_CLIENT_ID = store.APP_CLIENT_ID
# Where the native app (iOS and Android) collects its sign-in: its own URL
# scheme, opened by the system browser sheet the app signs in through. The
# same client id as the web app, so everything that asks "has this person
# used the app" counts the phone app too. Reserved: no other client may
# register it (see register_client), so a code with no consent screen can
# only ever go back to Daash.
NATIVE_SCHEME = "daash"
NATIVE_CALLBACK = f"{NATIVE_SCHEME}://oauth/callback"


def ensure_app_client() -> None:
    """Register the companion app as a client of this server, pointing at its callbacks:
    the web app's page on this server, and the native app's own scheme."""
    callback = app_callback()
    if not callback:
        return
    client = OAuthClientInformationFull(
        client_id=APP_CLIENT_ID, client_name="Daash app", redirect_uris=[callback, NATIVE_CALLBACK],
        grant_types=["authorization_code", "refresh_token"], response_types=["code"],
        token_endpoint_auth_method="none",
    )
    store.save_oauth_client(APP_CLIENT_ID, client.model_dump_json())


def first_party(parked: dict[str, Any] | None) -> bool:
    """Whether a waiting sign-in is the companion app's own, back to its own callback
    (the web app's page, or the native app's scheme)."""
    if not parked or parked.get("client_id") != APP_CLIENT_ID:
        return False
    return str(parked["params"].redirect_uri) in {app_callback(), NATIVE_CALLBACK}


def native_app(parked: dict[str, Any] | None) -> bool:
    """Whether a waiting sign-in is the native app's, back to its own scheme."""
    return first_party(parked) and str(parked["params"].redirect_uri) == NATIVE_CALLBACK  # type: ignore[index]


def _native_scheme(uri: str) -> bool:
    from urllib.parse import urlparse

    return urlparse(str(uri)).scheme.lower() == NATIVE_SCHEME


def app_for_redirect(uri: str) -> str:
    """Which app a sign-in is for, read from where its code is sent.

    For the reports: whether people use Daash from Claude, ChatGPT or
    something else. The redirect decides where the code goes, so unlike the
    name an app declares about itself at registration, it can't be dressed up.
    """
    from urllib.parse import urlparse

    parsed = urlparse(str(uri))
    host = (parsed.hostname or "").lower()
    if str(uri) in (app_callback(), NATIVE_CALLBACK):
        return "Daash app"
    if parsed.scheme == "http" and host in LOOPBACK_HOSTS:
        return "Desktop or command line"
    for app, domains in (("Claude", ("claude.ai", "claude.com")), ("ChatGPT", ("chatgpt.com", "openai.com")),
                         ("Grok", ("grok.com", "x.ai")), ("Gemini", ("gemini.google.com",))):
        if any(host == d or host.endswith("." + d) for d in domains):
            return app
    return "Other"


def app_named(app: str, client_name: str | None) -> str:
    """The Gemini CLI says its name when it registers; on its own its local
    callback reads as any desktop or command-line client."""
    if app == "Desktop or command line" and "gemini" in str(client_name or "").lower():
        return "Gemini CLI"
    return app


def app_for_flow(flow: str) -> str | None:
    """The app a sign-in in progress is for, while its request is parked."""
    entry = _PENDING_AUTH.get(flow)
    if not entry:
        return None
    return app_named(app_for_redirect(entry["params"].redirect_uri), entry.get("client_name"))


def app_once_for(flow: str) -> str | None:
    """The app a request was for, even once it has expired or been used."""
    if not flow:
        return None
    live = app_for_flow(flow)
    if live:
        return live
    remembered = _FLOW_APPS.get(flow)
    return remembered[0] if remembered else None


def native_once(flow: str) -> bool:
    """Whether a request was the phone app's own sign-in, even once it has expired."""
    if not flow:
        return False
    return native_app(_PENDING_AUTH.get(flow)) or flow in _NATIVE_FLOWS


def expired(flow: str) -> bool:
    """A request that came from an app and has since run out, rather than one never made."""
    _sweep()
    return bool(flow) and flow not in _PENDING_AUTH and flow in _FLOW_APPS


_APP_FOR_CLIENT: dict[str, str] = BoundedDict(20000)


def app_for_client(client_id: str) -> str:
    """The app a registered client is, from the redirects it registered."""
    if client_id not in _APP_FOR_CLIENT:
        raw = store.load_oauth_client(client_id)
        uris: list[str] = []
        name = None
        if raw:
            try:
                info = json.loads(raw)
                uris, name = info.get("redirect_uris") or [], info.get("client_name")
            except (ValueError, AttributeError):
                uris = []
        apps = {app_for_redirect(u) for u in uris}
        found = apps.pop() if len(apps) == 1 else ("Other" if apps else "Unknown")
        _APP_FOR_CLIENT[client_id] = app_named(found, name)
    return _APP_FOR_CLIENT[client_id]


def app_for_user(user_token: str) -> str | None:
    """Claude or ChatGPT: whichever of the two the account used Daash from last.

    Not simply the newest sign-in: the Daash app renews its own every hour it's
    open, and a ChatGPT-only runner was being sent to Claude (Nov 3).
    """
    for client in store.clients_by_use(user_token):
        app = app_for_client(client)
        if app in ("Claude", "ChatGPT"):
            return app
    return None


def assistant_for_user(user_token: str) -> str | None:
    """The AI app (Claude, ChatGPT, Gemini or Grok) the account used Daash from last, for an
    email that names it (BAR-69). None when they only use the Daash app."""
    from .welcome import ASSISTANTS

    for client in store.clients_by_use(user_token):
        app = app_for_client(client)
        if app in ASSISTANTS:
            return app
    return None


def recognised_redirect(uri: str) -> bool:
    """Whether a code going here is business as usual.

    Loopback covers the desktop and CLI clients, which register a callback on
    an arbitrary local port and cannot be listed in advance.
    """
    from urllib.parse import urlparse

    uri = str(uri)
    if uri == CLAUDE_CALLBACK or CHATGPT_CALLBACK.fullmatch(uri) or uri in _extra_redirects():
        return True
    if uri in (app_callback(), NATIVE_CALLBACK):
        return True
    parsed = urlparse(uri)
    if (parsed.scheme == "https" and parsed.hostname in FIRST_PARTY_HOSTS and not parsed.query
            and not parsed.fragment and not parsed.username and parsed.port is None and "@" not in uri):
        return True
    return parsed.scheme == "http" and parsed.hostname in LOOPBACK_HOSTS


# The address Daash is listed under in ChatGPT's and Claude's app directories.
# It is the same server as /mcp, for accounts that sign up by approving Daash
# on Garmin's own page: clients find it through its own resource metadata,
# ask for a token for it by name (RFC 8707), and that name is how a sign-in
# is known to have come from a directory.
LISTED_PATH = "/listed/mcp"
# The same server again, for a link that always gets the Garmin email and
# password form: someone sent here wants their whole history from day one,
# which Garmin's own sign-in doesn't give on Starter access. Known the same
# way, by the resource name the client asks for.
PASSWORD_PATH = "/password/mcp"
NAMED_PATHS = (LISTED_PATH, PASSWORD_PATH)
# The usual address, which clients also find metadata for by its own path.
MCP_PATH = "/mcp"


def _sweep() -> None:
    now = time.time()
    cutoff = now - PENDING_TTL
    for key, value in list(_PENDING_AUTH.items()):
        if value["started"] < cutoff:
            _PENDING_AUTH.pop(key, None)
    for key, value in list(_AWAITING_CONSENT.items()):
        if value["started"] < cutoff:
            _AWAITING_CONSENT.pop(key, None)
    for key, (_, at) in list(_FLOW_APPS.items()):
        if at < now - FLOW_APP_TTL:
            _FLOW_APPS.pop(key, None)
    for key, at in list(_NATIVE_FLOWS.items()):
        if at < now - FLOW_APP_TTL:
            _NATIVE_FLOWS.pop(key, None)


def _issued_for(resource: str | None) -> str | None:
    """The resource a token is stamped with.

    A token asked for by the listed address is stamped with this server's own
    resource: the listed address is the same endpoint, and the SDK accepts a
    token only for exactly the resource it serves. Its name has done its job
    by then, at /authorize.
    """
    if not resource or str(resource).rstrip("/").endswith(NAMED_PATHS) or _is_own_mcp(resource):
        return _own_resource()
    return resource


def _is_own_mcp(resource: str) -> bool:
    """Whether a client asked for this server's /mcp address by name (Nov 27).

    Clients look for the metadata at /.well-known/oauth-protected-resource/mcp
    first, find /mcp named as the resource there, and ask for a token for it.
    It is the same endpoint, so the token is stamped with this server's own
    resource, as a named address's is.
    """
    own = _own_resource()
    return bool(own) and str(resource).rstrip("/") == f"{own.rstrip('/')}{MCP_PATH}"


def _own_resource() -> str | None:
    """This server's identity as an OAuth resource, in the SDK's canonical form.

    Tokens are bound to it so one minted for somewhere else cannot be replayed
    here. A client that asks for no resource still gets a token stamped with
    ours, rather than an unbound one that the audience check then refuses.
    """
    base = os.environ.get("GARMIN_MCP_BASE_URL", "").strip().rstrip("/")
    if not base:
        return None
    from mcp.shared.auth_utils import resource_url_from_server_url
    from pydantic import AnyHttpUrl

    return resource_url_from_server_url(AnyHttpUrl(base))


# When each account's app last collected its sign-in, by user token, since
# this process started: the hosted server emails someone whose app approved on
# Garmin's page but never collected it (Oct 31, Claude's iPhone app, 4 times).
COLLECTED: dict[str, float] = BoundedDict(20000)

# Called with the account's token when an app or a connector collects a new sign-in, not a renewal (Dec 31).
# hosted.py puts welcome_signed_in here. It must return at once.
on_signed_in: Any = None


class GarminOAuthProvider(OAuthAuthorizationServerProvider):
    """Storage and the Garmin sign-in step; the SDK does the protocol."""

    # -- clients ----------------------------------------------------------

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        raw = await store.store_async(store.load_oauth_client, client_id)
        return OAuthClientInformationFull.model_validate_json(raw) if raw else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        # The native app's scheme belongs to Daash's own client, whatever
        # strict_redirects() says: a sign-in for it skips the consent screen.
        for uri in client_info.redirect_uris or []:
            if _native_scheme(str(uri)):
                raise RegistrationError(
                    error="invalid_redirect_uri",
                    error_description=f"{uri} is reserved for the Daash app.",
                )
        if strict_redirects():
            for uri in client_info.redirect_uris or []:
                if not recognised_redirect(str(uri)):
                    raise RegistrationError(
                        error="invalid_redirect_uri",
                        error_description=(
                            f"{uri} is not an allowed redirect for this server."
                        ),
                    )
        await store.store_async(store.save_oauth_client, client_info.client_id, client_info.model_dump_json())

    # -- authorization ----------------------------------------------------

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        """Park the request and send the person to sign in to Garmin.

        Returning a URL rather than a code: nothing can be issued until we know
        whose Garmin account this is, and finding that out means a password and
        possibly a code from their email.
        """
        _sweep()
        flow = secrets.token_urlsafe(24)
        _PENDING_AUTH[flow] = {
            "client_id": client.client_id,
            # Kept for the consent page. Self-declared at registration, so it
            # is shown as a claim rather than trusted, alongside the redirect
            # that actually determines where the code goes.
            "client_name": getattr(client, "client_name", None),
            "params": params,
            "started": time.time(),
            # Asked for by the listed address: Garmin's own sign-in only.
            "listed": str(params.resource or "").rstrip("/").endswith(LISTED_PATH),
            # Asked for by the password address: the password form only.
            "password": str(params.resource or "").rstrip("/").endswith(PASSWORD_PATH),
        }
        app = app_for_flow(flow)
        if app:
            _FLOW_APPS[flow] = (app, time.time())
        if native_app(_PENDING_AUTH[flow]):
            _NATIVE_FLOWS[flow] = time.time()
        return f"/connect?{urlencode({'flow': flow})}"

    def pending(self, flow: str) -> dict[str, Any] | None:
        _sweep()
        return _PENDING_AUTH.get(flow)

    def listed(self, flow: str) -> bool:
        """Whether a waiting sign-in came from the address in the app directories."""
        entry = self.pending(flow) if flow else None
        return bool(entry and entry.get("listed"))

    def password_only(self, flow: str) -> bool:
        """Whether a waiting sign-in came from the password address."""
        entry = self.pending(flow) if flow else None
        return bool(entry and entry.get("password"))

    def stage(self, flow: str, subject: str) -> tuple[str, dict[str, Any]] | None:
        """Sign-in succeeded; hold the handover until the person approves it.

        Registration is open to anyone, so a client asking for this code is not
        evidence that the person wanted it. Somebody can register a client
        pointing anywhere, send a crafted /authorize link, and collect a code
        from a sign-in that looked entirely normal on our own domain. PKCE does
        not help, because the attacker is the client and holds the verifier.

        The defence is that the person has to see who is asking and where the
        code goes, and say yes.
        """
        _sweep()
        entry = _PENDING_AUTH.get(flow)
        if entry is None:
            return None
        token = secrets.token_urlsafe(32)
        _AWAITING_CONSENT[token] = {
            "flow": flow,
            "subject": subject,
            "started": time.time(),
        }
        return token, entry

    def staged_subject(self, consent_token: str) -> str | None:
        """Whose sign-in a consent token holds, without spending the token."""
        entry = _AWAITING_CONSENT.get(consent_token)
        return entry["subject"] if entry else None

    def staged(self, consent_token: str) -> tuple[str, dict[str, Any]] | None:
        """(subject, the parked request) behind a consent token, without spending it."""
        _sweep()
        entry = _AWAITING_CONSENT.get(consent_token)
        parked = _PENDING_AUTH.get(entry["flow"]) if entry else None
        return (entry["subject"], parked) if entry and parked else None

    def restage(self, consent_token: str, subject: str) -> bool:
        """Point a waiting consent at another account: the one a Garmin approval was just joined to."""
        entry = _AWAITING_CONSENT.get(consent_token)
        if entry is None:
            return False
        entry["subject"] = subject
        return True

    def approve(self, consent_token: str) -> str | None:
        """Consent given: mint the code and hand back the return URL."""
        entry = _AWAITING_CONSENT.pop(consent_token, None)
        if entry is None:
            return None
        return self.complete(entry["flow"], entry["subject"])

    def deny(self, consent_token: str) -> str | None:
        """Consent refused: tell the client so, rather than leaving it hanging.

        The Garmin session stays; refusing a client is not disconnecting.
        """
        entry = _AWAITING_CONSENT.pop(consent_token, None)
        if entry is None:
            return None
        parked = _PENDING_AUTH.pop(entry["flow"], None)
        if parked is None:
            return None
        params: AuthorizationParams = parked["params"]
        returned = {
            "error": "access_denied",
            "error_description": "The person refused this client.",
        }
        if params.state:
            returned["state"] = params.state
        separator = "&" if "?" in str(params.redirect_uri) else "?"
        return f"{params.redirect_uri}{separator}{urlencode(returned)}"

    def complete(self, flow: str, subject: str) -> str | None:
        """Sign-in finished: mint a one-use code and hand back the return URL."""
        entry = _PENDING_AUTH.pop(flow, None)
        if entry is None:
            return None
        params: AuthorizationParams = entry["params"]

        code = secrets.token_urlsafe(32)
        record = AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=time.time() + CODE_TTL,
            client_id=entry["client_id"],
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject=subject,
        )
        store.save_oauth_code(
            code, record.model_dump_json(), int(record.expires_at)
        )

        returned = {"code": code}
        if params.state:
            returned["state"] = params.state
        separator = "&" if "?" in str(params.redirect_uri) else "?"
        return f"{params.redirect_uri}{separator}{urlencode(returned)}"

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        raw = await store.store_async(store.take_oauth_code, authorization_code)
        if not raw:
            return None
        record = AuthorizationCode.model_validate_json(raw)
        # A code belongs to the client it was issued to, and to no other.
        if record.client_id != client.client_id:
            return None
        if record.expires_at < time.time():
            return None
        return record

    # -- tokens -----------------------------------------------------------

    def _issue_new(self, **kwargs: Any) -> OAuthToken:
        """_issue, for a sign-in and not a renewal."""
        issued = self._issue(**kwargs)
        if on_signed_in is not None:
            on_signed_in(kwargs["subject"])
        return issued

    def _issue(
        self, *, client_id: str, subject: str, scopes: list[str], resource: str | None,
        parent_hash: str | None = None,
    ) -> OAuthToken:
        access = secrets.token_urlsafe(32)
        refresh = secrets.token_urlsafe(32)
        now = int(time.time())
        store.save_oauth_token(
            access, kind="access", client_id=client_id, subject=subject,
            scopes=" ".join(scopes), resource=resource, expires_at=now + ACCESS_TTL, parent_hash=parent_hash,
        )
        store.save_oauth_token(
            refresh, kind="refresh", client_id=client_id, subject=subject,
            scopes=" ".join(scopes), resource=resource, expires_at=now + REFRESH_TTL, parent_hash=parent_hash,
        )
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=ACCESS_TTL,
            refresh_token=refresh,
            scope=" ".join(scopes) or None,
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        # The last step of connecting, done by Claude or ChatGPT itself: without
        # it a person approved on our page but the app never got through.
        user = await store.store_async(store.get_user, authorization_code.subject or "")
        COLLECTED[authorization_code.subject or ""] = time.time()
        analytics.capture("connector_token_issued", (user.email_hash or user.user_token) if user else None,
                          {"client": app_for_client(client.client_id)})
        return await store.store_async(  # two writes: off the event loop (Dec 13)
            self._issue_new,
            client_id=client.client_id,
            subject=authorization_code.subject or "",
            scopes=authorization_code.scopes,
            resource=_issued_for(authorization_code.resource),
        )

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        # Looked at first: load_oauth_token deletes an expired row as it reads it.
        seen = await store.store_async(store.peek_oauth_token, refresh_token, "refresh")
        row = await store.store_async(store.load_oauth_token, refresh_token, "refresh")
        if not row or row["client_id"] != client.client_id:
            gone = None if seen else await store.store_async(store.retired_token, refresh_token)
            await store.store_async(_refresh_refused, seen, client.client_id, gone)  # reads the account
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=row["client_id"],
            scopes=row["scopes"],
            expires_at=row["expires_at"],
            resource=row["resource"],
            subject=row["subject"],
        )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        # The old refresh token keeps working until the app uses what this
        # renewal gives it (store.load_oauth_token retires it then, after
        # REFRESH_REUSE_GRACE). Nov 18: it used to stop two minutes after the
        # exchange whether or not the reply arrived, so a reply lost to a
        # restart or a dropped connection cut the person off for good, and
        # they had to connect again (15 refused renewals in five days).
        # Pairs minted from it before and never used are left to expire: one
        # may yet be the pair the app kept, if this request was a stray
        # duplicate.
        parent = store.token_hash(refresh_token.token)
        return await store.store_async(
            self._issue,
            client_id=client.client_id,
            subject=refresh_token.subject or "",
            scopes=scopes or refresh_token.scopes,
            resource=_issued_for(refresh_token.resource),
            parent_hash=parent,
        )

    def issue_for_app(self, subject: str) -> OAuthToken:
        """Tokens for the companion app, for a sign-in it proved another way:
        a code from the chat's Open in Daash link, or one sent by email."""
        return self._issue_new(client_id=APP_CLIENT_ID, subject=subject, scopes=[], resource=_issued_for(None))

    async def load_access_token(self, token: str) -> AccessToken | None:
        row = await store.store_async(store.load_oauth_token, token, "access")
        if not row:
            return None
        return AccessToken(
            token=token,
            client_id=row["client_id"],
            scopes=row["scopes"],
            expires_at=row["expires_at"],
            resource=row["resource"],
            subject=row["subject"],
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        await store.store_async(store.delete_oauth_token, token.token)


def _refresh_refused(seen: dict | None, client_id: str, gone: dict | None = None) -> None:
    """Report a refused refresh: to Claude it is a connection that has expired.

    Nothing else shows it. The person sees "connection expired" in Claude and
    the server only answered 400, so this is how a broken link gets noticed
    before someone has to message about it. A token deleted already is
    explained by store.oauth_retired (Nov 18: all fifteen refusals of the
    week before said "unknown", with no one's name on them): retired_rotated,
    retired_disconnected, retired_garmin_lapsed, retired_account_gone,
    retired_revoked or retired_expired; never_seen when Daash has no record.
    """
    if gone:
        reason = f"retired_{gone['reason']}"
    elif not seen:
        reason = "never_seen"
    elif seen["client_id"] != client_id:
        reason = "other_client"
    elif seen["expires_at"] is not None and seen["expires_at"] < (seen["created_at"] or 0) + REFRESH_TTL - 60:
        reason = "reused_after_rotation"
    else:
        reason = "expired"
    subject = (seen or gone or {}).get("subject")
    user = store.get_user(subject) if subject else None
    props: dict[str, Any] = {"reason": reason, "client": app_for_client(client_id)}
    if gone:
        props["hours_since_retired"] = round((time.time() - gone["retired_at"]) / 3600, 1)
    if user:
        props["account"] = user.email_masked
    person = (user.email_hash or user.user_token) if user else (gone or {}).get("person")
    analytics.capture("connection_refresh_refused", person, props)
