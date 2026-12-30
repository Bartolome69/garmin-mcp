"""The sign-in pages in Korean (Dec 4): which language a request gets, that every sentence the sign-in
says has a Korean version with the same links and placeholders, that no English is left in a Korean
page, and that English pages are untouched.

Run: .venv/bin/python tests/signin_lang_test.py
"""

from __future__ import annotations

import ast
import asyncio
import os
import re
import sys
import tempfile
from pathlib import Path
from string import Formatter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ["GARMIN_MCP_DB"] = tempfile.mktemp(suffix=".sqlite3")
os.environ.setdefault("GARMIN_EMAIL", "test@example.com")
os.environ.setdefault("GARMIN_PASSWORD", "hunter2")
os.environ["GARMIN_MCP_OAUTH"] = "1"
os.environ["GARMIN_MCP_BASE_URL"] = "http://127.0.0.1:8999"
from cryptography.fernet import Fernet  # noqa: E402
os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())

from starlette.requests import Request  # noqa: E402

import garmin_mcp.hosted as hosted  # noqa: E402
from garmin_mcp import i18n  # noqa: E402

failures = 0


def check(name: str, ok: bool, detail: object = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f" ({str(detail)[:300]})"))
    if not ok:
        failures += 1


def request(query: str = "", headers: dict[str, str] | None = None, path: str = "/connect") -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({"type": "http", "method": "GET", "path": path, "query_string": query.encode(),
                    "headers": raw, "client": ("203.0.113.9", 4000), "scheme": "https",
                    "server": ("daash.test", 443)})


def text_of(html_text: str) -> str:
    body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html_text, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).strip()


HANGUL = re.compile(r"[가-힣]")
# Three or more English words in a row: a sentence nobody translated. Brand names and the like come in twos.
ENGLISH_RUN = re.compile(r"[A-Za-z][A-Za-z'’]+(?:\s+[A-Za-z][A-Za-z'’]+){2,}")


def render(fn, lang: str, **kw) -> str:
    """Call a page builder inside a request that has chosen `lang`."""
    async def go() -> str:
        i18n.use(request(f"lang={lang}"))
        out = fn(**kw)
        return out.body.decode() if hasattr(out, "body") else str(out)
    return asyncio.run(go())


# ------------------------------------------------------------------------------------------- choosing
print("\n== which language a request gets")
check("Accept-Language: Korean first is Korean", i18n.from_header("ko-KR,ko;q=0.9,en-US;q=0.8") == "ko")
check("English first is English even with Korean later", i18n.from_header("en-US,en;q=0.9,ko;q=0.8") == "en")
check("by weight, not position", i18n.from_header("en;q=0.5, ko;q=0.9") == "ko")
check("nothing or a wildcard says nothing", i18n.from_header("") is None and i18n.from_header("*") is None)
check("another language reads as English", i18n.from_header("fr-FR,fr;q=0.9") == "en")
check("q=0 means not wanted", i18n.from_header("ko;q=0, en") == "en")
check("?lang= wins over the cookie and the browser",
      i18n.pick(request("lang=en", {"cookie": "daash_lang=ko", "accept-language": "ko"})) == ("en", True))
check("the cookie wins over the browser",
      i18n.pick(request("", {"cookie": "daash_lang=en", "accept-language": "ko"})) == ("en", False))
check("then the browser", i18n.pick(request("", {"accept-language": "ko-KR"})) == ("ko", False))
check("else English", i18n.pick(request("")) == ("en", False))
check("an unknown ?lang= is ignored", i18n.pick(request("lang=xx")) == ("en", False))
check("outside a request it is English", i18n.current() == "en" and i18n.t("Skip") == "Skip" and not i18n.switch())

# ----------------------------------------------------------------------------- every string has Korean
print("\n== the translations")
tree = ast.parse((ROOT / "garmin_mcp" / "hosted.py").read_text())
used: set[str] = set()
dynamic: list[int] = []
for node in ast.walk(tree):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "T":
        if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            used.add(node.args[0].value)
        else:
            dynamic.append(node.lineno)
