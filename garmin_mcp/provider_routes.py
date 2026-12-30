"""Connecting and disconnecting providers besides Garmin, from the app (providers/catalog.py).

Each provider's card shows only to people its flag is on for (provider_intervals_enabled:
Daash's own accounts and the PostHog flag; Bart first). Everyone else gets the
same 404 an unknown /app/api/ path gives, so nothing says the provider exists.

  GET  /app/api/providers                    the cards this person may see
  POST /app/api/providers/{name}/connect     {auth, credentials}: checked with the provider, stored encrypted
  POST /app/api/providers/{name}/disconnect  revoked where the provider can, then deleted
  POST /app/api/providers/{name}/authorize   OAuth: the provider's sign-in page to send the person to
  GET  /app/connect/{name}/callback          OAuth: the provider sends them back here with a code
  POST /app/connect/{name}/notify            webhooks: the provider pushes new data (Suunto), signed

OAuth (Intervals.icu): the app asks /authorize for the address, the person
approves at the provider, and the callback swaps the code for a token on the
server, stores it encrypted, and sends them back to the You screen with a
sentence saying how it went. The callback carries no Daash sign-in of its own:
it is bound to the person by the `state` that /authorize handed out to them.

The credentials are checked by the provider's Connector before anything is
stored. No adapter registered yet means Connect answers plainly that it isn't
ready: nothing is stored, nothing is guessed about the provider's API.

Events (the account's email goes on the person's PostHog profile when they connect, never on
these): provider_connected, provider_disconnected and provider_error, each with
the provider and, for errors, the kind; never the credentials.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import anyio
from starlette.requests import Request
from starlette.background import BackgroundTask
from starlette.responses import RedirectResponse, Response

from . import analytics, store
from . import app as app_routes
from .providers import catalog
from .server import mcp

log = logging.getLogger(__name__)

PREFIX = app_routes.API_PREFIX + "providers"
NOT_FOUND = {"error": "Not found"}


def _who() -> str | None:
    from . import official

    return official.current()


def _subject(user_token: str) -> str:
    user = store.get_user(user_token)
    return (user.email_hash if user and user.email_hash else None) or user_token


def _flag_on(flag: str, subject: str | None) -> bool:
    if not subject:
        return False
    return analytics.distinct_id(subject) in analytics.internal_ids() or analytics.flag_on(flag, subject)


def visible_to(user_token: str | None) -> list[catalog.Listing]:
    """The providers this person may see. None outside a signed-in request, or for the local server."""
    user = store.get_user(user_token) if user_token and user_token != "local" else None
    if user is None:
        return []
    shown = catalog.visible(_subject(user_token), _flag_on)  # type: ignore[arg-type]
    # The provider a Suunto-only account signed up with is theirs, flag or not (phase 2).
    own = catalog.listing(user.default_provider) if user.default_provider else None
    if own is not None and own not in shown:
        shown = [l for l in catalog.CATALOG.values() if l in shown or l is own]
    return shown


def card(user_token: str, l: catalog.Listing) -> dict[str, Any]:
    """One provider as the Connections card draws it."""
    conn = store.provider_connection(user_token, l.name)
    state = "connect" if conn is None else "live" if conn.status == "connected" else "reconnect"
    return {
        "name": l.name, "label": l.label, "via": l.via, "explainer": l.explainer, "auth": list(l.auth),
        "state": state,
        "words": {"connect": "Not connected", "live": f"Connected to {l.label}", "reconnect": "Reconnect needed"}[state],
        "error": conn.last_error if conn and conn.status != "connected" else None,
        "since": conn.created_at if conn else None,
        "can_connect": catalog.connector(l.name) is not None,
    }


def you_rows(user_token: str | None) -> list[dict[str, Any]]:
    """Rows for the You screen's Connections group (app.you_payload); empty when no provider is visible."""
    rows = []
    for l in visible_to(user_token):
        c = card(user_token, l)  # type: ignore[arg-type]
        rows.append({"l": l.label, "action": f"provider-{l.name}",
                     **({"v": "Live", "tone": "ok", "sub": l.via} if c["state"] == "live" else
                        {"v": "Reconnect", "tone": "red", "sub": c["error"] or "Reconnect needed"} if c["state"] == "reconnect" else
                        {"v": "Connect", "tone": "red", "sub": l.explainer})})
    return rows


def _track(event: str, user_token: str, properties: dict[str, Any], email: str | None = None) -> None:
    app_routes._track(event, {k: v for k, v in properties.items() if v is not None}, user_token, email=email)


def provider_failed(user_token: str, provider: str, kind: str, words: str | None = None) -> None:
    """For adapters: the provider refused or failed for this person. Marks the card
    Reconnect needed when the grant itself is gone, and reports the kind."""
    if kind in ("auth_revoked", "auth_expired"):
        store.mark_provider_error(user_token, provider, words or "Reconnect needed")
    _track("provider_error", user_token, {"provider": provider, "error_type": kind})


