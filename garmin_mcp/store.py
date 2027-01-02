"""Encrypted store of Garmin sessions, one row per person.

Only used by the hosted server. The local stdio server keeps its single token
file and never touches this.

What is stored is the token blob Garmin issues and the email it was issued to,
both encrypted at rest. The password is never written: it is exchanged for
tokens during sign-in and discarded.
"""

from __future__ import annotations

import atexit
import contextlib
import functools
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
import weakref
from datetime import datetime, timedelta, timezone
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any
from pathlib import Path
from typing import Any, Callable

from cryptography.fernet import Fernet, InvalidToken

DB_PATH = Path(os.environ.get("GARMIN_MCP_DB") or "/data/garmin-mcp.sqlite3")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_token    TEXT PRIMARY KEY,
    email_masked  TEXT NOT NULL,
    token_blob    BLOB NOT NULL,
    created_at    INTEGER NOT NULL,
    last_seen_at  INTEGER
);
"""

# Added after the first deploy, so it arrives by migration rather than in SCHEMA.
MIGRATIONS = (
    "ALTER TABLE users ADD COLUMN email_hash TEXT",
    "CREATE INDEX IF NOT EXISTS users_email_hash ON users (email_hash)",
    # The address itself, encrypted like the token, so whoever runs this can
    # get in touch about a connection. Rows from before this column are NULL.
    "ALTER TABLE users ADD COLUMN email_enc BLOB",
    # When the server last renewed this Garmin session on its own, for someone
    # who had not used it in a while. Kept apart from last_seen_at, which
    # counts people actually using the connector.
    "ALTER TABLE users ADD COLUMN kept_alive_at INTEGER",
    # The latest what's-new note this person has been shown in a chat.
    "ALTER TABLE users ADD COLUMN news_seen INTEGER",
    # The language Daash writes to this person in (garmin_mcp/language.py): "ko" or "en". lang_set is 1
    # once they chose it themselves, so nothing later overwrites it.
    "ALTER TABLE users ADD COLUMN lang TEXT",
    "ALTER TABLE users ADD COLUMN lang_set INTEGER",
    # The Coach's conversations, for review (Dec 5): what a message was about (garmin_mcp/coach_topics.py)
    # and in which language, on the person's message and on its reply; the reply's link back to the message
    # it answers; and a thumbs-down's reason (a word) and note, with when it was rated.
    "ALTER TABLE chat_messages ADD COLUMN lang TEXT",
    "ALTER TABLE chat_messages ADD COLUMN category TEXT",
    "ALTER TABLE chat_messages ADD COLUMN reply_to INTEGER",
    "ALTER TABLE chat_messages ADD COLUMN reason TEXT",
    "ALTER TABLE chat_messages ADD COLUMN note_enc BLOB",
    "ALTER TABLE chat_messages ADD COLUMN rated_at INTEGER",
    # Set when someone asks for no more update emails.
    "ALTER TABLE users ADD COLUMN email_opt_out INTEGER",
    # Set once this person has been told how to stop Claude asking permission
    # for every read.
    "ALTER TABLE users ADD COLUMN tip_seen INTEGER",
    # Set once this person has been offered a Daash crew in a chat.
    "ALTER TABLE users ADD COLUMN crew_offer_seen INTEGER",
    # Set while a preview account tries Daash on Garmin's official API alone:
    # its reads come only from what Garmin has pushed.
    "ALTER TABLE official_links ADD COLUMN official_only INTEGER",
    # "official" for someone who signed up by approving Daash on Garmin's own
    # page: there is no Garmin Connect session behind the row at all.
    "ALTER TABLE users ADD COLUMN route TEXT",
    # The Monday the weekly email last went to this person, as YYYY-MM-DD.
    "ALTER TABLE users ADD COLUMN weekly_sent TEXT",
    # When a chat last brought up the Daash app unasked, so it's at most weekly.
    "ALTER TABLE users ADD COLUMN app_offered_at INTEGER",
    # The Monday of the last weekly email this person clicked through from.
    "ALTER TABLE users ADD COLUMN weekly_clicked TEXT",
    # Nov 11: when the session heads-up goes, chosen in the app's You tab.
    "ALTER TABLE push_subs ADD COLUMN heads_up TEXT",
    # Nov 26 (pwa-v2): each phone's last delivery and failures in a row; which
    # notifications the person wants (JSON: today, plan, weekly); the local day
    # of the last daily one (one a day at most); the Monday of the week the
    # last weekly summary was about.
    "ALTER TABLE push_subs ADD COLUMN last_success_at INTEGER",
    "ALTER TABLE push_subs ADD COLUMN failures INTEGER",
    "ALTER TABLE push_subs ADD COLUMN kinds TEXT",
    "ALTER TABLE push_subs ADD COLUMN last_daily TEXT",
    "ALTER TABLE push_subs ADD COLUMN last_weekly TEXT",
    # Nov 15: a spent magic link is kept a day, marked, so a second tap reads
    # as "used" rather than "invalid".
    "ALTER TABLE app_handoffs ADD COLUMN used_at INTEGER",
    # Nov 18: a renewal no longer strands an app whose reply was lost. Each
    # token pair names the refresh token it was minted from (parent_hash); the
    # parent stays valid until the pair is first used (used_at), then retires.
    "ALTER TABLE oauth_tokens ADD COLUMN parent_hash TEXT",
    "ALTER TABLE oauth_tokens ADD COLUMN used_at INTEGER",
    "ALTER TABLE oauth_tokens ADD COLUMN retired TEXT",
    "CREATE INDEX IF NOT EXISTS oauth_tokens_parent ON oauth_tokens (parent_hash)",
    # Nov 27: where this person's data comes from (providers/registry.py).
    # NULL is the default provider, Garmin, which is everyone until another
    # provider exists and they choose it.
    "ALTER TABLE users ADD COLUMN default_provider TEXT",
    # Dec 6: a line's kind (goal, days, ...), for a table made before it had one.
    "ALTER TABLE coach_notes ADD COLUMN kind TEXT",
    # Dec 29: the welcome email looks for people who connected in the last two days, every five minutes.
    "CREATE INDEX IF NOT EXISTS users_created_at ON users (created_at)",
    # Dec 30: which variant of PostHog's welcome-email flag gave someone their group.
    "ALTER TABLE welcome_people ADD COLUMN variant TEXT",
    # Dec 31: when a Pro subscription cancelled ahead of time stops (Stripe's cancel_at), so You can say it. NULL: set to renew.
    "ALTER TABLE pro_subscriptions ADD COLUMN cancel_at INTEGER",
    # Dec 31: which paywall a checkout was opened from (pro.TRIGGERS), so the payment and any cancellation can say it.
    "ALTER TABLE pro_checkouts ADD COLUMN opened_from TEXT",
)

# Dec 3: the welcome emails (garmin_mcp/welcome.py). One row a person and email, so each email
# goes at most once however often the job runs; `user_id` is the email fingerprint, or the token
# without one (as watch_sends keys people). plans_made notes the first time a plan was put on
# someone's watch through create_plan, for the day-7 email's "no plan yet".
# Dec 29: the series is one email now (email_key welcome_app); rows of the earlier ones stay readable.
# welcome_people is one row a person: their group in the test of it (grp "test", who are sent it, or "control",
# who aren't; Dec 31), and how it ended (outcome "sent", "control" or a skip reason; null while the email is
# still to go). `tries` and `next_try` are Resend's refusals. `variant` (Dec 30) is PostHog's answer when its
# welcome-email flag chose the group; null when our own split did. A row from before Dec 31 has grp "email",
# "holdout" or null, and is left as it is: it belongs to no test, and nothing is sent for it.
# Dec 13 (BAR-69): fresh_links notes each fresh sign-in link emailed from a spent or expired
# one, by the old link's hash: one fresh link per old link, and a few a day per person.
WELCOME_SCHEMA = """
CREATE TABLE IF NOT EXISTS welcome_emails (
    user_id    TEXT NOT NULL,
    email_key  TEXT NOT NULL,
    sent_at    INTEGER NOT NULL,
    PRIMARY KEY (user_id, email_key)
);
CREATE TABLE IF NOT EXISTS welcome_people (
    person        TEXT PRIMARY KEY,
    grp           TEXT,
    connected_at  INTEGER NOT NULL,
    assigned_at   INTEGER NOT NULL,
    outcome       TEXT,
    outcome_at    INTEGER,
    tries         INTEGER NOT NULL DEFAULT 0,
    next_try      INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS welcome_people_to_send ON welcome_people (connected_at) WHERE grp = 'test' AND outcome IS NULL;
CREATE TABLE IF NOT EXISTS plans_made (
    person    TEXT PRIMARY KEY,
    first_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS fresh_links (
    code_hash  TEXT PRIMARY KEY,
    subject    TEXT NOT NULL,
    sent_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS fresh_links_subject ON fresh_links (subject, sent_at);
"""

# What people tell us from the app (Dec 5): the Send feedback form (type, text, whether we may
# reply) and a thumbs-down reason on a Coach reply (kind 'coach_reply', linked to the reply's id).
# The text is encrypted like a chat message. No Garmin data goes in; `screen` and `app_version`
# are short words. One reason per reply (message_id is unique where it is set).
FEEDBACK_SCHEMA = """
CREATE TABLE IF NOT EXISTS feedback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    person      TEXT NOT NULL,
    kind        TEXT NOT NULL,
    text_enc    BLOB NOT NULL,
    contact_ok  INTEGER NOT NULL DEFAULT 0,
    platform    TEXT,
    app_version TEXT,
    screen      TEXT,
    message_id  INTEGER,
    emailed_at  INTEGER,
    created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS feedback_person ON feedback (person, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS feedback_reply ON feedback (message_id) WHERE message_id IS NOT NULL;
"""

# What the coach knows about someone (Dec 5, coach_memory.py): a few short lines the runner agreed
# to keep, from the in-app coach (each through its Confirm card) or from Claude and other assistants
# on the connector. At most 12 a person, each at most 140 characters; the text is encrypted like a
# chat message. Keyed like chat_messages: the email fingerprint, or the token without one. Deleted
# with the account (forget_chat). `kind`, optional: what the line is about (coach_memory.KINDS), from
# the app's own Add or the phone's older Coach memory moved up; null for a line the coach saved.
COACH_NOTES_SCHEMA = """
CREATE TABLE IF NOT EXISTS coach_notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    person      TEXT NOT NULL,
    text_enc    BLOB NOT NULL,
    source      TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL,
    kind        TEXT
);
CREATE INDEX IF NOT EXISTS coach_notes_person ON coach_notes (person, id);
"""

# How a run felt (Dec 18, run_feel.py): Easy, OK, Hard or Very hard for one recorded run, and an optional
# line in the runner's own words (at most 140 characters), encrypted like a coach note. One row a person
# and activity; saving again replaces it. Keyed like coach_notes and deleted with the account (forget_chat).
RUN_FEEL_SCHEMA = """
CREATE TABLE IF NOT EXISTS run_feel (
    person      TEXT NOT NULL,
    activity_id INTEGER NOT NULL,
    level       TEXT NOT NULL,
    note_enc    BLOB,
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL,
    PRIMARY KEY (person, activity_id)
);
"""

# One row a niggle (Dec 31, niggles.py): `data_enc` is everything about the runner's health in one encrypted
# line of JSON (area, start date, pain score, tolerance, step-down, safety stop), so nothing about it can be
# read or searched here. What stays plain is bookkeeping: which coach note it belongs to (`note_id`), where it
# was saved from, what was agreed to and when, and the times. Keyed like coach_notes and deleted with the
# account (forget_chat).
NIGGLES_SCHEMA = """
CREATE TABLE IF NOT EXISTS niggles (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    person          TEXT NOT NULL,
    data_enc        BLOB NOT NULL,
    note_id         INTEGER,
    source          TEXT NOT NULL,
    consent_version TEXT NOT NULL,
    consent_at      INTEGER NOT NULL,
    checked_at      INTEGER NOT NULL,
    created_at      INTEGER NOT NULL,
    updated_at      INTEGER NOT NULL,
    resolved_at     INTEGER
);
CREATE INDEX IF NOT EXISTS niggles_person ON niggles (person, id);
"""

# Bart's friends using Daash, named from a chat (garmin_official's friends
# actions): their PostHog profile is marked friend, so a cohort of them fills
# itself. Fingerprints only, the way sign-in recognises a returning person,
# and the masked address to tell the rows apart.
# Things done once per key, whatever restarts happen: the first-run email.
NOTICES_SCHEMA = """
CREATE TABLE IF NOT EXISTS notices (
    kind  TEXT NOT NULL,
    key   TEXT NOT NULL,
    at    INTEGER NOT NULL,
    PRIMARY KEY (kind, key)
);
"""

# Single-use codes that carry a sign-in from the chat to the companion app:
# the session card's Open in Daash link holds one, so tapping it opens the
# app already signed in. Short-lived, used once, kept only as a hash.
APP_SCHEMA = """
CREATE TABLE IF NOT EXISTS app_handoffs (
    code_hash   TEXT PRIMARY KEY,
    subject     TEXT NOT NULL,
    expires_at  INTEGER NOT NULL
);
"""

# Dec 28: who opens Daash from an icon on their phone's home screen, and when last. An iPhone's
# home-screen app shares no storage with Safari, so a link opened in the browser can only learn
# from here that the app is installed. One row per person and kind of phone, keyed like usage_weeks.
INSTALL_SCHEMA = """
CREATE TABLE IF NOT EXISTS app_installs (
    person      TEXT NOT NULL,
    platform    TEXT NOT NULL,
    last_at     INTEGER NOT NULL,
    PRIMARY KEY (person, platform)
);
"""

# Races Daash has offered to plan for, from the Garmin calendar: when each was
# first seen, how often "Not now" put it off, and whether it's not a goal race.
# Keyed by the crews' member key and a hash of the race's date and name, so
# nothing here says which race it is.
RACE_PROMPT_SCHEMA = """
CREATE TABLE IF NOT EXISTS race_prompts (
    member      TEXT NOT NULL,
    race        TEXT NOT NULL,
    first_seen  INTEGER NOT NULL,
    snoozes     INTEGER NOT NULL DEFAULT 0,
    snoozed_at  INTEGER,
    shown_at    INTEGER,
    not_goal    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (member, race)
);
"""

# Phones that asked for the app's notifications (Nov 10): where to send them,
# and what has gone already. `owner` is the person's email fingerprint, which
# outlives a sign-in, or their token when there is none. The endpoint is the
# address the phone's own push service gave; p256dh and auth are the keys that
# make what Daash sends readable on that phone alone.
PUSH_SCHEMA = """
CREATE TABLE IF NOT EXISTS push_subs (
    endpoint      TEXT PRIMARY KEY,
    owner         TEXT NOT NULL,
    p256dh        TEXT NOT NULL,
    auth          TEXT NOT NULL,
    tz            TEXT,
    created_at    INTEGER NOT NULL,
    last_morning  TEXT,
    last_run      TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    name   TEXT PRIMARY KEY,
    value  BLOB NOT NULL
);
"""

# When each person first had a workout reach their watch through Daash (Nov 13:
# activation is a workout on the watch within a day of connecting). Keyed by
# the email fingerprint, or the token for a row without one, so a fresh
# sign-in, which replaces the users row, keeps it.
WATCH_SCHEMA = """
CREATE TABLE IF NOT EXISTS watch_sends (
    person        TEXT PRIMARY KEY,
    first_at      INTEGER NOT NULL
);
"""

# Backing Daash (Dec 7): when each person was last shown the ask, in a chat or in
# the app, and when they last closed it. One row per person, so the two share a
# cap however many sign-ins they've had.
SUPPORT_SCHEMA = """
CREATE TABLE IF NOT EXISTS support_prompts (
    person        TEXT PRIMARY KEY,
    shown_at      INTEGER,
    dismissed_at  INTEGER
);
"""

# Supporter payments (Dec 14), all keyed by `ref`: the opaque PostHog id the Stripe links carry as
# client_reference_id (support.ref_for), never an email or a name. support_clicks keeps only each
# person's last tap on a Back Daash link, so a payment can say what led to it. supporters keeps their
# state as /stripe/webhook last heard it, and the Stripe subscription id, because Stripe's subscription
# events don't carry the reference. stripe_events is the webhook's event ids, kept 30 days, so a
# delivery Stripe repeats is handled once.
SUPPORTER_SCHEMA = """
CREATE TABLE IF NOT EXISTS support_clicks (
    ref           TEXT PRIMARY KEY,
    at            INTEGER NOT NULL,
    kind          TEXT NOT NULL,
    surface       TEXT NOT NULL,
    placement     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS supporters (
    ref           TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,
    status        TEXT NOT NULL,
    since         INTEGER NOT NULL,
    updated_at    INTEGER NOT NULL,
    subscription  TEXT
);
CREATE INDEX IF NOT EXISTS supporters_subscription ON supporters (subscription);
CREATE TABLE IF NOT EXISTS stripe_events (
    id            TEXT PRIMARY KEY,
    at            INTEGER NOT NULL
);
"""

# Daash Pro (Dec 21, pro.py), keyed by `ref` like the supporter tables: the opaque PostHog id the Pro
# Payment Links carry as client_reference_id, never an email. pro_subscriptions is a person's Pro
# subscription as /stripe/webhook last heard it; updated_at is the Stripe event's own time, so an
# event older than what is kept changes nothing. Stripe's ids stay here and never go to analytics.
# pro_checkouts keeps each person's last tap on a Pro checkout button and their sign-in route then,
# so the payment that follows can say which route paid (Stripe's events don't know the account).
# pro_pilot (Dec 28) is who is in the app pilot: one row a person, written once under the cap, with when
# they joined (Coach's free messages count from then) and when they last closed Today's teaser.
# pro_preview is a tester's own row instead, so testers take none of the pilot's places: which state they
# asked to see (real, free, limit, pro) and the same two times.
# pro_flag (Dec 30) is the same again for whoever PostHog's daash-pro flag chose while DAASH_PRO=flag, apart
# from pro_pilot so they take none of its places. pro_teaser is when anyone last closed Today's teaser, for
# DAASH_PRO=on, where nobody joins and so has none of these rows. The flag is still asked every time: a row alone gates nobody.
# pro_trials (Jan 2) is each account's one trial: when it began and ends, when each of its cards was first seen and the last one
# closed, whether its end has been counted, and how often Goal confidence was opened in it. It is never written twice, and it
# stays when an account is deleted, so deleting and signing up again isn't a second trial: an opaque id and dates, no more.
# broken_connections is when a stored watch sign-in was first refused, until it works again; told_at is when a subscriber's was
# checked and still refused two days on (hosted.broken_pro_pass).
PRO_SCHEMA = """
CREATE TABLE IF NOT EXISTS pro_subscriptions (
    ref                 TEXT PRIMARY KEY,
    stripe_customer     TEXT,
    subscription        TEXT,
    price               TEXT,
    plan                TEXT NOT NULL,
    status              TEXT NOT NULL,
    current_period_end  INTEGER,
    updated_at          INTEGER NOT NULL,
    created_at          INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS pro_subscriptions_subscription ON pro_subscriptions (subscription);
CREATE TABLE IF NOT EXISTS pro_checkouts (
    ref    TEXT PRIMARY KEY,
    route  TEXT NOT NULL,
    plan   TEXT NOT NULL,
    at     INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS pro_pilot (
    ref                  TEXT PRIMARY KEY,
    route                TEXT NOT NULL,
    enrolled_at          INTEGER NOT NULL,
    teaser_dismissed_at  INTEGER
);
CREATE TABLE IF NOT EXISTS pro_flag (
    ref                  TEXT PRIMARY KEY,
    route                TEXT NOT NULL,
    enrolled_at          INTEGER NOT NULL,
    teaser_dismissed_at  INTEGER
);
CREATE TABLE IF NOT EXISTS pro_teaser (
    ref                  TEXT PRIMARY KEY,
    dismissed_at         INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS pro_preview (
    ref                  TEXT PRIMARY KEY,
    state                TEXT NOT NULL,
    enrolled_at          INTEGER NOT NULL,
    teaser_dismissed_at  INTEGER
);
CREATE TABLE IF NOT EXISTS pro_trials (
    ref                  TEXT PRIMARY KEY,
    route                TEXT NOT NULL,
    trial_started_at     INTEGER NOT NULL,
    trial_ends_at        INTEGER NOT NULL,
    started_seen_at      INTEGER,
    ending_seen_at       INTEGER,
    ended_seen_at        INTEGER,
    ended_noted_at       INTEGER,
    closed               TEXT,
    confidence_opens     INTEGER NOT NULL DEFAULT 0,
    confidence_opened_at INTEGER
);
CREATE TABLE IF NOT EXISTS broken_connections (
    user_token           TEXT PRIMARY KEY,
    person               TEXT NOT NULL,
    since                INTEGER NOT NULL,
    told_at              INTEGER
);
"""

# The Daash app offered on a workout push (Nov 23): the first push, and once
# more a week or more later for someone who hasn't opened the app. Keyed like
# watch_sends, so it's once per person, however many sign-ins they've had.
APP_PUSH_SCHEMA = """
CREATE TABLE IF NOT EXISTS app_push_offers (
    person        TEXT PRIMARY KEY,
    first_at      INTEGER NOT NULL,
    reminded_at   INTEGER
);
"""

# Nov 23: "Get your plan", for someone with no plan. Which of its two choices
# each person sees first (drawn once, 50/50, so position doesn't bias the
# result), the one they picked and where it was, and when the 7-day check on
# whether they still have a plan ran. Keyed like watch_sends; the user token
# is kept to read their plan for that check.
PLAN_CHOICE_SCHEMA = """
CREATE TABLE IF NOT EXISTS plan_choices (
    person        TEXT PRIMARY KEY,
    user_token    TEXT NOT NULL,
    first         TEXT NOT NULL,
    assigned_at   INTEGER NOT NULL,
    option        TEXT,
    position      INTEGER,
    picked_at     INTEGER,
    measured_at   INTEGER
);
"""

# Every email sent through Resend, counted by UTC day and kind (Nov 16): the
# free plan caps sends a day and a month, so the weekly email spends only
# what's left once sign-in codes and alerts have their room. Kinds: "weekly",
# "lifecycle" (first run, stuck connection), "welcome", "code", "alert".
EMAIL_SENDS_SCHEMA = """
CREATE TABLE IF NOT EXISTS email_sends (
    day   TEXT NOT NULL,
    kind  TEXT NOT NULL,
    n     INTEGER NOT NULL,
    PRIMARY KEY (day, kind)
);
"""

# Migration "usage_weeks" (Nov 16): each person's tool calls and workouts sent
# to the watch, per ISO week starting Monday (UTC), for seeing which features
# people come back to. Keyed like watch_sends: the email fingerprint where
# there is one, else the user token. Counts only, nothing about what was asked.
USAGE_WEEKS_SCHEMA = """
CREATE TABLE IF NOT EXISTS usage_weeks (
    person        TEXT NOT NULL,
    week_start    TEXT NOT NULL,
    tool_calls    INTEGER NOT NULL DEFAULT 0,
    watch_sends   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (person, week_start)
);
"""

# Every refresh token deleted, and why (Nov 18): a refused renewal said only
# "refresh token does not exist", with no one's name on it. Hashes only, as in
# oauth_tokens, kept 30 days (every hourly renewal leaves one).
OAUTH_RETIRED_SCHEMA = """
CREATE TABLE IF NOT EXISTS oauth_retired (
    token_hash  TEXT PRIMARY KEY,
    client_id   TEXT,
    subject     TEXT,
    person      TEXT,
    reason      TEXT NOT NULL,
    retired_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS oauth_retired_at ON oauth_retired (retired_at);
CREATE INDEX IF NOT EXISTS oauth_retired_subject ON oauth_retired (subject);
"""
RETIRED_KEPT = 30 * 86400

# Who has been reported as cut off (Nov 18), so each is reported once; a
# person who connects again is taken off, to be reported again if it recurs.
CUT_OFF_SCHEMA = """
CREATE TABLE IF NOT EXISTS cut_off_noted (
    subject   TEXT PRIMARY KEY,
    noted_at  INTEGER NOT NULL
);
"""

# Who has been told the weekly email waits for another day (Nov 17), so
# weekly_email_skipped goes once a person a day even when the server restarts
# in between (the in-memory note was lost on each restart: Nov 17's deploy
# logged everyone held three times). Rows older than two weeks are dropped.
WEEKLY_SKIPS_SCHEMA = """
CREATE TABLE IF NOT EXISTS weekly_skips (
    day     TEXT NOT NULL,
    person  TEXT NOT NULL,
    PRIMARY KEY (day, person)
);
"""

# The in-app coach (Nov 27, chat_pilot.py): a pilot at first, on for everyone
# signed in since Dec 4. One active thread a person; each message, and each
# change the model proposed, is a row. What was said, and a proposed change's
# arguments, are encrypted like the Garmin tokens. A proposed change runs only
# when its row moves from pending to running, once, on the person's Confirm.
# Keyed like watch_sends: the email fingerprint, or the token without one.
CHAT_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_threads (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    person      TEXT NOT NULL,
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS chat_threads_active ON chat_threads (person) WHERE active = 1;
CREATE TABLE IF NOT EXISTS chat_messages (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id     INTEGER NOT NULL,
    person        TEXT NOT NULL,
    role          TEXT NOT NULL,
    status        TEXT NOT NULL,
    content_enc   BLOB,
    tool          TEXT,
    args_enc      BLOB,
    starter       INTEGER,
    feedback      INTEGER,
    model         TEXT,
    input_tokens  INTEGER,
    output_tokens INTEGER,
    est_cost_usd  REAL,
    latency_ms    INTEGER,
    created_at    INTEGER NOT NULL,
    done_at       INTEGER
);
CREATE INDEX IF NOT EXISTS chat_messages_thread ON chat_messages (thread_id, id);
CREATE INDEX IF NOT EXISTS chat_messages_person ON chat_messages (person, created_at);
"""

# The answer to "How did you hear about Daash?" on the consent page, kept (Dec 1) so what people
# asked the AI assistant that led them here can be read together (scripts/ai_prompt_report.py).
# `person` is the email fingerprint, or the token without one; the prompt has its email addresses
# and phone numbers stripped before it gets here. Deleted with the person (forget_usage).
HEARD_SCHEMA = """
CREATE TABLE IF NOT EXISTS heard_from (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    person     TEXT NOT NULL,
    answer     TEXT NOT NULL,
    assistant  TEXT,
    where_text TEXT,
    ai_prompt  TEXT,
    at         INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS heard_from_at ON heard_from (at);
CREATE INDEX IF NOT EXISTS heard_from_person ON heard_from (person);
"""

# The native app (/app/api/v1/*, native.py). One plan row a person, made by
# onboarding and replaced each time: what weeks 2..N of a plan not yet on
# Garmin are, without writing them to Garmin. One row per watch operation the
# app confirmed, keyed by the app's own id so a retried send writes nothing
# twice; purged after 30 days. And one small JSON row of preferences (source
# priority, pairs kept apart, devices asked for), capped in size. Keyed like
# watch_sends: the email fingerprint, or the token without one.
NATIVE_SCHEMA = """
CREATE TABLE IF NOT EXISTS native_plans (
    person      TEXT PRIMARY KEY,
    data        TEXT NOT NULL,
    created_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS native_watch_ops (
    person       TEXT NOT NULL,
    op_id        TEXT NOT NULL,
    kind         TEXT NOT NULL,
    session_id   TEXT NOT NULL,
    day          TEXT NOT NULL,
    workout_id   INTEGER,
    schedule_id  INTEGER,
    claimed_at   INTEGER NOT NULL,
    accepted_at  INTEGER,
    result       TEXT,
    PRIMARY KEY (person, op_id)
);
CREATE INDEX IF NOT EXISTS native_watch_ops_session ON native_watch_ops (person, session_id);
CREATE TABLE IF NOT EXISTS native_prefs (
    person      TEXT PRIMARY KEY,
    data        TEXT NOT NULL,
    updated_at  INTEGER NOT NULL
);
"""

# The strength log (Dec 28, strength_log.py): finished strength workouts, logged set by set in either
# app, one row each, so both apps show the same ones. The workout is encrypted like a coach note;
# a deleted one keeps its row with nothing in it, so the other device hears of it. `rev` numbers a
# person's changes in order, `at` is when the device made the change (ms). Keyed and deleted like
# native_prefs (forget_native).
STRENGTH_SCHEMA = """
CREATE TABLE IF NOT EXISTS strength_log (
    person      TEXT NOT NULL,
    id          TEXT NOT NULL,
    rev         INTEGER NOT NULL,
    at          INTEGER NOT NULL,
    data_enc    BLOB,
    PRIMARY KEY (person, id)
);
CREATE UNIQUE INDEX IF NOT EXISTS strength_log_rev ON strength_log (person, rev);
"""

# Goal confidence (Dec 29, confidence_history.py): one small estimate a week ("weeks"), a summary of the
# person's own past builds ("builds") and whether an estimate felt right to them ("feel", confidence_feel.py), one encrypted JSON row each, capped there. Deleted like native_prefs.
CONFIDENCE_SCHEMA = """
CREATE TABLE IF NOT EXISTS confidence_notes (
    person      TEXT NOT NULL,
    kind        TEXT NOT NULL,
    data_enc    BLOB NOT NULL,
    updated_at  INTEGER NOT NULL,
    PRIMARY KEY (person, kind)
);
"""

# Planned sessions whose day has passed (Dec 30, plan_history.py), so a workout deleted from Garmin later
# doesn't change what was planned: one encrypted, compressed row a person, 26 weeks at most. Deleted like
# native_prefs.
PLAN_HISTORY_SCHEMA = """
CREATE TABLE IF NOT EXISTS plan_history (
    person      TEXT PRIMARY KEY,
    data_enc    BLOB NOT NULL,
    updated_at  INTEGER NOT NULL
);
"""

# Everyone who has ever connected, one row a person, kept when they disconnect
# (Nov 13), for the front page's count. Keyed like watch_sends. A trigger fills
# it on every new users row, whichever sign-in made it.
# Nov 27: a person's link to a data provider other than Garmin (providers/).
# Garmin keeps its own tables (users for the Connect session, official_links
# for the official API); every provider after it keeps its link here. The
# credentials (OAuth tokens, or an API key where the provider has no OAuth)
# are encrypted like Garmin's. `status` is connected or error; last_error is
# the provider's last refusal in words, for the connection card. The
# provider's app-level OAuth client (id and secret) is a Fly secret, not a row.
PROVIDER_SCHEMA = """
CREATE TABLE IF NOT EXISTS provider_connections (
    user_token       TEXT NOT NULL,
    provider         TEXT NOT NULL,
    auth             TEXT NOT NULL,
    credentials_enc  BLOB NOT NULL,
    external_id      TEXT,
    status           TEXT NOT NULL DEFAULT 'connected',
    last_error       TEXT,
    created_at       INTEGER NOT NULL,
    updated_at       INTEGER NOT NULL,
    PRIMARY KEY (user_token, provider)
);
CREATE INDEX IF NOT EXISTS provider_connections_external ON provider_connections (provider, external_id);
-- Dec 11: what a provider pushed for a person (Suunto's webhooks: workouts, nights,
-- Resources), kept encrypted like Garmin's official_summaries, so reads cost the
-- provider no calls. Deleted on Disconnect and with the account.
CREATE TABLE IF NOT EXISTS provider_items (
    user_token   TEXT NOT NULL,
    provider     TEXT NOT NULL,
    kind         TEXT NOT NULL,
    item_id      TEXT NOT NULL,
    start_time   INTEGER,
    data_enc     BLOB NOT NULL,
    received_at  INTEGER NOT NULL,
    PRIMARY KEY (user_token, provider, kind, item_id)
);
CREATE INDEX IF NOT EXISTS provider_items_time ON provider_items (user_token, provider, kind, start_time);
-- Calls made to a provider by the whole app, per period ("2026-W50"), where the
-- provider limits the app rather than each person (Suunto's Developer API).
CREATE TABLE IF NOT EXISTS provider_calls (
    provider  TEXT NOT NULL,
    period    TEXT NOT NULL,
    calls     INTEGER NOT NULL,
    PRIMARY KEY (provider, period)
);
"""

PEOPLE_SCHEMA = """
CREATE TABLE IF NOT EXISTS people_ever (
    person        TEXT PRIMARY KEY,
    first_at      INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS people_ever_on_user AFTER INSERT ON users BEGIN
    INSERT OR IGNORE INTO people_ever (person, first_at)
    VALUES (COALESCE(NEW.email_hash, NEW.user_token), NEW.created_at);
END;
"""

FRIENDS_SCHEMA = """
CREATE TABLE IF NOT EXISTS friends (
    email_hash    TEXT PRIMARY KEY,
    email_masked  TEXT NOT NULL,
    added_at      INTEGER NOT NULL
);
"""

# OAuth state. Separate from `users`: a person is one row there however many
# clients they authorise, and revoking a client must not touch their Garmin
# session. `subject` on the token rows is the user_token that owns them.
OAUTH_SCHEMA = """
CREATE TABLE IF NOT EXISTS oauth_clients (
    client_id     TEXT PRIMARY KEY,
    client_json   TEXT NOT NULL,
    created_at    INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_codes (
    code          TEXT PRIMARY KEY,
    code_json     TEXT NOT NULL,
    expires_at    INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_tokens (
    token_hash    TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,          -- 'access' or 'refresh'
    client_id     TEXT NOT NULL,
    subject       TEXT NOT NULL,
    scopes        TEXT NOT NULL,
    resource      TEXT,
    expires_at    INTEGER,
    created_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS oauth_tokens_subject ON oauth_tokens (subject);
CREATE INDEX IF NOT EXISTS oauth_tokens_client ON oauth_tokens (client_id);
CREATE TABLE IF NOT EXISTS email_codes (
    email_hash    TEXT PRIMARY KEY,
    code_hash     TEXT NOT NULL,
    sent_at       INTEGER NOT NULL,
    expires_at    INTEGER NOT NULL,
    attempts      INTEGER NOT NULL DEFAULT 0,
    sends         INTEGER NOT NULL DEFAULT 0,
    first_sent_at INTEGER NOT NULL DEFAULT 0
);
"""


# Garmin's official developer programme (official.py). A person's link to it
# is kept apart from `users`: it holds Garmin's OAuth tokens, not a session
# from the private sign-in, and Garmin identifies them by its own user id.
# Garmin pushes data rather than answering for it, so what it sends is kept
# here, encrypted, until the person disconnects.
OFFICIAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS official_links (
    user_token      TEXT PRIMARY KEY,
    garmin_user_id  TEXT NOT NULL UNIQUE,
    tokens_enc      BLOB NOT NULL,
    permissions     TEXT NOT NULL,
    created_at      INTEGER NOT NULL,
    updated_at      INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS official_summaries (
    garmin_user_id  TEXT NOT NULL,
    kind            TEXT NOT NULL,
    summary_id      TEXT NOT NULL,
    start_time      INTEGER,
    data_enc        BLOB NOT NULL,
    received_at     INTEGER NOT NULL,
    PRIMARY KEY (garmin_user_id, kind, summary_id)
);
CREATE INDEX IF NOT EXISTS official_summaries_time
    ON official_summaries (garmin_user_id, kind, start_time);
CREATE TABLE IF NOT EXISTS official_backfill (
    garmin_user_id  TEXT PRIMARY KEY,
    anchor          INTEGER NOT NULL,
    progress        TEXT NOT NULL,
    done            INTEGER NOT NULL DEFAULT 0,
    updated_at      INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS official_workouts (
    garmin_user_id  TEXT NOT NULL,
    workout_id      INTEGER NOT NULL,
    data_enc        BLOB NOT NULL,
    created_at      INTEGER NOT NULL,
    updated_at      INTEGER NOT NULL,
    PRIMARY KEY (garmin_user_id, workout_id)
);
CREATE TABLE IF NOT EXISTS official_schedules (
    garmin_user_id  TEXT NOT NULL,
    schedule_id     INTEGER NOT NULL,
    workout_id      INTEGER NOT NULL,
    day             TEXT NOT NULL,
    PRIMARY KEY (garmin_user_id, schedule_id)
);
CREATE INDEX IF NOT EXISTS official_schedules_day ON official_schedules (garmin_user_id, day);
"""


class StoreError(RuntimeError):
    """Something is wrong with the store's configuration."""


@dataclass(frozen=True)
class User:
    user_token: str
    email_masked: str
    created_at: int
    # The HMAC of the email, when the row has one. It outlives the token: a
    # fresh sign-in mints a new token but the same fingerprint, which is what
    # makes it the right thing to count a person by.
    email_hash: str | None = None
    # Where their data comes from (providers/registry.py); None is the default, Garmin.
    default_provider: str | None = None


def _cipher() -> Fernet:
    key = os.environ.get("GARMIN_MCP_SECRET", "").strip()
    if not key:
        raise StoreError(
            "GARMIN_MCP_SECRET is not set. Generate one with:\n"
            "    python -c \"from cryptography.fernet import Fernet; "
            'print(Fernet.generate_key().decode())"'
        )
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError) as exc:
        raise StoreError(
            "GARMIN_MCP_SECRET is not a valid Fernet key (44 url-safe base64 "
            "characters). Generate a fresh one rather than inventing a string."
        ) from exc


# How long a write waits for another one to finish before giving up. SQLite's
# own default is 5 seconds; on Nov 18 that wasn't enough while the server
# started (several jobs write at once then), and "database is locked" lost
# the cut-off report and the weekly email's note of who had been told, at
# every restart.
BUSY_WAIT = 30
# Nov 25: the same wait set explicitly as SQLite's busy_timeout (30,000 ms) on
# every connection, the cache's and the jobs table's too, now that a web and a
# worker process share the file. Lower (5,000 ms) would make "database is
# locked" likelier, not rarer.
#
# Dec 13: except in the web process when the worker runs beside it
# (init_db(web=True)). There a store call that waits 30 s holds a person's
# request for 30 s, and on 13 Dec three freezes had the event loop itself
# waiting here. The web process waits GARMIN_MCP_WEB_BUSY_MS (5,000 ms) and
# then says "try again"; the worker, which does the long writes, keeps 30 s.
WEB_BUSY_MS = 5000
_busy_ms = BUSY_WAIT * 1000
_conn_gen = [0]  # bumped when the busy wait changes, so every thread reopens

# Dec 13: one connection per thread, reused, and the schema made once per
# process (init_db) instead of on every call. _connect() used to open a new
# connection and run ~29 CREATE ... IF NOT EXISTS scripts plus every migration
# each time it was called, which is every store function.
_local = threading.local()
# path -> (st_dev, st_ino) of the file whose schema this process has made.
# Keyed by the file, not just its name, so a database replaced on disk (a
# restore, or a test starting afresh) gets its tables again.
_ready: dict[str, tuple[int, int]] = {}
_ready_lock = threading.Lock()
# Other modules' tables made alongside ours (crews.py), each fn(conn).
_schema_hooks: list[Callable[[sqlite3.Connection], None]] = []


def _file_id(path: str) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return None
    return (st.st_dev, st.st_ino)


class _Counted(sqlite3.Connection):
    """A connection that counts, per thread, the transactions `with conn:` commits.

    _retry_locked reads the count: a function that already committed part of
    its work is never run again after "database is locked" (Dec 13).
    """

    def __exit__(self, kind: Any, value: Any, tb: Any) -> Any:
        committing = kind is None and self.in_transaction
        result = super().__exit__(kind, value, tb)
        if committing:
            _commits.n = getattr(_commits, "n", 0) + 1
        return result


_commits = threading.local()


def _open_db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=_busy_ms / 1000, factory=_Counted)
    conn.execute(f"PRAGMA busy_timeout={int(_busy_ms)}")
    # WAL is a property of the file, set once by init_db; NORMAL is safe with
    # WAL (a power cut can lose the last commits, never corrupt) and skips an
    # fsync on every commit.
    conn.execute("PRAGMA synchronous=NORMAL")
    # A connection now lives as long as its thread (up to ~70 threads in the web
    # process: anyio's 40, the Garmin pool's 16, the background ones), so its page
    # cache is capped at 1 MB (SQLite's default is 2 MB): ~70 MB at the very most.
    # Before, every call opened a connection with an empty cache.
    conn.execute("PRAGMA cache_size=-1024")
    return conn


def _make_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    for script in (SCHEMA, OAUTH_SCHEMA, OFFICIAL_SCHEMA, FRIENDS_SCHEMA, NOTICES_SCHEMA, APP_SCHEMA,
                   RACE_PROMPT_SCHEMA, PUSH_SCHEMA, WATCH_SCHEMA, APP_PUSH_SCHEMA, SUPPORT_SCHEMA, SUPPORTER_SCHEMA, PRO_SCHEMA,
                   PLAN_CHOICE_SCHEMA, EMAIL_SENDS_SCHEMA, USAGE_WEEKS_SCHEMA, WEEKLY_SKIPS_SCHEMA,
                   OAUTH_RETIRED_SCHEMA, CUT_OFF_SCHEMA, PROVIDER_SCHEMA, CHAT_SCHEMA, NATIVE_SCHEMA,
                   HEARD_SCHEMA, WELCOME_SCHEMA, FEEDBACK_SCHEMA, COACH_NOTES_SCHEMA, RUN_FEEL_SCHEMA, NIGGLES_SCHEMA,
                   STRENGTH_SCHEMA, CONFIDENCE_SCHEMA, INSTALL_SCHEMA, PLAN_HISTORY_SCHEMA):
        conn.executescript(script)
    for statement in MIGRATIONS:
        try:
            conn.execute(statement)
        except sqlite3.OperationalError:
            pass  # Already applied.
    conn.executescript(PEOPLE_SCHEMA)
    for hook in list(_schema_hooks):
        hook(conn)
    conn.commit()


def init_db(*, web: bool | None = None) -> None:
    """Make the database's tables, once, before anything else uses it.

    Called at start-up by hosted.main and worker.main; anything else (a test,
    an admin command) gets it on its first store call. `web=True` is the web
    process with the worker beside it: its connections wait at most
    GARMIN_MCP_WEB_BUSY_MS for a lock (see WEB_BUSY_MS above).
    """
    global _busy_ms
    if web is not None:
        if web:
            try:
                _busy_ms = max(100, int(os.environ.get("GARMIN_MCP_WEB_BUSY_MS", WEB_BUSY_MS)))
            except ValueError:
                _busy_ms = WEB_BUSY_MS
        else:
            _busy_ms = BUSY_WAIT * 1000
        _conn_gen[0] += 1
    _ensure_schema(str(DB_PATH), force=True)


def _ensure_schema(path: str, force: bool = False) -> tuple[int, int] | None:
    with _ready_lock:
        found = _file_id(path)
        if not force and found is not None and _ready.get(path) == found:
            return found
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=BUSY_WAIT)
        try:
            conn.execute(f"PRAGMA busy_timeout={BUSY_WAIT * 1000}")
            _make_schema(conn)
        finally:
            conn.close()
        found = _file_id(path)
        if found is not None:
            _ready[path] = found
        return found


def add_schema(hook: Callable[[sqlite3.Connection], None]) -> None:
    """Another module's tables, made with ours by init_db (and now, if already made)."""
    with _ready_lock:
        _schema_hooks.append(hook)
        _ready.clear()


def _drop_connections() -> None:
    """Forget this thread's connections (the next call opens fresh ones)."""
    held = getattr(_local, "conns", None) or {}
    for conn, *_ in held.values():
        try:
            conn.close()
        except sqlite3.Error:
            pass
    _local.conns = {}


def _connect() -> sqlite3.Connection:
    """This thread's connection to the database, opened on first use.

    Used as `with _connect() as conn:`, which commits (or rolls back) on the
    way out but does not close: the connection stays for the thread's next
    call. Never close it, and never change its isolation_level; use
    open_connection() for a connection of your own.
    """
    path = str(DB_PATH)
    found = _file_id(path)
    if found is None or _ready.get(path) != found:
        found = _ensure_schema(path)
    held = getattr(_local, "conns", None)
    if held is None:
        held = _local.conns = {}
    entry = held.get(path)
    if entry is not None and entry[1] == found and entry[2] == _conn_gen[0]:
        return entry[0]
    if entry is not None:
        try:
            entry[0].close()
        except sqlite3.Error:
            pass
    conn = _open_db(path)
    held[path] = (conn, found, _conn_gen[0])
    return conn


@contextlib.contextmanager
def _durable_connect() -> Any:
    """`with _connect() as conn:`, with synchronous=FULL for this one transaction.

    synchronous=NORMAL (every other write) can lose the last commits, never
    corrupt, if the machine itself crashes. For sign-in credentials that would
    strand someone: a refresh token handed to Claude but never on disk, or a
    renewed Garmin session lost after Garmin retired the old one. So those
    writes sync the WAL on commit, as before Dec 13.
    """
    conn = _connect()
    outer = not conn.in_transaction  # inside another write, that one's setting stands
    if outer:
        conn.execute("PRAGMA synchronous=FULL")
    try:
        with conn:
            yield conn
    finally:
        if outer:
            conn.execute("PRAGMA synchronous=NORMAL")


def open_connection() -> sqlite3.Connection:
    """A connection of the caller's own, not shared with the thread: close it when done."""
    path = str(DB_PATH)
    if _ready.get(path) != _file_id(path):
        _ensure_schema(path)
    return _open_db(path)


def new_user_token() -> str:
    """The URL is the credential, so it has to be unguessable."""
    return secrets.token_urlsafe(32)


def email_fingerprint(email: str) -> str:
    """A stable, non-reversible handle for one person's email address.

    Signing in again has to be able to find and revoke that person's previous
    URLs, which means recognising them across sign-ins. Storing the address to
    do that would undo the point of only keeping a masked copy, so this keeps an
    HMAC of it instead: enough to match, not enough to read.
    """
    key = os.environ.get("GARMIN_MCP_SECRET", "").encode()
    return hmac.new(key, email.strip().lower().encode(), hashlib.sha256).hexdigest()


def save_user(
    email_masked: str,
    token_blob: str,
    user_token: str | None = None,
    *,
    email_hash: str | None = None,
    email: str | None = None,
) -> str:
    """Store someone's Garmin session, retiring any earlier one. Returns their token.

    Signing in again used to mint a second URL and leave the first one working
    for ever, with no way to take it back. Now the old rows go, so a fresh
    sign-in is also how you revoke a link you have lost.
    """
    user_token = user_token or new_user_token()
    encrypted = _cipher().encrypt(token_blob.encode())
    email_enc = _cipher().encrypt(email.strip().encode()) if email and email.strip() else None
    now = int(time.time())
    with _durable_connect() as conn:
        news_seen = opted_out = tip_seen = crew_offer_seen = weekly_sent = weekly_clicked = None
        kept_lang: tuple[str | None, int | None] = (None, None)
        if email_hash:
            # The person is the same, so what they have been told and what they
            # asked for outlives the row being replaced.
            news_seen, opted_out, tip_seen, crew_offer_seen, first_at, weekly_sent, weekly_clicked = conn.execute(
                "SELECT MAX(news_seen), MAX(email_opt_out), MAX(tip_seen), MAX(crew_offer_seen), MIN(created_at), "
                "MAX(weekly_sent), MAX(weekly_clicked) FROM users WHERE email_hash = ?",
                (email_hash,),
            ).fetchone()
            # The language they chose, if they did, outlives the row being replaced too.
            chosen = conn.execute("SELECT lang FROM users WHERE email_hash = ? AND lang_set = 1 AND lang IS NOT NULL "
                                  "ORDER BY created_at DESC LIMIT 1", (email_hash,)).fetchone()
            seen = conn.execute("SELECT lang FROM users WHERE email_hash = ? AND lang IS NOT NULL "
                                "ORDER BY created_at DESC LIMIT 1", (email_hash,)).fetchone()
            kept_lang = (chosen[0], 1) if chosen else ((seen[0], None) if seen else (None, None))
            # When they first connected, too: a new sign-in isn't a new person
            # (the weekly email waits for someone's first week, Nov 9).
            now = min(now, first_at) if first_at else now
            # A link to Garmin's official API belongs to the person, not the
            # row, so it moves to the new one rather than going with the old.
            conn.execute(
                "UPDATE OR IGNORE official_links SET user_token = ? WHERE user_token IN "
                "(SELECT user_token FROM users WHERE email_hash = ? AND user_token != ?)",
                (user_token, email_hash, user_token),
            )
            conn.execute(
                "DELETE FROM users WHERE email_hash = ? AND user_token != ?",
                (email_hash, user_token),
            )
        conn.execute(
            "INSERT INTO users (user_token, email_masked, token_blob, created_at, email_hash, email_enc, "
            "news_seen, email_opt_out, tip_seen, crew_offer_seen, weekly_sent, weekly_clicked) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(user_token) DO UPDATE SET "
            "  token_blob = excluded.token_blob, email_masked = excluded.email_masked, "
            "  email_hash = excluded.email_hash, "
            "  email_enc = COALESCE(excluded.email_enc, users.email_enc), "
            "  route = NULL",
            (user_token, email_masked, encrypted, now, email_hash, email_enc, news_seen, opted_out, tip_seen,
             crew_offer_seen, weekly_sent, weekly_clicked),
        )
        if kept_lang[0]:
            conn.execute("UPDATE users SET lang = ?, lang_set = ? WHERE user_token = ? AND lang IS NULL",
                         (kept_lang[0], kept_lang[1], user_token))
        # A Garmin Connect session stands behind the row now, so it reads from
        # Connect: full history, readiness, gear. Oct 30: someone who approved
        # Daash on Garmin's page, then signed in with a password on their phone,
        # kept the official-only mark and so read nothing from before that day.
        conn.execute("UPDATE official_links SET official_only = NULL WHERE user_token = ?", (user_token,))
        conn.execute("DELETE FROM broken_connections WHERE user_token = ? OR person = ?", (user_token, email_hash or user_token))
    return user_token


def repair_password_on_official() -> int:
    """Lift the official-only mark from rows a password sign-in has since joined.

    Before save_user cleared it (Oct 30), such a row kept route 'official' with
    a Connect session stored and unused. Returns how many were repaired.
    """
    cipher = _cipher()
    with _connect() as conn:
        rows = conn.execute("SELECT user_token, token_blob FROM users WHERE route = 'official'").fetchall()
        joined = []
        for user_token, blob in rows:
            try:
                if cipher.decrypt(blob):
                    joined.append(user_token)
            except InvalidToken:
                continue
        for user_token in joined:
            conn.execute("UPDATE users SET route = NULL WHERE user_token = ?", (user_token,))
            conn.execute("UPDATE official_links SET official_only = NULL WHERE user_token = ?", (user_token,))
        # A password sign-in that made a fresh row carried the link over with
        # its mark still on (the same morning, on a phone). Once only, so the
        # preview's own official-only switch isn't undone at every start.
        conn.execute("CREATE TABLE IF NOT EXISTS repairs (name TEXT PRIMARY KEY, done_at INTEGER)")
        if conn.execute("INSERT OR IGNORE INTO repairs VALUES ('official_only_carried', ?)",
                        (int(time.time()),)).rowcount:
            joined += [row[0] for row in conn.execute(
                "SELECT l.user_token FROM official_links l JOIN users u ON u.user_token = l.user_token "
                "WHERE l.official_only = 1 AND COALESCE(u.route, '') != 'official'").fetchall()]
            conn.execute(
                "UPDATE official_links SET official_only = NULL WHERE official_only = 1 AND user_token IN "
                "(SELECT user_token FROM users WHERE COALESCE(route, '') != 'official')")
    return len(joined)


def record_people() -> int:
    """Add everyone connected now to people_ever, for rows from before it. Returns how many were new."""
    with _connect() as conn:
        return conn.execute(
            "INSERT OR IGNORE INTO people_ever (person, first_at) "
            "SELECT COALESCE(email_hash, user_token), MIN(created_at) FROM users "
            "GROUP BY COALESCE(email_hash, user_token)"
        ).rowcount


def count_people_since(since: int) -> int:
    """People whose first connection was at or after `since`, disconnected or not."""
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM people_ever WHERE first_at >= ?", (since,)).fetchone()[0]


def add_friends(emails: list[tuple[str, str]]) -> int:
    """Name (address, masked address) pairs as Bart's friends. Returns how many were new."""
    now = int(time.time())
    with _connect() as conn:
        return sum(conn.execute("INSERT OR IGNORE INTO friends VALUES (?, ?, ?)",
                                (email_fingerprint(email), masked, now)).rowcount for email, masked in emails)


def add_friends_by_fingerprint(fingerprints: list[str]) -> int:
    """Name people already on Daash as friends by their fingerprint, with the masked
    address their account shows. Returns how many were new."""
    now = int(time.time())
    with _connect() as conn:
        added = 0
        for fingerprint in fingerprints:
            row = conn.execute("SELECT email_masked FROM users WHERE email_hash = ? ORDER BY created_at DESC",
                               (fingerprint,)).fetchone()
            added += conn.execute("INSERT OR IGNORE INTO friends VALUES (?, ?, ?)",
                                  (fingerprint, row[0] if row else "hidden", now)).rowcount
    return added


def remove_friends(emails: list[str]) -> int:
    with _connect() as conn:
        return sum(conn.execute("DELETE FROM friends WHERE email_hash = ?", (email_fingerprint(e),)).rowcount
                   for e in emails)


def friends() -> list[tuple[str, str]]:
    """Every friend as (fingerprint, masked address), oldest first."""
    with _connect() as conn:
        return [(h, m) for h, m in conn.execute("SELECT email_hash, email_masked FROM friends ORDER BY added_at")]


def email_hash_for(user_token: str) -> str | None:
    """The per-person handle behind one URL token, or None for an unknown token."""
    with _connect() as conn:
        row = conn.execute("SELECT email_hash FROM users WHERE user_token = ?", (user_token,)).fetchone()
    return row[0] if row and row[0] else None


def tokens_for(email_hash: str) -> list[str]:
    """Every URL token currently issued to one person, newest last."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT user_token FROM users WHERE email_hash = ? ORDER BY created_at",
            (email_hash,),
        ).fetchall()
    return [row[0] for row in rows]


def delete_user(user_token: str) -> bool:
    """Forget someone entirely. Their URL stops working immediately."""
    with _durable_connect() as conn:
        gone = conn.execute(
            "DELETE FROM users WHERE user_token = ?", (user_token,)
        ).rowcount > 0
        # Their links to other providers, credentials and all.
        conn.execute("DELETE FROM provider_connections WHERE user_token = ?", (user_token,))
        conn.execute("DELETE FROM provider_items WHERE user_token = ?", (user_token,))
    from . import garmin_cache  # what Garmin said about them goes too
    garmin_cache.forget(user_token)
    return gone


def load_blob(user_token: str) -> str | None:
    """Decrypt someone's token blob, or None if we don't know them."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT token_blob FROM users WHERE user_token = ?", (user_token,)
        ).fetchone()
    if not row:
        return None
    try:
        return _cipher().decrypt(row[0]).decode()
    except InvalidToken:
        # The encryption key changed; the stored blob is unreadable. Treat it as
        # absent so the person is asked to sign in again.
        return None


def update_blob(user_token: str, token_blob: str, *, in_use: bool = True) -> None:
    """Persist a refreshed token so the next request resumes from it.

    in_use=False is the keep-alive renewing an idle session: the token is
    saved but the person is not counted as having used the connector.
    """
    encrypted = _cipher().encrypt(token_blob.encode())
    with _durable_connect() as conn:
        if in_use:
            conn.execute(
                "UPDATE users SET token_blob = ?, last_seen_at = ? WHERE user_token = ?",
                (encrypted, int(time.time()), user_token),
            )
        else:
            conn.execute(
                "UPDATE users SET token_blob = ? WHERE user_token = ?",
                (encrypted, user_token),
            )
        conn.execute("DELETE FROM broken_connections WHERE user_token = ?", (user_token,))


def idle_users(idle_for: int) -> list[str]:
    """Connections neither used nor kept alive in the last `idle_for` seconds.

    Only those with a Garmin Connect session to keep alive: someone who signed
    up through Garmin's own page, or with Suunto alone, has none, and Garmin's
    tokens renew on use.
    """
    cutoff = int(time.time()) - idle_for
    with _connect() as conn:
        rows = conn.execute(
            "SELECT user_token FROM users "
            "WHERE COALESCE(last_seen_at, created_at) < ? AND COALESCE(kept_alive_at, 0) < ? "
            f"AND COALESCE(route, '') NOT IN ({', '.join('?' * len(NO_CONNECT_ROUTES))}) "
            "ORDER BY COALESCE(kept_alive_at, 0)",
            (cutoff, cutoff, *NO_CONNECT_ROUTES),
        ).fetchall()
    return [row[0] for row in rows]


def claim_news(user_token: str, version: int) -> bool:
    """True once per person per version: the caller shows the note, nobody else.

    One UPDATE that only matches while the note is still unseen, so two tool
    calls landing together can't both show it.
    """
    with _connect() as conn:
        return conn.execute(
            "UPDATE users SET news_seen = ? WHERE user_token = ? AND COALESCE(news_seen, 0) < ?",
            (version, user_token, version),
        ).rowcount > 0


def race_prompts(member: str, races: list[str], now: int | None = None) -> dict[str, dict[str, Any]]:
    """Each race's prompt state, recording the ones seen for the first time."""
    now = int(now or time.time())
    with _connect() as conn:
        conn.executemany("INSERT OR IGNORE INTO race_prompts (member, race, first_seen) VALUES (?, ?, ?)",
                         [(member, r, now) for r in races])
        rows = conn.execute(
            f"SELECT race, first_seen, snoozes, snoozed_at, shown_at, not_goal FROM race_prompts WHERE member = ? "
            f"AND race IN ({','.join('?' * len(races))})", (member, *races)).fetchall() if races else []
    return {r[0]: {"first_seen": r[1], "snoozes": r[2], "snoozed_at": r[3], "shown_at": r[4], "not_goal": bool(r[5])}
            for r in rows}


def race_prompt_shown(member: str, race: str, now: int | None = None) -> bool:
    """True once per showing of the full card: first, then again after each "Not now" runs out."""
    now = int(now or time.time())
    with _connect() as conn:
        return conn.execute(
            "UPDATE race_prompts SET shown_at = ? WHERE member = ? AND race = ? "
            "AND (shown_at IS NULL OR (snoozed_at IS NOT NULL AND shown_at < snoozed_at))",
            (now, member, race)).rowcount > 0


def race_prompt_snooze(member: str, race: str, now: int | None = None) -> None:
    with _connect() as conn:
        conn.execute("UPDATE race_prompts SET snoozes = snoozes + 1, snoozed_at = ? WHERE member = ? AND race = ?",
                     (int(now or time.time()), member, race))


def race_prompt_not_goal(member: str, race: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE race_prompts SET not_goal = 1 WHERE member = ? AND race = ?", (member, race))


def forget_race_prompts(member: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM race_prompts WHERE member = ?", (member,))


def claim_crew_offer(user_token: str) -> bool:
    """True the first time for each person, like claim_tip: the one offer to start a crew."""
    with _connect() as conn:
        return conn.execute(
            "UPDATE users SET crew_offer_seen = 1 WHERE user_token = ? AND COALESCE(crew_offer_seen, 0) = 0",
            (user_token,),
        ).rowcount > 0


def claim_tip(user_token: str) -> bool:
    """True the first time for each person, like claim_news, for the one-off tip."""
    with _connect() as conn:
        return conn.execute(
            "UPDATE users SET tip_seen = 1 WHERE user_token = ? AND COALESCE(tip_seen, 0) = 0",
            (user_token,),
        ).rowcount > 0


def claim_app_offer(user_token: str, every: int, now: int | None = None) -> bool:
    """True when a chat may bring up the Daash app: at most once per ``every`` seconds.

    Claimed like claim_news, in one UPDATE, so two answers at once can't both
    bring it up.
    """
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        return conn.execute(
            "UPDATE users SET app_offered_at = ? WHERE user_token = ? AND COALESCE(app_offered_at, 0) <= ?",
            (now, user_token, now - every),
        ).rowcount > 0


def used_client_since(subject: str, client_id: str, since: int) -> bool:
    """Whether this person signed in with, or refreshed, this client since then."""
    with _connect() as conn:
        return conn.execute(
            "SELECT 1 FROM oauth_tokens WHERE subject = ? AND client_id = ? AND created_at >= ? LIMIT 1",
            (subject, client_id, since),
        ).fetchone() is not None


def unsubscribe_signature(email_hash: str) -> str:
    """What makes an unsubscribe link genuine: only this server can sign one."""
    key = os.environ.get("GARMIN_MCP_SECRET", "").encode()
    return hmac.new(key, f"unsubscribe:{email_hash}".encode(), hashlib.sha256).hexdigest()[:24]


def claim_notice(kind: str, key: str) -> bool:
    """True the first time only: whoever claims it does it, nobody else."""
    with _connect() as conn:
        return conn.execute(
            "INSERT OR IGNORE INTO notices (kind, key, at) VALUES (?, ?, ?)", (kind, key, int(time.time()))
        ).rowcount > 0


def has_notice(kind: str, key: str) -> bool:
    """Whether this one-time notice has already been claimed."""
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM notices WHERE kind = ? AND key = ? LIMIT 1", (kind, key)).fetchone() is not None


def history_signature(garmin_user_id: str) -> str:
    """What makes a link to add someone's past runs genuine: only this server can sign one."""
    key = os.environ.get("GARMIN_MCP_SECRET", "").encode()
    return hmac.new(key, f"history:{garmin_user_id}".encode(), hashlib.sha256).hexdigest()[:24]


def email_recipient(user_token: str) -> tuple[str, str] | None:
    """(email, email_hash) for someone who can be emailed, else None."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT email_enc, email_hash FROM users WHERE user_token = ? AND email_enc IS NOT NULL "
            "AND email_hash IS NOT NULL",
            (user_token,),
        ).fetchone()
        if not row:
            return None
        out = conn.execute(
            "SELECT MAX(COALESCE(email_opt_out, 0)) FROM users WHERE email_hash = ?", (row[1],)
        ).fetchone()
    if out and out[0]:
        return None
    try:
        return _cipher().decrypt(row[0]).decode(), row[1]
    except InvalidToken:
        return None


def opt_out_of_email(email_hash: str) -> bool:
    """Stop update emails to this person. True if they were connected."""
    with _connect() as conn:
        return conn.execute(
            "UPDATE users SET email_opt_out = 1 WHERE email_hash = ?", (email_hash,)
        ).rowcount > 0


def emailable() -> list[tuple[str, str]]:
    """(email, email_hash) for everyone with an address kept who hasn't opted out."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT email_enc, email_hash FROM users "
            "WHERE email_enc IS NOT NULL AND email_hash IS NOT NULL AND COALESCE(email_opt_out, 0) = 0"
        ).fetchall()
    out = []
    for enc, fingerprint in rows:
        try:
            out.append((_cipher().decrypt(enc).decode(), fingerprint))
        except InvalidToken:
            continue
    return out


def weekly_recipients(joined_before: float | None = None) -> list[tuple[str, str, str]]:
    """(user_token, email, email_hash) for each person who can be emailed, once each.

    One person can have several connections (Claude, ChatGPT); the email comes
    from the one they used last, and goes once. With joined_before, only people
    who first connected before then: someone who joined last night has no week
    to sum up yet (Nov 9).
    """
    with _connect() as conn:
        rows = conn.execute(
            "SELECT user_token, email_enc, email_hash FROM users "
            "WHERE email_enc IS NOT NULL AND email_hash IS NOT NULL AND COALESCE(email_opt_out, 0) = 0 "
            "ORDER BY COALESCE(last_seen_at, created_at) DESC"
        ).fetchall()
        joined = dict(conn.execute(
            "SELECT email_hash, MIN(created_at) FROM users WHERE email_hash IS NOT NULL GROUP BY email_hash"
        ).fetchall())
    out, seen = [], set()
    for user_token, enc, fingerprint in rows:
        if fingerprint in seen:
            continue
        if joined_before is not None and (joined.get(fingerprint) or 0) > joined_before:
            seen.add(fingerprint)
            continue
        try:
            email = _cipher().decrypt(enc).decode()
        except InvalidToken:
            continue
        seen.add(fingerprint)
        out.append((user_token, email, fingerprint))
    return out


def weekly_standing() -> dict[str, tuple[int, str, str, int]]:
    """Per person (email_hash): (last used Daash, Monday of their last weekly email, of their
    last click, when they first connected).

    What orders the weekly email when it can't go to everyone (Nov 9, Nov 16).
    """
    with _connect() as conn:
        rows = conn.execute(
            "SELECT email_hash, MAX(COALESCE(last_seen_at, 0)), MAX(COALESCE(weekly_sent, '')), "
            "MAX(COALESCE(weekly_clicked, '')), MIN(COALESCE(created_at, 0)) FROM users "
            "WHERE email_hash IS NOT NULL GROUP BY email_hash"
        ).fetchall()
    return {fp: (seen, sent, clicked, joined) for fp, seen, sent, clicked, joined in rows}


def note_email_sent(kind: str, now: float | None = None) -> None:
    """Count one email Resend took, against today (UTC) and its kind."""
    day = time.strftime("%Y-%m-%d", time.gmtime(now or time.time()))
    with _connect() as conn:
        conn.execute("INSERT INTO email_sends (day, kind, n) VALUES (?, ?, 1) "
                     "ON CONFLICT(day, kind) DO UPDATE SET n = n + 1", (day, kind))


def emails_sent(day: str, kind: str | None = None) -> int:
    """Emails counted on a UTC day (YYYY-MM-DD), or a month (YYYY-MM), of one kind or all."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(n), 0) FROM email_sends WHERE day LIKE ?" + (" AND kind = ?" if kind else ""),
            (day + "%", kind) if kind else (day + "%",)).fetchone()
    return int(row[0])


def seed_email_count(day: str, kind: str, n: int) -> None:
    """Start a day's count where nothing was counted yet (sends from before counting began)."""
    if n <= 0:
        return
    with _connect() as conn:
        conn.execute("INSERT OR IGNORE INTO email_sends (day, kind, n) VALUES (?, ?, ?)", (day, kind, n))


def weekly_sent_count(monday: str) -> int:
    """How many people this Monday's email has gone to (or been tried for) so far."""
    with _connect() as conn:
        return conn.execute(
            "SELECT COUNT(DISTINCT email_hash) FROM users WHERE weekly_sent = ?", (monday,)
        ).fetchone()[0]


def mark_weekly_clicked(email_hash: str, monday: str) -> None:
    """Someone clicked through from a weekly email: they go first next time it's capped."""
    with _connect() as conn:
        conn.execute(
            "UPDATE users SET weekly_clicked = ? WHERE email_hash = ? AND COALESCE(weekly_clicked, '') < ?",
            (monday, email_hash, monday),
        )


def claim_weekly(email_hash: str, monday: str) -> bool:
    """True once per person per week: whoever claims it sends it, nobody else, restarts included."""
    with _connect() as conn:
        return conn.execute(
            "UPDATE users SET weekly_sent = ? WHERE email_hash = ? AND COALESCE(weekly_sent, '') < ?",
            (monday, email_hash, monday),
        ).rowcount > 0


def mark_kept_alive(user_token: str) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE users SET kept_alive_at = ? WHERE user_token = ?",
            (int(time.time()), user_token),
        )


def get_user(user_token: str) -> User | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT user_token, email_masked, created_at, email_hash, default_provider "
            "FROM users WHERE user_token = ?",
            (user_token,),
        ).fetchone()
    return User(*row) if row else None


def key_check(sample: int = 20) -> tuple[int, int]:
    """How many of the newest stored sessions were tried, and how many the key opened.

    A wrong GARMIN_MCP_SECRET fails quietly: every session reads as absent, and
    each person's connection is then dropped as signed out the next time they
    use it, one by one, until nobody is connected. The hosted server checks
    this before it starts. Every row holds a Fernet token, official-only ones
    an encrypted empty string, so the right key opens all of them.
    """
    with _connect() as conn:
        rows = conn.execute(
            "SELECT token_blob FROM users ORDER BY created_at DESC LIMIT ?", (sample,)
        ).fetchall()
    cipher = _cipher()
    readable = 0
    for (blob,) in rows:
        try:
            cipher.decrypt(blob)
            readable += 1
        except (InvalidToken, TypeError):
            pass
    return len(rows), readable


def count_users() -> int:
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def touch_user(user_token: str) -> bool:
    """Note that this person's connector was just used. True the first time.

    last_seen_at used to move only when a token refreshed, which is every few
    weeks at best. It now moves on use, so it can answer the one question the
    front page asks: how many people actually used this recently. The first
    touch is reported separately: it is the moment a sign-in turned into a
    connector that works.
    """
    with _connect() as conn:
        row = conn.execute(
            "SELECT last_seen_at FROM users WHERE user_token = ?", (user_token,)
        ).fetchone()
        conn.execute(
            "UPDATE users SET last_seen_at = ? WHERE user_token = ?",
            (int(time.time()), user_token),
        )
    return bool(row) and row[0] is None


def email_for(user_token: str) -> str | None:
    """The address this connection was signed in with, where one was kept."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT email_enc FROM users WHERE user_token = ?", (user_token,)
        ).fetchone()
    if not row or not row[0]:
        return None
    try:
        return _cipher().decrypt(row[0]).decode()
    except InvalidToken:
        return None


def count_active(days: int = 30) -> int:
    """People seen in the last `days` days. A fresh sign-in counts as seen."""
    cutoff = int(time.time()) - days * 86400
    with _connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM users WHERE last_seen_at >= ? OR created_at >= ?",
            (cutoff, cutoff),
        ).fetchone()[0]


# --------------------------------------------------------------------------
# OAuth
# --------------------------------------------------------------------------


def token_hash(token: str) -> str:
    """Tokens are stored hashed, so the database holds nothing usable.

    Unlike the Garmin blob, a bearer token needs no reversing: verifying one
    only means recognising it again. Anyone reading the database gets a list of
    hashes they cannot present to anything.
    """
    return hashlib.sha256(token.encode()).hexdigest()


def save_oauth_client(client_id: str, client_json: str) -> None:
    with _durable_connect() as conn:
        conn.execute(
            "INSERT INTO oauth_clients (client_id, client_json, created_at) "
            "VALUES (?, ?, ?) ON CONFLICT(client_id) DO UPDATE SET "
            "  client_json = excluded.client_json",
            (client_id, client_json, int(time.time())),
        )


def load_oauth_client(client_id: str) -> str | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT client_json FROM oauth_clients WHERE client_id = ?", (client_id,)
        ).fetchone()
    return row[0] if row else None


def save_oauth_code(code: str, code_json: str, expires_at: int) -> None:
    with _durable_connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO oauth_codes (code, code_json, expires_at) "
            "VALUES (?, ?, ?)",
            (token_hash(code), code_json, expires_at),
        )


def take_oauth_code(code: str) -> str | None:
    """Read an authorization code and consume it. Single use, by construction."""
    digest = token_hash(code)
    now = int(time.time())
    with _durable_connect() as conn:
        conn.execute("DELETE FROM oauth_codes WHERE expires_at < ?", (now,))
        row = conn.execute(
            "SELECT code_json FROM oauth_codes WHERE code = ?", (digest,)
        ).fetchone()
        conn.execute("DELETE FROM oauth_codes WHERE code = ?", (digest,))
    return row[0] if row else None


def clients_by_use(subject: str) -> list[str]:
    """The clients (Claude, ChatGPT, the Daash app…) this account has held a
    sign-in from, the one that took a token most recently first. A client in
    use renews its token every hour or so, so this is the one used last."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT client_id FROM oauth_tokens WHERE subject = ? GROUP BY client_id ORDER BY MAX(created_at) DESC",
            (subject,),
        ).fetchall()
    return [r[0] for r in rows]


def save_oauth_token(
    token: str,
    *,
    kind: str,
    client_id: str,
    subject: str,
    scopes: str,
    resource: str | None,
    expires_at: int | None,
    parent_hash: str | None = None,
) -> None:
    _cache_drop(token_hash(token))
    with _durable_connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO oauth_tokens "
            "(token_hash, kind, client_id, subject, scopes, resource, expires_at, created_at, parent_hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                token_hash(token), kind, client_id, subject, scopes,
                resource, expires_at, int(time.time()), parent_hash,
            ),
        )


# How long a refresh token keeps working once the pair minted from it has
# been used: long enough for a duplicate request sent at the same moment.
ROTATION_GRACE = 120


# Dec 13: access tokens are read on every /mcp request, twice (the auth
# middleware, then the SDK's load_access_token), so recently read ones are
# kept in memory for TOKEN_CACHE_TTL seconds, keyed by the token's hash, never
# the token. Revoking or deleting a token in this process drops it from the
# cache at once; a token deleted by the worker process is refused here within
# TOKEN_CACHE_TTL. Refresh tokens are read once an hour or so, at /token, and
# their expiry moves when they retire, so they are always read from SQLite.
TOKEN_CACHE_TTL = 60.0
TOKEN_CACHE_MAX = 10_000
_token_cache: "OrderedDict[str, tuple[float, dict]]" = OrderedDict()
_token_lock = threading.Lock()
# How many times load_oauth_token has read SQLite, for the tests.
token_reads = [0]
# Bumped on every drop, so a read that raced a revoke isn't cached after it.
_cache_gen = [0]

# A token's first use (used_at, and retiring the refresh token it was minted
# from) used to be an UPDATE inside load_oauth_token, on the request path: a
# write, so it waited for any write the worker held. Now the first use is
# noted here and written by a background thread every USE_FLUSH_EVERY seconds,
# and before any refresh token is read, so rotation behaves as it did.
USE_FLUSH_EVERY = 3.0
_pending_uses: dict[str, tuple[int, str | None]] = {}
_uses_lock = threading.Lock()
_flusher: list[threading.Thread] = []


def _cache_drop(hashed: str) -> None:
    with _token_lock:
        _cache_gen[0] += 1
        _token_cache.pop(hashed, None)


def _cache_drop_subject(subject: str) -> None:
    with _token_lock:
        _cache_gen[0] += 1
        for key in [k for k, (_, row) in _token_cache.items() if row["subject"] == subject]:
            _token_cache.pop(key, None)


def clear_token_cache() -> None:
    with _token_lock:
        _cache_gen[0] += 1
        _token_cache.clear()


def _note_use(hashed: str, at: int, parent: str | None) -> None:
    with _uses_lock:
        _pending_uses.setdefault(hashed, (at, parent))
        if not _flusher or not _flusher[0].is_alive():
            thread = threading.Thread(target=_flush_forever, name="token-uses", daemon=True)
            _flusher[:] = [thread]
            thread.start()


def _flush_forever() -> None:
    while True:
        time.sleep(USE_FLUSH_EVERY)
        try:
            flush_token_uses()
        except Exception:  # noqa: BLE001 - locked for a moment: the uses stay queued
            pass


def flush_token_uses() -> int:
    """Write the first uses noted since the last flush. Returns how many were new."""
    with _uses_lock:
        if not _pending_uses:
            return 0
        taking = dict(_pending_uses)
        _pending_uses.clear()
    written = 0
    try:
        with _durable_connect() as conn:
            for hashed, (at, parent) in taking.items():
                first = conn.execute("UPDATE oauth_tokens SET used_at = ? WHERE token_hash = ? AND used_at IS NULL",
                                     (at, hashed)).rowcount == 1
                if first:
                    written += 1
                    if parent:
                        _retire_hash(conn, parent, at + ROTATION_GRACE, "rotated")
    except BaseException:
        with _uses_lock:
            for hashed, use in taking.items():
                _pending_uses.setdefault(hashed, use)
        raise
    return written


def _flush_at_exit() -> None:
    try:
        flush_token_uses()
    except Exception:  # noqa: BLE001 - stopping anyway; the next use notes it again
        pass


atexit.register(_flush_at_exit)


def load_oauth_token(token: str, kind: str) -> dict | None:
    """Return a token's row, or None if unknown or expired.

    The first time a token minted by a renewal is used, the app has shown it
    got that renewal's reply, so the refresh token it replaced retires (after
    ROTATION_GRACE). Until then the old one still works: a reply lost to a
    restart or a dropped connection can't strand the app (Nov 18). That first
    use is written shortly after, by flush_token_uses (Dec 13).
    """
    hashed = token_hash(token)
    now = time.time()
    found = None
    gen = _cache_gen[0]
    if kind == "access":
        with _token_lock:
            held = _token_cache.get(hashed)
            if held is not None and now - held[0] < TOKEN_CACHE_TTL:
                found = held[1]
            elif held is not None:
                _token_cache.pop(hashed, None)
    else:
        try:
            flush_token_uses()  # a refresh token's expiry depends on uses noted so far
        except sqlite3.OperationalError:
            pass  # locked: they stay queued, and the token reads as it was

    if found is None:
        with _connect() as conn:
            row = conn.execute(
                "SELECT client_id, subject, scopes, resource, expires_at, parent_hash, used_at FROM oauth_tokens "
                "WHERE token_hash = ? AND kind = ?",
                (hashed, kind),
            ).fetchone()
        token_reads[0] += 1
        if not row:
            return None
        found = {"client_id": row[0], "subject": row[1], "scopes": row[2], "resource": row[3],
                 "expires_at": row[4], "parent_hash": row[5], "used": row[6] is not None}
        if kind == "access" and (row[4] is None or row[4] >= now):
            with _token_lock:
                if gen == _cache_gen[0]:
                    _token_cache[hashed] = (now, found)
                while len(_token_cache) > TOKEN_CACHE_MAX:
                    _token_cache.popitem(last=False)
    expires_at = found["expires_at"]
    if expires_at is not None and expires_at < now:
        _cache_drop(hashed)
        delete_oauth_token(token, reason=None)
        return None
    if not found["used"]:
        found["used"] = True
        _note_use(hashed, int(now), found["parent_hash"])
    return {
        "client_id": found["client_id"],
        "subject": found["subject"],
        "scopes": found["scopes"].split() if found["scopes"] else [],
        "resource": found["resource"],
        "expires_at": expires_at,
    }


# Nov 15: 15 minutes (was 30). A card tapped later than that falls back to
# the app's own sign-in, with the screen it was opening kept.
HANDOFF_LIFETIME = 15 * 60
# Dec 28: a link written into a chat's answer can't ask for a fresh one when it's tapped, as a
# card's button does, and is often tapped well after the answer: two hours.
CHAT_HANDOFF_LIFETIME = 2 * 3600
# How long a used or expired code is remembered, to say which it was.
# Dec 13 (BAR-69): kept two weeks past expiry, not one day, so a welcome email's link opened
# days late still knows whose it was and can offer a fresh one instead of "invalid".
HANDOFF_KEPT = 14 * 86400


def new_handoff(subject: str, lifetime: int = HANDOFF_LIFETIME) -> str:
    """A code that signs the companion app in as this person, once, within the lifetime."""
    code = secrets.token_urlsafe(24)
    now = int(time.time())
    with _connect() as conn:
        conn.execute("DELETE FROM app_handoffs WHERE expires_at < ?", (now - HANDOFF_KEPT,))
        conn.execute("INSERT INTO app_handoffs (code_hash, subject, expires_at) VALUES (?, ?, ?)",
                     (token_hash(code), subject, now + lifetime))
    return code


# A code to type on another device (Dec 4): the home-screen app on an iPhone keeps
# its own sign-in, so a link opened in Safari can't sign it in. Eight characters
# with nothing easy to misread, good for 10 minutes, spent once like any handoff.
PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PAIR_LIFETIME = 10 * 60


def pair_code_clean(code: str) -> str:
    return "".join(c for c in str(code).upper() if c in PAIR_ALPHABET)


def new_pair_code(subject: str) -> str:
    """A short code to type into the installed app, signing it in as this person."""
    code = "".join(secrets.choice(PAIR_ALPHABET) for _ in range(8))
    now = int(time.time())
    with _connect() as conn:
        conn.execute("DELETE FROM app_handoffs WHERE expires_at < ?", (now - HANDOFF_KEPT,))
        conn.execute("INSERT INTO app_handoffs (code_hash, subject, expires_at) VALUES (?, ?, ?)",
                     (token_hash(code), subject, now + PAIR_LIFETIME))
    return f"{code[:4]}-{code[4:]}"


def take_handoff(code: str) -> str | None:
    """Whose sign-in a code carries, spending it. None if unknown, used or expired."""
    subject, result = redeem_handoff(code)
    return subject if result == "success" else None


def redeem_handoff(code: str) -> tuple[str | None, str]:
    """Spend a magic-link code: (whose it is, what happened).

    The result is "success", "expired", "used" or "invalid". The subject comes
    back for expired and used codes too, so the attempt can be counted against
    the right person; it signs nobody in.
    """
    now = int(time.time())
    with _connect() as conn:
        row = conn.execute("SELECT subject, expires_at, used_at FROM app_handoffs WHERE code_hash = ?",
                           (token_hash(code),)).fetchone()
        if not row:
            return None, "invalid"
        subject, expires_at, used_at = row
        if used_at:
            return subject, "used"
        if expires_at < now:
            return subject, "expired"
        # Spent at once, in the same statement that checks it was unspent, so
        # two taps at the same moment can't both sign in.
        spent = conn.execute("UPDATE app_handoffs SET used_at = ? WHERE code_hash = ? AND used_at IS NULL",
                             (now, token_hash(code))).rowcount
    return (subject, "success") if spent == 1 else (subject, "used")


def peek_handoff(code: str) -> tuple[str | None, str]:
    """What redeem_handoff would say, without spending it: for offering a fresh link."""
    if not code:
        return None, "invalid"
    with _connect() as conn:
        row = conn.execute("SELECT subject, expires_at, used_at FROM app_handoffs WHERE code_hash = ?",
                           (token_hash(code),)).fetchone()
    if not row:
        return None, "invalid"
    subject, expires_at, used_at = row
    if used_at:
        return subject, "used"
    return subject, ("expired" if expires_at < int(time.time()) else "unused")


FRESH_LINKS_PER_DAY = 3


def claim_fresh_link(code: str, subject: str, now: int | None = None, per_day: int = FRESH_LINKS_PER_DAY) -> bool:
    """True when a fresh link may go for this spent or expired one: once per old link, and at most
    `per_day` a day per person, so a stale link can't be used to fill someone's inbox."""
    now = int(now or time.time())
    with _connect() as conn:
        today = conn.execute("SELECT COUNT(*) FROM fresh_links WHERE subject = ? AND sent_at > ?",
                             (subject, now - 86400)).fetchone()[0]
        if today >= per_day:
            return False
        return conn.execute("INSERT OR IGNORE INTO fresh_links (code_hash, subject, sent_at) VALUES (?, ?, ?)",
                            (token_hash(code), subject, now)).rowcount > 0


def release_fresh_link(code: str) -> None:
    """Give a claim back when the email didn't go, so a second tap can try again."""
    with _connect() as conn:
        conn.execute("DELETE FROM fresh_links WHERE code_hash = ?", (token_hash(code),))


INSTALL_PLATFORMS = ("ios", "android")
# An icon not opened for this long may well be gone.
INSTALL_RECENT = 60 * 86400


def note_app_install(person: str, platform: str, now: int | None = None) -> None:
    """Daash was opened from this person's home screen, on this kind of phone."""
    if platform not in INSTALL_PLATFORMS:
        return
    with _connect() as conn:
        conn.execute("INSERT INTO app_installs (person, platform, last_at) VALUES (?, ?, ?) "
                     "ON CONFLICT (person, platform) DO UPDATE SET last_at = excluded.last_at",
                     (person, platform, int(now or time.time())))


def has_app_install(person: str, platform: str, within: int = INSTALL_RECENT) -> bool:
    """Whether they've opened Daash from the home screen of this kind of phone lately."""
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM app_installs WHERE person = ? AND platform = ? AND last_at > ?",
                            (person, platform, int(time.time()) - within)).fetchone() is not None


def clients_for(subject: str) -> list[str]:
    """The clients that hold a sign-in for someone that hasn't lapsed: what they've connected Daash to."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT client_id FROM oauth_tokens WHERE subject = ? AND (expires_at IS NULL OR expires_at > ?)",
            (subject, int(time.time())),
        ).fetchall()
    return [r[0] for r in rows]


def peek_oauth_token(token: str, kind: str) -> dict | None:
    """A token's row even if it has expired, for saying why it was refused.

    Reads only: load_oauth_token is still what decides whether a token works.
    """
    if kind == "refresh":
        with contextlib.suppress(sqlite3.OperationalError):
            flush_token_uses()
    with _connect() as conn:
        row = conn.execute(
            "SELECT client_id, subject, expires_at, created_at FROM oauth_tokens "
            "WHERE token_hash = ? AND kind = ?",
            (token_hash(token), kind),
        ).fetchone()
    if not row:
        return None
    client_id, subject, expires_at, created_at = row
    return {"client_id": client_id, "subject": subject, "expires_at": expires_at, "created_at": created_at}


def sweep_expired_oauth() -> int:
    """Delete expired tokens and codes. They are refused already; this is space.

    An hour's access token and a rotated refresh token are only deleted when
    presented again, and most never are, so without this every renewal left
    two rows behind for ever.
    """
    now = int(time.time())
    clear_token_cache()
    with _connect() as conn:
        _remember_retired(conn, "t.expires_at IS NOT NULL AND t.expires_at < ?", (now,), None)
        removed = conn.execute(
            "DELETE FROM oauth_tokens WHERE expires_at IS NOT NULL AND expires_at < ?", (now,)
        ).rowcount
        conn.execute("DELETE FROM oauth_codes WHERE expires_at < ?", (now,))
        conn.execute("DELETE FROM oauth_retired WHERE retired_at < ?", (now - RETIRED_KEPT,))
    return removed


def _retire_hash(conn: sqlite3.Connection, hashed: str, at: int, reason: str) -> None:
    """Bring a token's expiry forward to `at` (never back), noting why."""
    _cache_drop(hashed)
    conn.execute(
        "UPDATE oauth_tokens SET expires_at = ?, retired = COALESCE(retired, ?) "
        "WHERE token_hash = ? AND (expires_at IS NULL OR expires_at > ?)",
        (at, reason, hashed, at),
    )


def _remember_retired(conn: sqlite3.Connection, where: str, args: tuple, reason: str | None) -> None:
    """Note the refresh tokens about to be deleted, and why, before they go.

    `reason` None keeps what the row says (rotated), else "expired". On a
    disconnect, nobody is named: Disconnect keeps nothing about the person.
    """
    named = reason != "disconnected"
    conn.execute(
        "INSERT OR REPLACE INTO oauth_retired (token_hash, client_id, subject, person, reason, retired_at) "
        f"SELECT t.token_hash, t.client_id, {'t.subject' if named else 'NULL'}, {'u.email_hash' if named else 'NULL'}, "
        f"COALESCE(?, t.retired, 'expired'), ? FROM oauth_tokens t LEFT JOIN users u ON u.user_token = t.subject "
        f"WHERE t.kind = 'refresh' AND {where}",
        (reason, int(time.time()), *args),
    )


def retired_token(token: str) -> dict | None:
    """Why a refresh token that no longer exists was deleted, and whose it was, if known."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT client_id, subject, person, reason, retired_at FROM oauth_retired WHERE token_hash = ?",
            (token_hash(token),),
        ).fetchone()
    if not row:
        return None
    return dict(zip(("client_id", "subject", "person", "reason", "retired_at"), row))


def delete_oauth_token(token: str, reason: str | None = "revoked") -> None:
    _cache_drop(token_hash(token))
    with _durable_connect() as conn:
        _remember_retired(conn, "t.token_hash = ?", (token_hash(token),), reason)
        conn.execute("DELETE FROM oauth_tokens WHERE token_hash = ?", (token_hash(token),))


def delete_tokens_for_subject(subject: str, reason: str = "revoked") -> int:
    """Revoke everything issued to one person.

    Disconnecting, or signing in again, has to take the access tokens with it.
    Otherwise deleting the Garmin session would leave live bearer tokens whose
    subject no longer resolves — working credentials pointing at nothing.
    `reason` is kept for each refresh token: disconnected, garmin_lapsed or
    account_gone.
    """
    _cache_drop_subject(subject)
    with _durable_connect() as conn:
        _remember_retired(conn, "t.subject = ?", (subject,), reason)
        gone = conn.execute(
            "DELETE FROM oauth_tokens WHERE subject = ?", (subject,)
        ).rowcount
    _cache_drop_subject(subject)  # and anything read again while this ran
    return gone


# The companion app's OAuth client id (oauth.APP_CLIENT_ID is this one).
APP_CLIENT_ID = "daash-app"


def cut_off_accounts(now: float | None = None, within: int = 30 * 86400) -> list[dict[str, Any]]:
    """People who used Daash in the last `within` seconds and now have no
    working sign-in in any app: connected, used it, then cut off. They have
    to connect again, and most won't know to.

    Every connection is through an app now (no one has used a connector URL
    in the month to Nov 18), so a recent user with no live refresh token is
    someone cut off, whatever did it. Why, where it's known: the last reason
    Daash noted for one of their sign-ins going; "before_tracking" when it
    went before Nov 18.

    A renewal whose reply never reached the app isn't guessed at (Nov 19).
    It was counted, from 18 Nov, as every live chat-app sign-in having been
    issued after the person last used Daash and never used since; but
    ChatGPT renews in the background, unasked, so people who were fine were
    counted too, and three of them used Daash again the next morning
    without reconnecting. Since Nov 18 a lost reply can't strand anyone (the
    old sign-in works until the new one is used), and a refused renewal
    names the person (connection_refresh_refused), so nothing needs the
    guess.
    """
    now = int(now or time.time())
    with _connect() as conn:
        rows = conn.execute(
            "SELECT u.user_token, u.email_hash, u.email_masked, u.last_seen_at, "
            "(SELECT r.reason FROM oauth_retired r WHERE r.subject = u.user_token AND r.reason != 'rotated' "
            " ORDER BY r.retired_at DESC LIMIT 1), "
            "(SELECT r.client_id FROM oauth_retired r WHERE r.subject = u.user_token "
            " ORDER BY r.retired_at DESC LIMIT 1), "
            "(SELECT n.noted_at FROM cut_off_noted n WHERE n.subject = u.user_token) "
            "FROM users u WHERE u.last_seen_at >= ? AND NOT EXISTS (SELECT 1 FROM oauth_tokens t "
            "WHERE t.subject = u.user_token AND t.kind = 'refresh' AND (t.expires_at IS NULL OR t.expires_at > ?))",
            (now - within, now),
        ).fetchall()
    return [{"subject": r[0], "email_hash": r[1], "account": r[2], "last_seen_at": r[3],
             "reason": r[4] or ("rotated" if r[5] else "before_tracking"), "client_id": r[5], "noted_at": r[6]}
            for r in rows]


def note_cut_off(subjects: list[str], now: float | None = None) -> None:
    """Mark exactly these people as reported: anyone noted before who isn't cut
    off any more (connected again, or gone) comes off, to be reported again
    if it happens again."""
    now = int(now or time.time())
    with _connect() as conn:
        conn.execute("DELETE FROM cut_off_noted WHERE subject NOT IN (SELECT value FROM json_each(?))",
                     (json.dumps(subjects),))
        conn.executemany("INSERT OR IGNORE INTO cut_off_noted (subject, noted_at) VALUES (?, ?)",
                         [(s, now) for s in subjects])


def cut_off_people(now: float | None = None, within: int = 30 * 86400) -> int:
    """How many people are cut off now (cut_off_accounts)."""
    return len(cut_off_accounts(now, within))


# --------------------------------------------------------------------------
# Garmin's official developer programme
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class OfficialLink:
    user_token: str
    garmin_user_id: str
    tokens: dict
    # None while Garmin hasn't said what the account agreed to share.
    permissions: list[str] | None
    created_at: int


def _official_link(row: tuple | None) -> OfficialLink | None:
    if not row:
        return None
    try:
        tokens = json.loads(_cipher().decrypt(row[2]).decode())
    except InvalidToken:
        return None
    return OfficialLink(row[0], row[1], tokens, json.loads(row[3]), row[4])


_LINK_COLUMNS = "user_token, garmin_user_id, tokens_enc, permissions, created_at"


def save_official_link(user_token: str, garmin_user_id: str, tokens: dict, permissions: list[str] | None) -> None:
    """Link a person to their Garmin account on the official API, replacing any earlier link.

    A Garmin account can be linked to one person here at a time, so a second
    person linking the same account takes it over.
    """
    with _durable_connect() as conn:
        _link_official(conn, user_token, garmin_user_id, tokens, permissions)


def _link_official(conn: sqlite3.Connection, user_token: str, garmin_user_id: str, tokens: dict,
                   permissions: list[str] | None) -> None:
    """save_official_link's writes, inside the caller's transaction."""
    now = int(time.time())
    encrypted = _cipher().encrypt(json.dumps(tokens).encode())
    conn.execute(
        "DELETE FROM official_links WHERE garmin_user_id = ? AND user_token != ?",
        (garmin_user_id, user_token),
    )
    conn.execute(
        "INSERT INTO official_links (user_token, garmin_user_id, tokens_enc, permissions, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(user_token) DO UPDATE SET "
        "garmin_user_id = excluded.garmin_user_id, tokens_enc = excluded.tokens_enc, "
        "permissions = excluded.permissions, updated_at = excluded.updated_at",
        (user_token, garmin_user_id, encrypted, json.dumps(permissions), now, now),
    )


def update_official_tokens(user_token: str, tokens: dict) -> None:
    encrypted = _cipher().encrypt(json.dumps(tokens).encode())
    with _durable_connect() as conn:
        conn.execute(
            "UPDATE official_links SET tokens_enc = ?, updated_at = ? WHERE user_token = ?",
            (encrypted, int(time.time()), user_token),
        )


def update_official_permissions(garmin_user_id: str, permissions: list[str]) -> bool:
    with _connect() as conn:
        return conn.execute(
            "UPDATE official_links SET permissions = ?, updated_at = ? WHERE garmin_user_id = ?",
            (json.dumps(permissions), int(time.time()), garmin_user_id),
        ).rowcount > 0


def official_link(user_token: str) -> OfficialLink | None:
    with _connect() as conn:
        row = conn.execute(
            f"SELECT {_LINK_COLUMNS} FROM official_links WHERE user_token = ?", (user_token,)
        ).fetchone()
    return _official_link(row)


def official_link_for_garmin_user(garmin_user_id: str) -> OfficialLink | None:
    with _connect() as conn:
        row = conn.execute(
            f"SELECT {_LINK_COLUMNS} FROM official_links WHERE garmin_user_id = ?", (garmin_user_id,)
        ).fetchone()
    return _official_link(row)


def forget_official_user(garmin_user_id: str) -> None:
    """Delete a Garmin account's link and everything Garmin sent for it."""
    with _connect() as conn:
        conn.execute("DELETE FROM official_links WHERE garmin_user_id = ?", (garmin_user_id,))
        conn.execute("DELETE FROM official_summaries WHERE garmin_user_id = ?", (garmin_user_id,))
        conn.execute("DELETE FROM official_workouts WHERE garmin_user_id = ?", (garmin_user_id,))
        conn.execute("DELETE FROM official_schedules WHERE garmin_user_id = ?", (garmin_user_id,))
        conn.execute("DELETE FROM official_backfill WHERE garmin_user_id = ?", (garmin_user_id,))


