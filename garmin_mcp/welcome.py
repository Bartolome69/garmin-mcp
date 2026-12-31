"""The welcome email (Dec 29): one short email from Bart, about an hour after someone first connects
Daash to their AI app, that brings them into the Daash app.

Plain functions, no I/O: when it goes and what it says. hosted.py runs the job (welcome_email_pass);
the store keeps who has had it (welcome_emails) and who is in the test of it, and in which group (welcome_people).

It replaces the four-email series of Dec 13 (d0_open, d1_watch, d3_prompts, d7_plan, BAR-69), which
replaced the one of Dec 3 (welcome, nudge, day7, day21). Their rows in welcome_emails stay, readable
by those keys; nothing sends them any more. KEY is a new one, so an old row never stands for this email.
"""

from __future__ import annotations

import html

MINUTE, HOUR, DAY = 60, 3600, 86400

SIGNED = "Bart"
KEY = "welcome_app"
# The earliest it goes, and when it is given up, both from when they first connected.
AFTER = 1 * HOUR
GIVE_UP = 48 * HOUR
# The Monday email, where that is on beside this one, leaves people alone for this long.
QUIET_DAYS = 14

# The button: the screen it opens, and its name in the link's `link=` (the app reads [a-z_] only).
ROUTE = "today"
LINK_NAME = "open"
UTM = "utm_source=welcome_email&utm_medium=email"

# The AI apps Daash connects to, named as whichever one the person used last
# (Dec 14, Bart on #130: "use the correct LLM they've connected").
ASSISTANTS = ("Claude", "ChatGPT", "Gemini", "Grok")

WORDS = {
    "en": {
        "subject": "Welcome to Daash",
        "preheader": "Your training, all in one place in the Daash app.",
        "hi": "Kia ora,",
        "who": "I'm Bart, and I build Daash on my own. Thanks for joining.",
        "connected": "You've connected Daash to {app}. That's one part of it. The rest lives in the Daash app, where you can:",
        "some_app": "your AI app",
        "features": ("See today's run and your whole week", "Build or adjust a plan for your next race"),
        "coach": "Ask Coach about your training",
        "watch": "Send a workout to your watch",
        "button": "Open the Daash app",
        "link": "The button signs you straight in. It works once, in the next 3 days. "
                "After that, sign in at daash.run/app with this email address.",
        "reply": "Got feedback, good or bad? Just reply. It comes straight to me.",
        "bye": f"Cheers,\n{SIGNED}",
        "footer": "This is the only welcome email you'll get.",
        "stop": "Unsubscribe from all Daash updates",
        "not_garmin": "Daash is an independent app, not made or endorsed by Garmin.",
        "not_maker": "Daash is an independent app, not made or endorsed by your watch brand.",
    },
    # Polite 해요체, as the emails before it.
    "ko": {
        "subject": "Daash에 오신 걸 환영해요",
        "preheader": "내 훈련을 Daash 앱 한곳에서 볼 수 있어요.",
        "hi": "안녕하세요,",
        "who": "저는 Bart예요. Daash를 혼자 만들고 있어요. 함께해 주셔서 고마워요.",
        "connected": "{app}에 Daash를 연결하셨네요. 하지만 그건 Daash의 일부일 뿐이에요. 나머지는 Daash 앱에 있어요. 앱에서는 이런 걸 할 수 있어요:",
        "some_app": "사용하시는 AI 앱",
        "features": ("오늘의 러닝과 한 주 전체 보기", "다음 레이스를 위한 계획을 만들거나 조정하기"),
        "coach": "Coach에게 내 훈련에 대해 물어보기",
        "watch": "워치로 워크아웃 보내기",
        "button": "Daash 앱 열기",
        "link": "버튼을 누르면 바로 로그인돼요. 앞으로 3일 안에 한 번 쓸 수 있어요. "
                "그 후에는 daash.run/app에서 이 이메일 주소로 로그인하시면 돼요.",
        "reply": "좋은 점이든 아쉬운 점이든 의견이 있으면 이 이메일에 답장해 주세요. 저에게 바로 와요.",
        "bye": f"{SIGNED} 드림",
        "footer": "환영 이메일은 이번 한 번만 보내 드려요.",
        "stop": "Daash 소식 이메일 모두 수신 거부",
        "not_garmin": "Daash는 독립적으로 만든 앱이며, Garmin이 만들거나 보증한 서비스가 아니에요.",
        "not_maker": "Daash는 독립적으로 만든 앱이며, 사용하시는 워치 브랜드가 만들거나 보증한 서비스가 아니에요.",
    },
}


