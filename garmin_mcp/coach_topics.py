"""What a Coach question is about (Dec 5): one category per message, for the weekly counts.

Keyword rules, not a model: nothing to pay for, nothing to wait on, the same answer every time, and it
runs after the reply has gone out. The first category whose words appear wins, so the order is the
priority: something that hurts is "unwell_injury" before it is anything else. English and Korean words;
a question none of them touch is "other". Only the category leaves this module: it is a word, never text.

Two readings (Dec 22). category() is the first one, and the Coach acts on it (a sore knee, a recovery question),
so its answers don't change. label() is the one that is counted: it knows more kinds of question, and what the turn
did (a run review, a proposed move), because most messages were landing in "other". It keeps category()'s words
where they still fit, so a count from before and after can be read together: "past_run" was mostly "data_question",
and "plan_progress" mostly "race_prep".
"""

from __future__ import annotations

import re
from collections.abc import Iterable

CATEGORIES = ("workout_explain", "plan_change", "pacing", "fueling", "race_prep", "recovery_sleep",
              "data_question", "strength_other_sport", "unwell_injury", "other")

# (category, pattern), in priority order. \b needs a Latin word edge, so Korean words are plain substrings.
_RULES: tuple[tuple[str, str], ...] = (
    ("unwell_injury", r"\b(pain|painful|injur\w*|hurts?|hurting|sore|soreness|niggle|ill|sick|unwell|fever|cold|flu|"
                      r"covid|cough|dizzy|strain\w*|sprain\w*|tendon\w*|achilles|shin ?splints?|calf|knee|hamstring|"
                      r"not feeling (100|great|well|good)|under the weather)\b|아프|아파|통증|부상|다쳤|다친|감기|몸살|열이|무릎|종아리|아킬레스"),
    ("race_prep", r"\b(race|races|racing|race day|taper\w*|marathon|half[- ]marathon|10 ?k|5 ?k|parkrun|goal time|"
                  r"target time|pb|pr|start line|bib)\b|레이스|대회|마라톤|테이퍼|목표 기록|풀코스|하프"),
    ("fueling", r"\b(fuel\w*|gels?|carbs?|carbohydrate\w*|eat|eating|food|nutrition|hydrat\w*|drink\w*|water|"
                r"electrolytes?|caffeine|breakfast|snack\w*|bonk\w*)\b|젤|탄수|영양|수분|먹|물을|카페인|식사"),
    ("workout_explain", r"\b(explain|talk me through|walk me through|what does .* (mean|involve)|what is (a|an|the)|"
                        r"what are|why (am i|is|does|do i)|how should i (run|do|approach)|what('s| is) the point)\b|"
                        r"설명|무슨 뜻|왜 |어떻게 달"),
    ("plan_change", r"\b(move|moving|swap\w*|change|reschedul\w*|adjust\w*|skip|skipping|shorten\w*|lengthen\w*|"
                    r"postpone\w*|push (it|back)|replace|add a (run|session|day)|drop|cancel|delete|ease|easier|"
                    r"short on time|no time|busy|travelling|traveling|miss(ed)? (a|my|the))\b|옮겨|바꿔|바꾸|조정|미뤄|건너|줄여|늘려|취소|시간이 없"),
    ("recovery_sleep", r"\b(sleep\w*|slept|recover\w*|rest|resting|hrv|readiness|body battery|fatigue\w*|tired|"
                       r"exhausted|stress\w*|overtrain\w*|nap|bedtime)\b|수면|잠|회복|피로|피곤|휴식|스트레스"),
    ("strength_other_sport", r"\b(strength|gym|lift\w*|weights?|squats?|deadlifts?|core|mobility|stretch\w*|yoga|"
                             r"pilates|cycling|cycle|bike|biking|ride|riding|swim\w*|row\w*|hike|hiking|"
                             r"cross[- ]train\w*|triathlon)\b|근력|웨이트|헬스|스쿼트|요가|필라테스|자전거|수영|등산|크로스"),
    ("pacing", r"\b(pace|paces|pacing|how fast|too fast|too slow|slow down|speed up|min/?km|per km|tempo pace|"
               r"zone ?\d?|zones|heart[- ]rate|bpm|cadence|splits?|negative split)\b|페이스|속도|심박|케이던스|구간"),
    ("data_question", r"\b(how (many|far|much|long|did|has|have|is my|are my|was)|how'?s my|total|average|avg|"
                      r"last (week|month|run|night)|this (week|month|year)|so far|compare\w*|trend\w*|vo2|"
                      r"fitness|load|volume|mileage|distance|streak|what('s| is| are) (on|my)|show me|"
                      r"personal best|record)\b|몇|얼마나|평균|지난주|이번 주|이번주|합계|비교|추세|거리"),
)
_COMPILED = tuple((name, re.compile(pattern, re.IGNORECASE)) for name, pattern in _RULES)

