"""Put the account email on the PostHog profile of people who signed up with
Intervals.icu, Suunto or Polar before Daash did that when they connect. One-off (Dec 30).

Sends one $identify per person, to the distinct id their events already use
(analytics.distinct_id of the email fingerprint, else of the token). It never
replaces an email: profiles that have one are looked up and skipped, and what is
sent is $set_once, which PostHog ignores where the property is already set. So
it can be run again, and it can't undo an address changed in between.

Only reads Daash's database. Runs on the hosted machine, where GARMIN_MCP_DB,
GARMIN_MCP_SECRET and GARMIN_MCP_POSTHOG_KEY are set. Standard library plus
cryptography, so it is copied there on its own:

    python3 backfill_provider_emails.py            # dry run: counts and masked emails, sends nothing
    python3 backfill_provider_emails.py --send     # send the $identify calls

Finding which profiles have an email needs a PostHog personal API key with the
"query:read" scope (the project key can only write). It is asked for without
being shown, or taken from POSTHOG_PERSONAL_API_KEY. A dry run goes without it
when left empty, and then can't say who would be skipped; --send refuses.

Prints masked emails, so not for a public log (a GitHub Actions run here is one).
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request

from cryptography.fernet import Fernet, InvalidToken

PROVIDERS = {"intervals": "Intervals.icu", "suunto": "Suunto", "polar": "Polar"}  # users.route: store.PROVIDER_ROUTES
PROJECT = "127720"  # Daash's PostHog project, for the lookup
BATCH = 50
PAUSE = 1.0  # seconds between requests; PostHog allows 240 queries a minute


def distinct_id(secret: str, subject: str) -> str:
    """Exactly garmin_mcp.analytics.distinct_id, so the profile is the one the events belong to."""
    return hmac.new(secret.encode(), b"posthog:" + subject.encode(), hashlib.sha256).hexdigest()[:32]


def mask(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}{'*' * max(len(local) - 1, 1)}@{domain}"


def people(db: str, secret: str) -> tuple[list[dict[str, str]], dict[str, dict[str, int]]]:
    """Everyone who signs in with a provider alone and has an email kept, and counts per provider."""
    cipher = Fernet(secret.encode())
    counts = {p: {"accounts": 0, "no_email": 0, "unreadable": 0} for p in PROVIDERS}
    found: dict[str, dict[str, str]] = {}
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            f"SELECT user_token, email_hash, email_enc, route FROM users WHERE route IN ({','.join('?' * len(PROVIDERS))}) "
            "ORDER BY created_at", tuple(PROVIDERS)).fetchall()
    finally:
        conn.close()
    for token, fingerprint, encrypted, provider in rows:
        counts[provider]["accounts"] += 1
        if not encrypted:
            counts[provider]["no_email"] += 1
            continue
        try:
            email = cipher.decrypt(encrypted).decode().strip()
        except (InvalidToken, ValueError):
            email = ""
        if "@" not in email:
            counts[provider]["unreadable"] += 1
            continue
        who = distinct_id(secret, fingerprint or token)
        found[who] = {"who": who, "email": email, "provider": provider}
    return list(found.values()), counts


def post(url: str, body: dict, headers: dict[str, str] | None = None) -> dict:
    request = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"content-type": "application/json", **(headers or {})})
    with urllib.request.urlopen(request, timeout=60) as response:
        answer = json.loads(response.read() or b"{}")
    return answer if isinstance(answer, dict) else {}


def with_email(host: str, project: str, api_key: str, ids: list[str]) -> set[str]:
    """Which of these distinct ids are on a profile that has an email. Raises when PostHog doesn't say."""
    listed = ", ".join(f"'{i}'" for i in ids)  # 32 hex characters each, made above
    answer = post(f"{host}/api/projects/{project}/query/", {
        "refresh": "force_blocking",  # not an answer remembered from an earlier run
        "query": {"kind": "HogQLQuery", "query":
                  "SELECT pdi.distinct_id, notEmpty(toString(coalesce(pdi.person.properties.email, ''))) "
                  f"FROM person_distinct_ids AS pdi WHERE pdi.distinct_id IN ({listed}) LIMIT {len(ids) + 1}"},
    }, {"authorization": f"Bearer {api_key}"})
    if not isinstance(answer.get("results"), list):
        raise ValueError("no results in PostHog's answer")
    return {row[0] for row in answer["results"] if row[1]}