# Asking Garmin for someone's history once they connect (backfill.py): how far
# back each kind has been asked for, counted back from when they connected.
def queue_backfill(garmin_user_id: str, anchor: int | None = None) -> bool:
    """Ask for this account's history, once. False when it was asked for already."""
    now = int(time.time())
    with _connect() as conn:
        return conn.execute(
            "INSERT OR IGNORE INTO official_backfill (garmin_user_id, anchor, progress, done, updated_at) "
            "VALUES (?, ?, '{}', 0, 0)", (garmin_user_id, int(anchor or now)),
        ).rowcount > 0


def queue_backfill_for_all_links() -> int:
    """Everyone linked before history was asked for gets theirs too."""
    with _connect() as conn:
        return conn.execute(
            "INSERT OR IGNORE INTO official_backfill (garmin_user_id, anchor, progress, done, updated_at) "
            "SELECT garmin_user_id, ?, '{}', 0, 0 FROM official_links", (int(time.time()),),
        ).rowcount


def next_backfill() -> tuple[str, int, dict] | None:
    """The account waiting longest for its next window: (Garmin id, anchor, progress)."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT garmin_user_id, anchor, progress FROM official_backfill WHERE done = 0 "
            "ORDER BY updated_at, rowid LIMIT 1"
        ).fetchone()
    return (row[0], int(row[1]), json.loads(row[2] or "{}")) if row else None


def save_backfill(garmin_user_id: str, progress: dict, done: bool, keep_turn: bool = False) -> None:
    with _connect() as conn:
        if keep_turn:
            conn.execute("UPDATE official_backfill SET progress = ?, done = ? WHERE garmin_user_id = ?",
                         (json.dumps(progress), int(done), garmin_user_id))
            return
        conn.execute(
            "UPDATE official_backfill SET progress = ?, done = ?, updated_at = ? WHERE garmin_user_id = ?",
            (json.dumps(progress), int(done), int(time.time() * 1000), garmin_user_id),
        )


def reopen_backfills(version: int) -> int:
    """Accounts asked for the old way, asked again from the start."""
    with _connect() as conn:
        rows = conn.execute("SELECT garmin_user_id, progress FROM official_backfill").fetchall()
        stale = [(gid,) for gid, progress in rows if json.loads(progress or "{}").get("v") != version]
        conn.executemany("UPDATE official_backfill SET progress = '{}', done = 0, updated_at = 0 WHERE garmin_user_id = ?", stale)
    return len(stale)


def backfill_state(garmin_user_id: str) -> tuple[int, dict, bool] | None:
    """(anchor, progress, done) for this account, or None if its history was never asked for."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT anchor, progress, done FROM official_backfill WHERE garmin_user_id = ?", (garmin_user_id,)
        ).fetchone()
    return (int(row[0]), json.loads(row[1] or "{}"), bool(row[2])) if row else None