# Strings inside f-strings are parsed as expressions too, so they were found above.
missing = sorted(k for k in used if k not in i18n.KO)
check("every T() sentence in hosted.py has a Korean entry", not missing, missing[:3])
labels = {label for _v, label in hosted.HEARD_FROM}  # translated through the one T(label) call
check("every Korean entry is used by a T() call (or is a heard-from label)", all(k in used or k in labels for k in i18n.KO),
      [k for k in i18n.KO if k not in used and k not in labels][:3])
check("the only T() call with a variable is the one over the heard-from labels", len(dynamic) == 1, dynamic)
check("and the labels it translates have Korean", all(label in i18n.KO for _v, label in hosted.HEARD_FROM
                                                      if label in ("Another AI", "A friend", "Somewhere else")))


def fields(s: str) -> set[str]:
    return {name for _lit, name, _spec, _conv in Formatter().parse(s) if name}


def tags(s: str) -> list[str]:
    return sorted(re.findall(r"</?\w+", s))


bad_fields = [k for k, v in i18n.KO.items() if fields(k) != fields(v)]
check("each Korean sentence has the same {placeholders}, except ones that are English-only plurals",
      all(fields(v) <= fields(k) for k, v in i18n.KO.items()) and all(fields(k) - fields(v) <= {"s"} for k, v in i18n.KO.items()),
      bad_fields[:3])
check("and the same HTML tags", all(tags(k) == tags(v) for k, v in i18n.KO.items()),
      [k for k, v in i18n.KO.items() if tags(k) != tags(v)][:2])
check("and every one is actually Korean (or a bare mark)", all(HANGUL.search(v) or len(v) <= 2 for v in i18n.KO.values()),
      [k for k, v in i18n.KO.items() if not HANGUL.search(v)][:3])
check("English text stays as it was in English",
      i18n.t("Skip") == "Skip" and i18n.t("Start again from {app}", app="Claude") == "Start again from Claude")

# ------------------------------------------------------------------------------------------ the pages
print("\n== the sign-in form")
en = render(hosted._password_form, "en", flow="abc")
ko = render(hosted._password_form, "ko", flow="abc")
check("English is as it was", "Sign in with your Garmin account" in en and "Garmin email" in en and "<html lang=en>" in en
      and ">Connect</button>" in en and "Forgot your Garmin password?" in en, text_of(en)[:200])
check("Korean has the form in Korean, in a Korean page", "<html lang=ko>" in ko and "Garmin 계정으로 로그인" in ko
      and "Garmin 이메일" in ko and "Garmin 비밀번호" in ko and ">연결</button>" in ko
      and "Garmin 비밀번호를 잊으셨나요?" in ko, text_of(ko)[:300])
check("no untranslated English sentence is left in it", not ENGLISH_RUN.findall(text_of(ko)), ENGLISH_RUN.findall(text_of(ko)))
check("the form still posts the same fields to the same place", all(x in ko for x in (
    'action=/connect', 'name=flow value="abc"', 'name=email', 'name=password', 'autocomplete=current-password')))
check("the button labels the script uses are in Korean too", 'data-show="비밀번호 표시"' in ko and 'data-hide="비밀번호 숨기기"' in ko
      and 'data-prefix="혹시 "' in ko and 'data-wait="Garmin에 연결하는 중&hellip;"' in ko, ko[ko.find("data-wait"):][:200])
check("and in English they are the English words", 'data-show="Show password"' in en and 'data-prefix="Did you mean "' in en)
check("the privacy and guide links are kept", "target=_blank" in ko and hosted.PRIVACY_URL in ko)
check("Korean pages say before the first try which password it is; English pages don't (Dec 16)",
      "id=ko-account-hint" in ko and "네이버나 다음 계정의" in ko and "ko-account-hint" not in en)