def _preheader(text: str) -> str:
    """The line a mail app shows after the subject, hidden in the email itself (HTML only)."""
    return ("<div style=\"display:none;font-size:1px;line-height:1px;max-height:0;max-width:0;opacity:0;"
            f"overflow:hidden;mso-hide:all\">{html.escape(text)}</div>")


def compose(app: str | None, unsubscribe: str, link: str | None = None, lang: str = "en",
            coach: bool = True, garmin: bool = True) -> tuple[str, str, str]:
    """(subject, plain text, html) of the welcome email.

    `app` is the AI app they connected, named when it is one of ASSISTANTS. `link` is the button's
    single-use sign-in link; without it the button and the line about it (and about after it) are left out rather than
    pointing nowhere. `coach` is whether they have Coach in the app; without it the third feature is
    sending a workout to the watch. `garmin` is whether their watch data comes from Garmin: nobody
    else's email says the name.
    """
    lang = lang if lang in WORDS else "en"
    w = WORDS[lang]
    features = (*w["features"], w["coach"] if coach else w["watch"])
    before = (w["hi"], w["who"], w["connected"].format(app=app if app in ASSISTANTS else w["some_app"]))
    after = (*((w["link"],) if link else ()), w["reply"], w["bye"])
    maker = w["not_garmin"] if garmin else w["not_maker"]

    text = "\n\n".join((*before, "\n".join(f"- {f}" for f in features),
                        *((f"{w['button']}: {link}",) if link else ()), *after))
    text += f"\n\n—\nDaash\n{w['footer']} {w['stop']}: {unsubscribe}\n{maker}\n"

    e = html.escape

    def paragraphs(lines: tuple[str, ...]) -> str:
        return "".join(f"<p style=\"margin:0 0 16px\">{e(line).replace(chr(10), '<br>')}</p>" for line in lines)

    button = (f"<p style=\"margin:4px 0 20px\"><a href=\"{e(link)}\" style=\"display:inline-block;"
              "padding:12px 22px;background:#E0312A;color:#fff;border-radius:999px;text-decoration:none;"
              f"font-weight:600\">{e(w['button'])}</a></p>") if link else ""
    items = "".join(f"<li style=\"margin:0 0 6px\">{e(f)}</li>" for f in features)
    page = (
        f"<!doctype html><html lang=\"{lang}\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width\"></head><body style=\"margin:0;background:#F7F8FA\">"
        "<div style=\"max-width:520px;margin:0 auto;padding:28px 20px;font:16px/1.55 -apple-system,'Segoe UI',"
        "Helvetica,Arial,sans-serif;color:#161B26\">"
        f"{_preheader(w['preheader'])}{paragraphs(before)}"
        f"<ul style=\"margin:0 0 20px;padding:0 0 0 22px\">{items}</ul>{button}{paragraphs(after)}"
        "<p style=\"margin:28px 0 0;font-size:13px;color:#5B6270\">"
        f"{e(w['footer'])} <a href=\"{e(unsubscribe)}\" style=\"color:#5B6270\">{e(w['stop'])}</a>.<br>{e(maker)}</p>"
        "</div></body></html>"
    )
    return w["subject"], text, page


def fresh_link_email(link: str, lang: str = "en") -> tuple[str, str, str]:
    """(subject, text, html) for a fresh sign-in link someone asked for from a spent or expired one.
    They asked for it, so it has no unsubscribe line."""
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
