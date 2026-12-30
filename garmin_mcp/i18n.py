"""Korean for the sign-in pages (Dec 4).

Most people connecting in the last day were in South Korea, and failed there about two and a
half times as often as everywhere else (wrong password, Garmin's lock), on pages that were English
only. This puts the sign-in flow in Korean: the sign-in form, what it says when something goes
wrong, the code step, the expired-request pages and the Allow/Cancel page.

How it works. The English sentence in the code is the key: `t("English sentence")` gives that
sentence unchanged for English, and the Korean one from KO when the page is Korean. So English
output cannot drift, and a string without a Korean entry just stays English. tests/signin_lang_test.py
fails if a `t()` call has no entry here. `{name}` placeholders are filled by `t(..., name=value)`
in both languages.

Which language: ?lang=ko or ?lang=en (and then remembered in a cookie), else the cookie, else the
browser's Accept-Language when its first choice is Korean, else English. The country isn't used:
someone in Korea with an English browser keeps English, and a Korean speaker abroad gets Korean.
A switch sits at the top right of every sign-in page.

The Korean is plain polite (해요체). It needs a native reader before it goes live: see the PR.
"""

from __future__ import annotations

import html
import re
from contextvars import ContextVar
from typing import Any
from urllib.parse import urlencode

LANGS = ("en", "ko")
COOKIE = "daash_lang"
COOKIE_AGE = 365 * 86400

# The language of the request being answered, set at the top of each sign-in route. A context
# variable, so it follows the request into the code that builds the page (and into a task or
# thread started from it) without being passed through every function.
_lang: ContextVar[str] = ContextVar("daash_lang", default="en")
# The switch links for this request, and whether the choice was explicit (so it is remembered).
_links: ContextVar[dict[str, str] | None] = ContextVar("daash_lang_links", default=None)
_remember: ContextVar[bool] = ContextVar("daash_lang_remember", default=False)


def from_header(header: str | None) -> str | None:
    """"ko" when the browser's most-preferred language is Korean, "en" when it is another, else None."""
    best: tuple[float, int, str] | None = None
    for i, part in enumerate((header or "").split(",")):
        tag, _, params = part.strip().partition(";")
        tag = tag.strip().lower()
        if not tag or tag == "*":
            continue
        q = 1.0
        m = re.search(r"q\s*=\s*([0-9.]+)", params)
        if m:
            try:
                q = float(m.group(1))
            except ValueError:
                q = 0.0
        if q <= 0:
            continue
        key = (-q, i, tag.split("-")[0])
        if best is None or key < best:
            best = key
    return None if best is None else ("ko" if best[2] == "ko" else "en")


def pick(request: Any) -> tuple[str, bool]:
    """(language, explicit): ?lang= first, then the cookie, then Accept-Language, then English."""
    asked = request.query_params.get("lang", "")
    if asked in LANGS:
        return asked, True
    saved = request.cookies.get(COOKIE, "")
    if saved in LANGS:
        return saved, False
    return from_header(request.headers.get("accept-language")) or "en", False


def use(request: Any) -> str:
    """Choose this request's language and the switch links. Call first in a sign-in route."""
    lang, explicit = pick(request)
    _lang.set(lang)
    _remember.set(explicit)
    links: dict[str, str] = {}
    for code in LANGS:
        pairs = [(k, v) for k, v in request.query_params.multi_items() if k != "lang"]
        links[code] = request.url.path + "?" + urlencode(pairs + [("lang", code)])
    _links.set(links)
    return lang


def follow(request: Any) -> str:
    """Choose this request's language for a page with no switch (its links would repeat the request,
    as on Garmin's callback, whose code works once). Nothing is remembered and no lang is added to events."""
    lang = pick(request)[0]
    _lang.set(lang)
    return lang


def current() -> str:
    return _lang.get()


def active() -> bool:
    """Whether this request is one of the sign-in pages (it has a language switch)."""
    return _links.get() is not None


def remembering() -> bool:
    return _remember.get()