# Beyond this the words matter less than the time it takes; the start of a message says what it is about.
_READ = 600


def category(text: str | None) -> str:
    """The category of one message, from CATEGORIES."""
    said = (text or "")[:_READ]
    for name, pattern in _COMPILED:
        if pattern.search(said):
            return name
    return "other"


# What label() can answer beyond category()'s ten.
FINER = ("past_run", "week_review", "next_session", "plan_progress", "plan_build", "workout_build", "calendar_cleanup",
         "app_help", "language", "crew", "follow_on")
LABELS = CATEGORIES[:-1] + FINER + ("other",)

# Read before category()'s rules, in this order. Each needs a phrase, not one word, so "race" or "watch" alone decides nothing.
_FINER_RULES: tuple[tuple[str, str], ...] = (
    ("language", r"\b((speak|reply|answer|respond|write|talk)( to me)? in (english|korean|spanish|german|french|italian|"
                 r"portuguese|dutch|japanese|chinese|polish|swedish|danish|norwegian)|in (english|korean) please|"
                 r"(change|switch) (the |your )?language)\b|한국어로|한글로|영어로"),
    ("calendar_cleanup", r"\b((clear|clean|wipe|tidy|empty)( up| out)? .{0,30}(calendar|plan|schedule|sessions?|workouts?)|"
                         r"(delete|remove|clear) (all|every|the old|old|my old|the rest|these|those|duplicates?)|"
                         r"duplicate[sd]?|(twice|double) (on|in) my (calendar|plan))\b|중복|전부 (삭제|지워)|모두 (삭제|지워)|다 (삭제|지워)"),
    ("app_help", r"\b(sync(s|ed|ing)?|(not|isn'?t|doesn'?t|didn'?t|won'?t|never) (show\w*|appear\w*|load\w*|work(ing)?|update\w*|send\w*|sent)|"
                 r"(send|get|put|push|transfer|see|find) .{0,30}(on|to|onto) (my|the) (watch|garmin|phone)|(the|this|your|daash) app|"
                 r"notifications?|log ?(in|out)|sign ?(in|out)|connect(ed|ing)? (my|to)|settings?|bug|"
                 r"garmin connect)\b|동기화|연동|앱|로그인|알림|워치에|시계에"),
    ("crew", r"\b(my|the|a|our|join|leave) crew\b|크루"),
    ("plan_build", r"\b((build|make|create|write|design|generate|give|need|want) (me )?(a|an|my|the|another|new)( new)?"
                   r"( [\w-]+){0,4} (plan|block|program(me)?|schedule)|training plan for)\b|(계획|플랜|훈련표).{0,8}(짜|만들|세워)"),
    ("workout_build", r"\b((build|make|create|write|design|give|add|need|want|suggest) (me )?(a|an|another|some)( [\w-]+){0,4} "
                      r"(workout|session|intervals?|fartlek|tempo|hill repeats|hills|strides|progression run))\b|"
                      r"(운동|워크아웃|인터벌|템포).{0,8}(만들|추천|짜)"),
    ("plan_progress", r"\b(on track|on course|on target|(am i|will i be|are we) (ready|behind|ahead)|realistic|achievable|"
                      r"(can|could|will) i (hit|reach|make|manage|achieve|break|run (a |under |sub))|my goal|"
                      r"(is|does|how is|how'?s|review|check|look at) (my|the) (\w+ )?(plan|training|block)|"
                      r"my training (going|look\w*))\b|목표|계획대로|준비가 (됐|되)|훈련.{0,6}어때"),
    ("week_review", r"\b((how (did|was|is|has)|how'?s|review|recap|sum up|summar\w+|look at) (my |this |last |the )?(\w+ )?week)\b|"
                    r"(이번 ?주|지난 ?주).{0,8}(어땠|어때|리뷰|정리)"),
    ("next_session", r"\b((what|which)('?s| is| are| do| should| am)? .{0,30}(today|tonight|tomorrow|next|this (morning|evening|weekend))|"
                     r"(today|tonight|tomorrow)'?s? (run|session|workout|plan)|(next|upcoming) (run|session|workout|long run)|"
                     r"(should|do|can) i (run|train|rest) (today|tonight|tomorrow))\b|(오늘|내일|다음).{0,8}(뭐|무엇|훈련|운동|러닝|세션)"),
)
_FINER = tuple((name, re.compile(pattern, re.IGNORECASE)) for name, pattern in _FINER_RULES)

