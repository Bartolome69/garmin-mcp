"""The welcome series (BAR-69, Dec 13): four short emails from Bart in a new person's first two
weeks, in place of the Monday plan email. One thing to do in each.

Plain functions, no I/O: when each email is due, who it is for, and what it says. hosted.py
runs the job; the store keeps who has had what (welcome_emails), so nothing goes twice.

    step 1  d0_open     on sign-up: welcome, and an Open Daash button that signs them in.
    step 2  d1_watch    a day in: send a first workout to the watch. Skipped if they already have.
    step 3  d3_prompts  three days in: three prompts that work well in ChatGPT or Claude.
    step 4  d7_plan     a week in: set up a race plan, or ask Coach. Skipped if they have a plan.

Each step has a window: past it the moment has gone and that step is not sent, so a job that
was down for a day never sends two emails at once or a "welcome" a week late. The Dec 3 series
(welcome, nudge, day7, day21) is replaced by this one; its rows in welcome_emails stay, unread.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Callable

MINUTE, HOUR, DAY = 60, 3600, 86400

SIGNED = "Bart"
# No two steps closer than this for one person, whatever the windows say.
MIN_GAP = 12 * HOUR
# Where someone without Claude or ChatGPT connected learns how (step 3).
CONNECT_URL = "https://daash.run"

# The AI apps Daash connects to, named in the emails as whichever one the person used last
# (Dec 14, Bart on #130: "use the correct LLM they've connected").
ASSISTANTS = ("Claude", "ChatGPT", "Gemini", "Grok")
# Step 2's short one-liners, each one a workout on the watch (Dec 14: a few to pick from, not one).
WATCH_PROMPTS = (
    "Send a 30-minute easy run to my watch for tomorrow",
    "Plan my next 3 runs and send them to my Garmin",
    "Put a 6 x 400 m interval session on my watch for Thursday",
)
# Step 3's three. Each maps to what Daash does best: the week, workouts to the watch, one run.
PROMPTS = (
    "How did my running go this week, and what should I change next week?",
    "Plan my next 3 runs around how recovered I am, and send them to my Garmin",
    "Look at my last long run. Was my pacing right?",
)

# Korean (polite 해요체), as the Dec 4 series had: the prompts are Korean too, so the AI app
# answers in Korean and names the workouts in Korean.
KO_WATCH_PROMPTS = (
    "내일 30분 이지런을 워치로 보내줘",
    "내 다음 러닝 3개를 계획해서 Garmin으로 보내줘",
    "목요일에 400m x 6 인터벌 세션을 워치에 넣어줘",
)
KO_PROMPTS = (
    "이번 주 러닝은 어땠는지, 다음 주엔 뭘 바꾸면 좋을지 알려줘",
    "내 회복 상태에 맞춰 다음 러닝 3개를 계획해서 Garmin으로 보내줘",
    "내 마지막 장거리 러닝을 봐줘. 페이스 조절이 괜찮았어?",
)
KO_FOOTER = "이 이메일은 2주쯤 지나면 저절로 멈춰요."
KO_NOT_GARMIN = "Daash는 독립적으로 만든 앱이며, Garmin이 만들거나 보증한 서비스가 아니에요."
KO_STOP = "지금 수신 중단"
KO_WHERE = "연결해 둔 AI 앱"
FOOTER = "These emails stop on their own after a couple of weeks."
NOT_GARMIN = "Daash is an independent app, not made or endorsed by Garmin."
STOP = "Stop them now"


@dataclass(frozen=True)
class Person:
    """What the skip rules read, all from Daash's own database."""
    connected_at: float
    sent_to_watch: bool
    has_plan: bool


@dataclass(frozen=True)
class Email:
    key: str
    step: int             # 1-4: the only thing about an email that goes to PostHog
    after: float          # earliest, seconds after connecting
    before: float         # latest: past this the moment has gone and it is not sent
    when: Callable[[Person], bool]
    why: str              # the rule in words, for the dry run and the PR


SERIES: tuple[Email, ...] = (
    Email("d0_open", 1, 0, 1 * DAY, lambda p: True,
          "on sign-up (within a day)"),
    Email("d1_watch", 2, 1 * DAY, 3 * DAY, lambda p: not p.sent_to_watch,
          "a day in, and no workout sent to the watch yet"),
    Email("d3_prompts", 3, 3 * DAY, 7 * DAY, lambda p: True,
          "three days in"),
    Email("d7_plan", 4, 7 * DAY, 14 * DAY, lambda p: not p.has_plan,
          "a week in, and no plan yet"),
)
KEYS = tuple(e.key for e in SERIES)
BY_KEY = {e.key: e for e in SERIES}
# The series is over this long after someone first connects; the Monday email waits until then.
QUIET_DAYS = 14

