"""The welcome series (BAR-69, Dec 13): four short emails from Bart in a new person's first two
weeks, in place of the Monday plan email. One thing to do in each.

Plain functions, no I/O: when each email is due, who it is for, and what it says. hosted.py
runs the job; the store keeps who has had what (welcome_emails), so nothing goes twice.

    step 1  d0_open     on sign-up: a note from Bart, and a button into the Daash app.
    step 2  d1_watch    a day in: send a first workout to the watch. Skipped if they already have.
    step 3  d3_prompts  three days in: three prompts for the AI app they connected.
    step 4  d7_plan     a week in: set up a race plan, or ask Coach. Skipped if they have a plan.

Every email has one button, it signs them in, and it always opens the Daash app (never the AI
app); the copy says how the two fit: plan and ask in the AI app, see and adjust the week and send
to the watch in the Daash app, one plan on the Garmin calendar. Each has a hidden preheader.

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

# Which link each email's button carries, by the app screen it opens. Every email has one button,
# and it always opens the Daash app (Dec 14). A link's `link=` name says which email it came from,
# with no digits (the app reads [a-z_] only).
LINK_NAMES = {"d0_open": "open", "d1_watch": "watch", "d3_prompts": "prompts", "d7_plan": "plan"}
ROUTES = {"d0_open": "today", "d1_watch": "plan", "d3_prompts": "today", "d7_plan": "build"}


def due(key: str, person: Person, now: float) -> bool:
    """Whether this email is for this person right now, by its window and its skip rule.
    (Not whether it has been sent already, or whether they unsubscribed: the store answers those.)"""
    email = BY_KEY[key]
    age = now - person.connected_at
    return email.after <= age < email.before and email.when(person)


def needs_link(key: str, app: str | None = None) -> bool:
    """Whether this email carries a sign-in link into the Daash app: every one of them does (Dec 14)."""
    return key in ROUTES


def _lines(key: str, app: str | None, ko: bool) -> tuple[str, str, list[str], str]:
    """(subject, preheader, lines, button label). A line starting with four spaces is a prompt to
    paste; "[button]" is where the one button goes. Every button says it opens the Daash app."""
    known = app in ASSISTANTS
    if ko:
        hi, bye = "안녕하세요,", f"{SIGNED} 드림"
        named = app if known else "Claude나 ChatGPT"
        if key == "d0_open":
            return ("Daash에 오신 걸 환영해요", "Daash를 만든 Bart가 보내는 짧은 인사예요.",
                    [hi, "저는 Bart예요. Daash를 혼자 만들었어요. 함께해 주셔서 정말 고마워요.",
                     "훈련을 보기 가장 쉬운 곳은 Daash 앱이에요. 아래를 누르면 바로 로그인돼요. "
                     "링크는 24시간 안에 한 번 쓸 수 있어요.",
                     "[button]",
                     "원하시면 Daash 앱을 홈 화면에 추가해 두세요. 한 번만 누르면 열려요.",
                     "좋은 점이든 아쉬운 점이든 의견이 있으면 이 이메일에 답장해 주세요. 저에게 바로 오고, 하나도 빠짐없이 읽어요.",
                     bye], "Daash 앱 열기")
        if key == "d1_watch" and known:
            return ("워치로 워크아웃을 보내 보세요", f"{app}에 붙여넣을 짧은 프롬프트 세 가지예요.",
                    [hi, "처음 해 보기 좋은 건 워크아웃 하나를 워치로 보내는 거예요. 몇 분이면 돼요.",
                     f"{app}에 이 중 하나를 붙여넣어 보세요:", *(f"    {p}" for p in KO_WATCH_PROMPTS),
                     "워치가 다음에 동기화되면 워크아웃이 나타나요. Daash 앱에서 직접 만들 수도 있어요: Plan에서 New workout을 누르세요.",
                     f"계획과 질문은 {app}에서 해요. Daash 앱에서는 한 주를 보고, 세션을 조정하고, 워치로 보내요. 모두 하나의 계획이에요.",
                     "[button]", bye], "Daash 앱에서 보기")
        if key == "d1_watch":
            return ("워치로 워크아웃을 보내 보세요", "Daash 앱에서 만들어 보세요.",
                    [hi, "처음 해 보기 좋은 건 워크아웃 하나를 워치로 보내는 거예요. 몇 분이면 돼요.",
                     "Daash 앱에서 Plan으로 가서 New workout을 누르고, 세션을 고른 다음 Send to watch를 누르세요. "
                     "워치가 다음에 동기화되면 나타나요.",
                     "[button]", bye], "Daash 앱에서 내 계획 열기")
        if key == "d3_prompts":
            lines = [hi, f"Daash를 연결한 {named}에서 제가 해 볼 만한 질문 세 가지예요. 이번 주에 하나 골라 보세요:",
                     *(f"    {p}" for p in KO_PROMPTS),
                     f"{named}에서 계획하거나 바꾼 내용은 Daash 앱에도 나타나요. 거기서 한 주를 확인해 보세요.",
                     "[button]"]
            if not known:
                lines.append(f"아직 Claude, ChatGPT, Gemini, Grok에 Daash를 연결하지 않으셨나요? 1분이면 돼요: {CONNECT_URL}")
            return (f"{named}에게 물어볼 세 가지", "하나 복사해서 붙여넣고, 답이 계획에 들어오는 걸 확인해 보세요.",
                    lines + [bye], "Daash 앱 열기")
        if key == "d7_plan":
            return ("다가오는 레이스가 있나요?", "Daash 앱이나 Coach와 함께 계획을 만들어 보세요.",
                    [hi, "Daash를 쓰신 지 일주일이 됐어요. 예정된 레이스가 있다면 Daash 앱에서 그 레이스에 맞춘 계획을 만들거나, "
                     f"앱의 Coach에게 같이 짜 달라고 할 수 있어요. {named}에게 만들어 달라고 해도 되고, 그러면 앱에도 나타나요.",
                     "[button]",
                     "Daash가 더 잘했으면 하는 게 있나요? 그냥 답장해 주세요. 저에게 바로 와요.",
                     bye], "Daash 앱에서 내 계획 만들기")
        raise KeyError(key)
    hi, bye = "Kia ora,", f"Cheers,\n{SIGNED}"
    named = app if known else "Claude or ChatGPT"
    if key == "d0_open":
        return ("Welcome to Daash", "A quick note from Bart, who built it.",
                [hi, "I'm Bart. I built Daash on my own, so thanks for joining, it means a lot.",
                 "The easiest way to see your training is in the Daash app. Tap below and it'll sign you straight in. "
                 "The link works once, any time in the next 24 hours.",
                 "[button]",
                 "If you like, add the Daash app to your home screen so it's one tap away.",
                 "Got feedback, good or bad? Just reply to this email. It comes straight to me, and I read every one.",
                 bye], "Open the Daash app")
    if key == "d1_watch" and known:
        return ("Get a workout on your watch", f"Three quick prompts for {app}.",
                [hi, "A good first thing to try is getting a workout onto your watch. It takes a couple of minutes.",
                 f"Paste one of these into {app}:", *(f"    {p}" for p in WATCH_PROMPTS),
                 "It'll be on your watch after its next sync. You can also build a workout in the Daash app: "
                 "on Plan, tap New workout.",
                 f"Planning and questions happen in {app}. The Daash app is where you see your week, tweak sessions "
                 "and send them to your watch. It's all one plan.",
                 "[button]", bye], "See it in the Daash app")
    if key == "d1_watch":
        return ("Get a workout on your watch", "Build one in the Daash app.",
                [hi, "A good first thing to try is getting a workout onto your watch. It takes a couple of minutes.",
                 "In the Daash app, go to Plan, tap New workout, pick your session and hit Send to watch. "
                 "It'll be on your watch after its next sync.",
                 "[button]", bye], "Open my plan in the Daash app")
    if key == "d3_prompts":
        lines = [hi, f"Here are three questions I'd try in {named} with Daash connected. Pick one this week:",
                 *(f"    {p}" for p in PROMPTS),
                 f"Whatever {named} plans or changes shows up in the Daash app too, so you can check your week there.",
                 "[button]"]
        if not known:
            lines.append(f"Haven't connected Daash to Claude, ChatGPT, Gemini or Grok yet? It takes a minute: {CONNECT_URL}")
        return (f"Three things to ask {named}", "Copy one, see the answer land in your plan.", lines + [bye],
                "Open the Daash app")
    if key == "d7_plan":
        return ("Got a race coming up?", "Build a plan in the Daash app, or with Coach.",
                [hi, "You've had Daash for a week now. If there's a race on the calendar, you can build a plan for it "
                     "in the Daash app, or ask Coach in the app to set one up with you. "
                     f"You can also ask {named} to build it, and it'll show up in the app.",
                 "[button]",
                 "Anything you'd like Daash to do better? Just reply, it comes straight to me.",
                 bye], "Build my plan in the Daash app")
    raise KeyError(key)


def _preheader(text: str) -> str:
    """The line a mail app shows after the subject, hidden in the email itself (HTML only)."""
    return ("<div style=\"display:none;font-size:1px;line-height:1px;max-height:0;max-width:0;opacity:0;"
            f"overflow:hidden;mso-hide:all\">{html.escape(text)}</div>")


def compose(key: str, app: str | None, unsubscribe: str, link: str | None = None,
            lang: str = "en") -> tuple[str, str, str]:
    """(subject, plain text, html) for one email of the series.

    `app` is the AI app they connected (Claude or ChatGPT), when known. `link` is the button's
    single-use sign-in link, for the emails that have one (needs_link); without it the button
    is left out rather than pointing nowhere.
    """
    ko = lang == "ko"
    subject, preheader, lines, label = _lines(key, app, ko)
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
        f"{_preheader(preheader)}{body}"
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
        subject, hi, pre = "새 Daash 링크예요", "안녕하세요,", "누르면 Daash 앱이 열리고 로그인돼요."
        said, label = "요청하신 새 링크예요. 누르면 Daash 앱이 열리고 로그인돼요.", "Daash 앱 열기"
        note = "24시간 안에 한 번 쓸 수 있어요. 요청하지 않으셨다면 이 이메일은 무시하셔도 돼요."
        bye = f"{SIGNED} 드림"
    else:
        subject, hi, pre = "Your fresh Daash link", "Kia ora,", "This opens the Daash app and signs you in."
        said, label = "Here's the fresh link you asked for. This opens the Daash app and signs you in.", "Open the Daash app"
        note = "It works once, any time in the next 24 hours. If you didn't ask for it, you can ignore this email."
        bye = f"Cheers,\n{SIGNED}"
    text = f"{hi}\n\n{said}\n\n{label}: {link}\n\n{note}\n\n{bye}\n"
    page = (
        "<!doctype html><html><body style=\"margin:0;background:#F7F8FA\"><div style=\"max-width:520px;margin:0 auto;"
        "padding:28px 20px;font:16px/1.55 -apple-system,'Segoe UI',Helvetica,Arial,sans-serif;color:#161B26\">"
        f"{_preheader(pre)}"
        f"<p style=\"margin:0 0 16px\">{e(hi)}</p><p style=\"margin:0 0 16px\">{e(said)}</p>"
        f"<p style=\"margin:4px 0 20px\"><a href=\"{e(link)}\" style=\"display:inline-block;padding:12px 22px;"
        f"background:#E0312A;color:#fff;border-radius:999px;text-decoration:none;font-weight:600\">{e(label)}</a></p>"
        f"<p style=\"margin:0 0 16px\">{e(note)}</p><p style=\"margin:0\">{e(bye).replace(chr(10), '<br>')}</p>"
        "</div></body></html>"
    )
    return subject, text, page