# An answer to what the Coach last said, all of it: "yes", "ok do it", "the second one", "네".
_ANSWER = re.compile(r"\W*(y|yes|yep|yeah|yup|no|nope|nah|ok|okay|sure|thanks?|thank you|cool|great|perfect|good|correct|right|"
                     r"please|both|neither|maybe|go|go ahead|go for it|do it|do that|sounds good|got it|that one|"
                     r"the (first|second|third|last|other) one|네|넵|예|응|좋아요?|아니요?|아뇨|그래요?|고마워요?|감사합니다|해줘|해주세요)"
                     r"(\W+(yes|please|thanks?|thank you|do it|do that|go ahead|ok|then|good|great|해줘))*\W*", re.IGNORECASE)
# A message this short that nothing matched, sent after a reply, is read as answering it.
_SHORT = 60

# What the turn proposed says what was asked, when the words didn't. In order: the first that fits.
_BY_TOOL = (("calendar_cleanup", ("remove_plan", "delete_workout")),
            ("plan_change", ("change_several", "change_hard_days", "move_session", "schedule_workout", "unschedule_workout", "update_workout")),
            ("workout_build", ("create_workout",)), ("strength_other_sport", ("create_strength_workout",)),
            ("plan_progress", ("set_race_target",)), ("crew", ("join_crew", "update_crew", "leave_crew")))


_ON_TRACK = re.compile(
    r"\b(on (track|course|target)|realistic|achievable|(am|will) i (be )?ready for|"
    r"(can|could|will) i (still )?(hit|reach|make|manage|achieve|break|run (under|sub)).{0,40}(\d:\d\d|sub|under|goal|target|\bpb\b|race))\b"
    r"|계획대로|목표.{0,12}(가능|현실|달성)|준비가 (됐|되)", re.IGNORECASE)


def asks_on_track(text: str | None) -> bool:
    """Whether they ask if they'll make their race or their goal: answered in its own short shape (chat_pilot.ON_TRACK_NOTE)."""
    return bool(_ON_TRACK.search((text or "")[:_READ]))


def label(text: str | None, *, run: bool = False, week: bool = False, plan: bool = False,
          proposed: Iterable[str] = (), after_reply: bool = False) -> str:
    """What a message is counted as, from LABELS. run, week and plan: the turn was a run review, a weekly review, or
    handed over to the plan builder. proposed: the tools it put on a card. after_reply: the Coach had spoken before."""
    said = (text or "")[:_READ]
    first = category(said)
    if first == "unwell_injury":
        return first
    if run or week or plan:
        return "past_run" if run else "week_review" if week else "plan_build"
    if after_reply and _ANSWER.fullmatch(said):
        return "follow_on"
    for name, pattern in _FINER:
        if pattern.search(said):
            # A change to today's session is a change, and what to eat before it is food.
            return first if name == "next_session" and first not in ("other", "data_question", "race_prep") else name
    if first != "other":
        return first
    tools = set(proposed)
    for name, names in _BY_TOOL:
        if tools & set(names):
            return name
    return "follow_on" if after_reply and 0 < len(said.strip()) <= _SHORT else "other"