# Which link each email's button carries, by the app screen it opens. A link's `link=` name
# says which email it came from, with no digits (the app reads [a-z_] only).
LINK_NAMES = {"d0_open": "open", "d1_watch": "watch", "d7_plan": "plan"}
ROUTES = {"d0_open": "today", "d1_watch": "plan", "d7_plan": "build"}


def due(key: str, person: Person, now: float) -> bool:
    """Whether this email is for this person right now, by its window and its skip rule.
    (Not whether it has been sent already, or whether they unsubscribed: the store answers those.)"""
    email = BY_KEY[key]
    age = now - person.connected_at
    return email.after <= age < email.before and email.when(person)


def needs_link(key: str, app: str | None) -> bool:
    """Whether this email carries a sign-in link: the first and last always; the second only for
    someone with no AI app to paste a prompt into, who sends a workout from the app instead."""
    if key == "d1_watch":
        return app not in ASSISTANTS
    return key in ROUTES


def _lines(key: str, app: str | None, ko: bool) -> tuple[str, list[str], str | None]:
    """(subject, lines, button label or None). A line starting with four spaces is a prompt to paste."""
    known = app in ASSISTANTS
    if ko:
        where = app if known else KO_WHERE
        hi, bye = "안녕하세요,", f"{SIGNED} 드림"
        if key == "d0_open":
            return ("Daash에 오신 걸 환영해요",
                    [hi, "저는 Daash를 만든 Bart예요. 함께해 주셔서 고마워요. Garmin이 연결됐고, 훈련을 바로 볼 수 있어요.",
                     "[button]", "버튼을 누르면 바로 로그인돼요. 24시간 안에 한 번 쓸 수 있어요.",
                     "의견이 있으면 좋은 점이든 아쉬운 점이든 이 이메일에 그냥 답장해 주세요. 저에게 바로 오고, "
                     "모두에게 잘 맞는 앱을 만드는 데 큰 도움이 돼요.", bye], "Daash 열기")
        if key == "d1_watch" and known:
            return ("워치로 워크아웃을 보내 보세요",
                    [hi, "Daash로 가장 먼저 해 볼 일은 워크아웃 하나를 워치로 보내는 거예요. 2분쯤 걸려요.",
                     f"{where}에 이 중 하나를 붙여넣어 보세요:", *(f"    {p}" for p in KO_WATCH_PROMPTS),
                     "워치가 다음에 동기화되면 러닝이 나타나요.", bye], None)
        if key == "d1_watch":
            return ("워치로 워크아웃을 보내 보세요",
                    [hi, "Daash로 가장 먼저 해 볼 일은 워크아웃 하나를 워치로 보내는 거예요. 2분쯤 걸려요.",
                     "Plan에서 New workout을 누르고, 세션을 고른 다음 Send to watch를 누르세요.",
                     "[button]", bye], "내 계획 열기")
        if key == "d3_prompts":
            lines = [hi, (f"Daash를 연결한 {app}에서" if known else "Daash를 연결한 ChatGPT나 Claude에서")
                     + " 특히 잘 되는 질문 세 가지예요. 이번 주에 하나 해 보세요:",
                     *(f"    {p}" for p in KO_PROMPTS)]
            if not known:
                lines.append(f"아직 ChatGPT나 Claude에 Daash를 연결하지 않으셨나요? 1분이면 돼요: {CONNECT_URL}")
            return "Daash에게 물어보기 좋은 세 가지", lines + [bye], None
        if key == "d7_plan":
            return ("다가오는 레이스가 있나요?",
                    [hi, "Daash를 쓰신 지 일주일이 됐어요. 예정된 레이스가 있다면 그 레이스에 맞춘 계획을 Daash가 짜 드려요. "
                     "앱의 Coach에게 같이 짜 달라고 해도 돼요.", "[button]", bye], "내 계획 만들기")
        raise KeyError(key)
    hi, bye = "Kia ora,", f"Cheers,\n{SIGNED}"
    if key == "d0_open":
        return ("Welcome to Daash",
                [hi, "I'm Bart, and I built Daash. Thanks for joining. Your Garmin's connected and your training "
                     "is ready to look at.",
                 "[button]", "The button signs you straight in. It works once, any time in the next 24 hours.",
                 "If you've got any feedback, good or bad, just reply to this email. It comes straight to me, "
                 "and it helps me build something that works for everyone.", bye],
                "Open Daash")
    if key == "d1_watch" and known:
        return ("Get a workout on your watch",
                [hi, "The best first thing to do with Daash is get a workout onto your watch. It takes about two minutes.",
                 f"Paste one of these into {app}:", *(f"    {p}" for p in WATCH_PROMPTS),
                 "Workouts show up on your watch next time it syncs.", bye], None)
    if key == "d1_watch":
        return ("Get a workout on your watch",
                [hi, "The best first thing to do with Daash is get a workout onto your watch. It takes about two minutes.",
                 "On Plan, tap New workout, pick your session and hit Send to watch.", "[button]", bye],
                "Open my plan")
    if key == "d3_prompts":
        lines = [hi, f"Here are three questions that work really well in {app if known else 'ChatGPT or Claude'} "
                     "with Daash connected. Give one a go this week:", *(f"    {p}" for p in PROMPTS)]
        if not known:
            lines.append(f"Haven't connected Daash to ChatGPT or Claude yet? It takes a minute: {CONNECT_URL}")
        return "Three things to ask Daash", lines + [bye], None
    if key == "d7_plan":
        return ("Got a race coming up?",
                [hi, "You've had Daash for a week now. If there's a race on the calendar, let Daash build you a plan "
                     "for it, or ask Coach in the app to set one up with you.", "[button]", bye],
                "Build my plan")
    raise KeyError(key)