def why(exc: Exception) -> str:
    """An error in a few words, with nothing of the request in it."""
    return f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__


def personal_key() -> str:
    key = os.environ.get("POSTHOG_PERSONAL_API_KEY", "").strip()
    if key or not sys.stdin.isatty():
        return key
    return getpass.getpass("PostHog personal API key (query:read), not shown; Enter to go without: ").strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Put provider sign-ups' emails on their PostHog profiles, where there is none.")
    parser.add_argument("--send", action="store_true", help="send the $identify calls (default: dry run)")
    parser.add_argument("--project", default=PROJECT, help="PostHog project id, for the lookup")
    args = parser.parse_args(argv)
    db = os.environ.get("GARMIN_MCP_DB") or "/data/garmin-mcp.sqlite3"
    secret = os.environ.get("GARMIN_MCP_SECRET", "").strip()
    key = os.environ.get("GARMIN_MCP_POSTHOG_KEY", "").strip()
    host = os.environ.get("GARMIN_MCP_POSTHOG_HOST", "").strip().rstrip("/") or "https://eu.i.posthog.com"
    if not secret:
        print("GARMIN_MCP_SECRET is not set: run this on the hosted machine.")
        return 1
    if args.send and not key:
        print("GARMIN_MCP_POSTHOG_KEY is not set: nothing sent.")
        return 1

    found, counts = people(db, secret)
    api_key = personal_key() if found else ""
    has: set[str] | None = None
    if api_key:
        has = set()
        try:
            for start in range(0, len(found), BATCH):
                if start:
                    time.sleep(PAUSE)
                # The API answers on eu.posthog.com, events go to eu.i.posthog.com.
                has |= with_email(host.replace(".i.posthog.com", ".posthog.com"), args.project, api_key,
                                  [p["who"] for p in found[start:start + BATCH]])
        except Exception as exc:  # noqa: BLE001 - without the whole answer nobody is touched
            print(f"PostHog didn't say which profiles have an email ({why(exc)}): nothing sent.")
            return 1
    todo = [p for p in found if p["who"] not in (has or set())]

    for provider, label in PROVIDERS.items():
        c = counts[provider]
        mine = [p for p in found if p["provider"] == provider]
        sending = [p for p in todo if p["provider"] == provider]
        print(f"{label}: {c['accounts']} accounts, {c['no_email']} with no email kept, {c['unreadable']} unreadable, "
              + (f"{len(mine) - len(sending)} already have one on their profile, " if has is not None else "")
              + f"{len(sending)} to set")
        for p in sending:
            print(f"  {mask(p['email'])}")

    if not args.send:
        if has is None and found:
            print("Profiles not checked (no personal API key), so some of these may already have an email.")
        print("Dry run: nothing sent. Run with --send to set these.")
        return 0
    if not found:
        print("Nobody to set.")
        return 0
    if has is None:
        print("--send needs a PostHog personal API key, to skip profiles that already have an email: nothing sent.")
        return 1

    sent = 0
    for start in range(0, len(todo), BATCH):
        chunk = todo[start:start + BATCH]
        time.sleep(PAUSE)
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        try:
            post(f"{host}/batch/", {"api_key": key, "batch": [
                {"event": "$identify", "distinct_id": p["who"], "timestamp": now,
                 "properties": {"$set_once": {"email": p["email"]}, "$process_person_profile": True,
                                "$lib": "daash-email-backfill"}} for p in chunk]})
        except Exception as exc:  # noqa: BLE001 - stop here: running it again picks up the rest
            print(f"Sent {sent} of {len(todo)}, then PostHog refused a batch ({why(exc)}). Run it again for the rest.")
            return 1
        sent += len(chunk)
    print(f"Sent {sent}. PostHog takes a minute or two to show them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