def save_official_summaries(garmin_user_id: str, kind: str, summaries: list[tuple[str, int | None, dict]]) -> int:
    """Keep what Garmin pushed: (summary id, start time, summary) each.

    A summary Garmin sends again, with more of the day in it, replaces the
    earlier one under the same id.
    """
    if not summaries:
        return 0
    cipher, now = _cipher(), int(time.time())
    rows = [
        (garmin_user_id, kind, summary_id, start, cipher.encrypt(json.dumps(data).encode()), now)
        for summary_id, start, data in summaries
    ]
    with _connect() as conn:
        conn.executemany(
            "INSERT INTO official_summaries (garmin_user_id, kind, summary_id, start_time, data_enc, received_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(garmin_user_id, kind, summary_id) DO UPDATE SET "
            "start_time = excluded.start_time, data_enc = excluded.data_enc, received_at = excluded.received_at",
            rows,
        )
    return len(rows)


def save_official_rows(rows: list[tuple[str, str, str, int | None, dict]]) -> int:
    """save_official_summaries for rows of any account and kind, in one transaction:
    (garmin user, kind, summary id, start time, summary) each. Encrypted before the
    transaction starts, so the write lock is held only for the writes."""
    if not rows:
        return 0
    cipher, now = _cipher(), int(time.time())
    sealed = [(user, kind, summary_id, start, cipher.encrypt(json.dumps(data).encode()), now)
              for user, kind, summary_id, start, data in rows]
    with _connect() as conn:
        conn.executemany(
            "INSERT INTO official_summaries (garmin_user_id, kind, summary_id, start_time, data_enc, received_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(garmin_user_id, kind, summary_id) DO UPDATE SET "
            "start_time = excluded.start_time, data_enc = excluded.data_enc, received_at = excluded.received_at",
            sealed,
        )
    return len(sealed)