print("\n== the language switch")


async def switch_links() -> tuple[str, str]:
    i18n.use(request("flow=abc123&route=password", {"accept-language": "ko"}))
    return i18n.switch(), i18n.current()


html_switch, lang_now = asyncio.run(switch_links())
check("the switch offers both, the current one not as a link", "<strong lang=ko" in html_switch and "한국어" in html_switch
      and 'hreflang=en' in html_switch and ">English</a>" in html_switch, html_switch)
check("and keeps the request it belongs to: the flow and other parameters",
      "flow=abc123" in html_switch and "route=password" in html_switch and "lang=en" in html_switch, html_switch)
check("the page carries the switch, English pages have it too", "class=langs" in ko and "class=langs" in render(hosted._password_form, "en", flow=""))
other = hosted.page("Not a sign-in", "<p>hello</p>")
check("pages outside the sign-in have no switch and are English", b"class=langs" not in other.body and b"lang=en" in other.body)

print("\n== the cookie")


async def page_cookie(query: str, headers: dict[str, str] | None = None) -> str:
    i18n.use(request(query, headers))
    return hosted.page("x", "y").headers.get("set-cookie", "")


check("choosing with ?lang= is remembered", "daash_lang=ko" in asyncio.run(page_cookie("lang=ko")))
check("and the cookie says secure", "Secure" in asyncio.run(page_cookie("lang=ko")))
check("a browser's own language isn't turned into a cookie", asyncio.run(page_cookie("", {"accept-language": "ko"})) == "")

print("\n== what goes wrong, in Korean")


class GarminConnectAuthenticationError(Exception):
    pass


class GarminConnectTooManyRequestsError(Exception):
    pass


cases = {
    "bad password": (GarminConnectAuthenticationError("401 unauthorized"), {}),
    "bad password, second time": (GarminConnectAuthenticationError("401"), {"failures": 2}),
    "bad password, inline": (GarminConnectAuthenticationError("401"), {"inline": True, "wrong_before": True}),
    "Garmin's lock": (GarminConnectAuthenticationError("account locked"), {"email": "a@b.co"}),
    "paused account": (GarminConnectAuthenticationError("401"), {"account_paused": True}),
    "rate limited": (GarminConnectTooManyRequestsError("429"), {"paused": False}),
    "rate limited, paused": (GarminConnectTooManyRequestsError("429"), {"paused": True}),
    "blocked": (Exception("403 forbidden"), {"paused": False, "tries": 3}),
    "blocked, paused": (Exception("403 forbidden"), {"paused": True}),
    # Dec 11: refused after one or two wrong passwords: turned away, not Garmin's lock.
    "turned away after a wrong password": (Exception("403 forbidden"), {"paused": False, "wrong_before": True, "failures": 1}),
    "rate limited after a wrong password": (GarminConnectTooManyRequestsError("429"), {"paused": False, "wrong_before": True, "failures": 2}),
    # Dec 25: the form shown again, then a refusal: probably the details, never stated as certain.
    "not accepted": (hosted._NotAccepted(), {"paused": False, "email": "a@b.co"}),
    "not accepted, inline": (hosted._NotAccepted(), {"paused": False, "inline": True, "failures": 1}),
    "Garmin down": (Exception("503 service unavailable"), {}),
    "timeout": (Exception("timed out"), {}),
    "other": (Exception("something odd"), {}),
}
for name, (exc, kw) in cases.items():
    en_html = render(hosted._signin_error, "en", exc=exc, flow="", **kw)
    ko_html = render(hosted._signin_error, "ko", exc=exc, flow="", **kw)
    check(f"{name}: Korean, with nothing left in English", bool(HANGUL.search(ko_html)) and not ENGLISH_RUN.findall(text_of(ko_html)),
          ENGLISH_RUN.findall(text_of(ko_html)))
    check(f"{name}: English is English, same links and buttons in both",
          not HANGUL.search(en_html) and re.findall(r'href="[^"]+"', en_html) == re.findall(r'href="[^"]+"', ko_html)
          and en_html.count("class=button") == ko_html.count("class=button") and en_html.count("<li>") == ko_html.count("<li>"),
          (re.findall(r'href="[^"]+"', en_html), re.findall(r'href="[^"]+"', ko_html)))