def _gate(name: str | None = None) -> tuple[str, catalog.Listing | None] | None:
    user_token = _who()
    shown = visible_to(user_token)
    if not shown:
        return None
    if name is None:
        return user_token, None  # type: ignore[return-value]
    l = next((x for x in shown if x.name == name), None)
    return (user_token, l) if l else None  # type: ignore[return-value]


def _not_found() -> Response:
    return app_routes._json(dict(NOT_FOUND), 404)


async def _body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


@mcp.custom_route(PREFIX, methods=["GET"])
async def api_providers(request: Request) -> Response:
    gate = _gate()
    if gate is None:
        return _not_found()
    user_token, _ = gate
    return app_routes._json({"providers": [card(user_token, l) for l in visible_to(user_token)]})


@mcp.custom_route(PREFIX + "/{name}/connect", methods=["POST"])
async def api_connect(request: Request) -> Response:
    gate = _gate(request.path_params["name"])
    if gate is None:
        return _not_found()
    user_token, l = gate
    assert l is not None
    body = await _body(request)
    auth = str(body.get("auth") or "")
    credentials = body.get("credentials")
    if auth not in l.auth:
        return app_routes._json({"error": f"{l.label} connects by {' or '.join(a.replace('_', ' ') for a in l.auth)}."}, 400)
    if not isinstance(credentials, dict) or not credentials:
        return app_routes._json({"error": "Nothing to connect with."}, 400)
    connector = catalog.connector(l.name)
    if connector is None:
        return app_routes._json({"error": f"Connecting {l.label} isn't ready yet. Nothing was stored."}, 409)
    try:
        external_id = connector.verify(auth, credentials)
    except catalog.ConnectError as exc:
        _track("provider_error", user_token, {"provider": l.name, "error_type": "refused", "auth": auth})
        return app_routes._json({"error": str(exc) or f"{l.label} didn't accept that."}, 400)
    except Exception:  # noqa: BLE001 - the provider was unreachable or answered oddly
        log.exception("connecting %s failed", l.name)
        _track("provider_error", user_token, {"provider": l.name, "error_type": "unreachable", "auth": auth})
        return app_routes._json({"error": f"{l.label} didn't answer. Try again in a moment."}, 502)
    again = await store.store_async(store.provider_connection, user_token, l.name) is not None
    await store.store_async(store.save_provider_connection, user_token, l.name, auth, credentials, external_id)
    _track("provider_connected", user_token, {"provider": l.name, "auth": auth, "reconnect": again or None},
           email=await store.store_async(store.email_for, user_token))
    return app_routes._json({"provider": card(user_token, l), "message": f"Connected to {l.label}."})


@mcp.custom_route(PREFIX + "/{name}/disconnect", methods=["POST"])
async def api_disconnect(request: Request) -> Response:
    gate = _gate(request.path_params["name"])
    if gate is None:
        return _not_found()
    user_token, l = gate
    assert l is not None
    if await store.store_async(store.route_of, user_token) == l.name:
        # A Suunto-only account signs in with Suunto: unlinking it would leave an account with no
        # way in and no data. Deleting the account (You, Delete) deauthorizes and forgets it all.
        return app_routes._json({"error": f"{l.label} is how you sign in to Daash, so it can't be disconnected "
                                          "on its own. To stop, delete your Daash account under You."}, 409)
    conn = store.provider_connection(user_token, l.name)
    connector = catalog.connector(l.name)
    if conn is not None and connector is not None:
        try:
            connector.revoke(conn.credentials)
        except Exception:  # noqa: BLE001 - Daash forgets it anyway; the provider's side is best effort
            log.warning("revoking %s failed", l.name, exc_info=True)
            _track("provider_error", user_token, {"provider": l.name, "error_type": "revoke_failed"})
    gone = await store.store_async(store.delete_provider_connection, user_token, l.name)
    _forget(user_token, l.name)
    if gone:
        _track("provider_disconnected", user_token, {"provider": l.name})
    return app_routes._json({"provider": card(user_token, l),
                             "message": f"Disconnected from {l.label}. Daash deleted what it kept from it."})


YOU_SCREEN = "/app/#/you"


def _forget(user_token: str, name: str) -> None:
    """Drop what the provider's adapter remembered for this person (after connecting or disconnecting)."""
    from . import server as server_mod

    reader = server_mod.PROVIDER_READERS.get(name)
    if reader is not None:
        reader.forget(user_token)


def _back_to_you(words: str) -> Response:
    """Back to the You screen, with a sentence for it to show once."""
    return RedirectResponse(f"{YOU_SCREEN}?said={quote(words)}", status_code=302)