def official_summary_counts(garmin_user_id: str) -> dict[str, dict]:
    """How many of each kind Garmin has sent, and when the latest one starts and arrived."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT kind, COUNT(*), MAX(start_time), MAX(received_at) FROM official_summaries "
            "WHERE garmin_user_id = ? GROUP BY kind",
            (garmin_user_id,),
        ).fetchall()
    return {kind: {"count": count, "latest_start": latest, "last_received": received}
            for kind, count, latest, received in rows}


def official_summaries(garmin_user_id: str, kind: str, since: int = 0, limit: int = 500) -> list[dict]:
    """The summaries of one kind starting at or after `since`, oldest first."""
    cipher = _cipher()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT data_enc FROM official_summaries WHERE garmin_user_id = ? AND kind = ? "
            "AND COALESCE(start_time, 0) >= ? ORDER BY start_time LIMIT ?",
            (garmin_user_id, kind, since, limit),
        ).fetchall()
    out = []
    for (blob,) in rows:
        try:
            out.append(json.loads(cipher.decrypt(blob).decode()))
        except InvalidToken:
            continue
    return out


def drop_official_kinds(keep: set[str]) -> int:
    """Delete every kept summary whose kind isn't in `keep`. Returns how many went."""
    marks = ", ".join("?" for _ in keep)
    with _connect() as conn:
        return conn.execute(f"DELETE FROM official_summaries WHERE kind NOT IN ({marks})", tuple(keep)).rowcount


def all_official_summaries(kinds: tuple[str, ...]) -> list[tuple[str, str, str, int | None, dict]]:
    """Every kept summary of these kinds, for every account: (garmin user, kind, id, start, summary)."""
    cipher = _cipher()
    marks = ", ".join("?" for _ in kinds)
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT garmin_user_id, kind, summary_id, start_time, data_enc FROM official_summaries WHERE kind IN ({marks})",
            kinds,
        ).fetchall()
    out = []
    for garmin_user_id, kind, summary_id, start, blob in rows:
        try:
            out.append((garmin_user_id, kind, summary_id, start, json.loads(cipher.decrypt(blob).decode())))
        except InvalidToken:
            continue
    return out


def set_official_only(user_token: str, on: bool) -> bool:
    """Read only from Garmin's official API for this person, or not. False when they aren't linked."""
    with _connect() as conn:
        return conn.execute("UPDATE official_links SET official_only = ? WHERE user_token = ?",
                            (1 if on else None, user_token)).rowcount > 0


def official_counts() -> dict[str, int]:
    """How many Garmin users have approved Daash through Garmin's official API, and how many of
    those have no Garmin Connect session behind them. Garmin's starter access caps the first."""
    with _connect() as conn:
        linked = conn.execute("SELECT COUNT(*) FROM official_links").fetchone()[0]
        alone = conn.execute("SELECT COUNT(*) FROM users WHERE route = 'official'").fetchone()[0]
    return {"linked": linked, "official_signups": alone}


def official_only(user_token: str) -> str | None:
    """The Garmin user id when this person reads only from the official API, else None."""
    with _connect() as conn:
        row = conn.execute("SELECT garmin_user_id FROM official_links WHERE user_token = ? AND official_only = 1",
                           (user_token,)).fetchone()
    return row[0] if row else None


# --------------------------------------------------------------------------
# Workouts and schedules made through Garmin's official Training API
# --------------------------------------------------------------------------
# The Training API has no way to list a person's workouts or their calendar
# beyond what this app put there, so what Daash creates is kept here: the
# workout as the tools shaped it, encrypted like everything else, and each
# date it was scheduled on.


