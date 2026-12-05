"""What a Coach question is about (Dec 5): one category per message, for the weekly counts.

Keyword rules, not a model: nothing to pay for, nothing to wait on, the same answer every time, and it
runs after the reply has gone out. The first category whose words appear wins, so the order is the
priority: something that hurts is "unwell_injury" before it is anything else. English and Korean words;
a question none of them touch is "other". Only the category leaves this module: it is a word, never text.
"""

from __future__ import annotations

import re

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