check("the wrong-password message says which password, in Korean", "Garmin Connect 비밀번호" in render(
    hosted._signin_error, "ko", exc=GarminConnectAuthenticationError("401"), flow=""))
check("a wrong password also says to check the keyboard (English letters, Caps Lock), in both languages",
      "키보드가 영어 입력" in render(hosted._signin_error, "ko", exc=GarminConnectAuthenticationError("401"), flow="")
      and "keyboard is typing English letters" in render(hosted._signin_error, "en", exc=GarminConnectAuthenticationError("401"), flow=""))
check("the reset button is Korean when it is a button", "Garmin 비밀번호 재설정" in render(
    hosted._signin_error, "ko", exc=GarminConnectAuthenticationError("401"), flow="", failures=2))
check("the address tried is shown back", "a@b.co" in render(
    hosted._signin_error, "ko", exc=GarminConnectAuthenticationError("locked"), flow="", email="a@b.co"))
tried = render(hosted._signin_error, "ko", exc=GarminConnectTooManyRequestsError("429"), flow="", paused=False, tries=3)
check("the number of other addresses tried is filled in", "2곳" in tried, text_of(tried))

print("\n== recovering from a wrong password (Dec 11)")
script = hosted._PASSWORD_SCRIPT
check("the form has the live keyboard hint, in both languages",
      "id=ime-hint" in en and "Your keyboard looks like it isn&rsquo;t typing English letters. Switch it and retype." in en
      and "키보드가 영어로 입력되지 않는 것 같아요" in ko)
check("the hint script watches both fields and records ime_warning with the field's name",
      'tap("ime_warning", null, {field: f[0]})' in script and '["email", email], ["password", input]' in script
      and 'email.addEventListener("input", imeCheck)' in script and 'input.addEventListener("input", imeCheck)' in script)
calls = re.findall(r"\btap\(([^;]*?)\);", script)
check("no tap the script sends carries a field's value: only words, the link, or the field's name",
      calls and all(".value" not in c and "email" not in c.replace('"email"', "") for c in calls)
      and "said[k] = extra[k]" in script and script.count(".value") == script.count("flow.value") + script.count("email.value")
      + script.count("f[1].value"), calls)
check("the value is only read to ask whether it has a non-English letter, never kept or sent",
      "wide(f[1].value)" in script and "sessionStorage.setItem(\"daash-garmin-email\", email.value)" in script
      and script.count("sessionStorage.setItem") == 1, "")
check("ime_warning and social_note_seen are taps the server accepts",
      {"ime_warning", "social_note_seen"} <= set(hosted.TAPS) and hosted.IME_FIELDS == ("email", "password"))
wrong = GarminConnectAuthenticationError("401")
for lang in ("en", "ko"):
    first = render(hosted._signin_error, lang, exc=wrong, flow="", inline=True, failures=1)
    check(f"{lang}: after one wrong password the reset is a button",
          "class=button data-tap=reset data-placement=after_failure data-failures=1" in first, first[:300])
    check(f"{lang}: and the Apple/Google note is there, counted when seen", "id=social-note" in first)
    check(f"{lang}: but Garmin's lock isn't mentioned until the second",
          ("Garmin locks accounts" not in first) if lang == "en" else ("잠" not in text_of(first)), text_of(first))
check("the Apple/Google note is Korean in a Korean page",
      "Apple 또는 Google로 로그인하시나요" in render(hosted._signin_error, "ko", exc=wrong, flow="", failures=1))