def save_official_workout(garmin_user_id: str, workout_id: int, data: dict) -> None:
    now = int(time.time())
    with _connect() as conn:
        conn.execute(
            "INSERT INTO official_workouts (garmin_user_id, workout_id, data_enc, created_at, updated_at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(garmin_user_id, workout_id) DO UPDATE SET data_enc = excluded.data_enc, updated_at = excluded.updated_at",
            (garmin_user_id, int(workout_id), _cipher().encrypt(json.dumps(data).encode()), now, now),
        )


def official_workout(garmin_user_id: str, workout_id: int) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT data_enc FROM official_workouts WHERE garmin_user_id = ? AND workout_id = ?",
                           (garmin_user_id, int(workout_id))).fetchone()
    if not row:
        return None
    try:
        return json.loads(_cipher().decrypt(row[0]).decode())
    except InvalidToken:
        return None


def official_workouts(garmin_user_id: str, limit: int = 100) -> list[dict]:
    """Newest first."""
    cipher = _cipher()
    with _connect() as conn:
        rows = conn.execute("SELECT data_enc FROM official_workouts WHERE garmin_user_id = ? ORDER BY updated_at DESC LIMIT ?",
                            (garmin_user_id, limit)).fetchall()
    out = []
    for (blob,) in rows:
        try:
            out.append(json.loads(cipher.decrypt(blob).decode()))
        except InvalidToken:
            continue
    return out


def delete_official_workout(garmin_user_id: str, workout_id: int) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM official_workouts WHERE garmin_user_id = ? AND workout_id = ?", (garmin_user_id, int(workout_id)))
        conn.execute("DELETE FROM official_schedules WHERE garmin_user_id = ? AND workout_id = ?", (garmin_user_id, int(workout_id)))


def save_official_schedule(garmin_user_id: str, schedule_id: int, workout_id: int, day: str) -> None:
    with _connect() as conn:
        conn.execute("INSERT OR REPLACE INTO official_schedules (garmin_user_id, schedule_id, workout_id, day) VALUES (?, ?, ?, ?)",
                     (garmin_user_id, int(schedule_id), int(workout_id), day))


def delete_official_schedule(garmin_user_id: str, schedule_id: int) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM official_schedules WHERE garmin_user_id = ? AND schedule_id = ?", (garmin_user_id, int(schedule_id)))


def official_schedules(garmin_user_id: str, start: str, end: str) -> list[tuple[int, int, str]]:
    """(schedule id, workout id, day) for every schedule between two dates, inclusive."""
    with _connect() as conn:
        rows = conn.execute("SELECT schedule_id, workout_id, day FROM official_schedules WHERE garmin_user_id = ? "
                            "AND day >= ? AND day <= ? ORDER BY day", (garmin_user_id, start, end)).fetchall()
    return [(int(a), int(b), c) for a, b, c in rows]



# --------------------------------------------------------------------------
# Signing up through Garmin's own page
# --------------------------------------------------------------------------

# Shown where an address would be, until the person gives one.
NO_EMAIL_YET = "Garmin account"


def save_official_user(garmin_user_id: str, tokens: dict, permissions: list[str] | None) -> str:
    """A new Daash account from an approval on Garmin's page alone. Returns its token.

    There is no Garmin Connect session behind it, so the row's session is
    empty and marked as the official route; its reads and writes come only
    from Garmin's official API. The email comes a step later, on the Allow page.
    """
    user_token = new_user_token()
    # One transaction (Dec 13): the account, its link and its official-only mark
    # land together or not at all, so trying again after "database is locked"
    # can't leave an account without its link.
    with _durable_connect() as conn:
        conn.execute(
            "INSERT INTO users (user_token, email_masked, token_blob, created_at, route) VALUES (?, ?, ?, ?, 'official')",
            (user_token, NO_EMAIL_YET, _cipher().encrypt(b""), int(time.time())),
        )
        _link_official(conn, user_token, garmin_user_id, tokens, permissions)
        conn.execute("UPDATE official_links SET official_only = 1 WHERE user_token = ?", (user_token,))
    return user_token


def has_connect(user_token: str) -> bool:
    """Whether a Garmin Connect session stands behind this account."""
    with _connect() as conn:
        row = conn.execute("SELECT route FROM users WHERE user_token = ?", (user_token,)).fetchone()
    return bool(row) and row[0] not in NO_CONNECT_ROUTES


# --------------------------------------------------------------------------
# Signing up with Suunto alone (Dec 15, phase 2: suunto_signup.py)
# --------------------------------------------------------------------------

# Accounts signed up with a provider alone (users.route = default_provider = the provider).
PROVIDER_ROUTES = ("suunto", "intervals", "polar")
# Accounts with no Garmin Connect session behind them: Garmin's own page, or a provider alone.
NO_CONNECT_ROUTES = ("official",) + PROVIDER_ROUTES
# Shown where an address would be, until a provider sign-up gives one.
NO_EMAIL_YET_SUUNTO = "Suunto account"
NO_EMAIL_YET_PROVIDER = {"suunto": NO_EMAIL_YET_SUUNTO, "intervals": "Intervals.icu account",
                         "polar": "Polar account"}


def save_provider_user(provider: str, external_id: str, credentials: dict) -> str:
    """A new Daash account from a provider's sign-in alone (Suunto, Intervals.icu). Returns its token.

    No Garmin session stands behind it: the row's session is empty, its route and
    its provider are the provider's name, so every read comes from that provider.
    The account, its provider link and its provider land in one transaction. The
    email comes a step later, on the Allow page.
    """
    if provider not in PROVIDER_ROUTES:
        raise ValueError(f"no sign-up with {provider!r} alone")
    user_token = new_user_token()
    now = int(time.time())
    with _durable_connect() as conn:
        conn.execute(
            "INSERT INTO users (user_token, email_masked, token_blob, created_at, route, default_provider) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_token, NO_EMAIL_YET_PROVIDER[provider], _cipher().encrypt(b""), now, provider, provider),
        )
        conn.execute(
            "INSERT INTO provider_connections (user_token, provider, auth, credentials_enc, external_id, "
            "status, last_error, created_at, updated_at) VALUES (?, ?, 'oauth', ?, ?, 'connected', NULL, ?, ?)",
            (user_token, provider, _cipher().encrypt(json.dumps(credentials).encode()), external_id, now, now))
    return user_token


def save_suunto_user(username: str, credentials: dict) -> str:
    """A new Daash account from a Suunto sign-in alone, keyed on the Suunto username."""
    return save_provider_user("suunto", username, credentials)


def save_intervals_user(athlete_id: str, credentials: dict) -> str:
    """A new Daash account from an Intervals.icu sign-in alone, keyed on the athlete id."""
    return save_provider_user("intervals", athlete_id, credentials)


def save_polar_user(user_id: str, credentials: dict) -> str:
    """A new Daash account from a Polar sign-in alone, keyed on Polar's user id."""
    return save_provider_user("polar", user_id, credentials)


def route_of(user_token: str) -> str | None:
    """How this account signs in: None (a Garmin password), 'official' (Garmin's page), or a provider alone
    ('suunto', 'intervals', 'polar')."""
    with _connect() as conn:
        row = conn.execute("SELECT route FROM users WHERE user_token = ?", (user_token,)).fetchone()
    return row[0] if row else None


def set_user_email(user_token: str, email: str, email_masked: str) -> str:
    """Keep the address someone gave on the Allow page. Returns its fingerprint."""
    fingerprint = email_fingerprint(email)
    with _connect() as conn:
        conn.execute(
            "UPDATE users SET email_hash = ?, email_enc = ?, email_masked = ? WHERE user_token = ?",
            (fingerprint, _cipher().encrypt(email.strip().encode()), email_masked, user_token),
        )
    return fingerprint


def join_official_account(source: str, target: str) -> None:
    """Move a Garmin approval made just now onto the account the person already had.

    `source` is the account the approval created a moment ago, `target` the
    one their email belongs to, proven by a code sent to it. Their plans,
    crew and history stay where they were; the new row goes. Someone who
    reads through Garmin Connect keeps doing so: only an account that was
    already on the official route alone stays official-only.
    """
    with _durable_connect() as conn:
        moving = conn.execute(
            "SELECT garmin_user_id FROM official_links WHERE user_token = ?", (source,)
        ).fetchone()
        if not moving:
            return
        held = conn.execute(
            "SELECT garmin_user_id FROM official_links WHERE user_token = ?", (target,)
        ).fetchone()
        if held and held[0] != moving[0]:
            # A different Garmin account was linked before: the person has
            # just approved this one, so it replaces that, and what the old
            # one sent goes with its link.
            for table in ("official_links", "official_summaries", "official_workouts", "official_schedules"):
                conn.execute(f"DELETE FROM {table} WHERE garmin_user_id = ?", (held[0],))
        route = conn.execute("SELECT route FROM users WHERE user_token = ?", (target,)).fetchone()
        alone = bool(route) and route[0] == "official"
        conn.execute(
            "UPDATE official_links SET user_token = ?, official_only = ? WHERE user_token = ?",
            (target, 1 if alone else None, source),
        )
        conn.execute("UPDATE oauth_tokens SET subject = ? WHERE subject = ?", (target, source))
        conn.execute("DELETE FROM users WHERE user_token = ?", (source,))
    _cache_drop_subject(source)


# A code by email, asked for only when an address already belongs to a Daash
# account: it proves the person typing it owns that account before a Garmin
# approval is joined to it.
CODE_LIFETIME = 10 * 60
CODE_RESEND_AFTER = 60
CODE_TRIES = 5
# Codes to one address in a day. With five tries each, guessing one of a
# million is hopeless, and the address's owner isn't flooded either.
CODE_SENDS_PER_DAY = 8


def _code_digest(email_hash: str, code: str) -> str:
    key = os.environ.get("GARMIN_MCP_SECRET", "").encode()
    return hmac.new(key, f"code:{email_hash}:{code}".encode(), hashlib.sha256).hexdigest()


def new_email_code(email_hash: str) -> str | None:
    """A fresh 6-digit code for this address.

    None if one went out under a minute ago, or the address has had its
    day's codes: the caller says which by asking code_wait.
    """
    now = int(time.time())
    with _connect() as conn:
        row = conn.execute("SELECT sent_at, sends, first_sent_at FROM email_codes WHERE email_hash = ?",
                           (email_hash,)).fetchone()
        if row and now - row[0] < CODE_RESEND_AFTER:
            return None
        sends, first = (row[1], row[2]) if row and now - row[2] < 86400 else (0, now)
        if sends >= CODE_SENDS_PER_DAY:
            return None
        code = f"{secrets.randbelow(1_000_000):06d}"
        conn.execute(
            "INSERT INTO email_codes (email_hash, code_hash, sent_at, expires_at, attempts, sends, first_sent_at) "
            "VALUES (?, ?, ?, ?, 0, ?, ?) "
            "ON CONFLICT(email_hash) DO UPDATE SET code_hash = excluded.code_hash, sent_at = excluded.sent_at, "
            "expires_at = excluded.expires_at, attempts = 0, sends = excluded.sends, "
            "first_sent_at = excluded.first_sent_at",
            (email_hash, _code_digest(email_hash, code), now, now + CODE_LIFETIME, sends + 1, first),
        )
        conn.execute("DELETE FROM email_codes WHERE first_sent_at < ?", (now - 2 * 86400,))
    return code


def code_wait(email_hash: str) -> str:
    """Why no code went out: "minute" (one just did) or "day" (the day's are used up)."""
    now = int(time.time())
    with _connect() as conn:
        row = conn.execute("SELECT sent_at FROM email_codes WHERE email_hash = ?", (email_hash,)).fetchone()
    return "minute" if row and now - row[0] < CODE_RESEND_AFTER else "day"


def check_email_code(email_hash: str, code: str) -> str:
    """"ok" (and the code is spent), "wrong", "expired" or "locked"."""
    now = int(time.time())
    code = "".join(ch for ch in str(code) if ch.isdigit())
    with _connect() as conn:
        row = conn.execute(
            "SELECT code_hash, expires_at, attempts FROM email_codes WHERE email_hash = ?", (email_hash,)
        ).fetchone()
        if not row or row[1] < now:
            return "expired"
        if row[2] >= CODE_TRIES:
            return "locked"
        if hmac.compare_digest(row[0], _code_digest(email_hash, code)):
            conn.execute("UPDATE email_codes SET expires_at = 0 WHERE email_hash = ?", (email_hash,))
            return "ok"
        conn.execute("UPDATE email_codes SET attempts = attempts + 1 WHERE email_hash = ?", (email_hash,))
        return "locked" if row[2] + 1 >= CODE_TRIES else "wrong"


# --------------------------------------------------------------------------
# App notifications (Nov 10)
# --------------------------------------------------------------------------

def secret_setting(name: str, make: Callable[[], bytes]) -> bytes:
    """A server secret kept in the database, encrypted, made once on first need."""
    with _connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
        if row:
            return _cipher().decrypt(row[0])
        value = make()
        conn.execute("INSERT OR IGNORE INTO settings (name, value) VALUES (?, ?)", (name, _cipher().encrypt(value)))
        row = conn.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    return _cipher().decrypt(row[0])


# The app comes up again on a push this long after it first did, if it hasn't been opened since.
APP_REMIND_AFTER = 7 * 24 * 3600
# When the one-off app mention after a first watch send went live (15 Nov, 13:15
# UTC): whoever's first send came after it has been offered the app already.
FIRST_MENTION_LIVE = 1794748500


def note_earlier_app_offers() -> int:
    """Once: count the people offered the app by the first-send mention as offered. Returns how many."""
    with _connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS repairs (name TEXT PRIMARY KEY, done_at INTEGER)")
        if not conn.execute("INSERT OR IGNORE INTO repairs VALUES ('app_push_offers_from_mentions', ?)",
                            (int(time.time()),)).rowcount:
            return 0
        return conn.execute("INSERT OR IGNORE INTO app_push_offers (person, first_at) "
                            "SELECT person, first_at FROM watch_sends WHERE first_at >= ?",
                            (FIRST_MENTION_LIVE,)).rowcount


def claim_app_push(person: str, opened_since: Callable[[int], bool], now: int | None = None) -> str | None:
    """Whether this workout push brings up the Daash app, and why.

    "first_push" the first time for this person; "reminder" once, on a push at
    least APP_REMIND_AFTER later, when ``opened_since(first_at)`` says they
    haven't opened the app since; otherwise None. Each is claimed in a single
    statement, so two pushes at the same moment can't both bring it up.
    """
    if not person:
        return None
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        if conn.execute("INSERT OR IGNORE INTO app_push_offers (person, first_at) VALUES (?, ?)",
                        (person, now)).rowcount:
            return "first_push"
        row = conn.execute("SELECT first_at, reminded_at FROM app_push_offers WHERE person = ?", (person,)).fetchone()
    if not row or row[1] is not None or now - row[0] < APP_REMIND_AFTER or opened_since(row[0]):
        return None
    with _connect() as conn:
        claimed = conn.execute("UPDATE app_push_offers SET reminded_at = ? WHERE person = ? AND reminded_at IS NULL",
                               (now, person)).rowcount
    return "reminder" if claimed else None


def first_seen(person: str) -> int | None:
    """When this person first connected, whichever sign-in it was; None if never recorded."""
    with _connect() as conn:
        row = conn.execute("SELECT first_at FROM people_ever WHERE person = ?", (person,)).fetchone()
    return int(row[0]) if row and row[0] else None


def support_prompt_due(person: str, every: int, now: int | None = None) -> bool:
    """Whether the ask to back Daash may be shown: not shown and not closed within ``every`` seconds."""
    if not person:
        return False
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        row = conn.execute("SELECT shown_at, dismissed_at FROM support_prompts WHERE person = ?", (person,)).fetchone()
    return not row or max(row[0] or 0, row[1] or 0) <= now - every


def claim_support_prompt(person: str, every: int, now: int | None = None) -> bool:
    """True when the ask may be shown now, and it is then counted as shown.

    One statement, like claim_app_offer, so a chat answer and the app at the
    same moment can't both show it.
    """
    if not person:
        return False
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        return conn.execute(
            "INSERT INTO support_prompts (person, shown_at) VALUES (?, ?) "
            "ON CONFLICT(person) DO UPDATE SET shown_at = excluded.shown_at "
            "WHERE COALESCE(support_prompts.shown_at, 0) <= ? AND COALESCE(support_prompts.dismissed_at, 0) <= ?",
            (person, now, now - every, now - every),
        ).rowcount > 0


def dismiss_support_prompt(person: str, now: int | None = None) -> None:
    """They closed the ask: nothing for the next cap from now, in a chat or in the app."""
    if not person:
        return
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        conn.execute("INSERT INTO support_prompts (person, dismissed_at) VALUES (?, ?) "
                     "ON CONFLICT(person) DO UPDATE SET dismissed_at = excluded.dismissed_at", (person, now))


def note_support_click(ref: str | None, kind: str, surface: str, placement: str, now: int | None = None) -> None:
    """Keep a person's last tap on a Back Daash link (Dec 14): which link, where, when. One row a person."""
    if not ref:
        return
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        conn.execute("INSERT INTO support_clicks (ref, at, kind, surface, placement) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT(ref) DO UPDATE SET at = excluded.at, kind = excluded.kind, "
                     "surface = excluded.surface, placement = excluded.placement",
                     (ref, now, kind, surface, placement))


def last_support_click(ref: str | None, within: int, now: int | None = None) -> dict[str, Any] | None:
    """Their last tap on a Back Daash link, if it was within `within` seconds of now."""
    if not ref:
        return None
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        row = conn.execute("SELECT at, kind, surface, placement FROM support_clicks WHERE ref = ? AND at >= ?",
                           (ref, now - within)).fetchone()
    return {"at": row[0], "kind": row[1], "surface": row[2], "placement": row[3]} if row else None


STRIPE_EVENTS_KEPT = 30 * 86400


def claim_stripe_event(event_id: str, now: int | None = None) -> bool:
    """True the first time a Stripe event id is seen (in 30 days); False for a repeat delivery."""
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        conn.execute("DELETE FROM stripe_events WHERE at < ?", (now - STRIPE_EVENTS_KEPT,))
        return conn.execute("INSERT OR IGNORE INTO stripe_events (id, at) VALUES (?, ?)",
                            (event_id, now)).rowcount > 0


def release_stripe_event(event_id: str) -> None:
    """Forget an event id whose handling failed, so Stripe's retry is handled."""
    with _connect() as conn:
        conn.execute("DELETE FROM stripe_events WHERE id = ?", (event_id,))


def supporter(ref: str | None = None, subscription: str | None = None) -> dict[str, Any] | None:
    """A supporter's state, by their reference or by their Stripe subscription id."""
    if not ref and not subscription:
        return None
    with _connect() as conn:
        row = conn.execute(
            "SELECT ref, kind, status, since, updated_at, subscription FROM supporters WHERE "
            + ("ref = ?" if ref else "subscription = ?"), (ref or subscription,)).fetchone()
    keys = ("ref", "kind", "status", "since", "updated_at", "subscription")
    return dict(zip(keys, row)) if row else None


def save_supporter(ref: str, kind: str, status: str, since: int, subscription: str | None,
                   now: int | None = None) -> None:
    """Write a supporter's state. `since` is only ever kept at its earliest; a subscription id, once known, stays
    unless a new one replaces it."""
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        conn.execute(
            "INSERT INTO supporters (ref, kind, status, since, updated_at, subscription) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(ref) DO UPDATE SET kind = excluded.kind, status = excluded.status, "
            "since = MIN(supporters.since, excluded.since), updated_at = excluded.updated_at, "
            "subscription = COALESCE(excluded.subscription, supporters.subscription)",
            (ref, kind, status, since, now, subscription))


_PRO_KEYS = ("ref", "stripe_customer", "subscription", "price", "plan", "status", "current_period_end",
             "updated_at", "created_at", "cancel_at")


def pro_subscription(ref: str | None = None, subscription: str | None = None) -> dict[str, Any] | None:
    """A person's Daash Pro subscription, by their reference or by its Stripe subscription id."""
    if not ref and not subscription:
        return None
    with _connect() as conn:
        row = conn.execute(f"SELECT {', '.join(_PRO_KEYS)} FROM pro_subscriptions WHERE "
                           + ("ref = ?" if ref else "subscription = ?"), (ref or subscription,)).fetchone()
    return dict(zip(_PRO_KEYS, row)) if row else None


def pro_customer(customer: str) -> bool:
    """Whether a Stripe customer id is a Daash Pro subscriber's."""
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM pro_subscriptions WHERE stripe_customer = ? LIMIT 1",
                            (customer,)).fetchone() is not None


def save_pro_subscription(ref: str, *, plan: str, status: str, subscription: str | None, customer: str | None,
                          price: str | None, current_period_end: int | None, updated_at: int,
                          now: int | None = None, cancel_at: int | None = None) -> bool:
    """Write a person's Pro state as of a Stripe event's time. False (nothing written) when what is kept is newer.

    For the same subscription, what an event leaves out (its price, its period end) keeps what was known. cancel_at is
    always the event's own: none means it is set to renew.
    """
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        return conn.execute(
            "INSERT INTO pro_subscriptions (ref, stripe_customer, subscription, price, plan, status, current_period_end, "
            "updated_at, created_at, cancel_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(ref) DO UPDATE SET "
            "stripe_customer = COALESCE(excluded.stripe_customer, pro_subscriptions.stripe_customer), "
            "price = CASE WHEN excluded.price IS NULL AND excluded.subscription IS pro_subscriptions.subscription "
            "THEN pro_subscriptions.price ELSE excluded.price END, "
            "current_period_end = CASE WHEN excluded.current_period_end IS NULL AND "
            "excluded.subscription IS pro_subscriptions.subscription THEN pro_subscriptions.current_period_end "
            "ELSE excluded.current_period_end END, "
            "subscription = excluded.subscription, plan = excluded.plan, status = excluded.status, "
            "updated_at = excluded.updated_at, cancel_at = excluded.cancel_at "
            "WHERE excluded.updated_at >= pro_subscriptions.updated_at",
            (ref, customer, subscription, price, plan, status, current_period_end, updated_at, now, cancel_at)).rowcount > 0


def note_pro_checkout(ref: str | None, route: str, plan: str, now: int | None = None, opened_from: str | None = None) -> None:
    """Keep a person's last tap on a Pro checkout button, with their sign-in route then and the paywall it was on."""
    if not ref:
        return
    with _connect() as conn:
        conn.execute("INSERT OR REPLACE INTO pro_checkouts (ref, route, plan, at, opened_from) VALUES (?, ?, ?, ?, ?)",
                     (ref, route, plan, int(now or time.time()), opened_from))


def pro_checkout_route(ref: str) -> str | None:
    with _connect() as conn:
        row = conn.execute("SELECT route FROM pro_checkouts WHERE ref = ?", (ref,)).fetchone()
    return row[0] if row else None


def pro_checkout_from(ref: str) -> str | None:
    """The paywall a person's last tap on a Pro checkout button was on."""
    with _connect() as conn:
        row = conn.execute("SELECT opened_from FROM pro_checkouts WHERE ref = ?", (ref,)).fetchone()
    return row[0] if row else None


def pro_pilot(ref: str) -> dict[str, Any] | None:
    """A person's place in the Daash Pro app pilot, or None."""
    with _connect() as conn:
        row = conn.execute("SELECT route, enrolled_at, teaser_dismissed_at FROM pro_pilot WHERE ref = ?", (ref,)).fetchone()
    return dict(zip(("route", "enrolled_at", "teaser_dismissed_at"), row)) if row else None


def pro_pilot_size() -> int:
    with _connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM pro_pilot").fetchone()[0])


def join_pro_pilot(ref: str, route: str, cap: int, now: int | None = None) -> bool:
    """Give this person a place in the pilot. True only when this call wrote it: False when they already had
    one, or when all `cap` places are taken. Counted and written in one transaction, so any number of
    people opening the app at once can't pass the cap."""
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT COUNT(*) FROM pro_pilot").fetchone()[0] >= cap:
            return False
        return conn.execute("INSERT OR IGNORE INTO pro_pilot (ref, route, enrolled_at) VALUES (?, ?, ?)",
                            (ref, route, now)).rowcount > 0


def pro_flag(ref: str) -> dict[str, Any] | None:
    """When this person was first offered Pro by the daash-pro flag, or None."""
    with _connect() as conn:
        row = conn.execute("SELECT route, enrolled_at, teaser_dismissed_at FROM pro_flag WHERE ref = ?", (ref,)).fetchone()
    return dict(zip(("route", "enrolled_at", "teaser_dismissed_at"), row)) if row else None


def join_pro_flag(ref: str, route: str, now: int | None = None) -> bool:
    """Keep that the flag chose this person. Someone from the pilot keeps the day they joined it, so their free
    messages don't start again. True only when this call wrote it."""
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        return conn.execute("INSERT OR IGNORE INTO pro_flag (ref, route, enrolled_at) VALUES (?, ?, "
                            "COALESCE((SELECT enrolled_at FROM pro_pilot WHERE ref = ?), ?))",
                            (ref, route, ref, now)).rowcount > 0


_TRIAL_KEYS = ("route", "trial_started_at", "trial_ends_at", "started_seen_at", "ending_seen_at", "ended_seen_at", "ended_noted_at",
               "closed", "confidence_opens", "confidence_opened_at")
TRIAL_OPEN_GAP = 600  # Goal confidence drawn again within this is the same look at it


def pro_trial(ref: str) -> dict[str, Any] | None:
    """A person's one Pro trial, running or over, or None before it starts."""
    with _connect() as conn:
        row = conn.execute(f"SELECT {', '.join(_TRIAL_KEYS)} FROM pro_trials WHERE ref = ?", (ref,)).fetchone()
    return dict(zip(_TRIAL_KEYS, row)) if row else None