def compose(key: str, app: str | None, unsubscribe: str, link: str | None = None,
            lang: str = "en") -> tuple[str, str, str]:
    """(subject, plain text, html) for one email of the series.

    `app` is the AI app they connected (Claude or ChatGPT), when known. `link` is the button's
    single-use sign-in link, for the emails that have one (needs_link); without it the button
    is left out rather than pointing nowhere.
    """
    ko = lang == "ko"
    subject, lines, label = _lines(key, app, ko)
    if not (label and link):
        lines = [line for line in lines if line != "[button]"]

    footer, not_garmin, stop = (KO_FOOTER, KO_NOT_GARMIN, KO_STOP) if ko else (FOOTER, NOT_GARMIN, STOP)
    text_lines = [f"{label}: {link}" if line == "[button]" else line for line in lines]
    text = "\n\n".join(text_lines) + f"\n\n—\nDaash\n{footer} {stop}: {unsubscribe}\n{not_garmin}\n"

    e = html.escape
    body = ""
    for line in lines:
        if line == "[button]":
            body += (f"<p style=\"margin:4px 0 20px\"><a href=\"{e(link or '')}\" style=\"display:inline-block;"
                     "padding:12px 22px;background:#E0312A;color:#fff;border-radius:999px;text-decoration:none;"
                     f"font-weight:600\">{e(label or '')}</a></p>")
        elif line.startswith("    "):
            body += ("<p style=\"margin:0 0 12px;padding:10px 12px;background:#fff;border-left:3px solid #E0312A;"
                     f"font-family:ui-monospace,Menlo,Consolas,monospace;font-size:15px\">{e(line.strip())}</p>")
        elif CONNECT_URL in line:
            before, _sep, after = line.partition(CONNECT_URL)
            body += (f"<p style=\"margin:0 0 16px\">{e(before)}<a href=\"{e(CONNECT_URL)}\" style=\"color:#E0312A\">"
                     f"{e(CONNECT_URL)}</a>{e(after)}</p>")
        else:
            body += f"<p style=\"margin:0 0 16px\">{e(line).replace(chr(10), '<br>')}</p>"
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


def fresh_link_email(link: str, lang: str = "en") -> tuple[str, str, str]:
    """(subject, text, html) for a fresh sign-in link someone asked for from a spent or expired one.
    Not part of the series: they asked for it, so it has no unsubscribe line."""
    e = html.escape
    if lang == "ko":
        subject, hi = "새 Daash 링크예요", "안녕하세요,"
        said, label, note = "요청하신 새 링크예요.", "Daash 열기", "24시간 안에 한 번 쓸 수 있어요. 요청하지 않으셨다면 이 이메일은 무시하셔도 돼요."
        bye = f"{SIGNED} 드림"
    else:
        subject, hi = "Your fresh Daash link", "Kia ora,"
        said, label = "Here's the fresh link you asked for.", "Open Daash"
        note = "It works once, any time in the next 24 hours. If you didn't ask for it, you can ignore this email."
        bye = f"Cheers,\n{SIGNED}"
    text = f"{hi}\n\n{said}\n\n{label}: {link}\n\n{note}\n\n{bye}\n"
    page = (
        "<!doctype html><html><body style=\"margin:0;background:#F7F8FA\"><div style=\"max-width:520px;margin:0 auto;"
        "padding:28px 20px;font:16px/1.55 -apple-system,'Segoe UI',Helvetica,Arial,sans-serif;color:#161B26\">"
        f"<p style=\"margin:0 0 16px\">{e(hi)}</p><p style=\"margin:0 0 16px\">{e(said)}</p>"
        f"<p style=\"margin:4px 0 20px\"><a href=\"{e(link)}\" style=\"display:inline-block;padding:12px 22px;"
        f"background:#E0312A;color:#fff;border-radius:999px;text-decoration:none;font-weight:600\">{e(label)}</a></p>"
        f"<p style=\"margin:0 0 16px\">{e(note)}</p><p style=\"margin:0\">{e(bye).replace(chr(10), '<br>')}</p>"
        "</div></body></html>"
    )
    return subject, text, page
