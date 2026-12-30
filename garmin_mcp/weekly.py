"""The Monday email: last week in a line and one thing it showed, this week at a glance, and the way back in.

Two-thirds of people a week into Daash are still using it; the quieter third
drift off between runs. One short email on a Monday morning, from their own
Garmin, is the reminder: what they did, what's next, and a question to ask.
Built from the plan card's own answer (get_plan), so it says nothing the card
wouldn't, and sent only when there is something to say.
"""

from __future__ import annotations

import html
import re
from datetime import date, timedelta
from typing import Any, Callable
from urllib.parse import quote

from .domain import plan_frame

DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
# The kinds of session worth naming as the week's key one, most important first.
KEY_TYPES = ("race", "long", "threshold", "intervals", "sub")


def _km(value: Any) -> str:
    r = round(float(value or 0), 1)
    return str(int(r)) if r == int(r) else f"{r:.1f}"


def _name(session: dict[str, Any]) -> str:
    """A session's name as it reads on the watch, without the plan code after the dot."""
    name = re.sub(r"\s*·\s*[A-Z0-9]{1,4}\s*$", "", str(session.get("name") or "").strip())
    name = re.sub(r"(\d)\s*[x×]\s*(\d)", "\\1 × \\2", name)
    return re.sub(r"(\d)(km|k|mi)\b", lambda m: f"{m.group(1)} {'km' if m.group(2) == 'k' else m.group(2)}", name) or "Session"


def _week(answer: dict[str, Any], starts: date) -> dict[str, Any] | None:
    return next((w for w in answer.get("weeks") or [] if isinstance(w, dict) and w.get("starts") == starts.isoformat()), None)


def _keys(week: dict[str, Any] | None, today: date) -> list[dict[str, Any]]:
    """A week's key sessions still to come, at most two, in the order they come."""
    ahead = [x for x in (week or {}).get("sessions") or [] if isinstance(x, dict)
             and x.get("status") in ("ahead", "today") and x.get("date", "") >= today.isoformat()]
    ranked = sorted((x for x in ahead if x.get("type") in KEY_TYPES), key=lambda x: (
        KEY_TYPES.index(x.get("type")), -float(x.get("planned_km") or 0)))[:2]
    out = []
    for best in sorted(ranked, key=lambda x: x["date"]):
        day = date.fromisoformat(best["date"])
        out.append({"date": best["date"], "day": DAY_NAMES[day.weekday()], "name": _name(best),
                    "km": _km(best["planned_km"]) if best.get("planned_km") else None})
    return out


def _block(answer: dict[str, Any], monday: date | None = None, frame: Any = None) -> dict[str, Any] | None:
    """The block under way: its short name, which week of how many, and how it's gone so far.

    The week and the total are the plan frame's, the same the app's Plan, Block and Today and the Coach
    say (a week's place in the whole plan, not in the block Garmin counts on its own): the leading plan's
    frame when given, else the Garmin calendar's. Garmin's own block count only when there is no frame."""
    plan = answer.get("current_plan")
    if not isinstance(plan, dict):
        return None
    name = str(plan.get("name") or plan.get("goal") or "").split(":")[0].strip()
    week, total = plan.get("week"), plan.get("weeks_total")
    if monday:
        frame = frame or plan_frame.from_garmin(answer, plan_frame.season_of(answer))
        if frame and frame.number(monday):
            week, total = frame.number(monday), frame.total
    if not name and not week:
        return None
    return {"name": name or None, "week": week, "weeks": total, "percent": answer.get("completion_percent")}


NUMBERS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
# Sessions worth comparing with the last one of the same kind: same type, so like for like.
COMPARED = ("threshold", "intervals", "sub", "long")