def start_pro_trial(ref: str, route: str, now: int, ends: int) -> bool:
    """Start it. True only when this call wrote it: there is one a person, ever."""
    with _connect() as conn:
        return conn.execute("INSERT OR IGNORE INTO pro_trials (ref, route, trial_started_at, trial_ends_at) VALUES (?, ?, ?, ?)",
                            (ref, route, now, ends)).rowcount > 0


def note_pro_trial(ref: str, what: str, now: int) -> bool:
    """Keep the first time something happened in it. True only the first time."""
    if what not in ("started_seen_at", "ending_seen_at", "ended_seen_at", "ended_noted_at"):
        raise ValueError(what)
    with _connect() as conn:
        return conn.execute(f"UPDATE pro_trials SET {what} = ? WHERE ref = ? AND {what} IS NULL", (now, ref)).rowcount > 0


def close_pro_trial_card(ref: str, kind: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE pro_trials SET closed = ? WHERE ref = ?", (kind, ref))


def count_trial_confidence(ref: str, now: int) -> None:
    with _connect() as conn:
        conn.execute("UPDATE pro_trials SET confidence_opens = confidence_opens + 1, confidence_opened_at = ? "
                     "WHERE ref = ? AND trial_ends_at > ? AND COALESCE(confidence_opened_at, 0) <= ?", (now, ref, now, now - TRIAL_OPEN_GAP))


def connection_broke(user_token: str, person: str, now: int | None = None) -> None:
    """A stored watch sign-in was refused. The first time stands until it works again."""
    with _connect() as conn:
        conn.execute("INSERT OR IGNORE INTO broken_connections (user_token, person, since) VALUES (?, ?, ?)",
                     (user_token, person, int(now or time.time())))


def connection_works(user_token: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM broken_connections WHERE user_token = ?", (user_token,))


def broken_since(before: int) -> list[tuple[str, str]]:
    """(token, person) of every connection refused since before then that hasn't been told of."""
    with _connect() as conn:
        return [(r[0], r[1]) for r in conn.execute("SELECT user_token, person FROM broken_connections "
                                                   "WHERE since <= ? AND told_at IS NULL ORDER BY since", (before,))]


def tell_broken(user_token: str, now: int) -> bool:
    with _connect() as conn:
        return conn.execute("UPDATE broken_connections SET told_at = ? WHERE user_token = ? AND told_at IS NULL", (now, user_token)).rowcount > 0


def broken_connection(user_token: str) -> bool:
    """Whether this connection was checked after two days and is still refused."""
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM broken_connections WHERE user_token = ? AND told_at IS NOT NULL",
                            (user_token,)).fetchone() is not None


def pro_preview(ref: str) -> dict[str, Any] | None:
    """What a tester asked to see (pro.py), or None before they first open the app."""
    with _connect() as conn:
        row = conn.execute("SELECT state, enrolled_at, teaser_dismissed_at FROM pro_preview WHERE ref = ?", (ref,)).fetchone()
    return dict(zip(("state", "enrolled_at", "teaser_dismissed_at"), row)) if row else None


def set_pro_preview(ref: str, state: str, restart: bool = False, now: int | None = None) -> None:
    """Keep the state a tester asked for. `restart` also starts their free messages and Today's teaser again."""
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        conn.execute("INSERT INTO pro_preview (ref, state, enrolled_at) VALUES (?, ?, ?) "
                     "ON CONFLICT(ref) DO UPDATE SET state = excluded.state"
                     + (", enrolled_at = excluded.enrolled_at, teaser_dismissed_at = NULL" if restart else ""),
                     (ref, state, now))


def end_pro_preview(ref: str) -> None:
    """A tester paid: back to their real state, so the app shows the subscription they just bought."""
    with _connect() as conn:
        conn.execute("UPDATE pro_preview SET state = 'real' WHERE ref = ?", (ref,))


def dismiss_pro_teaser(ref: str, now: int | None = None) -> None:
    now = int(time.time()) if now is None else now
    with _connect() as conn:
        for table in ("pro_pilot", "pro_flag", "pro_preview"):
            conn.execute(f"UPDATE {table} SET teaser_dismissed_at = ? WHERE ref = ?", (now, ref))
        conn.execute("INSERT INTO pro_teaser (ref, dismissed_at) VALUES (?, ?) "
                     "ON CONFLICT(ref) DO UPDATE SET dismissed_at = excluded.dismissed_at", (ref, now))


def pro_teaser_dismissed(ref: str) -> int | None:
    """When this person last closed Today's teaser, or None."""
    with _connect() as conn:
        row = conn.execute("SELECT dismissed_at FROM pro_teaser WHERE ref = ?", (ref,)).fetchone()
    return row[0] if row else None


# A renewed app sign-in is recorded when the old one is swept, some hours after it was used, so two of them
# only show two different days when they are this far apart.
RENEWALS_APART = 36 * 3600


def got_value(user_token: str, person: str) -> str | None:
    """How this person has already got something out of Daash, or None: "watch_send" for a workout that reached
    their watch, "two_days" for use on two different days (UTC). From rows Daash already keeps: when they
    first connected, their Coach messages, the weeks they used an assistant's tools, and the app's own
    sign-in renewals. Opening the app now is not counted as one of the days."""
    if has_sent_to_watch(person):
        return "watch_send"
    first = first_seen(person)
    with _connect() as conn:
        days = {r[0] for r in conn.execute(
            "SELECT DISTINCT date(created_at, 'unixepoch') FROM chat_messages WHERE person = ? AND role = 'user' LIMIT 3",
            (person,))}
        weeks = [r[0] for r in conn.execute(
            "SELECT week_start FROM usage_weeks WHERE person = ? AND tool_calls > 0 ORDER BY week_start DESC LIMIT 2", (person,))]
        began = datetime.fromtimestamp(first, tz=timezone.utc).date().isoformat() if first else None
        if began:
            days.add(began)
        # A whole week that began after the first of those days is another day of use, whichever it was.
        if len(days) >= 2 or len(weeks) >= 2 or (weeks and days and weeks[0] > min(days)):
            return "two_days"
        earliest, latest = conn.execute(
            "SELECT MIN(retired_at), MAX(retired_at) FROM oauth_retired WHERE subject = ? AND client_id = ? AND reason = 'rotated'",
            (user_token, APP_CLIENT_ID)).fetchone()
    if latest and latest - min(t for t in (earliest, first) if t) >= RENEWALS_APART:
        return "two_days"
    return None


PLAN_CHOICES = ("chat", "app")


def plan_choice_first(person: str, user_token: str, draw: Callable[[], float] | None = None,
                      now: int | None = None) -> str:
    """Which "Get your plan" choice this person sees first: drawn once, 50/50, then kept."""
    import random

    first = PLAN_CHOICES[0] if (draw or random.random)() < 0.5 else PLAN_CHOICES[1]
    with _connect() as conn:
        conn.execute("INSERT OR IGNORE INTO plan_choices (person, user_token, first, assigned_at) VALUES (?, ?, ?, ?)",
                     (person, user_token, first, int(now or time.time())))
        row = conn.execute("SELECT first FROM plan_choices WHERE person = ?", (person,)).fetchone()
    return row[0]


def record_plan_pick(person: str, user_token: str, option: str, position: int, now: int | None = None) -> bool:
    """Note the choice someone picked, for the 7-day check. The latest pick
    counts until that check has run; after it, nothing changes. True if noted."""
    now = int(now or time.time())
    with _connect() as conn:
        conn.execute("INSERT OR IGNORE INTO plan_choices (person, user_token, first, assigned_at) VALUES (?, ?, ?, ?)",
                     (person, user_token, option if position == 1 else next(c for c in PLAN_CHOICES if c != option), now))
        return conn.execute(
            "UPDATE plan_choices SET option = ?, position = ?, picked_at = ?, user_token = ? "
            "WHERE person = ? AND measured_at IS NULL", (option, position, now, user_token, person)).rowcount > 0


# The check on whether someone still has a plan runs this long after their pick.
PLAN_CHECK_AFTER = 7 * 24 * 3600


def due_plan_checks(now: int | None = None, limit: int = 20) -> list[tuple[str, str, str, int, int]]:
    """(person, user_token, option, position, picked_at) for picks a week old or more, not yet checked."""
    now = int(now or time.time())
    with _connect() as conn:
        return [tuple(r) for r in conn.execute(
            "SELECT person, user_token, option, position, picked_at FROM plan_choices "
            "WHERE picked_at IS NOT NULL AND measured_at IS NULL AND picked_at <= ? ORDER BY picked_at LIMIT ?",
            (now - PLAN_CHECK_AFTER, limit)).fetchall()]


def mark_plan_checked(person: str, now: int | None = None) -> None:
    with _connect() as conn:
        conn.execute("UPDATE plan_choices SET measured_at = ? WHERE person = ?", (int(now or time.time()), person))


def mark_sent_to_watch(person: str, now: int | None = None) -> bool:
    """Note that a workout reached this person's watch. True the first time ever."""
    if not person:
        return False
    with _connect() as conn:
        cur = conn.execute("INSERT OR IGNORE INTO watch_sends (person, first_at) VALUES (?, ?)",
                           (person, int(now or time.time())))
    return cur.rowcount == 1


def week_start(now: float | None = None) -> str:
    """The Monday (UTC) of the ISO week holding `now`, as YYYY-MM-DD."""
    day = datetime.fromtimestamp(now or time.time(), tz=timezone.utc).date()
    return (day - timedelta(days=day.weekday())).isoformat()


def count_usage(person: str, tool_calls: int = 0, watch_sends: int = 0, now: float | None = None) -> None:
    """Add to this person's counts for the current week, in one statement.

    Only while they still have a connection: a count landing just after a
    disconnect must not bring back a row the disconnect deleted.
    """
    if not person or (tool_calls <= 0 and watch_sends <= 0):
        return
    with _connect() as conn:
        conn.execute(
            "INSERT INTO usage_weeks (person, week_start, tool_calls, watch_sends) "
            "SELECT ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM users WHERE email_hash = ? OR user_token = ?) "
            "ON CONFLICT(person, week_start) DO UPDATE SET tool_calls = tool_calls + excluded.tool_calls, "
            "watch_sends = watch_sends + excluded.watch_sends",
            (person, week_start(now), max(tool_calls, 0), max(watch_sends, 0), person, person))


def usage_week(person: str, week: str) -> tuple[int, int]:
    """(tool calls, watch sends) for one person in the week starting `week`."""
    with _connect() as conn:
        row = conn.execute("SELECT tool_calls, watch_sends FROM usage_weeks WHERE person = ? AND week_start = ?",
                           (person, week)).fetchone()
    return (int(row[0]), int(row[1])) if row else (0, 0)


def note_weekly_skips(day: str, people: list[str]) -> set[str]:
    """Note that these people were told their weekly email waits, on `day`
    (YYYY-MM-DD); the ones not already noted that day, so told only once."""
    fresh: set[str] = set()
    if not people:
        return fresh
    oldest = (datetime.fromisoformat(day) - timedelta(days=14)).date().isoformat()
    with _connect() as conn:
        conn.execute("DELETE FROM weekly_skips WHERE day < ?", (oldest,))
        for person in people:
            if conn.execute("INSERT OR IGNORE INTO weekly_skips (day, person) VALUES (?, ?)",
                            (day, person)).rowcount == 1:
                fresh.add(person)
    return fresh


def forget_usage(user_token: str, email_hash: str | None) -> None:
    """Disconnect deletes their weekly counts too, and their name on old sign-in records."""
    with _connect() as conn:
        conn.execute("UPDATE oauth_retired SET subject = NULL, person = NULL WHERE subject = ? OR person = ?",
                     (user_token, email_hash or user_token))
        conn.execute("DELETE FROM usage_weeks WHERE person IN (?, ?)", (user_token, email_hash or user_token))
        conn.execute("DELETE FROM weekly_skips WHERE person IN (?, ?)", (user_token, email_hash or user_token))
        conn.execute("DELETE FROM heard_from WHERE person IN (?, ?)", (user_token, email_hash or user_token))
        conn.execute("DELETE FROM welcome_emails WHERE user_id IN (?, ?)", (user_token, email_hash or user_token))
        conn.execute("DELETE FROM welcome_people WHERE person IN (?, ?)", (user_token, email_hash or user_token))
        conn.execute("DELETE FROM fresh_links WHERE subject = ?", (user_token,))
        conn.execute("DELETE FROM app_installs WHERE person IN (?, ?)", (user_token, email_hash or user_token))
        conn.execute("DELETE FROM plans_made WHERE person IN (?, ?)", (user_token, email_hash or user_token))
        conn.execute("DELETE FROM support_prompts WHERE person IN (?, ?)", (user_token, email_hash or user_token))
        from . import analytics

        refs = (analytics.distinct_id(user_token), analytics.distinct_id(email_hash or user_token))
        conn.execute("DELETE FROM support_clicks WHERE ref IN (?, ?)", refs)
        conn.execute("DELETE FROM supporters WHERE ref IN (?, ?)", refs)
        conn.execute("DELETE FROM pro_subscriptions WHERE ref IN (?, ?)", refs)
        conn.execute("DELETE FROM pro_checkouts WHERE ref IN (?, ?)", refs)
        conn.execute("DELETE FROM pro_pilot WHERE ref IN (?, ?)", refs)
        conn.execute("DELETE FROM pro_flag WHERE ref IN (?, ?)", refs)
        conn.execute("DELETE FROM pro_teaser WHERE ref IN (?, ?)", refs)
        conn.execute("DELETE FROM pro_preview WHERE ref IN (?, ?)", refs)
        # The dates alone stay, under the opaque id, so a trial is given once (the privacy page says so).
        conn.execute("UPDATE pro_trials SET route = '', confidence_opens = 0, confidence_opened_at = NULL WHERE ref IN (?, ?)", refs)
        conn.execute("DELETE FROM broken_connections WHERE user_token = ? OR person = ?", (user_token, email_hash or user_token))


def save_heard_from(person: str, answer: str, assistant: str | None = None, where: str = "",
                    ai_prompt: str = "", now: float | None = None) -> None:
    """Keep one heard-from answer (and, for an AI assistant, what they asked it).

    One row a person: answering again on a later connection replaces the earlier row, so a
    reconnect doesn't count them twice.
    """
    if not person or not answer:
        return
    with _connect() as conn:
        conn.execute("DELETE FROM heard_from WHERE person = ?", (person,))
        conn.execute(
            "INSERT INTO heard_from (person, answer, assistant, where_text, ai_prompt, at) VALUES (?, ?, ?, ?, ?, ?)",
            (person, answer, assistant or None, where or None, ai_prompt or None, int(now if now is not None else time.time())))


def heard_from_rows(since: float, until: float | None = None) -> list[dict[str, Any]]:
    """The heard-from answers kept since `since` (a Unix time), newest first."""
    query = "SELECT answer, assistant, where_text, ai_prompt, at FROM heard_from WHERE at >= ?"
    args: list[Any] = [int(since)]
    if until is not None:
        query += " AND at < ?"
        args.append(int(until))
    with _connect() as conn:
        rows = conn.execute(query + " ORDER BY at DESC, id DESC", args).fetchall()
    return [{"answer": r[0], "assistant": r[1], "where": r[2] or "", "ai_prompt": r[3] or "", "at": int(r[4])} for r in rows]


def has_sent_to_watch(person: str) -> bool:
    """Whether a workout has ever reached this person's watch through Daash."""
    if not person:
        return False
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM watch_sends WHERE person = ?", (person,)).fetchone() is not None


def mark_plan_made(person: str, now: int | None = None) -> None:
    """Note that a plan was put on this person's watch through Daash (the first time sticks)."""
    if not person:
        return
    with _connect() as conn:
        conn.execute("INSERT OR IGNORE INTO plans_made (person, first_at) VALUES (?, ?)",
                     (person, int(now or time.time())))


def has_plan(person: str) -> bool:
    """Whether Daash has made this person a plan: one put on the watch from a chat, or one built in the app."""
    if not person:
        return False
    with _connect() as conn:
        return (conn.execute("SELECT 1 FROM plans_made WHERE person = ?", (person,)).fetchone() is not None
                or conn.execute("SELECT 1 FROM native_plans WHERE person = ?", (person,)).fetchone() is not None)


def latest_usage_week(person: str) -> str | None:
    """The Monday (YYYY-MM-DD) of the latest week this person made a tool call, or None. Kept per person,
    so it outlives a new sign-in (which starts a fresh users row with last_seen_at empty)."""
    if not person:
        return None
    with _connect() as conn:
        row = conn.execute("SELECT MAX(week_start) FROM usage_weeks WHERE person = ? AND tool_calls > 0",
                           (person,)).fetchone()
    return row[0] if row and row[0] else None


# When the 50/50 test of the welcome email started (Dec 31; welcome_v3_since was the email's first version, with
# a fifth held back, and stays unread). Set by the first pass that sends for real, not by a deploy with the email
# off, so nobody who connected before the test is in it.
WELCOME_SINCE = "welcome_v4_since"


def welcome_since() -> int | None:
    """When the welcome email's test started here, or None while it hasn't. Reads only."""
    seen = get_setting(WELCOME_SINCE)
    return int(seen) if seen.isdigit() else None


def start_welcome(now: float | None = None) -> int:
    """When the test started, set to now the first time this is called."""
    seen = welcome_since()
    if seen is not None:
        return seen
    with _connect() as conn:
        conn.execute("INSERT OR IGNORE INTO settings (name, value) VALUES (?, ?)",
                     (WELCOME_SINCE, str(int(now or time.time())).encode()))
    return welcome_since() or int(now or time.time())


def welcome_candidates(oldest: float, newest: float, limit: int = 200,
                       token: str | None = None) -> list[tuple[str, str, int, bool, bool]]:
    """(person, user_token, first connected at, has an address, opted out) for people who first connected
    between `oldest` and `newest` (Unix times), whose app or connector has collected its sign-in, and who
    are not in welcome_people yet. Oldest first, one row a person; `token` asks about that account alone.

    Reads only the rows in that window (users_created_at), so it costs the same however many people Daash
    has. Someone back after disconnecting isn't new: people_ever remembers when they first came.
    """
    with _connect() as conn:
        rows = conn.execute(
            "SELECT COALESCE(u.email_hash, u.user_token) AS person, MAX(u.user_token), MIN(u.created_at), "
            "MAX(u.email_enc IS NOT NULL AND u.email_hash IS NOT NULL), MAX(COALESCE(u.email_opt_out, 0)) "
            "FROM users u WHERE u.created_at >= ? AND u.created_at <= ? "
            + ("AND u.user_token = ? " if token else "") +
            "AND EXISTS (SELECT 1 FROM oauth_tokens t WHERE t.subject = u.user_token) "
            # Under their token too: an address given after their group was must not make them someone new.
            "AND NOT EXISTS (SELECT 1 FROM welcome_people w WHERE w.person IN (u.email_hash, u.user_token)) "
            "AND NOT EXISTS (SELECT 1 FROM users o WHERE o.email_hash = u.email_hash AND o.created_at < u.created_at) "
            "AND NOT EXISTS (SELECT 1 FROM people_ever e WHERE e.person = COALESCE(u.email_hash, u.user_token) "
            "AND e.first_at < u.created_at) "
            "GROUP BY person ORDER BY MIN(u.created_at) LIMIT ?",
            (int(oldest), int(newest), *((token,) if token else ()), int(limit))).fetchall()
    return [(r[0], r[1], int(r[2]), bool(r[3]), bool(r[4])) for r in rows]


def settle_welcome(person: str, connected_at: int, group: str, now: float | None = None,
                   variant: str | None = None) -> bool:
    """Keep this person's group, "test" or "control", with PostHog's variant when its flag chose it. True the
    first time only; it never changes a group already given."""
    now = int(now or time.time())
    outcome = "control" if group == "control" else None
    with _connect() as conn:
        # Someone whose address came after their account is in people_ever under their token alone; under
        # their fingerprint too, they aren't new again if they disconnect and come back.
        conn.execute("INSERT OR IGNORE INTO people_ever (person, first_at) VALUES (?, ?)", (person, int(connected_at)))
        return conn.execute(
            "INSERT OR IGNORE INTO welcome_people (person, grp, connected_at, assigned_at, outcome, outcome_at, variant) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (person, group, int(connected_at), now, outcome, now if outcome else None, variant)).rowcount > 0


def welcome_standing(person: str) -> tuple[str | None, str | None]:
    """(group, PostHog's variant) this person was given; (None, None) for someone not in the test."""
    with _connect() as conn:
        row = conn.execute("SELECT grp, variant FROM welcome_people WHERE person = ? AND grp IN ('test', 'control')",
                           (person,)).fetchone()
    return (row[0], row[1]) if row else (None, None)


def welcome_groups() -> dict[str, str]:
    """Everyone in the test, and their group."""
    with _connect() as conn:
        return dict(conn.execute("SELECT person, grp FROM welcome_people WHERE grp IN ('test', 'control')").fetchall())


def welcome_waiting() -> list[tuple[str, int, int, int]]:
    """(person, connected at, tries so far, next try at) for everyone in the test group still to be sent
    it, oldest first: today's, and those the day's cap carried over."""
    with _connect() as conn:
        return [(r[0], int(r[1]), int(r[2]), int(r[3])) for r in conn.execute(
            "SELECT person, connected_at, tries, next_try FROM welcome_people "
            "WHERE grp = 'test' AND outcome IS NULL ORDER BY connected_at")]


def welcome_done(person: str, outcome: str, now: float | None = None) -> bool:
    """Record how it ended for someone in the test group: "sent", or why not. True the first time only."""
    with _connect() as conn:
        return conn.execute("UPDATE welcome_people SET outcome = ?, outcome_at = ? "
                            "WHERE person = ? AND grp = 'test' AND outcome IS NULL",
                            (outcome, int(now or time.time()), person)).rowcount > 0


def welcome_retry_at(person: str, at: float) -> None:
    """Resend refused it: count the try, and don't try them again before `at`."""
    with _connect() as conn:
        conn.execute("UPDATE welcome_people SET tries = tries + 1, next_try = ? WHERE person = ?", (int(at), person))


def welcome_claimed_at(person: str, key: str) -> int | None:
    """When this email was claimed for this person, or None."""
    with _connect() as conn:
        row = conn.execute("SELECT sent_at FROM welcome_emails WHERE user_id = ? AND email_key = ?", (person, key)).fetchone()
    return int(row[0]) if row else None


def opted_out_of_email(email_hash: str) -> bool:
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM users WHERE email_hash = ? AND email_opt_out = 1 LIMIT 1",
                            (email_hash,)).fetchone() is not None


def claim_welcome(person: str, key: str, now: int | None = None) -> bool:
    """True the first time only: whoever claims it sends it, nobody else, restarts included."""
    with _connect() as conn:
        return conn.execute("INSERT OR IGNORE INTO welcome_emails (user_id, email_key, sent_at) VALUES (?, ?, ?)",
                            (person, key, int(now or time.time()))).rowcount > 0


def release_welcome(person: str, key: str) -> None:
    """Give a claim back when Resend refused the email, so the next pass can try again."""
    with _connect() as conn:
        conn.execute("DELETE FROM welcome_emails WHERE user_id = ? AND email_key = ?", (person, key))


def get_setting(name: str) -> str:
    """A plain setting kept by the server (not a secret), or "" when unset."""
    with _connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    if not row or row[0] is None:
        return ""
    return row[0].decode() if isinstance(row[0], bytes) else str(row[0])


def set_setting(name: str, value: str) -> None:
    with _connect() as conn:
        conn.execute("INSERT INTO settings (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                     (name, value.encode()))


def set_language(user_token: str, lang: object, *, chosen: bool = False) -> bool:
    """Record the language Daash writes to this person in. True if it changed what is stored.

    `chosen` is for a language they picked themselves (the sign-in page's ?lang=): it is kept and
    nothing else overwrites it. Anything else only fills in a person who has no language yet or
    whose language wasn't chosen. An unknown language is ignored.
    """
    from . import language

    code = language.normalise(lang)
    if code is None or not user_token:
        return False
    with _connect() as conn:
        if chosen:
            done = conn.execute("UPDATE users SET lang = ?, lang_set = 1 WHERE user_token = ? "
                                "AND (lang IS NOT ? OR lang_set IS NOT 1)", (code, user_token, code)).rowcount
        else:
            done = conn.execute("UPDATE users SET lang = ? WHERE user_token = ? AND COALESCE(lang_set, 0) = 0 "
                                "AND lang IS NOT ?", (code, user_token, code)).rowcount
    return done > 0


def language_of(user_token: str | None) -> str:
    """The language for this person: what is stored, else what their address suggests, else English."""
    from . import language

    if not user_token:
        return language.DEFAULT
    try:
        with _connect() as conn:
            # A token, or the email hash that stands for the person (the Coach is given that).
            row = conn.execute("SELECT user_token, lang FROM users WHERE user_token = ? OR email_hash = ? "
                               "ORDER BY COALESCE(lang_set, 0) DESC, created_at DESC LIMIT 1",
                               (user_token, user_token)).fetchone()
        stored = language.normalise(row[1]) if row else None
        return stored or language.from_email(email_for(row[0]) if row else None)
    except sqlite3.Error:
        return language.DEFAULT


def write_probe() -> bool:
    """Can the database take a write right now? Not when the disk is full (4 Dec).

    One small row, replaced each time, so it costs nothing and fills nothing.
    """
    try:
        set_setting("health_probe", str(int(time.time())))
        return True
    except (sqlite3.Error, OSError):
        return False


def push_owner(user_token: str) -> str:
    """Who a phone's notifications belong to: the email fingerprint, else the token."""
    return email_hash_for(user_token) or user_token


# When the heads-up about a planned session goes: the evening before (8pm), or
# that morning at 6, 7 or 8. The evening before suits people out the door early.
HEADS_UP = ("evening", "6", "7", "8")
DEFAULT_HEADS_UP = "evening"


def save_push(user_token: str, endpoint: str, p256dh: str, auth: str, tz: str | None,
              default_heads_up: str | None = None) -> None:
    owner = push_owner(user_token)
    with _connect() as conn:
        # A second phone takes the time and the choices already made on their first;
        # a first phone takes default_heads_up (Nov 26: 7am under pwa-v2).
        conn.execute(
            "INSERT INTO push_subs (endpoint, owner, p256dh, auth, tz, created_at, heads_up, kinds) VALUES (?, ?, ?, ?, ?, ?, "
            "COALESCE((SELECT heads_up FROM push_subs WHERE owner = ? AND heads_up IS NOT NULL LIMIT 1), ?), "
            "(SELECT kinds FROM push_subs WHERE owner = ? AND kinds IS NOT NULL LIMIT 1)) "
            "ON CONFLICT(endpoint) DO UPDATE SET owner = excluded.owner, p256dh = excluded.p256dh, "
            "auth = excluded.auth, tz = excluded.tz",
            (endpoint, owner, p256dh, auth, tz, int(time.time()), owner,
             default_heads_up if default_heads_up in HEADS_UP else None, owner),
        )


# Nov 26 (pwa-v2): the notifications someone can switch on and off, all on to start.
PUSH_KINDS = ("today", "plan", "weekly")


def push_kinds_for(user_token: str) -> dict[str, bool]:
    with _connect() as conn:
        row = conn.execute("SELECT kinds FROM push_subs WHERE owner IN (?, ?) AND kinds IS NOT NULL LIMIT 1",
                           (push_owner(user_token), user_token)).fetchone()
    return kinds_from(row[0] if row else None)


def kinds_from(raw: Any) -> dict[str, bool]:
    try:
        said = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        said = {}
    said = said if isinstance(said, dict) else {}
    return {k: said.get(k) is not False for k in PUSH_KINDS}


def set_push_kind(user_token: str, kind: str, on: bool) -> dict[str, bool] | None:
    """Switch one kind of notification on all of someone's phones. None when they have none."""
    if kind not in PUSH_KINDS:
        raise ValueError(kind)
    kinds = push_kinds_for(user_token)
    kinds[kind] = bool(on)
    with _connect() as conn:
        changed = conn.execute("UPDATE push_subs SET kinds = ? WHERE owner IN (?, ?)",
                               (json.dumps(kinds), push_owner(user_token), user_token)).rowcount
    return kinds if changed else None


def note_push_result(endpoint: str, ok: bool, now: float | None = None) -> None:
    with _connect() as conn:
        if ok:
            conn.execute("UPDATE push_subs SET last_success_at = ?, failures = 0 WHERE endpoint = ?",
                         (int(now or time.time()), endpoint))
        else:
            conn.execute("UPDATE push_subs SET failures = COALESCE(failures, 0) + 1 WHERE endpoint = ?", (endpoint,))


def heads_up_for(user_token: str) -> str | None:
    """When their session heads-up goes, or None without notifications on."""
    with _connect() as conn:
        rows = conn.execute("SELECT heads_up FROM push_subs WHERE owner IN (?, ?) ORDER BY created_at",
                            (push_owner(user_token), user_token)).fetchall()
    if not rows:
        return None
    return rows[0][0] if rows[0][0] in HEADS_UP else DEFAULT_HEADS_UP


def set_heads_up(user_token: str, when: str) -> bool:
    """Set the heads-up time on all of someone's phones. False when they have none."""
    if when not in HEADS_UP:
        raise ValueError(when)
    with _connect() as conn:
        return conn.execute("UPDATE push_subs SET heads_up = ? WHERE owner IN (?, ?)",
                            (when, push_owner(user_token), user_token)).rowcount > 0


def drop_push(endpoint: str, user_token: str | None = None) -> bool:
    """Forget one phone. With a token, only if it's that person's."""
    with _connect() as conn:
        if user_token is None:
            return conn.execute("DELETE FROM push_subs WHERE endpoint = ?", (endpoint,)).rowcount > 0
        return conn.execute("DELETE FROM push_subs WHERE endpoint = ? AND owner IN (?, ?)",
                            (endpoint, push_owner(user_token), user_token)).rowcount > 0


def forget_push(user_token: str, email_hash: str | None) -> None:
    """Disconnect deletes every phone of theirs."""
    with _connect() as conn:
        conn.execute("DELETE FROM push_subs WHERE owner IN (?, ?)", (user_token, email_hash or user_token))


def push_subs() -> list[dict[str, Any]]:
    keys = ("endpoint", "owner", "p256dh", "auth", "tz", "last_morning", "last_run", "heads_up",
            "kinds", "last_daily", "last_weekly", "last_success_at", "failures")
    with _connect() as conn:
        rows = conn.execute(f"SELECT {', '.join(keys)} FROM push_subs ORDER BY created_at").fetchall()
    return [dict(zip(keys, r)) for r in rows]


def has_push(user_token: str) -> bool:
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM push_subs WHERE owner IN (?, ?) LIMIT 1",
                            (push_owner(user_token), user_token)).fetchone() is not None


def mark_push(owner: str, *, morning: str | None = None, run: str | None = None,
              daily: str | None = None, weekly: str | None = None) -> None:
    """Record, for all of someone's phones, the morning or run already sent,
    the local day of the day's one notification, and the week last summed up."""
    with _connect() as conn:
        if daily is not None:
            conn.execute("UPDATE push_subs SET last_daily = ? WHERE owner = ?", (daily, owner))
        if weekly is not None:
            conn.execute("UPDATE push_subs SET last_weekly = ? WHERE owner = ?", (weekly, owner))
        if morning is not None:
            conn.execute("UPDATE push_subs SET last_morning = ? WHERE owner = ?", (morning, owner))
        if run is not None:
            conn.execute("UPDATE push_subs SET last_run = ? WHERE owner = ?", (run, owner))


def token_for_owner(owner: str) -> str | None:
    """The person's current token: their newest sign-in, or the token itself."""
    found = tokens_for(owner)
    if found:
        return found[-1]
    return owner if get_user(owner) is not None else None


# --------------------------------------------------------------------------
# Data providers (providers/): the default one, and links to the others
# --------------------------------------------------------------------------


def set_default_provider(user_token: str, provider: str | None) -> bool:
    """Choose where this person's data comes from; None goes back to the default."""
    with _connect() as conn:
        return conn.execute("UPDATE users SET default_provider = ? WHERE user_token = ?",
                            (provider, user_token)).rowcount > 0


@dataclass(frozen=True)
class ProviderConnection:
    user_token: str
    provider: str
    auth: str  # "oauth" or "api_key"
    credentials: dict
    external_id: str | None
    status: str  # "connected" or "error"
    last_error: str | None
    created_at: int
    updated_at: int


def save_provider_connection(user_token: str, provider: str, auth: str, credentials: dict,
                             external_id: str | None = None) -> None:
    """Link (or re-link) a person to a provider. The credentials are encrypted."""
    if auth not in ("oauth", "api_key"):
        raise ValueError(f"unknown auth {auth!r}")
    now = int(time.time())
    blob = _cipher().encrypt(json.dumps(credentials).encode())
    with _durable_connect() as conn:  # credentials: synced on commit
        conn.execute(
            "INSERT INTO provider_connections (user_token, provider, auth, credentials_enc, external_id, "
            "status, last_error, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'connected', NULL, ?, ?) "
            "ON CONFLICT (user_token, provider) DO UPDATE SET auth = excluded.auth, "
            "credentials_enc = excluded.credentials_enc, external_id = excluded.external_id, "
            "status = 'connected', last_error = NULL, updated_at = excluded.updated_at",
            (user_token, provider, auth, blob, external_id, now, now))


def _provider_connection(row: tuple | None) -> ProviderConnection | None:
    if not row:
        return None
    user_token, provider, auth, blob, external_id, status, last_error, created_at, updated_at = row
    try:
        credentials = json.loads(_cipher().decrypt(blob))
    except InvalidToken:
        return None  # sealed with a key that's gone: as good as not linked
    return ProviderConnection(user_token, provider, auth, credentials, external_id, status, last_error,
                              created_at, updated_at)


_PROVIDER_COLUMNS = ("user_token, provider, auth, credentials_enc, external_id, status, last_error, "
                     "created_at, updated_at")


def provider_connection(user_token: str, provider: str) -> ProviderConnection | None:
    with _connect() as conn:
        row = conn.execute(f"SELECT {_PROVIDER_COLUMNS} FROM provider_connections "
                           "WHERE user_token = ? AND provider = ?", (user_token, provider)).fetchone()
    return _provider_connection(row)


def provider_connections(user_token: str) -> list[ProviderConnection]:
    with _connect() as conn:
        rows = conn.execute(f"SELECT {_PROVIDER_COLUMNS} FROM provider_connections "
                            "WHERE user_token = ? ORDER BY provider", (user_token,)).fetchall()
    return [c for c in map(_provider_connection, rows) if c is not None]


def update_provider_credentials(user_token: str, provider: str, credentials: dict) -> bool:
    """New tokens after a refresh, keeping everything else."""
    blob = _cipher().encrypt(json.dumps(credentials).encode())
    with _durable_connect() as conn:  # a refreshed token may be single-use
        return conn.execute("UPDATE provider_connections SET credentials_enc = ?, updated_at = ? "
                            "WHERE user_token = ? AND provider = ?",
                            (blob, int(time.time()), user_token, provider)).rowcount > 0


def mark_provider_error(user_token: str, provider: str, error: str | None) -> bool:
    """Note the provider's last refusal (None clears it and marks the link connected again)."""
    with _connect() as conn:
        return conn.execute("UPDATE provider_connections SET status = ?, last_error = ?, updated_at = ? "
                            "WHERE user_token = ? AND provider = ?",
                            ("error" if error else "connected", error, int(time.time()), user_token,
                             provider)).rowcount > 0


def delete_provider_connection(user_token: str, provider: str) -> bool:
    """Unlink a provider. If it was their default, they go back to the default provider."""
    with _connect() as conn:
        gone = conn.execute("DELETE FROM provider_connections WHERE user_token = ? AND provider = ?",
                            (user_token, provider)).rowcount > 0
        # What it pushed goes with it.
        conn.execute("DELETE FROM provider_items WHERE user_token = ? AND provider = ?", (user_token, provider))
        conn.execute("UPDATE users SET default_provider = NULL WHERE user_token = ? AND default_provider = ?",
                     (user_token, provider))
    return gone

def provider_users(provider: str, external_id: str) -> list[str]:
    """The Daash accounts linked to this id at the provider (a webhook names the person by it)."""
    with _connect() as conn:
        rows = conn.execute("SELECT user_token FROM provider_connections WHERE provider = ? AND external_id = ?",
                            (provider, external_id)).fetchall()
    return [r[0] for r in rows]


def save_provider_items(user_token: str, provider: str, kind: str, items: list[tuple[str, int | None, dict]]) -> int:
    """Keep (item_id, start_time, data) rows a provider sent; the same id again replaces the old copy."""
    now = int(time.time())
    cipher = _cipher()
    with _connect() as conn:
        conn.executemany(
            "INSERT INTO provider_items (user_token, provider, kind, item_id, start_time, data_enc, received_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (user_token, provider, kind, item_id) DO UPDATE SET "
            "start_time = excluded.start_time, data_enc = excluded.data_enc, received_at = excluded.received_at",
            [(user_token, provider, kind, str(item_id), start, cipher.encrypt(json.dumps(data).encode()), now)
             for item_id, start, data in items])
    return len(items)


def provider_items(user_token: str, provider: str, kind: str, since: int | str | None = None,
                   until: int | str | None = None, limit: int = 1000) -> list[dict]:
    """Kept items, oldest first. since/until bound start_time (inclusive), or item_id when given as text."""
    where, args = ["user_token = ?", "provider = ?", "kind = ?"], [user_token, provider, kind]
    for value, op in ((since, ">="), (until, "<=")):
        if value is None:
            continue
        where.append(f"{'item_id' if isinstance(value, str) else 'start_time'} {op} ?")
        args.append(value)
    with _connect() as conn:
        rows = conn.execute(f"SELECT data_enc FROM provider_items WHERE {' AND '.join(where)} "
                            "ORDER BY start_time, item_id LIMIT ?", (*args, limit)).fetchall()
    out = []
    for (blob,) in rows:
        try:
            out.append(json.loads(_cipher().decrypt(blob)))
        except InvalidToken:
            continue
    return out


def delete_provider_item(user_token: str, provider: str, kind: str, item_id: str) -> bool:
    """Forget one kept item (a workout deleted from an Intervals.icu-only account's library)."""
    with _connect() as conn:
        return conn.execute("DELETE FROM provider_items WHERE user_token = ? AND provider = ? AND kind = ? "
                            "AND item_id = ?", (user_token, provider, kind, str(item_id))).rowcount > 0


def count_provider_call(provider: str, period: str) -> int:
    """Count one call to a provider in this period; the count including it. Older periods are dropped."""
    with _connect() as conn:
        conn.execute("INSERT INTO provider_calls (provider, period, calls) VALUES (?, ?, 1) "
                     "ON CONFLICT (provider, period) DO UPDATE SET calls = calls + 1", (provider, period))
        conn.execute("DELETE FROM provider_calls WHERE provider = ? AND period < ?", (provider, period))
        return conn.execute("SELECT calls FROM provider_calls WHERE provider = ? AND period = ?",
                            (provider, period)).fetchone()[0]


# -- the in-app chat pilot (Nov 27, chat_pilot.py) -------------------------------

CHAT_FIELDS = ("id", "role", "status", "content", "tool", "args", "starter", "feedback", "model",
               "input_tokens", "output_tokens", "est_cost_usd", "latency_ms", "created_at", "done_at")


def _seal(value: Any) -> bytes | None:
    if value is None:
        return None
    text = value if isinstance(value, str) else json.dumps(value, separators=(",", ":"))
    return _cipher().encrypt(text.encode())


def _open(blob: bytes | None) -> str | None:
    if blob is None:
        return None
    try:
        return _cipher().decrypt(blob).decode()
    except InvalidToken:
        return None


def _chat_row(row: tuple) -> dict[str, Any]:
    out = dict(zip(CHAT_FIELDS, row))
    out["content"] = _open(out["content"])
    raw = _open(out["args"])
    try:
        out["args"] = json.loads(raw) if raw else None
    except ValueError:
        out["args"] = None
    return out


_CHAT_SELECT = ("SELECT id, role, status, content_enc, tool, args_enc, starter, feedback, model, input_tokens, "
                "output_tokens, est_cost_usd, latency_ms, created_at, done_at FROM chat_messages ")


def chat_thread(person: str, now: int | None = None) -> int:
    """The person's one active thread, started if there is none."""
    now = int(now or time.time())
    with _connect() as conn:
        row = conn.execute("SELECT id FROM chat_threads WHERE person = ? AND active = 1", (person,)).fetchone()
        if row:
            return int(row[0])
        return int(conn.execute("INSERT INTO chat_threads (person, active, created_at, updated_at) VALUES (?, 1, ?, ?)",
                                (person, now, now)).lastrowid)


def chat_new_thread(person: str) -> None:
    """Put the active thread away (kept, not deleted); any change it still proposes expires."""
    with _connect() as conn:
        conn.execute("UPDATE chat_messages SET status = 'expired' WHERE person = ? AND role = 'action' "
                     "AND status = 'pending' AND thread_id IN (SELECT id FROM chat_threads WHERE person = ? AND active = 1)",
                     (person, person))
        conn.execute("UPDATE chat_threads SET active = 0 WHERE person = ? AND active = 1", (person,))


def chat_add(thread_id: int, person: str, role: str, status: str, content: str | None = None, *,
             tool: str | None = None, args: Any = None, starter: bool | None = None, model: str | None = None) -> int:
    now = int(time.time())
    with _connect() as conn:
        conn.execute("UPDATE chat_threads SET updated_at = ? WHERE id = ?", (now, thread_id))
        return int(conn.execute(
            "INSERT INTO chat_messages (thread_id, person, role, status, content_enc, tool, args_enc, starter, model, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (thread_id, person, role, status, _seal(content), tool, _seal(args),
             None if starter is None else int(starter), model, now)).lastrowid)


