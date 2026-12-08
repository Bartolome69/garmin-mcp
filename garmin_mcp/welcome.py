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

# The Korean series (Dec 4): the same four emails, polite 해요체, km and min/km. The prompts are in
# Korean too, so the AI app answers in Korean and writes the workout names in Korean.
KO_PROMPT = "내 다음 러닝 3개를 계획해서 Garmin으로 보내줘"
KO_PLAN_PROMPT = "내 목표 레이스에 맞춰 훈련 계획을 만들어서 Garmin으로 보내줘"
KO_WEEK_PROMPT = "다음 주 훈련을 짜서 Garmin으로 보내줘"
KO_FOOTER = "이 이메일은 2주쯤 지나면 저절로 멈춰요."
KO_NOT_GARMIN = "Daash는 독립적으로 만든 앱이며, Garmin이 만들거나 보증한 서비스가 아니에요."
KO_STOP = "지금 수신 중단"
KO_WHERE = "연결해 둔 AI 앱"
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


def _ko_lines(key: str, where: str, link: str) -> tuple[str, str, list[str]]:
    """(subject, prompt, lines) of one email in Korean. Same lines, in the same places, as the English."""
    if key == "welcome":
        return ("첫 워크아웃을 워치로 보내 보세요", KO_PROMPT,
                ["안녕하세요,",
                 "Daash가 연결됐어요. 가장 먼저 해 볼 일은 워크아웃 하나를 워치로 보내는 거예요.",
                 f"{where}에 이렇게 붙여넣어 보세요:",
                 "    {prompt}",
                 "2분쯤 걸려요. 워치가 다음에 동기화되면 러닝이 나타나요.",
                 "헷갈리는 게 있으면 이 이메일에 그냥 답장해 주세요. 저에게 바로 와요."])
    if key == "nudge":
        return ("아직 워치에 워크아웃이 없어요", KO_PROMPT,
                ["안녕하세요,",
                 "Daash는 연결됐지만 아직 워치로 보낸 워크아웃이 없어요. 남은 단계는 이것 하나고, 2분이면 돼요.",
                 f"{where}에 이렇게 붙여넣어 보세요:",
                 "    {prompt}",
                 f"입력보다 터치가 편하신가요? 대신 Daash 앱을 열어 보세요: {link}",
                 "막히는 부분이 있으면 답장해 주세요."])
    if key == "day7":
        return ("목표 레이스가 있나요?", KO_PLAN_PROMPT,
                ["안녕하세요,",
                 "Daash를 쓰신 지 일주일이 됐는데, 아직 워치에 훈련 계획이 없어요. "
                 "목표 레이스가 있다면 그 레이스를 향해 쌓아 가는 계획을 요청해 보세요.",
                 f"{where}에 이렇게 붙여넣어 보세요:",
                 "    {prompt}",
                 "레이스, 날짜, 목표 기록을 알려 주면 주별로 계획을 짜 줘요.",
                 "막히면 답장해 주세요."])
    if key == "day21":
        return ("다음 주 훈련, 제가 짜 드릴까요?", KO_WEEK_PROMPT,
                ["안녕하세요,",
                 "다음 주 훈련, 제가 짜 드릴까요?",
                 f"{where}에 이렇게 붙여넣어 보세요:",
                 "    {prompt}"])
    raise KeyError(key)


def compose(key: str, app: str | None, unsubscribe: str, app_link: str | None = None,
            lang: str = "en") -> tuple[str, str, str]:
    """(subject, plain text, html) for one email of the series.

    `app` is the AI app they connected (Claude or ChatGPT), when known. `app_link` is the link to
    the Daash app for the nudge's fallback; it defaults to the plain address.
    """
    where = _app(app)
    link = app_link or APP_URL
    prompt = PROMPT
    ko = lang == "ko"
    if ko:
        where = app if app in ("Claude", "ChatGPT") else KO_WHERE
        subject, prompt, template = _ko_lines(key, where, link)
        lines = [line.replace("{prompt}", prompt) for line in template]
    elif key == "welcome":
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

    footer, not_garmin, stop = (KO_FOOTER, KO_NOT_GARMIN, KO_STOP) if ko else (FOOTER, NOT_GARMIN, "Stop them now")
    foot = f"{footer} {stop}: {unsubscribe}\n{not_garmin}"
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
        "<!doctype html><html lang=\"" + ("ko" if ko else "en") + "\"><body style=\"margin:0;background:#F7F8FA\">"
        "<div style=\"max-width:520px;margin:0 auto;padding:28px 20px;font:16px/1.55 -apple-system,'Segoe UI',"
        "Helvetica,Arial,sans-serif;color:#161B26\">"
        f"{body}"
        "<p style=\"margin:28px 0 0;font-size:13px;color:#5B6270\">"
        f"{e(footer)} <a href=\"{e(unsubscribe)}\" style=\"color:#5B6270\">{e(stop)}</a>.<br>{e(not_garmin)}</p>"
        "</div></body></html>"
    )
    return subject, text, page