def switch() -> str:
    """The 한국어 / English switch for the top of a sign-in page, or nothing off those pages."""
    links = _links.get()
    if not links:
        return ""
    lang = _lang.get()

    def one(code: str, label: str) -> str:
        if code == lang:
            return f'<strong lang={code} aria-current=true>{label}</strong>'
        return f'<a lang={code} hreflang={code} href="{html.escape(links[code], quote=True)}">{label}</a>'

    return f'<nav class=langs aria-label="Language">{one("ko", "한국어")} &middot; {one("en", "English")}</nav>'


def t(english: str, **kw: Any) -> str:
    """The sentence in this request's language. `{name}` placeholders are filled from `kw`."""
    text = KO.get(english, english) if _lang.get() == "ko" else english
    return text.format(**kw) if kw else text


# English sentence (exactly as written in the code, HTML entities and all) -> Korean.
KO: dict[str, str] = {
    # ------------------------------------------------------------------ the sign-in form
    "Sign in with your Garmin account": "Garmin 계정으로 로그인",
    "This page is Daash&rsquo;s, not Garmin&rsquo;s. Your Garmin email and password are sent from here to "
    "Garmin, then the password is dropped. It is never stored.":
        "이 페이지는 Garmin이 아니라 Daash의 페이지예요. Garmin 이메일과 비밀번호는 여기서 Garmin으로 "
        "전송된 뒤, 비밀번호는 바로 삭제돼요. 저장되지 않아요.",
    "Connecting to Garmin&hellip;": "Garmin에 연결하는 중&hellip;",
    "Garmin email": "Garmin 이메일",
    "Garmin password": "Garmin 비밀번호",
    "Show password": "비밀번호 표시",
    "Hide password": "비밀번호 숨기기",
    "Caps Lock is on.": "Caps Lock이 켜져 있어요.",
    "Forgot your Garmin password?": "Garmin 비밀번호를 잊으셨나요?",
    "Connect": "연결",
    "Occasional Daash emails, easy to stop.": "가끔 Daash 이메일을 보내 드려요. 언제든 쉽게 받지 않을 수 있어요.",
    "Still working. Garmin can be slow to answer, and Daash keeps trying for you. Please stay on this page.":
        "아직 진행 중이에요. Garmin의 응답이 느릴 수 있지만 Daash가 계속 시도하고 있어요. "
        "이 페이지에 그대로 계세요.",
    "Signing you in to Garmin. This can take a minute or more, so please don&rsquo;t press again or leave "
    "this page.":
        "Garmin에 로그인하는 중이에요. 1분 이상 걸릴 수 있으니 다시 누르거나 이 페이지를 벗어나지 마세요.",
    "What&rsquo;s stored, and what isn&rsquo;t": "저장되는 것과 저장되지 않는 것",
    "New to Daash? See what you can ask it": "Daash가 처음이신가요? 물어볼 수 있는 것 보기",
    "Did you mean ": "혹시 ",
    # Dec 16: before the first try, on Korean pages only.
    "Use the email and password you sign in to the Garmin Connect app with. The password may not be the "
    "same as your Naver or Daum one.":
        "Garmin Connect 앱에 로그인할 때 쓰는 이메일과 비밀번호를 입력하세요. 네이버나 다음 계정의 "
        "비밀번호와 다를 수 있어요.",
    "?": " 맞나요?",
    # --------------------------------------------------------------------- what goes wrong
    "Try again": "다시 시도",
    "Reset your Garmin password": "Garmin 비밀번호 재설정",
    # Dec 16: Garmin's PASSWORD_CHANGE_REQUIRED answer.
    "Garmin is asking you to change your Garmin password.": "Garmin에서 Garmin 비밀번호를 변경해 달라고 요청하고 있어요.",
    "Garmin won&rsquo;t sign this account in until the password is changed. It&rsquo;s Garmin&rsquo;s "
    "request, not Daash&rsquo;s. Change it on Garmin&rsquo;s page, then come back and sign in here with the "
    "new password.":
        "비밀번호를 변경하기 전에는 Garmin이 이 계정의 로그인을 허용하지 않아요. Daash가 아니라 Garmin의 "
        "요청이에요. Garmin 페이지에서 비밀번호를 변경한 뒤, 돌아와서 새 비밀번호로 로그인해 주세요.",
    "Change your Garmin password": "Garmin 비밀번호 변경",
    # Dec 20: after a wrong password, where a password manager keeps it.
    "Password managers save it under garmin.com, not daash.run, so look there before guessing again.":
        "비밀번호 관리자에는 daash.run이 아니라 garmin.com으로 저장되어 있어요. 다시 추측하기 전에 거기서 확인해 보세요.",
    "Check that your keyboard is typing English letters and that Caps Lock is off.":
        "키보드가 영어 입력으로 되어 있는지, Caps Lock이 꺼져 있는지 확인해 보세요.",
    # Dec 11: said while typing, when a field gets a letter that isn't English.
    "Your keyboard looks like it isn&rsquo;t typing English letters. Switch it and retype.":
        "키보드가 영어로 입력되지 않는 것 같아요. 영어 입력으로 바꾼 뒤 다시 입력해 주세요.",
    # Dec 11: after a wrong password, for people who sign in to Garmin with Apple or Google.
    "Signed in to Garmin with Apple or Google? Set a Garmin password in Garmin Connect first, then come back.":
        "Garmin에 Apple 또는 Google로 로그인하시나요? 먼저 Garmin Connect에서 Garmin 비밀번호를 설정한 뒤 다시 와 주세요.",
    "Reset it here": "여기서 재설정하세요",
    "Email used:": "입력한 이메일:",
    "Garmin has temporarily locked sign-ins to your account.": "Garmin이 회원님 계정의 로그인을 일시적으로 잠갔어요.",
    "It&rsquo;s Garmin&rsquo;s own safety lock after wrong passwords, not Daash, and trying again now restarts "
    "the wait. Reset your Garmin password, or wait about 30 minutes before trying again.":
        "비밀번호를 여러 번 잘못 입력하면 Garmin이 자체 보안을 위해 거는 잠금이며, Daash와는 관계없어요. "
        "지금 다시 시도하면 대기 시간이 처음부터 다시 시작돼요. Garmin 비밀번호를 재설정하거나 약 30분 "
        "기다린 뒤 다시 시도하세요.",
    "Reset your password on Garmin&rsquo;s page, or wait about 30 minutes from your last try.":
        "Garmin 페이지에서 비밀번호를 재설정하거나, 마지막 시도 후 약 30분 기다리세요.",
    "Come back and sign in here with your Garmin Connect password.":
        "돌아와서 Garmin Connect 비밀번호로 여기서 로그인하세요.",
    ", and Daash tried again from another address": " 그동안 Daash가 다른 주소에서 다시 시도해 봤어요.",
    ", and Daash tried again from {n} other addresses": " 그동안 Daash가 다른 주소 {n}곳에서 다시 시도해 봤어요.",
    "Garmin is limiting sign-ins for a few minutes.": "Garmin이 몇 분 동안 로그인을 제한하고 있어요.",
    "It is not your password. Garmin limits how many sign-ins it takes{tried}. Please try again shortly.":
        "비밀번호 문제가 아니에요. Garmin은 받아들이는 로그인 횟수를 제한해요.{tried} 잠시 후 다시 시도해 주세요.",
    "Garmin is asking this server to slow down.": "Garmin이 이 서버에 속도를 줄이라고 요청하고 있어요.",
    "It is not your password. Garmin limits how many sign-ins it takes from one address, and several people "
    "have signed in through here recently. Sign-ins are paused for {minutes} minutes so the limit can clear; "
    "try again after that.":
        "비밀번호 문제가 아니에요. Garmin은 한 주소에서 받아들이는 로그인 횟수를 제한하는데, 최근 여러 "
        "사람이 이곳을 통해 로그인했어요. 제한이 풀리도록 로그인을 {minutes}분 동안 중단했어요. "
        "그 뒤에 다시 시도해 주세요.",
    "Garmin turned this sign-in away, sorry.": "죄송해요, Garmin이 이 로그인을 거부했어요.",
    # Dec 11: a refusal after one or two wrong passwords, which is not Garmin's lock.
    "Garmin turned this attempt away before checking your password.":
        "Garmin이 비밀번호를 확인하기 전에 이번 시도를 거부했어요.",
    "Try again in a minute.": "1분 뒤 다시 시도해 주세요.",
    "It is not your password: Garmin refused the request before checking it{tried}. Please try again in a "
    "few minutes, or later today.":
        "비밀번호 문제가 아니에요. Garmin이 비밀번호를 확인하기도 전에 요청을 거부했어요.{tried} "
        "몇 분 뒤나 오늘 중에 다시 시도해 주세요.",
    "It is not your password: Garmin refused the request before checking it, because of where Daash connects "
    "from, not anything you did. Sign-ins are paused for {minutes} minutes; please try again after that, or "
    "later today.":
        "비밀번호 문제가 아니에요. Garmin이 비밀번호를 확인하기도 전에 요청을 거부했는데, 회원님이 "
        "한 일 때문이 아니라 Daash가 접속하는 위치 때문이에요. 로그인을 {minutes}분 동안 중단했으니 "
        "그 뒤나 오늘 중에 다시 시도해 주세요.",
    # Dec 25: Garmin showed its form again and gave no reason: most often the details, not certainly.
    "Garmin didn&rsquo;t accept that sign-in.": "Garmin이 이 로그인을 받아들이지 않았어요.",
    "It didn&rsquo;t say why, but it&rsquo;s most often a typo in the email or a different password. Check both below. "
    "It&rsquo;s your Garmin Connect password (the one for the Garmin app), not your email password.":
        "Garmin이 이유를 알려 주지는 않았지만, 대부분 이메일 오타이거나 비밀번호가 다른 경우예요. 아래에서 둘 다 "
        "확인해 주세요. 이메일 비밀번호가 아니라 Garmin 앱에서 쓰는 Garmin Connect 비밀번호예요.",
    "If you&rsquo;re sure both are right, wait a few minutes and try again.":
        "둘 다 확실히 맞다면 몇 분 뒤에 다시 시도해 주세요.",
    "That password didn&rsquo;t work.": "비밀번호가 맞지 않아요.",
    "It&rsquo;s your Garmin Connect password (the one for the Garmin app), not your email password. {reset}.":
        "Garmin 앱에서 쓰는 Garmin Connect 비밀번호를 입력해야 해요. 이메일 비밀번호가 아니에요. {reset}.",
    " Garmin locks accounts after several wrong tries. If you&rsquo;re not sure, reset it rather than guessing.":
        " 여러 번 틀리면 Garmin이 계정을 잠가요. 확실하지 않다면 추측하지 말고 재설정하세요.",
    "Garmin&rsquo;s sign-in isn&rsquo;t answering right now.": "Garmin 로그인이 지금 응답하지 않아요.",
    "It&rsquo;s on Garmin&rsquo;s side, not your password. Try again in a few minutes.":
        "Garmin 쪽 문제이며 비밀번호 문제가 아니에요. 몇 분 뒤 다시 시도해 주세요.",
    "Garmin took too long to answer.": "Garmin의 응답이 너무 오래 걸렸어요.",
    "It&rsquo;s not your password. Try again in a minute.": "비밀번호 문제가 아니에요. 1분 뒤 다시 시도해 주세요.",
    "Garmin didn&rsquo;t finish signing you in.": "Garmin 로그인이 완료되지 않았어요.",
    "Try again in a minute. If it happens again, email support@daash.run and we&rsquo;ll sort it out.":
        "1분 뒤 다시 시도해 주세요. 계속 같은 문제가 생기면 support@daash.run으로 이메일을 보내 주세요. "
        "해결해 드릴게요.",
    "Sign in to Garmin": "Garmin 로그인",
    "Too many sign-in attempts. Wait fifteen minutes and try again.":
        "로그인 시도가 너무 많아요. 15분 뒤에 다시 시도해 주세요.",
    "That invite code isn't right. Ask whoever sent you the link.":
        "초대 코드가 올바르지 않아요. 링크를 보낸 사람에게 문의하세요.",
    "Email and password required.": "이메일과 비밀번호를 입력해 주세요.",
    "Garmin asked this server to slow down, so sign-ins are paused for a little while.":
        "Garmin이 이 서버에 속도를 줄이라고 요청해서 로그인이 잠시 중단되었어요.",
    "It is not your password, and nothing was sent to Garmin. Try again in about {minutes} minute{s}; trying "
    "sooner would only keep Garmin's limit in place for longer.":
        "비밀번호 문제가 아니며 Garmin에는 아무것도 전송되지 않았어요. 약 {minutes}분 뒤에 다시 시도해 주세요. "
        "더 일찍 시도하면 Garmin의 제한이 더 오래 이어져요.",
    "Something went wrong on our side. Please try again.": "저희 쪽에 문제가 생겼어요. 다시 시도해 주세요.",
    # ------------------------------------------------------------------------- the code step
    "Enter your code": "인증 코드 입력",
    "Garmin has sent you a code by text message or email, whichever you chose when you turned on two-step "
    "verification. It can take a minute to arrive. If it went to email, check your spam folder too.":
        "2단계 인증을 설정할 때 선택한 방법에 따라 Garmin이 문자 메시지 또는 이메일로 코드를 보냈어요. "
        "도착하는 데 1분 정도 걸릴 수 있어요. 이메일로 보냈다면 스팸함도 확인해 보세요.",
    "Code": "코드",
    "Continue": "계속",
    "Checking your code&hellip;": "코드를 확인하는 중&hellip;",
    "Checking with Garmin. Please don&rsquo;t press again.": "Garmin에서 확인하는 중이에요. 다시 누르지 마세요.",
    "That code step has closed.": "코드 입력 단계가 종료되었어요.",
    "Garmin&rsquo;s codes only last a few minutes. Sign in again and Garmin will send you a new one.":
        "Garmin 코드는 몇 분 동안만 유효해요. 다시 로그인하면 Garmin이 새 코드를 보내 드려요.",
    "Garmin is busy checking codes.": "Garmin이 코드를 확인하느라 바빠요.",
    "Wait a minute, then press Continue again with the same code.":
        "1분 기다린 뒤 같은 코드로 '계속'을 다시 눌러 주세요.",
    "That code wasn&rsquo;t accepted.": "코드가 승인되지 않았어요.",
    " Check it against the latest one Garmin sent and type it again. If you asked for more than one, only the "
    "newest works.":
        " Garmin이 보낸 가장 최근 코드와 맞는지 확인하고 다시 입력해 주세요. 여러 번 요청했다면 가장 최근 "
        "코드만 유효해요.",
    " Sign in again below and Garmin will send you a new code.":
        " 아래에서 다시 로그인하면 Garmin이 새 코드를 보내 드려요.",
    # ----------------------------------------------------------------------- expired requests
    "Start again from {app}": "{app}에서 다시 시작하세요",
    "This sign-in timed out": "로그인 시간이 초과되었어요",
    # Dec 20: the Daash app's own sign-in timed out.
    "Start sign-in again": "다시 로그인하기",
    "The sign-in waited too long and has closed. Nothing is wrong with your Garmin account.":
        "로그인 대기 시간이 너무 길어져 닫혔어요. Garmin 계정에는 아무 문제가 없어요.",
    "It takes you back to the Daash app, where you can sign in again.":
        "Daash 앱으로 돌아가서 다시 로그인할 수 있어요.",
    "It opens the Daash app&rsquo;s sign-in. It only takes a minute.":
        "Daash 앱의 로그인 화면이 열려요. 1분이면 충분해요.",
    "The request from {app} waited too long and has closed. Nothing is wrong with your Garmin account.":
        "{app}의 요청이 너무 오래 대기해서 종료되었어요. Garmin 계정에는 문제가 없어요.",
    "Go back to {app} and press <strong>Connect</strong> on Daash again. It opens a fresh sign-in, and it only "
    "takes a minute.":
        "{app} 앱으로 돌아가 Daash에서 <strong>Connect</strong>를 다시 눌러 주세요. 새 로그인 창이 열리며 "
        "1분이면 충분해요.",
    "Request expired": "요청 만료",
    "That request has expired or was already answered.": "이 요청은 만료되었거나 이미 처리되었어요.",
    "Go back to {app} and press <strong>Connect</strong> on Daash again.":
        "{app} 앱으로 돌아가 Daash에서 <strong>Connect</strong>를 다시 눌러 주세요.",
    # ------------------------------------------------------------------- the Allow / Cancel page
    "Connect Daash to {app}?": "Daash를 {app}에 연결할까요?",
    "Garmin approved.": "Garmin 승인 완료.",
    "You started this from {app}.": "{app}에서 연결을 시작하셨어요.",
    "{opening} {app} can read your Garmin data and add or change workouts on your watch.":
        "{opening} {app} 앱이 Garmin 데이터를 읽고 워치의 워크아웃을 추가하거나 변경할 수 있어요.",
    "{app} is an AI assistant, made by {maker}. Daash never uses your data to train AI.":
        "{app}: {maker}에서 만든 AI 어시스턴트예요. Daash는 회원님의 데이터를 AI 학습에 사용하지 않아요.",
    "Not showing as connected in the Claude app? Connect from claude.ai on a computer, and it works on your phone too.":
        "Claude 앱에 연결된 것으로 보이지 않나요? 컴퓨터에서 claude.ai로 연결하면 휴대폰에서도 사용할 수 있어요.",
    "AI Transparency Statement": "AI 투명성 성명",
    "Access goes back to {host} only.": "접근 권한은 다음 주소로만 전달돼요: {host}",
    "How did you hear about Daash?": "Daash를 어떻게 알게 되셨나요?",
    "Optional": "선택 사항",
    "Another AI": "다른 AI",
    "A friend": "지인",
    "Somewhere else": "기타",
    "Where? Optional": "어디서요? (선택 사항)",
    "Where did you hear about Daash?": "Daash를 어디서 알게 되셨나요?",
    "What did you ask when you found Daash? Roughly is fine.":
        "Daash를 처음 알게 됐을 때 AI에게 무엇을 물어보셨나요? 대략적으로도 괜찮아요.",
    "e.g. how do I get my Garmin data into ChatGPT": "예: Garmin 데이터를 ChatGPT에서 보려면 어떻게 하나요",
    "Skip": "건너뛰기",
    "Allow": "허용",
    "Cancel": "취소",
    "You stay signed in to Garmin either way. Cancelling refuses this app, it does not disconnect you.":
        "어느 쪽을 선택해도 Garmin 로그인 상태는 유지돼요. 취소하면 이 앱의 접근만 거부되며, 연결이 "
        "끊어지지는 않아요.",
    # ------------------------------------------------------------------ the app, after Garmin's sign-in (Dec 12)
    "Daash has its own app too, with your plan, today&rsquo;s session and the Coach.":
        "Daash 앱도 있어요. 훈련 계획, 오늘의 운동, 코치를 한곳에서 볼 수 있어요.",
    "Open your plan in the Daash app": "Daash 앱에서 내 훈련 계획 열기",
    # Dec 21: the one quiet line on the "Connected to Garmin" page, under the first prompts.
    "Your plan is in the Daash app too.": "훈련 계획은 Daash 앱에서도 볼 수 있어요.",
    "Open the Daash app": "Daash 앱 열기",
    "On iPhone or iPad, open it in Safari, tap Share, then Add to Home Screen.":
        "iPhone이나 iPad에서는 Safari로 열고 공유를 누른 다음 홈 화면에 추가를 누르세요.",
    "On Android, open it in Chrome, tap the menu, then Add to Home screen (or Install app).":
        "Android에서는 Chrome으로 열고 메뉴를 누른 다음 홈 화면에 추가(또는 앱 설치)를 누르세요.",
    # Garmin's callback page after a link sign-in, which now carries the app block.
    "Connected": "연결됨",
    "Connected to Garmin": "Garmin에 연결됐어요",
    "Daash is linked to Garmin's official API. You can close this page and go back to your chat.":
        "Daash가 Garmin 공식 API에 연결됐어요. 이 페이지를 닫고 채팅으로 돌아가셔도 돼요.",
}