def chat_finish(message_id: int, status: str, content: str | None = None, args: Any = None, **usage: Any) -> None:
    """Close a message: its text, how it ended, and for an answer the tokens, cost and time it took.
    `args`, for an answer: what it looked up (chat_pilot, Dec 16), sealed like the rest."""
    sets, values = ["status = ?", "done_at = ?"], [status, int(time.time())]
    if content is not None:
        sets.append("content_enc = ?")
        values.append(_seal(content))
    if args is not None:
        sets.append("args_enc = ?")
        values.append(_seal(args))
    for key in ("model", "input_tokens", "output_tokens", "est_cost_usd", "latency_ms"):
        if usage.get(key) is not None:
            sets.append(f"{key} = ?")
            values.append(usage[key])
    with _connect() as conn:
        conn.execute(f"UPDATE chat_messages SET {', '.join(sets)} WHERE id = ?", (*values, message_id))


def chat_messages(thread_id: int, limit: int = 100) -> list[dict[str, Any]]:
    """The thread's last messages, oldest first."""
    with _connect() as conn:
        rows = conn.execute(_CHAT_SELECT + "WHERE thread_id = ? ORDER BY id DESC LIMIT ?",
                            (thread_id, limit)).fetchall()
    return [_chat_row(r) for r in reversed(rows)]


def chat_message(message_id: int, person: str) -> dict[str, Any] | None:
    """One message, only if it is this person's."""
    with _connect() as conn:
        row = conn.execute(_CHAT_SELECT + "WHERE id = ? AND person = ?", (message_id, person)).fetchone()
    return _chat_row(row) if row else None


def chat_sent_since(person: str, since: int, until: int | None = None) -> int:
    """How many messages the person has sent since a moment (the daily cap), or between two (their Pro trial)."""
    with _connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM chat_messages WHERE person = ? AND role = 'user' AND created_at >= ?"
                                + ("" if until is None else " AND created_at < ?"),
                                (person, since) if until is None else (person, since, until)).fetchone()[0])


def chat_claim_action(message_id: int, person: str, to: str, not_before: int = 0) -> bool:
    """Move a proposed change from pending to `to` (running or declined), once.

    One UPDATE that only matches a pending row of this person's, proposed no
    earlier than not_before, so a double tap or two phones can't both run it.
    """
    with _connect() as conn:
        return conn.execute(
            "UPDATE chat_messages SET status = ?, done_at = ? WHERE id = ? AND person = ? AND role = 'action' "
            "AND status = 'pending' AND created_at >= ?",
            (to, int(time.time()), message_id, person, not_before)).rowcount > 0


def chat_claim_undo(message_id: int, person: str) -> bool:
    """Take a change that was made back to running, for its Undo: one UPDATE, so a double tap can't undo it twice."""
    with _connect() as conn:
        return conn.execute(
            "UPDATE chat_messages SET status = 'running' WHERE id = ? AND person = ? AND role = 'action' "
            "AND status IN ('done', 'done_unverified')", (message_id, person)).rowcount > 0


def chat_feedback(message_id: int, person: str, value: int, *, reason: str | None = None,
                  note: str | None = None, now: float | None = None) -> bool:
    """Rate a reply: 1 or -1, kept on the reply itself, so the question and reply it belongs to are one
    stored pair. A thumbs-down may say why (a word, `reason`) and add a `note`; sent again, it replaces
    them; a thumbs-up clears them."""
    down = value < 0
    with _connect() as conn:
        return conn.execute(
            "UPDATE chat_messages SET feedback = ?, reason = ?, note_enc = ?, rated_at = ? "
            "WHERE id = ? AND person = ? AND role = 'assistant'",
            (value, reason if down else None, _seal(note) if down and note else None,
             int(now if now is not None else time.time()), message_id, person)).rowcount > 0


def chat_rating(message_id: int, person: str) -> tuple[int | None, str | None] | None:
    """(rating, reason) now kept on a reply, or None if it isn't this person's reply."""
    with _connect() as conn:
        row = conn.execute("SELECT feedback, reason FROM chat_messages WHERE id = ? AND person = ? AND role = 'assistant'",
                           (message_id, person)).fetchone()
    return (row[0], row[1]) if row else None


def chat_tag(user_id: int, assistant_id: int, category: str, lang: str | None) -> None:
    """After a reply: what the question was about and in which language, on both messages of the pair, and
    the reply's link to the question it answers."""
    with _connect() as conn:
        conn.execute("UPDATE chat_messages SET category = ?, lang = ? WHERE id IN (?, ?)",
                     (category, lang, user_id, assistant_id))
        conn.execute("UPDATE chat_messages SET reply_to = ? WHERE id = ?", (user_id, assistant_id))


def chat_pair_category(message_id: int, person: str) -> str | None:
    """The category of the question a reply answers, for events."""
    with _connect() as conn:
        row = conn.execute("SELECT category FROM chat_messages WHERE id = ? AND person = ?", (message_id, person)).fetchone()
    return row[0] if row else None


# Coach conversations are kept this long (Dec 5), then deleted: messages, replies, ratings and notes.
CHAT_KEPT_DAYS = 90
_chat_pruned = [0.0]


def chat_prune(now: float | None = None, days: int = CHAT_KEPT_DAYS) -> int:
    """Delete Coach messages older than `days`, and threads left with none. Returns messages deleted."""
    cutoff = int((now if now is not None else time.time()) - days * 86400)
    with _connect() as conn:
        gone = conn.execute("DELETE FROM chat_messages WHERE created_at < ?", (cutoff,)).rowcount
        conn.execute("DELETE FROM chat_threads WHERE active = 0 AND NOT EXISTS "
                     "(SELECT 1 FROM chat_messages m WHERE m.thread_id = chat_threads.id)")
    return gone


def chat_prune_maybe(now: float | None = None, every: float = 3600) -> int:
    """chat_prune at most once an `every` seconds, from wherever a message is sent: no worker of its own."""
    at = now if now is not None else time.time()
    if at - _chat_pruned[0] < every:
        return 0
    _chat_pruned[0] = at
    return chat_prune(at)


def chat_category_counts(since: int, until: int | None = None) -> list[tuple[str, int]]:
    """How many questions in each category since a time, most first (people's messages, not replies)."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT COALESCE(category, 'unclassified'), COUNT(*) FROM chat_messages WHERE role = 'user' "
            "AND created_at >= ? AND created_at < ? GROUP BY 1 ORDER BY 2 DESC",
            (since, until if until is not None else 2**31)).fetchall()
    return [(r[0], r[1]) for r in rows]


def chat_thumbs_down(since: int) -> list[dict[str, Any]]:
    """Replies rated thumbs-down since a time, newest first, each with its question, reason and note."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT a.id, a.person, a.thread_id, a.created_at, a.rated_at, a.content_enc, a.reason, a.note_enc, "
            "a.category, a.lang, COALESCE(a.reply_to, (SELECT MAX(u.id) FROM chat_messages u WHERE u.thread_id = a.thread_id "
            "AND u.role = 'user' AND u.id < a.id)) AS qid FROM chat_messages a "
            "WHERE a.role = 'assistant' AND a.feedback = -1 AND COALESCE(a.rated_at, a.created_at) >= ? "
            "ORDER BY COALESCE(a.rated_at, a.created_at) DESC", (since,)).fetchall()
        out = []
        for r in rows:
            q = conn.execute("SELECT content_enc, category, lang FROM chat_messages WHERE id = ?", (r[10],)).fetchone() if r[10] else None
            out.append({"id": r[0], "person": r[1], "asked_at": r[3], "rated_at": r[4], "reply": _open(r[5]) or "",
                        "reason": r[6], "note": _open(r[7]) or "", "category": r[8] or (q[1] if q else None),
                        "lang": r[9] or (q[2] if q else None), "question": (_open(q[0]) if q else None) or ""})
    return out


def chat_questions(since: int, until: int | None = None) -> list[dict[str, Any]]:
    """Every question put to the Coach since a time, oldest first, each with the reply it got.

    For the owner's own review (coach_report --all): it opens people's words, so it is read where the
    key is and printed to a terminal, never sent anywhere.
    """
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, person, thread_id, created_at, content_enc, category, lang, starter FROM chat_messages "
            "WHERE role = 'user' AND created_at >= ? AND created_at < ? ORDER BY id",
            (since, until if until is not None else 2**31)).fetchall()
        out = []
        for r in rows:
            a = conn.execute(
                "SELECT content_enc, status, feedback, output_tokens, latency_ms FROM chat_messages "
                "WHERE role = 'assistant' AND thread_id = ? AND (reply_to = ? OR (reply_to IS NULL AND id > ?)) "
                "ORDER BY id LIMIT 1", (r[2], r[0], r[0])).fetchone()
            tools = [t[0] for t in conn.execute(
                "SELECT tool FROM chat_messages WHERE role = 'action' AND thread_id = ? AND id > ? AND tool IS NOT NULL "
                "AND id < COALESCE((SELECT MIN(id) FROM chat_messages WHERE role = 'user' AND thread_id = ? AND id > ?), 1e18) "
                "ORDER BY id", (r[2], r[0], r[2], r[0])).fetchall()]
            out.append({"id": r[0], "person": r[1], "thread": r[2], "asked_at": r[3], "question": _open(r[4]) or "",
                        "category": r[5], "lang": r[6], "starter": bool(r[7]),
                        "reply": (_open(a[0]) if a else None) or "", "status": a[1] if a else "no reply",
                        "feedback": a[2] if a else None, "output_tokens": a[3] if a else None,
                        "latency_ms": a[4] if a else None, "proposed": tools})
    return out


FEEDBACK_TYPES = ("app", "coach", "bug", "idea", "coach_reply")