check("the note is not under the form for everyone", "id=social-note" not in en and "id=social-note" not in ko
      and "Apple or Google" not in en)
others = [render(hosted._signin_error, "en", exc=e, flow="", **kw) for e, kw in (
    (Exception("403 forbidden"), {"paused": False}), (GarminConnectTooManyRequestsError("429"), {"paused": False}),
    (GarminConnectAuthenticationError("account locked"), {}), (Exception("timed out"), {}),
    (Exception("403 forbidden"), {"paused": False, "wrong_before": True, "failures": 1}))]
check("the note only follows a wrong password, not a refusal, the lock or a timeout",
      not any("id=social-note" in o for o in others))
hosted.SOCIAL_NOTE_AFTER_WRONG = False
check("GARMIN_SOCIAL_NOTE_AFTER_WRONG=0 turns it off", "id=social-note" not in render(
    hosted._signin_error, "en", exc=wrong, flow="", failures=1))
hosted.SOCIAL_NOTE_AFTER_WRONG = True
check("it does not depend on GARMIN_SOCIAL_NOTE", hosted.SOCIAL_SIGNIN_NOTE is False and hosted.SOCIAL_NOTE_AFTER_WRONG)
retry = render(hosted._password_form, "ko", flow="abc", email="a@b.co", reveal=True)
check("the retry form shows the password through the eye, with the email kept",
      re.search(r"id=password name=password type=text\b", retry) is not None and "aria-pressed=true" in retry
      and 'aria-label="비밀번호 숨기기"' in retry and 'value="a@b.co"' in retry)
check("the first form keeps it hidden", re.search(r"id=password name=password type=password\b", ko) is not None)
groups = {a: hosted._email_domain_group(a) for a in (
    "x@gmail.com", "X@GMail.com", "x@googlemail.com", "x@naver.com", "x@hanmail.net", "x@daum.net",
    "x@nate.com", "x@kakao.com", "x@example.com", "x@gmail.co", "", "not-an-address")}
check("email_domain_group is gmail, kr_portal or other",
      [groups[a] for a in groups] == ["gmail"] * 3 + ["kr_portal"] * 5 + ["other"] * 4, groups)
check("and never the address or any part of it", all(g in ("gmail", "kr_portal", "other") for g in groups.values()))

print("\n== the code step, expired pages and Allow")
code_ko = render(hosted._code_form, "ko", pending_id="p1")
check("the code form is Korean, nothing left in English", "인증 코드 입력" in code_ko and not ENGLISH_RUN.findall(text_of(code_ko))
      and 'action=/mfa' in code_ko and 'name=pending value="p1"' in code_ko, ENGLISH_RUN.findall(text_of(code_ko)))
check("and English as it was", "Enter your code" in render(hosted._code_form, "en", pending_id="p1"))
exp_ko = render(hosted._request_expired, "ko", flow="")
check("the timed-out page is Korean and names the app", "로그인 시간이 초과되었어요" in exp_ko and "Claude or ChatGPT" in exp_ko
      and not ENGLISH_RUN.findall(text_of(exp_ko).replace("Claude or ChatGPT", "")), text_of(exp_ko))
check("and English as it was", "This sign-in timed out" in render(hosted._request_expired, "en", flow=""))
check("the expired-request page is Korean", "이 요청은 만료되었거나" in render(hosted._consent_expired, "ko"))


class Params:
    redirect_uri = "https://claude.ai/api/mcp/auth_callback"


parked = {"params": Params(), "client_name": "Claude", "client_id": "c1"}
allow_ko = render(hosted._consent_page, "ko", consent_token="tok", parked=parked)
allow_en = render(hosted._consent_page, "en", consent_token="tok", parked=parked)
check("the Allow page: English as it was", "Connect Daash to Claude?" in allow_en and ">Allow</button>" in allow_en
      and "How did you hear about Daash?" in allow_en)