@mcp.custom_route(PREFIX + "/{name}/authorize", methods=["POST"])
async def api_authorize(request: Request) -> Response:
    gate = _gate(request.path_params["name"])
    if gate is None:
        return _not_found()
    user_token, l = gate
    assert l is not None
    connector = catalog.connector(l.name)
    if connector is None or not hasattr(connector, "start"):
        return app_routes._json({"error": f"Connecting {l.label} isn't ready yet. Nothing was stored."}, 409)
    try:
        url = connector.start(user_token)
    except catalog.ConnectError as exc:
        return app_routes._json({"error": str(exc)}, 409)
    return app_routes._json({"url": url})


@mcp.custom_route("/app/connect/{name}/callback", methods=["GET"])
async def oauth_callback(request: Request) -> Response:
    """Where the provider sends the person back. Always ends on the You screen with words."""
    l = catalog.listing(request.path_params["name"])
    connector = catalog.connector(l.name) if l else None
    if l is None or connector is None or not hasattr(connector, "finish"):
        return _back_to_you("That connection isn't available.")
    q = request.query_params
    state = q.get("state")
    signup = getattr(connector, "signup_flow", None)
    path = provider_signup.for_provider(l.name)
    if signup is not None and path is not None and signup(state) is not None:
        # Signing up (or back in) with a provider alone (Suunto phase 2, Intervals.icu): there is
        # no Daash account to go back to yet, so the sign-in pages take it from here (provider_signup.py).
        return await path.callback(request, connector, state, q.get("code"), q.get("error"))
    user_token = connector.claim(state)
    # The flag can have been turned off between leaving and coming back.
    if user_token is None or l not in visible_to(user_token):
        if user_token is None and path is not None:
            # Dec 20: a sign-up whose state this server no longer holds (a restart or deploy in
            # between, or it waited too long) came back to nothing and recorded nothing. It can
            # also be a Connect from You that went stale: the browser's sign-up id tells them apart.
            path.failed(request, "state_unknown",
                        provider_error=provider_signup._code(q.get("error"), "other") if q.get("error") else None,
                        signup_seen=provider_signup.held_funnel_id(request) is not None)
        return _back_to_you("That sign-in took too long or didn't start here. Tap Connect to try again.")
    if q.get("error"):
        try:
            connector.finish(state, None)
        except catalog.ConnectError:
            pass
        _track("provider_error", user_token, {"provider": l.name, "error_type": "declined", "auth": "oauth"})
        return _back_to_you(f"Nothing was connected: {l.label} sign-in was cancelled.")
    try:
        who, credentials, external_id = await anyio.to_thread.run_sync(connector.finish, state, q.get("code"))
    except catalog.ConnectError as exc:
        _track("provider_error", user_token, {"provider": l.name, "error_type": "refused", "auth": "oauth"})
        return _back_to_you(str(exc))
    except Exception:  # noqa: BLE001 - the provider was unreachable or answered oddly
        log.exception("finishing the %s sign-in failed", l.name)
        _track("provider_error", user_token, {"provider": l.name, "error_type": "unreachable", "auth": "oauth"})
        return _back_to_you(f"{l.label} didn't answer. Tap Connect to try again.")
    again = await store.store_async(store.provider_connection, who, l.name) is not None
    await store.store_async(store.save_provider_connection, who, l.name, "oauth", credentials, external_id)
    _forget(who, l.name)
    _track("provider_connected", who, {"provider": l.name, "auth": "oauth", "reconnect": again or None},
           email=await store.store_async(store.email_for, who))
    response = _back_to_you(f"Connected to {l.label}.")
    after = getattr(connector, "after_connect", None)
    if after is not None:
        # The first weeks of data (Suunto: a few calls), after the person is already back on You.
        response.background = BackgroundTask(anyio.to_thread.run_sync, after, who)
    return response


@mcp.custom_route("/app/connect/{name}/notify", methods=["POST"])
async def provider_notify(request: Request) -> Response:
    """A provider pushing new data. Answered at once (Suunto wants a 2xx within 2 seconds);
    kept after the answer has gone. Unsigned or wrongly signed bodies are refused."""
    l = catalog.listing(request.path_params["name"])
    connector = catalog.connector(l.name) if l else None
    if connector is None or not hasattr(connector, "signed") or not hasattr(connector, "notified"):
        return Response("not found", status_code=404, media_type="text/plain")
    body = await request.body()
    if not connector.signed(body, request.headers):
        log.warning("%s notification with a bad or missing signature", l.name)
        return Response("bad signature", status_code=401, media_type="text/plain")
    return Response("ok", media_type="text/plain",
                    background=BackgroundTask(_take_notification, l.name, connector, body))


async def _take_notification(name: str, connector: Any, body: bytes) -> None:
    try:
        await anyio.to_thread.run_sync(connector.notified, body)
    except Exception:  # noqa: BLE001 - the answer has gone; a bad body mustn't take the server down
        log.exception("keeping a %s notification failed", name)


# Signing up with a provider alone: their routes, and the callback above hands sign-ups to them.
from . import provider_signup  # noqa: E402
from . import intervals_signup, polar_signup, suunto_signup, watch_picker  # noqa: E402,F401