def add_feedback(person: str, kind: str, text: str, *, contact_ok: bool = False, platform: str | None = None,
                 app_version: str | None = None, screen: str | None = None, message_id: int | None = None,
                 now: float | None = None) -> int:
    """Keep one piece of feedback and return its id. A thumbs-down reason (message_id) replaces the one
    already kept for that reply, so sending it again edits it."""
    blob = _cipher().encrypt(text.encode())
    at = int(now if now is not None else time.time())
    with _connect() as conn:
        if message_id is not None:
            row = conn.execute("SELECT id FROM feedback WHERE message_id = ?", (message_id,)).fetchone()
            if row:
                conn.execute("UPDATE feedback SET text_enc = ?, platform = ?, app_version = ?, emailed_at = NULL "
                             "WHERE id = ?", (blob, platform, app_version, row[0]))
                return row[0]
        return conn.execute(
            "INSERT INTO feedback (person, kind, text_enc, contact_ok, platform, app_version, screen, message_id, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (person, kind, blob, 1 if contact_ok else 0, platform, app_version, screen, message_id, at)).lastrowid


def feedback_sent_since(person: str, since: int) -> int:
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM feedback WHERE person = ? AND created_at >= ? AND message_id IS NULL",
                            (person, since)).fetchone()[0]


def get_feedback(feedback_id: int) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute("SELECT id, person, kind, text_enc, contact_ok, platform, app_version, screen, message_id, "
                           "created_at FROM feedback WHERE id = ?", (feedback_id,)).fetchone()
    if not row:
        return None
    try:
        text = _cipher().decrypt(row[3]).decode()
    except InvalidToken:
        text = ""
    return {"id": row[0], "person": row[1], "kind": row[2], "text": text, "contact_ok": bool(row[4]),
            "platform": row[5], "app_version": row[6], "screen": row[7], "message_id": row[8], "created_at": row[9]}


def mark_feedback_emailed(feedback_id: int, now: float | None = None) -> None:
    with _connect() as conn:
        conn.execute("UPDATE feedback SET emailed_at = ? WHERE id = ?", (int(now if now is not None else time.time()), feedback_id))


def forget_chat(*people: str | None) -> None:
    """Everything the chat pilot kept for someone, when they delete their account."""
    people_ = [p for p in people if p]
    if not people_:
        return
    marks = ",".join("?" * len(people_))
    with _connect() as conn:
        conn.execute(f"DELETE FROM chat_messages WHERE person IN ({marks})", people_)
        conn.execute(f"DELETE FROM chat_threads WHERE person IN ({marks})", people_)
        conn.execute(f"DELETE FROM feedback WHERE person IN ({marks})", people_)
        conn.execute(f"DELETE FROM coach_notes WHERE person IN ({marks})", people_)
        conn.execute(f"DELETE FROM run_feel WHERE person IN ({marks})", people_)
        conn.execute(f"DELETE FROM niggles WHERE person IN ({marks})", people_)


# -- how a run felt (Dec 18, run_feel.py) -------------------------------------------

def set_run_feel(person: str, activity_id: int, level: str, note: str | None) -> None:
    """Keep how one run felt, replacing what was kept for it before."""
    now = int(time.time())
    with _connect() as conn:
        conn.execute("INSERT INTO run_feel (person, activity_id, level, note_enc, created_at, updated_at) "
                     "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (person, activity_id) DO UPDATE SET level = excluded.level, "
                     "note_enc = excluded.note_enc, updated_at = excluded.updated_at",
                     (person, int(activity_id), level, _seal(note) if note else None, now, now))


def run_feels(person: str, activity_ids: Any) -> dict[int, dict[str, Any]]:
    """How these runs felt, by activity id: {level, note, updated_at}. A run with none is left out."""
    ids = [int(a) for a in activity_ids or [] if str(a).isdigit()][:50]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    with _connect() as conn:
        rows = conn.execute(f"SELECT activity_id, level, note_enc, updated_at FROM run_feel WHERE person = ? "
                            f"AND activity_id IN ({marks})", (person, *ids)).fetchall()
    return {int(r[0]): {"level": r[1], "note": _open(r[2]) if r[2] is not None else None, "updated_at": r[3]} for r in rows}


def delete_run_feel(person: str, activity_id: int) -> bool:
    with _connect() as conn:
        return conn.execute("DELETE FROM run_feel WHERE person = ? AND activity_id = ?",
                            (person, int(activity_id))).rowcount > 0


# -- what the coach knows (Dec 5, coach_memory.py) ---------------------------------

def coach_notes(person: str) -> list[dict[str, Any]]:
    """The person's lines, oldest first: {id, text, source, created_at, updated_at, kind}. A line the key can't open is left out."""
    with _connect() as conn:
        rows = conn.execute("SELECT id, text_enc, source, created_at, updated_at, kind FROM coach_notes WHERE person = ? "
                            "ORDER BY id", (person,)).fetchall()
    out = []
    for row in rows:
        text = _open(row[1])
        if text is not None:
            out.append({"id": row[0], "text": text, "source": row[2], "created_at": row[3], "updated_at": row[4],
                        "kind": row[5]})
    return out


def add_coach_note(person: str, text: str, source: str, cap: int, kind: str | None = None) -> int | None:
    """Keep one line and return its id, or None when the person already has `cap` lines. Counted and
    written in one transaction, so two writes at once can't pass the cap."""
    now = int(time.time())
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT COUNT(*) FROM coach_notes WHERE person = ?", (person,)).fetchone()[0] >= cap:
            return None
        return int(conn.execute("INSERT INTO coach_notes (person, text_enc, source, created_at, updated_at, kind) "
                                "VALUES (?, ?, ?, ?, ?, ?)", (person, _seal(text), source, now, now, kind)).lastrowid)


def change_coach_note(person: str, note_id: int, text: str, source: str, kind: str | None = None) -> bool:
    """One line's new words; its kind too when one is given, else it keeps its own."""
    with _connect() as conn:
        return conn.execute("UPDATE coach_notes SET text_enc = ?, source = ?, updated_at = ?, kind = COALESCE(?, kind) "
                            "WHERE id = ? AND person = ?",
                            (_seal(text), source, int(time.time()), kind, note_id, person)).rowcount > 0


def delete_coach_note(person: str, note_id: int) -> bool:
    """One line gone. A niggle it was linked to stays, without the link."""
    with _connect() as conn:
        conn.execute("UPDATE niggles SET note_id = NULL WHERE note_id = ? AND person = ?", (note_id, person))
        return conn.execute("DELETE FROM coach_notes WHERE id = ? AND person = ?", (note_id, person)).rowcount > 0


def clear_coach_notes(person: str) -> int:
    """Every line the person has (the app's Clear memory); how many went. Their niggles go too: until You lists them
    (BAR-158) this is the only place to have them forgotten."""
    with _connect() as conn:
        conn.execute("DELETE FROM niggles WHERE person = ?", (person,))
        return conn.execute("DELETE FROM coach_notes WHERE person = ?", (person,)).rowcount


# -- niggles (Dec 31, niggles.py) ----------------------------------------------------

_NIGGLE_SELECT = ("SELECT id, data_enc, note_id, source, consent_version, consent_at, checked_at, created_at, updated_at, "
                  "resolved_at FROM niggles ")
_NIGGLE_PLAIN = ("note_id", "source", "consent_version", "consent_at", "checked_at", "resolved_at")


def _niggle_row(row: tuple) -> dict[str, Any] | None:
    raw = _open(row[1])
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return None
    return {**data, "id": row[0], "note_id": row[2], "source": row[3], "consent_version": row[4], "consent_at": row[5],
            "checked_at": row[6], "created_at": row[7], "updated_at": row[8], "resolved_at": row[9]}


def niggles(person: str, resolved: bool = False) -> list[dict[str, Any]]:
    """The person's open niggles, oldest first; with `resolved`, the ones that have gone too. One the key can't open is left out."""
    with _connect() as conn:
        rows = conn.execute(_NIGGLE_SELECT + "WHERE person = ?" + ("" if resolved else " AND resolved_at IS NULL")
                            + " ORDER BY id", (person,)).fetchall()
    return [x for x in map(_niggle_row, rows) if x is not None]


def niggle(person: str, niggle_id: int) -> dict[str, Any] | None:
    """One niggle of this person's, open or not; None for anybody else's."""
    with _connect() as conn:
        row = conn.execute(_NIGGLE_SELECT + "WHERE id = ? AND person = ?", (niggle_id, person)).fetchone()
    return _niggle_row(row) if row else None


def add_niggle(person: str, data: dict[str, Any], *, note_id: int | None, source: str, consent_version: str,
               cap: int, now: float | None = None) -> int | None:
    """Keep one niggle and return its id, or None when the person has `cap` open already (counted in the same transaction)."""
    at = int(now if now is not None else time.time())
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT COUNT(*) FROM niggles WHERE person = ? AND resolved_at IS NULL", (person,)).fetchone()[0] >= cap:
            return None
        return int(conn.execute(
            "INSERT INTO niggles (person, data_enc, note_id, source, consent_version, consent_at, checked_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (person, _seal(data), note_id, source, consent_version, at, at, at, at)).lastrowid)


def change_niggle(person: str, niggle_id: int, data: dict[str, Any], now: float | None = None, **plain: Any) -> bool:
    """Lay `data` over what is kept for an open niggle, and set any plain columns. Read and written in one transaction, so
    two changes at once can't undo each other (a pain score from the app, a safety stop from a chat)."""
    at = int(now if now is not None else time.time())
    columns = {k: v for k, v in plain.items() if k in _NIGGLE_PLAIN}
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(_NIGGLE_SELECT + "WHERE id = ? AND person = ? AND resolved_at IS NULL", (niggle_id, person)).fetchone()
        kept = _niggle_row(row) if row else None
        if kept is None:
            return False
        held = {k: v for k, v in kept.items() if k not in (*_NIGGLE_PLAIN, "id", "created_at", "updated_at")}
        sets = "".join(f", {k} = ?" for k in columns)
        conn.execute(f"UPDATE niggles SET data_enc = ?, updated_at = ?{sets} WHERE id = ? AND person = ?",
                     (_seal({**held, **data}), at, *columns.values(), niggle_id, person))
    return True


def delete_niggle(person: str, niggle_id: int) -> bool:
    with _connect() as conn:
        return conn.execute("DELETE FROM niggles WHERE id = ? AND person = ?", (niggle_id, person)).rowcount > 0


# -- the native app (native.py) -------------------------------------------------

NATIVE_OPS_KEPT = 30 * 86400
NATIVE_PREFS_MAX = 16_000
# A claim with no result this old is a send that died with its process: it may be taken again.
NATIVE_CLAIM_STALE = 120


def save_native_plan(person: str, data: dict[str, Any]) -> None:
    """The person's onboarding plan, replacing any before it."""
    with _connect() as conn:
        conn.execute("INSERT INTO native_plans (person, data, created_at) VALUES (?, ?, ?) "
                     "ON CONFLICT(person) DO UPDATE SET data = excluded.data, created_at = excluded.created_at",
                     (person, json.dumps(data, separators=(",", ":")), int(time.time())))


def delete_native_plan(person: str) -> bool:
    """The person's onboarding plan forgotten (the app's Remove this plan). True when there was one."""
    with _connect() as conn:
        gone = conn.execute("DELETE FROM native_plans WHERE person = ?", (person,)).rowcount
    return bool(gone)


def native_plan(person: str) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute("SELECT data FROM native_plans WHERE person = ?", (person,)).fetchone()
    try:
        return json.loads(row[0]) if row else None
    except ValueError:
        return None


def native_op(person: str, op_id: str) -> dict[str, Any] | None:
    """A watch operation as recorded: its claim, and its result once it has one."""
    with _connect() as conn:
        row = conn.execute("SELECT kind, session_id, day, workout_id, schedule_id, claimed_at, accepted_at, result "
                           "FROM native_watch_ops WHERE person = ? AND op_id = ?", (person, op_id)).fetchone()
    if not row:
        return None
    try:
        result = json.loads(row[7]) if row[7] else None
    except ValueError:
        result = None
    return {"kind": row[0], "session_id": row[1], "day": row[2], "workout_id": row[3], "schedule_id": row[4],
            "claimed_at": row[5], "accepted_at": row[6], "result": result}


def claim_native_op(person: str, op_id: str, kind: str, session_id: str, day: str) -> bool:
    """Take a watch operation to carry out. False when another request has it, or it's done."""
    now = int(time.time())
    with _connect() as conn:
        conn.execute("DELETE FROM native_watch_ops WHERE claimed_at < ?", (now - NATIVE_OPS_KEPT,))
        if conn.execute("INSERT OR IGNORE INTO native_watch_ops (person, op_id, kind, session_id, day, claimed_at) "
                        "VALUES (?, ?, ?, ?, ?, ?)", (person, op_id, kind, session_id, day, now)).rowcount:
            return True
        # Left unfinished by a send that died: taken again, keeping a workout it already made.
        return conn.execute("UPDATE native_watch_ops SET claimed_at = ? WHERE person = ? AND op_id = ? "
                            "AND result IS NULL AND claimed_at < ?",
                            (now, person, op_id, now - NATIVE_CLAIM_STALE)).rowcount > 0


def native_op_made(person: str, op_id: str, workout_id: Any, schedule_id: Any = None) -> None:
    """A write done for an operation not finished yet, kept the moment Garmin takes it.

    A workout made: a retry schedules it rather than making another. Scheduled
    too: a retry leaves it where it is and carries on from the next step.
    """
    with _connect() as conn:
        conn.execute("UPDATE native_watch_ops SET workout_id = ?, schedule_id = COALESCE(?, schedule_id) "
                     "WHERE person = ? AND op_id = ?",
                     (int(workout_id), int(schedule_id) if schedule_id is not None else None, person, op_id))


def finish_native_op(person: str, op_id: str, result: dict[str, Any], *, accepted: bool,
                     workout_id: Any = None, schedule_id: Any = None) -> None:
    with _connect() as conn:
        conn.execute("UPDATE native_watch_ops SET result = ?, accepted_at = ?, "
                     "workout_id = COALESCE(?, workout_id), schedule_id = COALESCE(?, schedule_id) "
                     "WHERE person = ? AND op_id = ?",
                     (json.dumps(result), int(time.time()) if accepted else None,
                      int(workout_id) if workout_id is not None else None,
                      int(schedule_id) if schedule_id is not None else None, person, op_id))


def release_native_op(person: str, op_id: str) -> None:
    """A send that failed in a way worth retrying: the same id may try again straight away.

    Marked as a claim just gone stale, not as claimed at 0: the 30-day purge in
    claim_native_op would take a row claimed at 0, and with it the workout the
    first try already made, so the retry would make a second one.
    """
    stale = int(time.time()) - NATIVE_CLAIM_STALE - 1
    with _connect() as conn:
        conn.execute("UPDATE native_watch_ops SET claimed_at = ? WHERE person = ? AND op_id = ? AND result IS NULL",
                     (stale, person, op_id))


def native_ops_accepted(person: str, op_ids: list[str]) -> dict[str, int]:
    """op id -> when Garmin accepted it, for those of these ids it did."""
    ids = [i for i in op_ids if isinstance(i, str)][:200]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    with _connect() as conn:
        rows = conn.execute(f"SELECT op_id, accepted_at FROM native_watch_ops WHERE person = ? AND op_id IN ({marks}) "
                            "AND accepted_at IS NOT NULL", (person, *ids)).fetchall()
    return {r[0]: r[1] for r in rows}


def native_last_removed(person: str, session_id: str) -> dict[str, Any] | None:
    """The workout behind a Garmin session the app took off the calendar, for moving it back on."""
    with _connect() as conn:
        row = conn.execute("SELECT workout_id, schedule_id FROM native_watch_ops WHERE person = ? AND session_id = ? "
                           "AND kind = 'remove' AND workout_id IS NOT NULL AND accepted_at IS NOT NULL "
                           "ORDER BY accepted_at DESC LIMIT 1", (person, session_id)).fetchone()
    return {"workout_id": row[0], "schedule_id": row[1]} if row else None


def native_last_added(person: str, session_id: str) -> dict[str, Any] | None:
    """Where the app last put a Garmin session it moved: the schedule its latest add made.

    A move takes the session off its day and schedules its workout again on the new one, so
    Garmin gives it a new schedule id. The app may still name it by the old one (until it reads
    the plan again, or for Undo): this is how the old id finds the session it became."""
    with _connect() as conn:
        row = conn.execute("SELECT workout_id, schedule_id, day FROM native_watch_ops WHERE person = ? AND session_id = ? "
                           "AND kind = 'add' AND schedule_id IS NOT NULL AND accepted_at IS NOT NULL "
                           "ORDER BY accepted_at DESC, rowid DESC LIMIT 1", (person, session_id)).fetchone()
    return {"workout_id": row[0], "schedule_id": row[1], "day": row[2]} if row else None


def native_prefs(person: str) -> dict[str, Any]:
    with _connect() as conn:
        row = conn.execute("SELECT data FROM native_prefs WHERE person = ?", (person,)).fetchone()
    try:
        found = json.loads(row[0]) if row else {}
    except ValueError:
        found = {}
    return found if isinstance(found, dict) else {}


def save_native_prefs(person: str, data: dict[str, Any]) -> bool:
    """False, and nothing kept, when it's over the size cap."""
    text = json.dumps(data, separators=(",", ":"))
    if len(text) > NATIVE_PREFS_MAX:
        return False
    with _connect() as conn:
        conn.execute("INSERT INTO native_prefs (person, data, updated_at) VALUES (?, ?, ?) "
                     "ON CONFLICT(person) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at",
                     (person, text, int(time.time())))
    return True


def forget_native(*people: str | None) -> None:
    """Everything the native app kept for someone, and both apps' strength log, Goal confidence's notes and the plan history, when they delete their account."""
    people_ = [p for p in people if p]
    if not people_:
        return
    marks = ",".join("?" * len(people_))
    with _connect() as conn:
        for table in ("native_plans", "native_watch_ops", "native_prefs", "strength_log", "confidence_notes", "plan_history"):
            conn.execute(f"DELETE FROM {table} WHERE person IN ({marks})", people_)


def confidence_note(person: str, kind: str) -> str | None:
    with _connect() as conn:
        row = conn.execute("SELECT data_enc FROM confidence_notes WHERE person = ? AND kind = ?", (person, kind)).fetchone()
    return _open(row[0]) if row else None


def confidence_people(kind: str) -> list[str]:
    """Whose notes of one kind there are, for a report run by hand (confidence_feel.py)."""
    with _connect() as conn:
        return [r[0] for r in conn.execute("SELECT person FROM confidence_notes WHERE kind = ? ORDER BY updated_at", (kind,))]


def save_confidence_note(person: str, kind: str, data: str) -> None:
    with _connect() as conn:
        conn.execute("INSERT INTO confidence_notes (person, kind, data_enc, updated_at) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT(person, kind) DO UPDATE SET data_enc = excluded.data_enc, updated_at = excluded.updated_at",
                     (person, kind, _seal(data), int(time.time())))


def plan_history(person: str) -> str | None:
    with _connect() as conn:
        row = conn.execute("SELECT data_enc FROM plan_history WHERE person = ?", (person,)).fetchone()
    return _open(row[0]) if row else None


def save_plan_history(person: str, data: str) -> None:
    with _connect() as conn:
        conn.execute("INSERT INTO plan_history (person, data_enc, updated_at) VALUES (?, ?, ?) "
                     "ON CONFLICT(person) DO UPDATE SET data_enc = excluded.data_enc, updated_at = excluded.updated_at",
                     (person, _seal(data), int(time.time())))


def sync_strength(person: str, since: int, changes: list[tuple[str, int, str | None]], page: int, most: int) -> dict[str, Any]:
    """Keep these changes (id, at, JSON or None for a delete) and return what changed after `since`:
    {rev, more, workouts, deleted, refused}. The later change of a workout stays and a deleted one stays deleted.
    One that loses is answered with what is kept, however old, so the device that sent it catches up."""
    lost: list[str] = []
    refused: list[str] = []
    with _connect() as conn:
        if changes:
            # The write lock first: two devices at once must not take the same number.
            conn.execute("BEGIN IMMEDIATE")
            rev = conn.execute("SELECT COALESCE(MAX(rev), 0) FROM strength_log WHERE person = ?", (person,)).fetchone()[0]
            count = conn.execute("SELECT COUNT(*) FROM strength_log WHERE person = ?", (person,)).fetchone()[0]
            for wid, at, data in changes:
                kept = conn.execute("SELECT at, data_enc FROM strength_log WHERE person = ? AND id = ?", (person, wid)).fetchone()
                if kept is None:
                    if count >= most:
                        refused.append(wid)
                        continue
                    count += 1
                elif data is not None and (kept[1] is None or kept[0] >= at):
                    # The same change sent again is not a loss, but its answer is the same: what is kept.
                    lost.append(wid)
                    continue
                elif data is None and kept[1] is None:
                    continue
                rev += 1
                conn.execute("INSERT INTO strength_log (person, id, rev, at, data_enc) VALUES (?, ?, ?, ?, ?) "
                             "ON CONFLICT (person, id) DO UPDATE SET rev = excluded.rev, at = excluded.at, data_enc = excluded.data_enc",
                             (person, wid, rev, at, _seal(data)))
        rows = conn.execute("SELECT id, rev, at, data_enc FROM strength_log WHERE person = ? AND rev > ? ORDER BY rev LIMIT ?",
                            (person, int(since), page + 1)).fetchall()
        more, rows = len(rows) > page, rows[:page]
        seen = {r[0] for r in rows}
        behind = [conn.execute("SELECT id, rev, at, data_enc FROM strength_log WHERE person = ? AND id = ?", (person, wid)).fetchone()
                  for wid in dict.fromkeys(lost) if wid not in seen]
    workouts, deleted = [], []
    for wid, _rev, at, blob in rows + behind:
        text = _open(blob)
        if blob is None:
            deleted.append(wid)
        elif text is not None:
            workouts.append({"id": wid, "at": at, "workout": json.loads(text)})
    return {"rev": rows[-1][1] if rows else int(since), "more": more, "workouts": workouts, "deleted": deleted, "refused": refused}


# Dec 13: store calls from async code get threads of their own, at most
# STORE_THREADS at once, apart from anyio's default 40. Store calls waiting on
# a lock the worker holds then can't take every thread that /health/deep,
# Garmin's push handler and the rest of to_thread need.
STORE_THREADS = 24
_limiters: "weakref.WeakKeyDictionary[Any, Any]" = weakref.WeakKeyDictionary()


def _store_limiter() -> Any:
    """This event loop's limiter (a test can run several loops, one after another)."""
    import asyncio

    import anyio

    loop = asyncio.get_running_loop()
    limiter = _limiters.get(loop)
    if limiter is None:
        limiter = _limiters[loop] = anyio.CapacityLimiter(STORE_THREADS)
    return limiter


async def store_async(fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Any:
    """fn(*args, **kwargs) on a worker thread, for a store call made from async code (Dec 13).

    A store call waits on SQLite: for a lock the worker process holds (up to
    the busy wait), or on the disk. On the event loop that wait stopped every
    request, /health included (13 Dec freezes at 10:30, 12:43 and 19:11).
    """
    import anyio

    return await anyio.to_thread.run_sync(functools.partial(fn, *args, **kwargs), limiter=_store_limiter())


# --------------------------------------------------------------------------
# Writes that find the database locked (Dec 13)
# --------------------------------------------------------------------------
#
# In the web process a store call waits GARMIN_MCP_WEB_BUSY_MS (5 s) for a
# lock, not 30 s. A write that still finds the database locked then (the
# worker in a long write) is tried again, up to LOCKED_TRIES times in all, so
# a token issued, a Garmin session renewed or a counter bumped isn't lost or
# turned into a 500 by a worker job that runs a few seconds long. A try that
# fails rolls its transaction back, so trying again is the same as trying the
# first time; a function that had already committed part of its work (two
# transactions, one done) is not tried again. Never on the event loop's own
# thread: a store call there waits one busy wait at most, then raises. The
# worker, and the inline mode, wait their 30 s once, as before. The auth
# middleware calls the function underneath (`fn.__wrapped__`) once, and
# answers 503 instead.
LOCKED_TRIES = 3
_tries = threading.local()

from asyncio import events as asyncio_events  # noqa: E402 - _get_running_loop: is this the event loop's thread?

_log = __import__("logging").getLogger(__name__)


def is_locked(exc: BaseException) -> bool:
    return isinstance(exc, sqlite3.OperationalError) and ("locked" in str(exc) or "busy" in str(exc))


def _retry_locked(fn: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(fn)
    def tried(*args: Any, **kwargs: Any) -> Any:
        if (getattr(_tries, "inside", False) or _busy_ms >= BUSY_WAIT * 1000
                or asyncio_events._get_running_loop() is not None):
            # An outer call does the retrying; or the worker's 30 s wait, once; or this is
            # the event loop's own thread, which must not wait more than one busy wait.
            return fn(*args, **kwargs)
        _tries.inside = True
        try:
            for attempt in range(1, LOCKED_TRIES + 1):
                committed = getattr(_commits, "n", 0)
                try:
                    return fn(*args, **kwargs)
                except sqlite3.OperationalError as exc:
                    # Never again once part of the work is committed: running it a second
                    # time would do that part twice (a second account, say).
                    if not is_locked(exc) or attempt == LOCKED_TRIES or getattr(_commits, "n", 0) != committed:
                        raise
                    _log.warning("store.%s found the database locked (try %d of %d); trying again",
                                 fn.__name__, attempt, LOCKED_TRIES)
        finally:
            _tries.inside = False
        raise AssertionError("unreachable")  # pragma: no cover

    return tried


def _wrap_store_calls() -> None:
    import inspect

    plain = {"store_async", "init_db", "open_connection", "add_schema", "clear_token_cache", "flush_token_uses",
             "token_hash", "email_fingerprint", "new_user_token", "unsubscribe_signature", "history_signature",
             "pair_code_clean", "is_locked"}
    for name, fn in list(globals().items()):
        if (name.startswith("_") or name in plain or not inspect.isfunction(fn) or fn.__module__ != __name__
                or inspect.iscoroutinefunction(fn) or inspect.isgeneratorfunction(fn)):
            continue
        globals()[name] = _retry_locked(fn)


_wrap_store_calls()
