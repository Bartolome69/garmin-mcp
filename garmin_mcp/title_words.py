"""The training words in a run's title, put into English, so purpose.py can read them.

Korean, Spanish, Portuguese, French, German, Dutch and Italian. Only words and phrases that mean one
kind of run and nothing else: "이지런" and "rodaje suave" are easy running, but a plain "carrera",
"course" or "Dauerlauf" can be any run, so it isn't here. A title with none of these words comes back
None and is read as it always was. Nothing here is shown to anyone. Standard library only, as purpose.py is.
"""

from __future__ import annotations

import re
import unicodedata

# A phrase that looks like a kind of run and isn't it: the aerobic threshold is easy running, not threshold.
UNCLEAR = "(unclear)"

_HALF = "half marathon pace"
# In order: a longer phrase comes before the word inside it. Accents are dropped before matching.
_WORDS: tuple[tuple[str, str], ...] = (
    # The aerobic threshold. The anaerobic one is matched below.
    (r"유산소\s?역치|\bumbral aerobico|\blimiar aerobico|\bseuil aerobie|\baerobe[rn]? (?:schwelle|drempel)|\bsoglia aerobica", UNCLEAR),
    # Paces, before the words for the runs they are part of.
    (r"하프\s?(?:마라톤\s?)?페이스|\bhalbmarathon-?(?:renn)?tempo|\bhmrt\b|\bhm-tempo|\bhalve[ -]marathon-?tempo"
     r"|\britmo (?:de |di )?(?:media|meia|mezza)(?: maraton\w*)?\b|\ballure semi(?:[ -]marathon)?\b", _HALF),
    (r"마라톤\s?페이스|\bmarathon-?(?:renn)?tempo|\bmrt\b|\britmo (?:de |di )?maratona?\b|\ballure marathon\b", "marathon pace"),
    (r"(?:대회|레이스|목표)\s?페이스|\b(?:wettkampf|renn|wedstrijd)tempo|\britmo (?:de )?(?:competicion|prova|objetivo)\b"
     r"|\britmo gara\b|\ballure specifique\b", "race pace"),
    (r"\b(\d+)\s?k(?:m)?\s?페이스|\b(?:allure|ritmo(?: de)?) (\d+) ?km?\b(?!\s?/)|\b(\d+) ?km?-tempo\b", r"\1\2\3k pace"),
    # Easy at an easy "tempo": in German and Dutch the word only means pace.
    (r"\b(?:locker|ruhig)e[smn]? tempo\b|\brustig(?:e|er)? tempo\b", "easy"),
    # Run-walks.
    (r"걷뛰|(?:달리기|뛰기|러닝|런)\s?[/+·&]\s?걷기|걷기\s?[/+·&]\s?(?:달리기|뛰기|러닝|런)"
     r"|\bcorrer\W+(?:y\W+)?caminar\b|\bcaminar\W+(?:y\W+)?correr\b|\bcorrida\W+(?:e\W+)?caminhada\b|\bcaminhada\W+(?:e\W+)?corrida\b"
     r"|\bcourse\W+(?:et\W+)?marche\b|\bmarche\W+(?:et\W+)?course\b|\blaufen?\W+(?:und\W+)?gehen\b|\bgehen\W+(?:und\W+)?laufen\b"
     r"|\bhardlopen\W+(?:en\W+)?wandelen\b|\bwandelen\W+(?:en\W+)?hardlopen\b|\bcorsa\W+(?:e\W+)?camminata\b", "run/walk"),
    (r"[쉐셰]이크\s?아웃", "shakeout"),
    # Recovery runs. The bare word is the rest between reps, so it has to be a run.
    (r"회복\s?(?:주(?!간|차)|런|러닝|조깅|달리기)|리커버리\s?(?:런|러닝|조깅)"
     r"|\b(?:rodaje|carrera|trote|corrida|rodagem|corsa)(?: de| di)? recupera?\w*|\b(?:rodaje |carrera |trote |corrida |rodagem )?regenerativ[oa]\b"
     r"|\b(?:footing|jogging|sortie|course)(?: de)? recup\w*|\bdecrassage\b"
     r"|\bregenerationslauf\b|\bregenerative[rn]? (?:dauer)?lauf\b|\berholungslauf\b|\brekom\b"
     r"|\bherstel(?:loop|run|duurloop|training)\b|\b(?:corsa )?rigenerante\b", "recovery"),
    # Long runs.
    (r"롱\s?런|롱\s?러닝|장거리\s?(?:런|러닝|달리기|주(?!간|차))|\blsd\b"
     r"|\btirada larga\b|\b(?:rodaje|fondo) largo\b|\bcarrera larga\b|\blongao\b|\b(?:corrida|rodagem) longa\b|\btreino longo\b"
     r"|\bsortie longue\b|\blongue sortie\b|\bfooting long\b|\blange[rn]? (?:dauer)?lauf\b|\blongrun\b"
     r"|\blange (?:rustige )?(?:duur)?loop\b|\blange run\b"
     r"|(?<!recupero )\blungo\b(?! recupero)|\blunghissimo\b|\bcorsa lunga\b", "long run"),
    # Strides, and a run that builds from easy to harder.
    (r"스트라이[드즈]|\blignes droites\b|\bsteigerungen\b|\bsteigerungslaufe\b|\ballunghi\b", "strides"),
    (r"빌드업\s?(?:런|러닝|조깅|주(?!간|차))|\b(?:rodaje |carrera |corrida |corsa |footing )?progres+iv?[oa]\b|\b(?:footing )?progressif\b"
     r"|\bsteigerungslauf\b", "progression"),
    (r"\bendbeschleunigung\b", "fast finish"),
    # Below threshold, then threshold.
    (r"서브\s?(?:쓰레숄드|스레숄드|역치)|\bsub-? ?(?:umbral|limiar)\b|\bsublimiar\b|\b(?:sous|infra)[ -]seuil\b|\bsotto ?soglia\b", "sub-threshold"),
    (r"(?:젖산\s?|무산소\s?)?역치|쓰레숄드|스레숄드|\bumbral(?: anaerobico)?\b|\blimiar(?: anaerobico)?\b|\bseuil(?: anaerobie)?\b"
     r"|\b(?:anaerobe[rn]? )?schwelle(?:n\w*)?\b|\btempodauerlauf\b|\btdl\b|\b(?:anaerobe )?drempel(?:loop|training|duurloop)?\b|\bomslagpunt\b"
     r"|\bsoglia(?: anaerobica)?\b", "threshold"),
    # Reps, before "tempo": German Tempoläufe are repeats, a Tempolauf is one run.
    (r"언덕\s?(?:훈련|반복|인터벌|질주)|힐\s?(?:훈련|반복|리핏|인터벌)|업힐\s?(?:훈련|반복|인터벌)|\bcuestas\b|\bcotes\b"
     r"|\b(?:berg|hugel)(?:intervalle|sprints|wiederholungen)\b|\bheuvel(?:training|sprints|intervallen|herhalingen)\b"
     r"|\b(?:ripetute|sprint|scatti) in salita\b", "hills"),
    (r"파[틀트]렉", "fartlek"),
    (r"최대\s?산소\s?섭취량?|\bvma\b", "VO2"),
    (r"인터벌|\bintervalos\b|\btreino intervalado\b|\bseries de (?=\d)|(?<=\d )series\b|\bfractionnes?\b|\bintervall\w*|\bintervaltraining\b"
     r"|\btempolaufe\b|\bripetute\b", "interval"),
    (r"템포\s?(?:런|러닝|주(?!간|차))?", "tempo"),
    (r"\bzugige[rn]? dauerlauf\b", "steady"),
    # Easy running, last: "suave" beside a harder word is its warm-up.
    (r"(?<![가-힣])이지\s?(?:런|러닝|조깅|페이스)|(?<![가-힣])이지(?![가-힣])|조깅|(?:가벼운|편안한|편한)\s?(?:런|러닝|달리기)|존\s?[12](?!\d)"
     r"|\brodaje(?: muy)?(?: suave| facil| ligero| comodo)\b|\brodaje\b(?! (?:medio|alegre|vivo|rapido|fuerte|controlado|intenso|a ritmo))"
     r"|\btrote\b|\bsuave\b|\bcarrera (?:facil|ligera)\b|\britmo (?:facil|comodo|leve|lento)\b|\bfacil\b"
     r"|\b(?:corrida|rodagem|treino) leve\b|\brodagem\b"
     r"|\bfooting\b|\bjogging\b|\b(?:allure|course|sortie|corsa) facile\b|\bcorsa (?:lenta|leggera)\b|\bfondo lento\b"
     r"|\blocker(?:e[rsnm]?)? (?:dauerlauf|lauf\w*|dl|\d)|\b(?:dauerlauf|lauf|km) locker\b|\bruhige[rn]? (?:dauer)?lauf\b|\blangsame[rn]? dauerlauf\b"
     r"|\bgrundlagenausdauer 1\b|\bga ?1\b"
     r"|\brustige? (?:duur)?loop\b|\bduurloop rustig\b|\brustige? run\b|\bkm rustig\b|\brustig\b", "easy "),
)
_RES = tuple((re.compile(pattern, re.IGNORECASE), f" {english} ") for pattern, english in _WORDS)
# Endurance fondamentale, as French plans write it. Capitals only.
_EF_RE = re.compile(r"\bEF\b")


def in_english(name: str | None) -> str | None:
    """The title with its training words in English, or None when it has none we know in these languages."""
    # Hangul is put back together after the accents go, or no Korean word would match.
    plain = "".join(c for c in unicodedata.normalize("NFD", name or "") if unicodedata.category(c) != "Mn")
    before = out = unicodedata.normalize("NFC", plain)
    out = _EF_RE.sub(" easy ", out)
    for pattern, english in _RES:
        out = pattern.sub(english, out)
    return None if out == before else " ".join(out.split())