def _pace(value: Any) -> int | None:
    """Seconds per km from "5:09 /km"."""
    m = re.match(r"\s*(\d+):(\d{2})", str(value or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _reps(session: dict[str, Any]) -> int:
    """Work reps in a session's shape, strides left out."""
    return sum(1 for p in session.get("shape") or [] if isinstance(p, dict)
               and p.get("k") == "work" and float(p.get("km") or 0) >= 0.4)


def _count(n: int) -> str:
    return NUMBERS[n] if 0 <= n < len(NUMBERS) else str(n)


def _done(week: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [x for x in (week or {}).get("sessions") or [] if isinstance(x, dict) and x.get("status") == "done"]


def _insight(answer: dict[str, Any], monday: date, ride: bool) -> str | None:
    """One thing last week showed, in a sentence, from the numbers already on the card. None when
    nothing stands out: a made-up insight is worse than none."""
    last_start = monday - timedelta(days=7)
    weeks = sorted((w for w in answer.get("weeks") or [] if isinstance(w, dict)
                    and str(w.get("starts") or "") <= last_start.isoformat()), key=lambda w: w["starts"])
    if not weeks or weeks[-1].get("starts") != last_start.isoformat():
        return None
    last, earlier = weeks[-1], weeks[:-1]

    def ago(then: dict[str, Any]) -> str:
        gap = (last_start - date.fromisoformat(then["_week"])).days // 7
        return "the week before" if gap <= 1 else f"{_count(gap)} weeks before"

    def day_of(x: dict[str, Any]) -> str:
        return DAY_NAMES[date.fromisoformat(x["date"]).weekday()]

    # 1. A hard session against the last one of its kind: more reps or quicker, at what heart rate.
    if answer.get("source") != "log":
        hard = sorted((x for x in _done(last) if x.get("type") in COMPARED and x.get("actual_bpm")
                       and _pace(x.get("actual_pace"))), key=lambda x: COMPARED.index(x["type"]))
        for now in hard:
            before = [x | {"_week": w["starts"]} for w in earlier for x in _done(w) if x.get("type") == now["type"]
                      and x.get("actual_bpm") and _pace(x.get("actual_pace"))]
            if not before:
                continue
            then = before[-1]
            bpm, dhr = int(now["actual_bpm"]), int(now["actual_bpm"]) - int(then["actual_bpm"])
            dpace = _pace(now["actual_pace"]) - _pace(then["actual_pace"])
            more = _reps(now) - _reps(then)
            hr = "the same heart rate as" if dhr >= -1 else f"{-dhr} bpm lower than"
            lead, was = f"{day_of(now)}'s {_name(now)}", f"{_name(then)} {ago(then)}"
            if more > 0 and dhr <= 1:
                return f"{lead} averaged {bpm} bpm, {hr} {was}, with {_count(more)} more rep{'s' if more > 1 else ''}."
            similar = more == 0 and abs(float(now.get("actual_km") or 0) - float(then.get("actual_km") or 0)) \
                <= 0.15 * max(float(then.get("actual_km") or 0), 1)
            if similar and dhr <= 1 and dpace <= -5:
                return f"{lead} was {-dpace} s/km quicker than {was}, at {hr.removesuffix(' as').removesuffix(' than')}."
            if similar and dhr >= 5 and dpace >= -2:
                return (f"{lead} averaged {bpm} bpm, {dhr} higher than {was} at the same pace: tiredness, heat or "
                        "hills can do that, so check how you've recovered before the next hard day.")

        # 2. Easy runs: the same pace for fewer beats, or more beats for the same pace.
        def easy(ws: list[dict[str, Any]]) -> tuple[float, float, float] | None:
            runs = [x for w in ws for x in _done(w) if x.get("type") == "easy" and x.get("kind") == "run"
                    and x.get("actual_bpm") and _pace(x.get("actual_pace")) and x.get("actual_km")]
            km = sum(float(x["actual_km"]) for x in runs)
            if len(runs) < 2 or km <= 0:
                return None
            return (km, sum(float(x["actual_bpm"]) * float(x["actual_km"]) for x in runs) / km,
                    sum(_pace(x["actual_pace"]) * float(x["actual_km"]) for x in runs) / km)
        now_easy, then_easy = easy([last]), easy(earlier)
        if not ride and now_easy and then_easy:
            dhr, dpace = round(now_easy[1] - then_easy[1]), round(now_easy[2] - then_easy[2])
            if dhr <= -3 and dpace <= 3:
                return (f"Easy runs averaged {round(now_easy[1])} bpm, {-dhr} lower than the weeks before at "
                        f"{'the same pace' if dpace >= -3 else 'a quicker pace'}: the easy running is paying off.")
            if dhr >= 4 and dpace >= -3:
                return (f"Easy runs averaged {round(now_easy[1])} bpm, {dhr} higher than the weeks before at the same "
                        "pace or slower: worth keeping them truly easy this week.")

    # 3. The biggest week, or the longest run, of the weeks on the card.
    field = "ride_km" if ride else "run_km"
    before_km = [float(w.get(field) or 0) for w in earlier if float(w.get(field) or 0) > 0]
    now_km = float(last.get(field) or 0)
    if len(before_km) >= 2 and now_km >= max(before_km) + 1:
        return (f"Your biggest week of the last {_count(len(earlier) + 1)}, "
                f"{_km(now_km - before_km[-1])} km up on the one before." if float(earlier[-1].get(field) or 0) > 0
                else f"Your biggest week of the last {_count(len(earlier) + 1)}.")
    kind = "ride" if ride else "run"

    def outings(w: dict[str, Any]) -> list[dict[str, Any]]:
        return [x for x in (w.get("sessions") or []) + (w.get("extra") or []) if isinstance(x, dict)
                and x.get("kind") == kind and x.get("actual_km") and x.get("status") in ("done", "logged", None)]
    # A session saved as several recordings is no one run of that length (Dec 24).
    single = [x for x in outings(last) if not (x.get("match") or {}).get("runs")]
    longest = max(single, key=lambda x: float(x["actual_km"]), default=None)
    before_long = [float(x["actual_km"]) for w in earlier for x in outings(w)]
    if longest and len(earlier) >= 2 and before_long and float(longest["actual_km"]) >= max(before_long) + 0.5:
        return (f"{day_of(longest)}'s {_km(longest['actual_km'])} km was your longest {kind} "
                f"in {_count(len(earlier) + 1)} weeks.")
    return None


def _ref(x: dict[str, Any]) -> dict[str, Any]:
    """A session as the email names it: its date, day, name and distance."""
    day = date.fromisoformat(x["date"])
    return {"date": x["date"], "day": DAY_NAMES[day.weekday()], "name": _name(x),
            "km": _km(x["planned_km"]) if x.get("planned_km") else None}


def _remaining(week: dict[str, Any] | None, today: date) -> list[dict[str, Any]]:
    """A week's sessions still to come (today's included), in date order."""
    return sorted((x for x in (week or {}).get("sessions") or [] if isinstance(x, dict)
                   and x.get("status") in ("ahead", "today") and x.get("date", "") >= today.isoformat()),
                  key=lambda x: x["date"])


def is_empty(answer: Any) -> bool:
    """A real answer with no plan and no runs or rides in any week it shows: someone connected
    with nothing yet to say. An error or an answer that isn't one is not empty, just unread."""
    if not isinstance(answer, dict) or "error" in answer or answer.get("source") != "log":
        return False
    return not any(float(w.get(k) or 0) for w in answer.get("weeks") or [] if isinstance(w, dict)
                   for k in ("run_km", "ride_km", "runs", "rides"))


def summary(answer: Any, today: date, frame: Any = None) -> dict[str, Any] | None:
    """What Monday's email says, from a get_plan answer. None when there's nothing to say.
    `frame` is the leading plan's (native.leading_frame), for a plan made in the app."""
    if not isinstance(answer, dict) or "error" in answer:
        return None
    monday = today - timedelta(days=today.weekday())
    last, this = _week(answer, monday - timedelta(days=7)), _week(answer, monday)
    following = _week(answer, monday + timedelta(days=7))
    logged = answer.get("source") == "log"
    ride = answer.get("primary") == "ride"

    last_line, last_km, done, planned = None, None, None, None
    if last:
        km = last.get("ride_km" if ride else "run_km") or 0
        count = last.get("rides" if ride else "runs")
        last_km = _km(km) if km else None
        if not logged and last.get("planned"):
            planned, done = last.get("planned") or 0, last.get("done") or 0
            last_line = f"{done} of {planned} planned sessions done" + (f", {_km(km)} km {'ridden' if ride else 'run'}" if km else "")
            if done == planned:
                last_line = f"Every planned session done" + (f", {_km(km)} km {'ridden' if ride else 'run'}" if km else "")
        elif km:
            things = "rides" if ride else "runs"
            last_line = (f"{count} {things}, " if count else "") + f"{_km(km)} km"

    keys, planned_week, schedule, coming = [], None, [], []
    if this and not logged:
        coming = _remaining(this, today)
        if coming:
            planned_week = {"sessions": len(coming), "km": sum(float(x.get("planned_km") or 0) for x in coming)}
            keys = _keys(this, today)
            key_at = {(k["date"], k["name"]) for k in keys}
            # Only the days still to come, today first: a rest day that has passed is not news.
            for offset in range(today.weekday(), 7):
                day = monday + timedelta(days=offset)
                items = [{"name": _name(x), "key": (x.get("date"), _name(x)) in key_at or x.get("type") in KEY_TYPES,
                          # "11 km easy" says its distance already; "Sub-T 3 × 3 km" doesn't say its total.
                          "km": _km(x["planned_km"]) if x.get("planned_km")
                          and f"{_km(x['planned_km'])} km" not in _name(x) else None}
                         for x in coming if x.get("date") == day.isoformat()]
                schedule.append({"day": DAY_NAMES[offset][:3], "date": day.isoformat(), "items": items})

    if not last_line and not planned_week:
        return None
    nxt_week = _remaining(following, monday + timedelta(days=7)) if following and not logged else []
    races = [x for x in coming + nxt_week if x.get("type") == "race"]
    race = None
    if races:
        race = _ref(races[0]) | {"next_week": races[0] in nxt_week}
    key_now = next((x for x in coming if x.get("type") in KEY_TYPES), None)
    return {
        "last_week": last_line,
        "last_week_km": last_km,
        "done": done,
        "planned": planned,
        "insight": _insight(answer, monday, ride) if last_line else None,
        "key_sessions": keys,
        "next_key": _ref(key_now) if key_now else None,
        "next_session": _ref(coming[0]) if coming else None,
        "next_race": race,
        "this_week": planned_week and {"sessions": planned_week["sessions"], "km": _km(planned_week["km"])},
        "schedule": schedule or None,
        "block": None if logged else _block(answer, monday, frame),
        "next_week": _keys(following, monday + timedelta(days=7)) if following and not logged else [],
        "no_plan": logged,
        "sport": "riding" if ride else "running",
        # Garmin's credit, "Garmin [device model]", as the plan's answer carries it (Nov 10).
        "credit": str(answer.get("credit") or "Garmin"),
    }


def _short(name: str) -> str:
    """A session's name for a subject line: "Long 19 km w 4 × 2 km sub-T" is "Long 19 km"."""
    return re.split(r"\s+(?:w|with|\+)\s+", name, maxsplit=1)[0]


# Both apps open a new chat with the question already typed, from a link.
ASK_LINKS = {"Claude": "https://claude.ai/new?q=", "ChatGPT": "https://chatgpt.com/?q="}
# Replies go to hello@daash.run, which is passed on to Bart's inbox.
FEEDBACK = "Got feedback or an idea for Daash? Just reply to this email. It comes straight to me. Bart"
# What the email's button asks, by kind: a plan to build, or the week so far.
QUESTIONS = {
    "plan": "Build me a training plan from my recent running and put it on my Garmin.",
    "week": "How's my training going this week?",
    "run": "How did my last run go?",
    "crew": "Start a Daash crew for me and the friends I run with.",
}
# For someone in no crew yet: crews are how Daash spreads between friends, and
# two weeks after they launched 3 people had opened one (Nov 2).
CREW_LINE = "Run with friends? Start a Daash crew and see who's running when, and which runs you could do together."
# The page that explains crews, for anyone wondering before they start one.
CREW_PAGE = "https://daash.run/crews?utm_source=weekly-email&utm_medium=email&utm_campaign=crews"


# Nov 16: the email leads into the Daash app. Every link carries where it came
# from (utm_source) and which link it was, for weekly_email_clicked and the
# app's own events.
LINKS = ("primary_button", "ai_link", "day_row")
UTM = "utm_source=weekly_email&utm_medium=email"
# Dec 2: which email a click came from, so the reworked one can be compared with the one
# before it. Links already in inboxes carry no variant and count as the first.
VARIANT = "v2"
EMPTY_VARIANT = "empty"
VARIANTS = ("v1", VARIANT, EMPTY_VARIANT)
BUTTON = "See this week in the app"
# Someone with nothing planned has no week to see: the app's Plan tab offers to build one.
BUTTON_NO_PLAN = "Build a plan in the app"
BUTTON_EMPTY = "Get a plan on your watch"


def email_links(base: str, fingerprint: str, signature: str, week: str,
                code: str | None = None, variant: str = VARIANT) -> tuple[Callable[..., str], Callable[[str, str], str]]:
    """(into the app, into a chat): the email's links, each by way of Daash so the click is counted.

    `code` is a single-use sign-in code made when the email is sent; it works for a week
    (hosted.weekly_link_lifetime), after which the app asks to sign in and then goes where
    the link was going.
    """
    who = f"u={fingerprint}&s={signature}&w={week}&var={variant}"

    def into_app(link: str, day: str | None = None, session: bool = False) -> str:
        return (f"{base}/email/open?{who}&link={link}" + (f"&d={day}" if day else "")
                + ("&v=session" if session else "") + (f"&c={code}" if code else "") + f"&{UTM}")

    def into_chat(app: str, kind: str) -> str:
        return f"{base}/email/ask?{who}&a={app.lower()}&q={kind}&link=ai_link&{UTM}"

    return into_app, into_chat


def ask_link(app: str, kind: str) -> str:
    """The chat link itself: a new chat in that app with the question typed."""
    return ASK_LINKS[app] + quote(f"Ask Daash: {QUESTIONS[kind]}")


def credit_line(device: Any = None) -> str:
    """Garmin's credit for what an email says from someone's Garmin data:
    "Based in part on data from your Garmin Forerunner 265"."""
    from .share import attribution
    return f"Based in part on data from your {attribution(device)}."


def _when(ref: dict[str, Any]) -> str:
    """The day a session or race falls on; "next Sunday" for next week's, which "Sunday" alone would misplace."""
    return f"next {ref['day']}" if ref.get("next_week") else ref["day"]


def subject_for(s: dict[str, Any]) -> str:
    """The subject: the next key session and its day. With none left this week but a race this
    or next week, the race; with no key session at all, the next session of any kind."""
    key, race, nxt = s.get("next_key"), s.get("next_race"), s.get("next_session")
    if key:
        return f"{_short(key['name'])} on {key['day']}"
    if race:
        return f"{_short(race['name'])} is on {_when(race)}"
    if nxt:
        return f"{_short(nxt['name'])} on {nxt['day']}"
    return "Your week ahead"


def preheader_for(s: dict[str, Any]) -> str:
    """The line a mail app shows after the subject. A race coming: the next session, then the race.
    Otherwise the week's size and the next session."""
    nxt, race, total = s.get("next_session"), s.get("next_race"), s.get("this_week") or {}
    if race:
        return (f"{_short(nxt['name'])} first. " if nxt else "") + f"{_short(race['name'])} is {_when(race)}."
    if nxt:
        return ((f"{total['sessions']} sessions, {total['km']} km. " if total else "")
                + f"{_short(nxt['name'])} on {nxt['day']}.")
    return ""


def opening(s: dict[str, Any]) -> str:
    """One sentence on the next session and the week's key session."""
    nxt, key = s.get("next_session"), s.get("next_key")
    if nxt and key and (nxt["date"], nxt["name"]) == (key["date"], key["name"]):
        return f"Next up is {nxt['name']} on {nxt['day']}, the key session of the week."
    if nxt and key:
        return f"Next up is {nxt['name']} on {nxt['day']}. The key session of the week is {key['name']} on {key['day']}."
    if nxt:
        return f"Next up is {nxt['name']} on {nxt['day']}."
    return ""


def last_week_sentence(s: dict[str, Any]) -> str:
    """Last week in a sentence, with the insight when there is one (never an invented one)."""
    if s.get("planned") and s.get("done") is not None:
        line = f"Last week you did {s['done']} of {s['planned']}" + (f", {s['last_week_km']} km." if s.get("last_week_km") else ".")
    elif s.get("last_week"):
        line = f"Last week: {s['last_week']}."
    else:
        return ""
    return line + (f" {s['insight']}" if s.get("insight") else "")


def race_next_week(s: dict[str, Any]) -> str:
    race = s.get("next_race")
    return f"{race['name']} is next week, on {race['day']}." if race and race.get("next_week") else ""


_HIDDEN = "display:none;max-height:0;overflow:hidden;opacity:0;mso-hide:all;font-size:1px;line-height:1px;color:#F7F8FA"


def _page(body: str, unsubscribe: str, credit: str | None, preheader: str = "") -> str:
    e = html.escape
    hidden = (f"<div style=\"{_HIDDEN}\">{e(preheader)}" + "&nbsp;&zwnj;" * 40 + "</div>") if preheader else ""
    return (
        "<!doctype html><html><body style=\"margin:0;background:#F7F8FA\">" + hidden +
        "<div style=\"max-width:520px;margin:0 auto;padding:28px 20px;font:16px/1.55 -apple-system,'Segoe UI',Helvetica,Arial,sans-serif;color:#161B26\">"
        "<div style=\"font-weight:900;font-style:italic;font-size:24px;color:#E0312A;margin-bottom:14px\">Daash</div>"
        f"{body}"
        f"<p style=\"margin:22px 0 0;color:#5B6270\">{e(FEEDBACK)}</p>"
        "<p style=\"margin:28px 0 0;font-size:13px;color:#5B6270\">"
        + (f"{e(credit)}<br>" if credit else "")
        + "You get this because you connected Daash to your Garmin. "
        f"<a href=\"{e(unsubscribe)}\" style=\"color:#5B6270\">Stop these emails</a>.</p>"
        "</div></body></html>"
    )


def _button(url: str, label: str) -> str:
    return (f"<p style=\"margin:8px 0 0\"><a href=\"{html.escape(url)}\" style=\"display:inline-block;"
            f"background:#E0312A;color:#fff;text-decoration:none;font-weight:600;padding:11px 18px;border-radius:10px\">"
            f"{html.escape(label)}</a></p>")


def compose(s: dict[str, Any], unsubscribe: str, app: str | None = None,
            ask: Callable[[str, str], str] = ask_link, in_crew: bool = True,
            into_app: Callable[..., str] | None = None) -> tuple[str, str, str]:
    """(subject, plain text, html) for one person's Monday email.

    `ask` makes each app's link from the app and the kind of question, so the
    sender can route it through a page that counts the click. Someone in no
    crew gets a line asking them to start one. With `into_app` (Nov 16), the
    one button opens the week in the Daash app, each day of the week opens
    that day, and asking in Claude or ChatGPT is a plain link under it.
    Dec 2: short and in km; the subject names the next key session, the Garmin
    credit moves to the footer.
    """
    subject = subject_for(s)
    preheader = preheader_for(s)
    block = s.get("block") or {}
    context = " · ".join(x for x in (
        block.get("name"),
        f"week {block['week']} of {block['weeks']}" if block.get("week") and block.get("weeks") else None,
        f"{block['percent']}% of sessions done so far" if block.get("percent") is not None else None) if x)
    kind = "plan" if s.get("no_plan") else "week"
    question = QUESTIONS[kind]
    chosen = {a: ask(a, kind) for a in ([app] if app in ASK_LINKS else ASK_LINKS)}
    lead, last_week, race = opening(s), last_week_sentence(s), race_next_week(s)
    total = s.get("this_week") or {}
    head = f"This week · {total['km']} km" if total else "This week"
    credit = credit_line(s.get("credit"))

    parts: list[str] = [p for p in (lead, context) if p]
    if s.get("schedule"):
        rows = [f"{d['day']}  " + (" + ".join(i["name"] + (f" ({i['km']} km)" if i.get("km") else "") for i in d["items"])
                                   or "Rest") for d in s["schedule"]]
        parts.append(head + "\n" + "\n".join(rows))
    if last_week or race:
        parts.append(" ".join(x for x in (last_week, race) if x))
    if s.get("no_plan"):
        parts.append(f"Nothing planned this week. Ask Daash to build you a plan from your recent {s['sport']}, "
                     "and every session goes on your watch.")
    named = app if app in ASK_LINKS else "your AI"
    ask_words = f"Ask for a plan in {named}" if s.get("no_plan") else f"Ask about it in {named}"
    if into_app:
        parts.append(f"{BUTTON_NO_PLAN if s.get('no_plan') else BUTTON}: {into_app('primary_button')}\n"
                     f"{ask_words}: {ask(app if app in ASK_LINKS else 'choose', kind)}")
    else:
        parts.append(f"Ask Daash: {question}\n" + "\n".join(f"{a}: {u}" for a, u in chosen.items()))
    crew_links = {} if in_crew else {a: ask(a, "crew") for a in chosen}
    if crew_links:
        parts.append(CREW_LINE + "\n" + "\n".join(f"{a}: {u}" for a, u in crew_links.items())
                     + f"\nHow crews work: {CREW_PAGE}")
    parts.append(FEEDBACK)
    foot = f"{credit}\nYou get this because you connected Daash to your Garmin. Stop these emails: {unsubscribe}"
    text = "\n\n".join(parts) + "\n\n—\nDaash\n" + foot + "\n"

    # HTML, styled inline for email.
    e = html.escape
    body = f"<p style=\"margin:0 0 {'6' if context else '16'}px\">{e(lead)}</p>" if lead else ""
    if context:
        body += f"<p style=\"margin:0 0 16px;font-size:13px;color:#5B6270\">{e(context)}</p>"
    if s.get("schedule"):
        rows = ""
        for d in s["schedule"]:
            if d["items"]:
                cell = "<br>".join((f"<strong>{e(i['name'])}</strong>" if i.get("key") else e(i["name"]))
                                   + (f" <span style=\"color:#5B6270\">· {e(i['km'])} km</span>" if i.get("km") else "")
                                   for i in d["items"])
            else:
                cell = "<span style=\"color:#9AA1AD\">Rest</span>"
            if into_app and d.get("date"):
                # Each day opens that day in the app: its session, or the week on a rest day.
                href = e(into_app("day_row", d["date"], session=bool(d["items"])))
                link = f"<a href=\"{href}\" style=\"color:inherit;text-decoration:none;display:block\">"
                rows += (f"<tr><td style=\"padding:7px 10px 7px 0;color:#5B6270;vertical-align:top;width:44px\">{link}{e(d['day'])}</a></td>"
                         f"<td style=\"padding:7px 0;vertical-align:top\">{link}{cell}</a></td></tr>")
            else:
                rows += (f"<tr><td style=\"padding:7px 10px 7px 0;color:#5B6270;vertical-align:top;width:44px\">{e(d['day'])}</td>"
                         f"<td style=\"padding:7px 0;vertical-align:top\">{cell}</td></tr>")
        body += (f"<p style=\"margin:0 0 6px;font-weight:600\">{e(head)}</p>"
                 "<table role=\"presentation\" style=\"width:100%;border-collapse:collapse;margin:0 0 16px;"
                 "border-top:1px solid #E6E8EC;font-size:15px\">" + rows + "</table>")
    if last_week or race:
        body += f"<p style=\"margin:0 0 16px\">{e(' '.join(x for x in (last_week, race) if x))}</p>"
    if s.get("no_plan"):
        body += (f"<p style=\"margin:0 0 16px\">Nothing planned this week. Ask Daash to build you a plan from your "
                 f"recent {e(s['sport'])}, and every session goes on your watch.</p>")
    label = "Ask Daash to build a plan" if s.get("no_plan") else "Ask Daash about your week"
    if into_app:
        # The app first, as the one button; the chat under it, a plain link.
        body += (_button(into_app('primary_button'), BUTTON_NO_PLAN if s.get('no_plan') else BUTTON)
                 + f"<p style=\"margin:10px 0 0;font-size:14px\"><a href=\"{e(ask(app if app in ASK_LINKS else 'choose', kind))}\" "
                 f"style=\"color:#5B6270\">{e(ask_words)}</a></p>")
    elif len(chosen) == 1:
        (only, url), = chosen.items()
        body += _button(url, f"{label} in {only}")
    else:
        body += (f"<p style=\"margin:8px 0 0\">{label}: "
                 + " · ".join(f"<a href=\"{e(u)}\" style=\"color:#E0312A;font-weight:600\">in {e(a)}</a>" for a, u in chosen.items())
                 + "</p>")
    if crew_links:
        body += (f"<p style=\"margin:22px 0 0\">{e(CREW_LINE)} "
                 + " · ".join(f"<a href=\"{e(u)}\" style=\"color:#E0312A;font-weight:600\">"
                              f"Start a crew{'' if len(crew_links) == 1 else ' in ' + e(a)}</a>" for a, u in crew_links.items())
                 + f" · <a href=\"{e(CREW_PAGE)}\" style=\"color:#5B6270\">How crews work</a></p>")
    return subject, text, _page(body, unsubscribe, credit, preheader)


EMPTY_SUBJECT = "Your first week in Daash"


def compose_empty(unsubscribe: str, into_app: Callable[..., str] | None = None) -> tuple[str, str, str]:
    """(subject, plain text, html) for someone connected a week or more with no plan and no
    runs: one note, once, and one button. Nothing here is drawn from their Garmin data, so
    it carries no Garmin credit."""
    lead = ("You connected Daash to your Garmin, and there's nothing in it yet. Get a plan and every "
            "session goes on your watch.")
    url = into_app("primary_button") if into_app else "https://daash.run/"
    foot = f"You get this because you connected Daash to your Garmin. Stop these emails: {unsubscribe}"
    text = "\n\n".join([lead, f"{BUTTON_EMPTY}: {url}", FEEDBACK]) + "\n\n—\nDaash\n" + foot + "\n"
    body = f"<p style=\"margin:0 0 16px\">{html.escape(lead)}</p>" + _button(url, BUTTON_EMPTY)
    return EMPTY_SUBJECT, text, _page(body, unsubscribe, None, "Get a plan on your watch.")


# The first activity from Garmin, to someone who signed up through Garmin's own
# page: their first day looked empty, as Garmin sends only what syncs after
# connecting, and some left then (Oct 30). This says it's arrived.
_NOUNS = (("swim", "swim"), ("cycl", "ride"), ("bik", "ride"), ("ride", "ride"), ("run", "run"),
          ("walk", "walk"), ("hik", "hike"), ("strength", "workout"))


def _noun(type_key: str) -> str:
    key = (type_key or "").lower()
    return next((noun for part, noun in _NOUNS if part in key), "activity")


def compose_first_run(activity: dict[str, Any], unsubscribe: str, app: str | None = None,
                      ask: Callable[[str, str], str] = ask_link, history: str | None = None) -> tuple[str, str, str]:
    """(subject, plain text, html) for the email that someone's first activity has arrived.

    `activity` is Garmin's summary as it was pushed. `history` is the link to
    add their past runs from Garmin Connect's CSV, when there is one.
    """
    noun = _noun(str(activity.get("activityType") or ""))
    km = activity.get("distanceInMeters")
    seconds = activity.get("durationInSeconds")
    bits = []
    if isinstance(km, (int, float)) and km >= 100 and noun != "workout":
        bits.append(f"{km / 1000:.1f} km")
    if isinstance(seconds, (int, float)) and seconds > 0:
        m, sec = divmod(int(seconds), 60)
        h, m = divmod(m, 60)
        bits.append(f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}")
    what = f"Your {noun}" + (f" ({', '.join(bits)})" if bits else "")
    subject = f"Your first {noun} is in Daash"
    question = QUESTIONS["run"] if noun == "run" else f"How did my last {noun} go?"
    chosen = {a: ask(a, "run") for a in ([app] if app in ASK_LINKS else ASK_LINKS)}
    lead = (f"{what} just arrived from Garmin, so Daash can see your training now. "
            "Everything you record from here on comes through as your watch syncs.")
    past = ("Want Daash to know your training from before you connected? On a computer, open Garmin "
            "Connect's activities list, press Export CSV at the top right, and add the file here: "
            f"{history}") if history else None
    parts = [credit_line(activity.get("deviceName")), lead,
             f"Ask Daash: {question}\n" + "\n".join(f"{a}: {u}" for a, u in chosen.items())]
    if past:
        parts.append(past)
    parts.append(FEEDBACK)
    foot = f"You get this because you connected Daash to your Garmin. Stop these emails: {unsubscribe}"
    text = "\n\n".join(parts) + "\n\n—\nDaash\n" + foot + "\n"

    e = html.escape
    label = f"Ask Daash about your {noun}"
    if len(chosen) == 1:
        (only, url), = chosen.items()
        button = (f"<p style=\"margin:8px 0 0\"><a href=\"{e(url)}\" style=\"display:inline-block;background:#E0312A;"
                  f"color:#fff;text-decoration:none;font-weight:600;padding:11px 18px;border-radius:10px\">{e(label)} in {e(only)}</a></p>")
    else:
        button = (f"<p style=\"margin:8px 0 0\">{e(label)}: "
                  + " · ".join(f"<a href=\"{e(u)}\" style=\"color:#E0312A;font-weight:600\">in {e(a)}</a>" for a, u in chosen.items())
                  + "</p>")
    body = (f"<p style=\"margin:0 0 12px;font-size:13px;color:#5B6270\">{e(credit_line(activity.get('deviceName')))}</p>"
            f"<p style=\"margin:0 0 16px\">{e(lead)}</p>" + button)
    if history:
        body += ("<p style=\"margin:22px 0 0\">Want Daash to know your training from before you connected? On a "
                 "computer, open Garmin Connect's activities list, press <strong>Export CSV</strong> at the top right, "
                 f"and <a href=\"{e(history)}\" style=\"color:#E0312A;font-weight:600\">add the file here</a>.</p>")
    page = (
        "<!doctype html><html><body style=\"margin:0;background:#F7F8FA\">"
        "<div style=\"max-width:520px;margin:0 auto;padding:28px 20px;font:16px/1.55 -apple-system,'Segoe UI',Helvetica,Arial,sans-serif;color:#161B26\">"
        "<div style=\"font-weight:900;font-style:italic;font-size:24px;color:#E0312A;margin-bottom:14px\">Daash</div>"
        f"{body}"
        f"<p style=\"margin:22px 0 0;color:#5B6270\">{e(FEEDBACK)}</p>"
        "<p style=\"margin:28px 0 0;font-size:13px;color:#5B6270\">You get this because you connected Daash to your Garmin. "
        f"<a href=\"{e(unsubscribe)}\" style=\"color:#5B6270\">Stop these emails</a>.</p>"
        "</div></body></html>"
    )
    return subject, text, page


# Approved on Garmin's page, but the app never collected its sign-in: Oct 31,
# Claude's iPhone app did this four times to one person, who then gave up.
# Seven days before, 4 of 11 such phone sign-ins with Claude got through.
CONNECTOR_SETTINGS = {
    "Claude": ("claude.ai", "https://claude.ai/settings/connectors", "Settings, then Connectors"),
    "ChatGPT": ("chatgpt.com", "https://chatgpt.com/#settings/Connectors", "Settings, then Apps & Connectors"),
}


def compose_stuck(app: str | None, unsubscribe: str) -> tuple[str, str, str]:
    """(subject, plain text, html) for someone whose app didn't finish connecting."""
    name = app if app in CONNECTOR_SETTINGS else "your assistant"
    subject = f"Finish connecting Daash to {name}"
    lead = (f"You approved Daash on Garmin's page, but {name} didn't finish connecting it. This happens "
            "sometimes in a phone app after the trip to Garmin's sign-in, and it's nothing you did.")
    if app in CONNECTOR_SETTINGS:
        site, link, where = CONNECTOR_SETTINGS[app]
        fix = (f"The quickest fix: on a computer, open {site}, go to {where} ({link}), find Daash and press "
               f"Connect, then approve on Garmin's page. Once it's connected there, it works in the {app} app "
               "on your phone too.")
    else:
        fix = ("The quickest fix: connect Daash again from your assistant on a computer, in its connector "
               "settings. Once it's connected there, it works in its phone app too.")
    help_line = "If it still won't connect, just reply to this email and I'll help. Bart"
    foot = f"You get this because you connected Daash to your Garmin. Stop these emails: {unsubscribe}"
    text = "\n\n".join([lead, fix, help_line]) + "\n\n—\nDaash\n" + foot + "\n"
    e = html.escape
    body = f"<p style=\"margin:0 0 16px\">{e(lead)}</p><p style=\"margin:0 0 16px\">{e(fix)}</p>"
    if app in CONNECTOR_SETTINGS:
        site, link, _where = CONNECTOR_SETTINGS[app]
        body += (f"<p style=\"margin:8px 0 0\"><a href=\"{e(link)}\" style=\"display:inline-block;background:#E0312A;"
                 f"color:#fff;text-decoration:none;font-weight:600;padding:11px 18px;border-radius:10px\">Open {e(site)} "
                 "connectors</a></p>")
    page = (
        "<!doctype html><html><body style=\"margin:0;background:#F7F8FA\">"
        "<div style=\"max-width:520px;margin:0 auto;padding:28px 20px;font:16px/1.55 -apple-system,'Segoe UI',Helvetica,Arial,sans-serif;color:#161B26\">"
        "<div style=\"font-weight:900;font-style:italic;font-size:24px;color:#E0312A;margin-bottom:14px\">Daash</div>"
        f"{body}"
        f"<p style=\"margin:22px 0 0;color:#5B6270\">{e(help_line)}</p>"
        "<p style=\"margin:28px 0 0;font-size:13px;color:#5B6270\">You get this because you connected Daash to your Garmin. "
        f"<a href=\"{e(unsubscribe)}\" style=\"color:#5B6270\">Stop these emails</a>.</p>"
        "</div></body></html>"
    )
    return subject, text, page
