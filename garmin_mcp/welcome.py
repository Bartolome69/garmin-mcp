"""The welcome series (Dec 3): four short emails from Bart that nudge a new person to a first
workout on their watch, a plan, and back, aimed at week-4 retention.

Plain functions, no I/O: when each email is due, who it is for, and what it says. hosted.py
runs the job; the store keeps who has had what (welcome_emails).

    welcome   about 15 minutes after connecting. One job: a first workout on the watch.
    nudge     a day after, only if nothing has been sent to the watch yet.
    day7      a week after, only if the connector has been used but there is no plan yet.
    day21     three weeks after, only if the connector hasn't been used for a week.

Each goes at most once. The first three stop 14 days after connecting; each also has a window,
so a late first run of the job (the flag turned on days after the deploy) never sends a
"15 minutes after connecting" email to someone who connected last week.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Callable

MINUTE, HOUR, DAY = 60, 3600, 86400

# The prompt each email suggests pasting into the AI app the person connected Daash to.
PROMPT = "Plan my next 3 runs and send them to my Garmin"
PLAN_PROMPT = "Build me a training plan for my goal race and send it to my Garmin"
WEEK_PROMPT = "Set up my next week of training and send it to my Garmin"

APP_URL = "https://daash.run/app"
SIGNED = "Bart"
# These stop by themselves, and say so; the unsubscribe link stops them sooner.
FOOTER = "These emails stop on their own after a couple of weeks."
NOT_GARMIN = "Daash is an independent app, not made or endorsed by Garmin."


@dataclass(frozen=True)
class Person:
    """What the conditions read, all from Daash's own database."""
    connected_at: float
    last_used_at: float | None  # None: the connector has never been used
    sent_to_watch: bool
    has_plan: bool


def _used_since(p: Person, now: float, seconds: float) -> bool:
    return p.last_used_at is not None and now - p.last_used_at < seconds


@dataclass(frozen=True)
class Email:
    key: str
    after: float          # earliest, seconds after connecting
    before: float         # latest: past this the moment has gone and it is not sent
    when: Callable[[Person, float], bool]
    why: str              # the condition in words, for the dry run


SERIES: tuple[Email, ...] = (
    Email("welcome", 15 * MINUTE, 6 * HOUR,
          lambda p, now: not p.sent_to_watch,
          "connected 15 min ago or more, and no workout on the watch yet"),
    Email("nudge", 24 * HOUR, 48 * HOUR,
          lambda p, now: not p.sent_to_watch,
          "connected a day ago, still no workout on the watch"),
    Email("day7", 7 * DAY, 14 * DAY,
          lambda p, now: p.last_used_at is not None and not p.has_plan,
          "connected a week ago, has used the connector, no plan yet"),
    Email("day21", 21 * DAY, 28 * DAY,
          lambda p, now: not _used_since(p, now, 7 * DAY),
          "connected three weeks ago, connector not used for 7 days or more"),
)
KEYS = tuple(e.key for e in SERIES)
BY_KEY = {e.key: e for e in SERIES}


def due(key: str, person: Person, now: float) -> bool:
    """Whether this email is for this person right now, by its window and its condition.
    (Not whether it has been sent already, or whether they unsubscribed: the store answers those.)"""
    email = BY_KEY[key]
    age = now - person.connected_at
    return email.after <= age <= email.before and email.when(person, now)


def _app(app: str | None) -> str:
    return app if app in ("Claude", "ChatGPT") else "the AI you connected Daash to"


def compose(key: str, app: str | None, unsubscribe: str, app_link: str | None = None) -> tuple[str, str, str]:
    """(subject, plain text, html) for one email of the series.

    `app` is the AI app they connected (Claude or ChatGPT), when known. `app_link` is the link to
    the Daash app for the nudge's fallback; it defaults to the plain address.
    """
    where = _app(app)
    link = app_link or APP_URL
    prompt = PROMPT
    if key == "welcome":
        subject = "Your first workout on your watch"
        lines = ["Hi,",
                 "Daash is connected. The one thing worth doing first is getting a workout onto your watch.",
                 f"Paste this into {where}:",
                 f"    {prompt}",
                 "It takes about two minutes. The runs show up on your watch the next time it syncs.",
                 "If anything's confusing, just reply to this email. It comes straight to me."]
    elif key == "nudge":
        subject = "Nothing's on your watch yet"
        lines = ["Hi,",
                 "Daash is connected, but you haven't sent a workout to your watch yet. That's the one step left, "
                 "and it takes 2 minutes.",
                 f"Paste this into {where}:",
                 f"    {prompt}",
                 f"Prefer tapping to typing? Open the Daash app instead: {link}",
                 "Reply if something's in the way."]
    elif key == "day7":
        subject = "Got a goal race?"
        prompt = PLAN_PROMPT
        lines = ["Hi,",
                 "You've been using Daash for a week, but there's no plan on your watch yet. "
                 "If you have a goal race, ask for a plan that builds towards it.",
                 f"Paste this into {where}:",
                 f"    {prompt}",
                 "Tell it the race, the date and the time you're aiming for, and it lays out the weeks.",
                 "Reply if you get stuck."]
    elif key == "day21":
        subject = "Want me to set up next week?"
        prompt = WEEK_PROMPT
        lines = ["Hi,",
                 "Want me to set up next week?",
                 f"Paste this into {where}:",
                 f"    {prompt}"]
    else:
        raise KeyError(key)
    lines.append(SIGNED)

    foot = f"{FOOTER} Stop them now: {unsubscribe}\n{NOT_GARMIN}"
    text = "\n\n".join(lines[:-1]) + f"\n\n{lines[-1]}\n\n—\nDaash\n{foot}\n"

    e = html.escape
    body = ""
    for line in lines:
        if line.startswith("    "):
            body += ("<p style=\"margin:0 0 16px;padding:10px 12px;background:#fff;border-left:3px solid #E0312A;"
                     f"font-family:ui-monospace,Menlo,Consolas,monospace;font-size:15px\">{e(line.strip())}</p>")
        elif link in line and key == "nudge":
            before, _sep, _after = line.partition(link)
            body += f"<p style=\"margin:0 0 16px\">{e(before)}<a href=\"{e(link)}\" style=\"color:#E0312A\">{e(link)}</a></p>"
        else:
            body += f"<p style=\"margin:0 0 16px\">{e(line)}</p>"
    page = (
        "<!doctype html><html><body style=\"margin:0;background:#F7F8FA\">"
        "<div style=\"max-width:520px;margin:0 auto;padding:28px 20px;font:16px/1.55 -apple-system,'Segoe UI',"
        "Helvetica,Arial,sans-serif;color:#161B26\">"
        f"{body}"
        "<p style=\"margin:28px 0 0;font-size:13px;color:#5B6270\">"
        f"{e(FOOTER)} <a href=\"{e(unsubscribe)}\" style=\"color:#5B6270\">Stop them now</a>.<br>{e(NOT_GARMIN)}</p>"
        "</div></body></html>"
    )
    return subject, text, page