check("the Allow page is Korean", "Daash를 Claude에 연결할까요?" in allow_ko and ">허용</button>" in allow_ko
      and ">취소</button>" in allow_ko and "Daash를 어떻게 알게 되셨나요?" in allow_ko, text_of(allow_ko)[:300])
check("with the question's choices, brand names kept", ">ChatGPT</span>" in allow_ko and ">다른 AI</span>" in allow_ko
      and ">지인</span>" in allow_ko and ">기타</span>" in allow_ko)
brands = "ChatGPT Claude Gemini Grok Perplexity"  # the choices that are product names, kept as they are
check("no untranslated English sentence in it", not ENGLISH_RUN.findall(text_of(allow_ko).replace(brands, "")),
      ENGLISH_RUN.findall(text_of(allow_ko).replace(brands, "")))
check("the answers still post the same values", 'name=decision value=allow' in allow_ko and 'name=heard' in allow_ko
      and 'value="chatgpt"' in allow_ko and 'name=ai_prompt' in allow_ko and 'name=consent value="tok"' in allow_ko)

print("\n== no app link on the Allow page after Garmin's sign-in (Dec 21)")
garmin_ko = render(hosted._consent_page, "ko", consent_token="tok", parked=parked, garmin=True)
garmin_en = render(hosted._consent_page, "en", consent_token="tok", parked=parked, garmin=True)
check("English: no app button or home-screen steps", "Open your plan in the Daash app" not in garmin_en
      and "class=app-link" not in garmin_en and "Add to Home Screen" not in garmin_en)
check("Korean: the same", "Daash 앱에서 내 훈련 계획 열기" not in garmin_ko and "class=app-link" not in garmin_ko
      and "홈 화면에 추가" not in garmin_ko)
quiet_en = render(lambda: hosted._app_link_block("official_page", quiet=True), "en")
quiet_ko = render(lambda: hosted._app_link_block("official_page", quiet=True), "ko")
check("the quiet line (official page) in Korean: nothing in English, same link as in English",
      "훈련 계획은 Daash 앱에서도 볼 수 있어요." in quiet_ko and ">Daash 앱 열기</a>" in quiet_ko
      and not ENGLISH_RUN.findall(text_of(quiet_ko))
      and re.findall(r'href="(https://daash.run/app[^"]*)"', quiet_ko)
      == re.findall(r'href="(https://daash.run/app[^"]*)"', quiet_en) != [], text_of(quiet_ko))
block_ko = render(lambda: hosted._app_link_block("official_page", "ios"), "ko")
check("the block alone, on an iPhone, in Korean: the Safari steps only, nothing in English",
      "Safari" in block_ko and "Chrome" not in block_ko and not ENGLISH_RUN.findall(text_of(block_ko)), text_of(block_ko))

print("\n== the events say which language the page was in")


async def events_lang(query: str) -> tuple[dict, dict]:
    r = request(query, {"user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148 Safari/604.1"})
    i18n.use(r)
    return hosted._with_source(r, {}), hosted._signin_context(r, "")


ko_with, ko_ctx = asyncio.run(events_lang("lang=ko"))
en_with, en_ctx = asyncio.run(events_lang("lang=en"))
check("sign_in_shown and connected carry lang", ko_with.get("lang") == "ko" and en_with.get("lang") == "en", (ko_with, en_with))
check("and so do the failure events", ko_ctx.get("lang") == "ko" and en_ctx.get("lang") == "en", ko_ctx)
check("nothing else about the person is added", set(ko_ctx) <= {"via", "login_route", "device", "browser", "os", "country", "lang", "app", "ai_client"},
      set(ko_ctx))
check("outside the sign-in pages no lang is added", "lang" not in hosted._with_source(request(""), {}))

print("\n== the context")


async def after() -> str:
    return i18n.current()


check("one request's language doesn't reach the next", asyncio.run(after()) == "en")

print("\nall checks passed" if not failures else f"\n{failures} FAILED")
raise SystemExit(1 if failures else 0)
