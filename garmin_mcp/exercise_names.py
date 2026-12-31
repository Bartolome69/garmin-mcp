"""What somebody calls a strength exercise, as an entry in Garmin's catalogue (Dec 27).

Garmin's 1,527 names are specific ("Single-leg Hip Raise", "Body-weight Wall
Squat") and people's aren't ("single leg glute bridge", "wall sit"). Everything
here is a fixed rule over the catalogue garminconnect ships: no model, no call
to Garmin, the same answer every time.

The rules, in the order they're tried:

1. Garmin's own name, exactly.
2. The same words. Case, accents, punctuation, plurals, word order, British
   spellings and gym shorthand are folded on both sides, so "calf raises,
   standing" and "BB back squat" are the names Garmin has.
3. Another word for the same movement (ALIASES, SWAPS): "press-up",
   "lateral lunge", "heel raise".
4. "Bodyweight X", where Garmin has X and Weighted X: the plain one.
5. A dumbbell, barbell or kettlebell version Garmin doesn't have: the weighted
   one, or else the plain one, with the weight kept beside it. "DB RDL" is
   Romanian Deadlift, done with a dumbbell.
6. The same movement done a certain way that Garmin has no name for ("eccentric",
   "paused", "seated" for the one leg curl): the plain one, with that kept
   beside it the same way (Dec 31).
7. Garmin's only version, when all it adds is the kind of movement:
   "clapping" is Clapping Push-up.

Anything else is a question. Every word asked for has to be in the answer, so
equipment that was named is never changed or lost, and a version with
equipment nobody named ("split squat" has only a dumbbell and a barbell one)
is offered, not picked. The few names that do carry their own equipment are
in IMPLIED_EQUIPMENT.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from functools import lru_cache
from typing import Iterable, NamedTuple

Entry = dict[str, str]


class Match(NamedTuple):
    entry: Entry
    # Garmin's name uses other words than the ones asked for, so the answer says which was used.
    renamed: bool
    # What was asked for that Garmin's name leaves out, a weight or a way of doing it ("dumbbell", "eccentric"):
    # the result and the step's note say it.
    kit: str | None = None


class Unresolved(NamedTuple):
    asked: str
    # Whether Garmin has versions of it to choose from; otherwise it has nothing by that name.
    several: bool
    suggestions: list[str]
    more: bool


# --------------------------------------------------------------------------
# Words
# --------------------------------------------------------------------------

# Too common to say two names are alike, or to tell two apart.
_FILLER = {"with", "and", "on", "the", "a", "an", "of", "to", "in", "using", "your"}

# How many and which side: part of the sets and reps, not of the name.
_COUNTS = re.compile(r"\b\d+\s*x\s*\d+\b|\b(?:each|per|both|either)\s+(?:side|leg|arm|way|direction)s?\b")

# One spelling each, applied to Garmin's names and to what's asked for alike.
# Longest first; a phrase that becomes one word with "_" is matched whole, so
# the "leg" of "single leg" never finds a leg raise.
_SPELLINGS: dict[str, str] = {
    # sides
    "single legged": "single_leg", "one legged": "single_leg", "1 legged": "single_leg", "single leg": "single_leg",
    "one leg": "single_leg", "1 leg": "single_leg", "sl": "single_leg",
    "single armed": "single_arm", "one armed": "single_arm", "single arm": "single_arm", "one arm": "single_arm",
    "1 arm": "single_arm", "sa": "single_arm",
    "rear foot": "back_foot", "back foot": "back_foot", "front foot": "front_foot",
    "alternate": "alternating", "alt": "alternating",
    # equipment
    "db": "dumbbell", "dumb bell": "dumbbell", "dumbell": "dumbbell", "dumbel": "dumbbell",
    "bb": "barbell", "bar bell": "barbell", "barbel": "barbell",
    "kb": "kettlebell", "kettle bell": "kettlebell", "kettlebel": "kettlebell",
    "resistance band": "band", "mini band": "band", "miniband": "band", "loop band": "band", "thera band": "band",
    "theraband": "band", "banded": "band",
    "swiss ball": "swiss_ball", "stability ball": "swiss_ball", "exercise ball": "swiss_ball",
    "gym ball": "swiss_ball", "physio ball": "swiss_ball", "yoga ball": "swiss_ball",
    "medicine ball": "medicine_ball", "med ball": "medicine_ball",
    "bosu balance trainer": "bosu", "bosu ball": "bosu",
    "trx suspended": "suspension", "trx": "suspension", "suspended": "suspension", "suspension trainer": "suspension",
    "ez curl bar": "ez_bar", "ez bar": "ez_bar", "ezbar": "ez_bar", "ez": "ez_bar",
    "trap bar": "trap_bar", "hex bar": "trap_bar", "smith machine": "smith_machine", "body bar": "body_bar",
    "weight plate": "plate", "foam roller": "foam_roller", "battle rope": "battle_rope", "tyre": "tire",
    "sliding disc": "sliding", "slider": "sliding",
    "no weight": "body_weight", "unweighted": "body_weight", "body weight": "body_weight",
    "bodyweight": "body_weight", "bw": "body_weight", "with weight": "weighted",
    # movements, run together, abbreviated or spelled the other way
    "push up": "push_up", "pushup": "push_up", "press up": "push_up", "pressup": "push_up",
    "pull up": "pull_up", "pullup": "pull_up", "chin up": "chin_up", "chinup": "chin_up",
    "sit up": "sit_up", "situp": "sit_up", "step up": "step_up", "stepup": "step_up", "get up": "get_up",
    "getup": "get_up", "v up": "v_up", "curl up": "curl_up",
    "hspu": "handstand push_up", "pikeup": "pike up",
    "pulldown": "pull down", "pushdown": "press down", "push down": "press down", "kickback": "kick back",
    "pullover": "pull over", "rollout": "roll out", "facepull": "face pull", "goodmorning": "good morning",
    "dead lift": "deadlift", "dl": "deadlift", "rdl": "romanian deadlift", "slrdl": "single_leg romanian deadlift",
    "ohp": "overhead press", "bss": "bulgarian split squat", "rfess": "back_foot elevated split squat",
    "hyper": "hyperextension", "tib": "tibialis", "deadbug": "dead bug", "birddog": "bird dog", "clam shell": "clamshell",
    "wood chop": "woodchop", "wood chopper": "woodchop", "woodchopper": "woodchop",
    "stiff legged": "straight leg", "stiff leg": "straight leg", "straight legged": "straight leg",
    "jump rope": "jump_rope", "skipping rope": "jump_rope", "skip rope": "jump_rope",
    "side to side": "side_to_side", "knee to chest": "knee_to_chest",
    "jumping": "jump", "marching": "march", "curtsey": "curtsy", "flye": "fly", "flie": "fly", "laying": "lying",
    "calve": "calf", "centre": "center",
}
_LONGEST = max(len(k.split()) for k in _SPELLINGS)


def _singular(word: str) -> str:
    # "press" and "swiss" keep their s; "lunges" and "push-ups" lose it;
    # "crunches" loses its es (it read "crunche", and missed "Crunch").
    if len(word) > 4 and word.endswith(("ches", "shes", "xes", "sses")):
        return word[:-2]
    if len(word) > 2 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def words(text: str, *, asked: bool = False) -> list[str]:
    """The name as the words that are compared: "RDLs (DB)" is romanian, deadlift, dumbbell."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", str(text)) if not unicodedata.combining(c))
    plain = plain.replace("'", "").replace("\u2019", "").replace("_", " ").lower()
    if asked:
        plain = _COUNTS.sub(" ", plain)
    raw = [_singular(w) for w in re.findall(r"[^\W_]+", plain)]
    out: list[str] = []
    at = 0
    while at < len(raw):
        for size in range(min(_LONGEST, len(raw) - at), 0, -1):
            spelled = _SPELLINGS.get(" ".join(raw[at:at + size]))
            if spelled:
                out += spelled.split()
                at += size
                break
        else:
            out.append(raw[at])
            at += 1
    return out


def _key(text: str, *, asked: bool = False) -> frozenset[str]:
    return frozenset(words(text, asked=asked)) - _FILLER


# --------------------------------------------------------------------------
# What people call it, and what Garmin does
# --------------------------------------------------------------------------

# A whole name. Only the same movement with the same equipment: a near miss is
# the wrong exercise on someone's watch, and those stay a question (NEAR).
ALIASES: dict[str, str] = {
    # squats
    "bodyweight squat": "Air Squat",
    "barbell squat": "Barbell Back Squat",
    "single leg squat to bench": "Single-leg Bench Squat",
    "wall sit hold": "Body-weight Wall Squat",
    "bodyweight wall sit": "Body-weight Wall Squat",
    "plyo squat": "Jump Squat",
    # lunges
    "alternating lunge": "Lunge",
    "jump lunge": "Alternating Jump Lunge",
    "plyo lunge": "Alternating Jump Lunge",
    "split squat jump": "Alternating Jump Lunge",
    # hips and hamstrings
    "bridge": "Hip Raise",
    "glute bridge hold": "Hip Raise",
    "bodyweight single leg calf raise": "Single-leg Standing Calf Raise",
    "barbell glute bridge": "Barbell Hip Thrust on Floor",
    "donkey kick": "Quadruped Hip Extension",
    "fire hydrant": "Fire Hydrant Kicks",
    "side lying hip abduction": "Side-lying Leg Raise",
    "cable hip abduction": "Standing Cable Hip Abduction",
    "swiss ball hamstring curl": "Swiss Ball Hip Raise and Leg Curl",
    # trunk
    "side bridge": "Side Plank",
    "plank hold": "Plank",
    "side plank hold": "Side Plank",
    "shoulder tap": "Straight-arm Plank with Shoulder Touch",
    "plank shoulder tap": "Straight-arm Plank with Shoulder Touch",
    "high plank shoulder tap": "Straight-arm Plank with Shoulder Touch",
    "bird dog": "Opposite Arm and Leg Balance",
    "superman": "Superman from Floor",
    "superman hold": "Superman from Floor",
    "reverse plank": "Lying Reverse Plank",
    "ab wheel rollout": "Kneeling Ab Wheel",
    "ab rollout": "Kneeling Ab Wheel",
    "ab wheel": "Kneeling Ab Wheel",
    "woodchop": "Chop",
    # upper body and the rest
    "banded pull up": "Banded Pull-ups (Progression)",
    "goblet": "Goblet Squat",
    "knee push up": "Kneeling Push-up",
    "push up on knees": "Kneeling Push-up",
    "straight leg raise": "Lying Straight-leg Raise",
    "lying leg raise": "Leg Raise",
    "child pose": "Child's Pose Stretch",
    "pigeon pose": "Pigeon Pose Stretch",
    "hip flexor stretch": "Lunging Hip Flexor Stretch",
    "pull down": "Lat Pull-down",
    "dumbbell curl": "Dumbbell Biceps Curl",
    "barbell curl": "Barbell Biceps Curl",
    "single arm dumbbell row": "Single-arm Neutral-grip Dumbbell Row",
    "russian kettlebell swing": "Kettlebell Swing",
}

# The movement comes with its equipment, so one of the two names may leave it out.
IMPLIED_EQUIPMENT: dict[str, str] = {
    # Garmin's one clamshell is the banded one. It has resolved since Nov 19.
    "clamshell": "Banded Clam Shells", "side lying clamshell": "Banded Clam Shells",
    "barbell hip thrust": "Barbell Hip Thrust with Bench",
    "dumbbell chest press": "Dumbbell Bench Press",
    "incline dumbbell press": "Incline Dumbbell Bench Press",
    "incline barbell press": "Incline Barbell Bench Press",
    "pull apart": "Banded Pull Apart",
    "pull through": "Cable Pull-through",
    # The connector's own example until Dec 27, and never a name Garmin had.
    "cable tricep pushdown": "Triceps Press-down",
    "power clean": "Barbell Power Clean", "hang power clean": "Barbell Hang Power Clean",
    "power snatch": "Barbell Power Snatch", "hang power snatch": "Barbell Hang Power Snatch",
    "hack squat": "Barbell Hack Squat",
    "leg press machine": "Leg Press", "leg curl machine": "Leg Curl", "leg extension machine": "Leg Extensions",
}

# Part of a name: whatever else was asked for stays and still has to match, so
# "dumbbell lateral lunge" is Dumbbell Side Lunge.
SWAPS: tuple[tuple[str, str], ...] = (
    ("glute bridge", "hip raise"), ("hip bridge", "hip raise"), ("single leg bridge", "single leg hip raise"),
    ("march bridge", "march hip raise"),
    ("wall sit", "wall squat"), ("wall squat", "body weight wall squat"),
    ("lateral lunge", "side lunge"), ("forward lunge", "lunge"),
    ("backward lunge", "reverse lunge"), ("rear lunge", "reverse lunge"), ("step back lunge", "reverse lunge"),
    ("back foot elevated split squat", "bulgarian split squat"),
    ("box step up", "step up"), ("side step up", "lateral step up"),
    ("heel raise", "calf raise"), ("calf raise", "standing calf raise"),
    ("conventional deadlift", "deadlift"),
    ("hamstring curl", "leg curl"),
    ("front plank", "plank"), ("forearm plank", "plank"), ("elbow plank", "plank"), ("low plank", "plank"),
    ("high plank", "straight arm plank"),
    ("straight knee calf raise", "calf raise"),
    ("skull crusher", "lying tricep extension"), ("rear delt fly", "reverse fly"),
    ("chest fly", "fly"), ("bicep curl", "curl"),
)

# Shown first when a name has no safe match, because words alone don't find
# them. Never used on their own: each is a different movement or equipment.
NEAR: dict[str, tuple[str, ...]] = {
    "hip thrust": ("Barbell Hip Thrust with Bench", "Barbell Hip Thrust on Floor", "Weighted Hip Raise", "Hip Raise"),
    "single leg hip thrust": ("Single-leg Hip Raise", "Weighted Single-leg Hip Raise"),
    "dumbbell hip thrust": ("Weighted Hip Raise", "Barbell Hip Thrust with Bench"),
    "split squat": ("Dumbbell Split Squat", "Barbell Split Squat"),
    "bulgarian split squat": ("Dumbbell Bulgarian Split Squat", "Barbell Bulgarian Split Squat"),
    "reverse lunge": ("Dumbbell Reverse Lunge", "Barbell Reverse Lunge"),
    "single leg romanian deadlift": ("Single-leg Romanian Deadlift with Dumbbell",
                                     "Single-leg Barbell Straight-leg Deadlift"),
    "single leg deadlift": ("Single-leg Romanian Deadlift with Dumbbell", "Single-leg Barbell Deadlift",
                            "Suspension Single-leg Deadlift"),
    "pallof press": ("Cable Core Press",),
    "monster walk": ("Banded Lateral Band Walks", "Lateral Walks with Band at Ankles"),
    "clam": ("Banded Clam Shells", "Clam Bridge"),
    "hip abduction": ("Standing Hip Abduction", "Side-lying Leg Raise"),
    "single arm press": ("Single-arm Dumbbell Shoulder Press",),
    "box squat": ("Barbell Box Squat", "Squat"),
    "cossack squat": ("Side Lunge", "Shifting Side Lunge"),
    "dip": ("Body-weight Dip", "Bench Dip"),
    "tricep dip": ("Body-weight Dip", "Bench Dip"),
    "hammer curl": ("Dumbbell Hammer Curl", "Cable Hammer Curl"),
    "nordic curl": ("Sliding Leg Curl", "Leg Curl"),
    "nordic hamstring curl": ("Sliding Leg Curl", "Leg Curl"),
    "tibialis raise": ("Seated Dumbbell Toe Raise",),
    "toe raise": ("Seated Dumbbell Toe Raise",),
    "soleus raise": ("Seated Calf Raise", "Single-leg Bent-knee Calf Raise"),
    "bent knee calf raise": ("Seated Calf Raise", "Single-leg Bent-knee Calf Raise"),
    "step down": ("Step-up", "Partial Single-leg Squat"),
    "skater jump": ("Lateral Leap and Hop", "Side-to-Side Shuffle Jump"),
    "hollow hold": ("Hollow, Hold, and Roll", "Hollow Rock"),
    "hollow body hold": ("Hollow, Hold, and Roll", "Hollow Rock"),
    # Dec 31: what runners' sessions ask for that Garmin doesn't have, or only near enough to offer.
    "copenhagen plank": ("Side Plank with Leg Lift", "Side Plank", "Standing Adduction"),
    "copenhagen adduction": ("Side Plank with Leg Lift", "Standing Adduction", "Side Plank"),
    "wall tibialis raise": ("Seated Dumbbell Toe Raise",),
    "heel drop": ("Standing Calf Raise", "Single-leg Standing Calf Raise"),
    "single leg soleus raise": ("Single-leg Bent-knee Calf Raise", "Seated Calf Raise"),
    "pogo": ("Jump Rope", "Jumping Jacks"),
    "pogo jump": ("Jump Rope", "Jumping Jacks"),
    "pogo hop": ("Jump Rope", "Jumping Jacks"),
    "ankle hop": ("Jump Rope", "Jumping Jacks"),
    "skipping": ("Jump Rope", "Walking High Knees"),
    "single leg hop": ("Lateral Leap and Hop",),
    "skater": ("Lateral Leap and Hop", "Side-to-Side Shuffle Jump"),
    "skater hop": ("Lateral Leap and Hop", "Side-to-Side Shuffle Jump"),
    "lateral bound": ("Lateral Leap and Hop", "Side-to-Side Shuffle Jump"),
    "bounding": ("Lateral Leap and Hop", "Box Jump"),
    "broad jump": ("Box Jump", "Jump Squat"),
    "drop jump": ("Depth Jump", "Box Jump"),
    "high step up": ("Step-up", "Weighted Step-up"),
    "step up with knee drive": ("Step-up", "Weighted Step-up"),
    "reverse lunge with knee drive": ("Dumbbell Reverse Lunge", "Barbell Reverse Lunge"),
    "lateral step down": ("Step-up", "Partial Single-leg Squat"),
    "single leg balance": ("Runner's Lunge to Balance", "Standing T-rotation Balance"),
    "hip hike": ("Standing Hip Abduction", "Side-lying Leg Raise"),
    "hip adduction": ("Standing Adduction", "Banded Leg Adduction", "Sliding Hip Adduction"),
    "world greatest stretch": ("Elbow-to-Foot Lunge", "Lunge with Spinal Twist Stretch"),
}

# How a movement is done, not which one it is. A hold isn't here: held for time, it's another exercise.
_MANNER = frozenset({"eccentric", "paused", "pause", "tempo", "slow"})
# Garmin has one leg curl. Which machine it's done on is a note beside it.
_POSITIONS: dict[frozenset[str], str] = {
    frozenset({"seated", "leg", "curl"}): "seated", frozenset({"lying", "leg", "curl"}): "lying",
    frozenset({"prone", "leg", "curl"}): "lying",
}

# A version with one of these isn't the plain exercise.
EQUIPMENT = frozenset({
    "dumbbell", "barbell", "kettlebell", "band", "cable", "swiss_ball", "medicine_ball", "bosu", "suspension",
    "ez_bar", "trap_bar", "smith_machine", "body_bar", "plate", "foam_roller", "battle_rope", "tire", "sliding",
    "weighted", "sandbag", "sled", "ring", "rope", "towel", "machine", "bar", "bench", "box", "ladder", "chair", "ball",
})
# Weights that are held: the movement is the same whichever it is, so Garmin's name may leave them
# out (Dec 27, on "DB RDL" and "DB goblet squat"). Bands, cables and balls change it, and stay a question.
HELD = frozenset({"dumbbell", "barbell", "kettlebell"})
# Held weights change these: a dumbbell push-up is done on the dumbbells.
_NOT_HELD = frozenset({"push_up", "stretch"})
# All that rule 6 may add, to a name with none: what kind of movement it is, never how it's done.
_KINDS = frozenset({"squat", "lunge", "deadlift", "plank", "crunch", "raise", "curl", "press", "row", "stretch",
                    "push_up", "pull_up", "sit_up", "fly", "shrug", "kick", "lift", "extension", "pose"})


class _Named(NamedTuple):
    entry: Entry
    said: str
    key: frozenset[str]


@lru_cache(maxsize=1)
def _catalogue() -> tuple[_Named, ...]:
    from garminconnect import exercises

    return tuple(_Named(e, " ".join(words(e["name"])), _key(e["name"])) for e in exercises.EXERCISES)


@lru_cache(maxsize=1)
def _by_key() -> dict[frozenset[str], list[_Named]]:
    found: dict[frozenset[str], list[_Named]] = {}
    for named in _catalogue():
        found.setdefault(named.key, []).append(named)
    return found


@lru_cache(maxsize=1)
def _aliases() -> dict[frozenset[str], str]:
    return {_key(asked, asked=True): garmin for asked, garmin in {**ALIASES, **IMPLIED_EQUIPMENT}.items()}


@lru_cache(maxsize=1)
def _near() -> dict[frozenset[str], tuple[str, ...]]:
    return {_key(asked, asked=True): names for asked, names in NEAR.items()}


@lru_cache(maxsize=1)
def _swaps() -> tuple[tuple[frozenset[str], frozenset[str]], ...]:
    return tuple((_key(old, asked=True), _key(new, asked=True)) for old, new in SWAPS)


def _garmin(name: str) -> Entry | None:
    from garminconnect import exercises

    return exercises.resolve(name)


def _same_words(key: frozenset[str], asked: str) -> Entry | None:
    """Garmin's entry with exactly these words. Two can share them ("Squats with
    Band", "Banded Squat"): the one spelled most like what was asked, then the one under its own heading, then the shortest."""
    same = _by_key().get(key)
    if not same:
        return None
    said = " ".join(words(asked, asked=True))
    typed = set(re.findall(r"[^\W_]+", str(asked).lower()))

    def rank(n: _Named) -> tuple[bool, int, bool, int, str]:
        name = n.entry["name"].lower()
        # Garmin files "Suspended Row" under lateral raises and "Suspension Row" under suspension.
        misfiled = n.entry["category"].replace("_", " ").lower() not in name.replace("-", " ")
        return n.said != said, -len(typed & set(re.findall(r"[^\W_]+", name))), misfiled, len(name), name

    return min(same, key=rank).entry


def _other_words(key: frozenset[str]) -> list[frozenset[str]]:
    """The name with SWAPS made, one at a time and then together, fewest first."""
    seen, turn = [key], [key]
    for _ in range(3):
        turn = [new for k in turn for old, put in _swaps() if old <= k
                if (new := (k - old) | put) not in seen]
        turn = list(dict.fromkeys(turn))
        seen += turn
    return seen


def match(asked: str) -> Match | None:
    """The one catalogue entry this name safely means, or None when it's a question."""
    exact = _garmin(str(asked).strip())
    if exact:
        return Match(exact, False)
    key = _key(asked, asked=True)
    if not key:
        return None
    same = _same_words(key, asked)
    if same:
        return Match(same, False)
    ways = _other_words(key)
    for way in ways:
        garmin = _aliases().get(way)
        found = _garmin(garmin) if garmin else _same_words(way, asked)
        if found:
            return Match(found, True)
    # Garmin's plain name is the body-weight one wherever it lists a weighted one beside it.
    for way in ways:
        plain = way - {"body_weight"}
        if plain != way and plain and not plain & EQUIPMENT and plain | {"weighted"} in _by_key():
            found = _same_words(plain, asked)
            if found:
                return Match(found, True)
    # Garmin has it, but not with that weight. Its weighted version says more than its plain one.
    held = [w for w in HELD if w in key]
    if len(held) == 1 and not key & _NOT_HELD:
        for extra in ({"weighted"}, set()):
            for way in ways:
                bare = way - {held[0]}
                garmin = _aliases().get(bare) if not extra else None
                found = _garmin(garmin) if garmin else _same_words(bare | extra, asked)
                # "Clamshell" alone is Garmin's banded one, which isn't a dumbbell clamshell.
                if found and bare and _key(found["name"]) & EQUIPMENT <= bare | extra:
                    return Match(found, True, held[0])
    # The same movement done slowly, with a pause or on another leg curl machine: Garmin's plain one, and how it's done.
    for way in ways:
        if way in _POSITIONS:
            return Match(_garmin("Leg Curl"), True, _POSITIONS[way])
    how = [w for w in words(asked, asked=True) if w in _MANNER]
    if how:
        plain_one = match(" ".join(w for w in words(asked, asked=True) if w not in _MANNER))
        if plain_one:
            return Match(plain_one.entry, True, ", ".join(filter(None, [plain_one.kit, *dict.fromkeys(how)])))
    # Garmin's only version, give or take a weighted copy of it.
    fits = [n for n in _catalogue() if key < n.key and "weighted" not in n.key - key]
    if not key & _KINDS and len({n.key for n in fits}) == 1 and fits[0].key - key <= _KINDS and len(fits[0].key - key) == 1:
        return Match(min(fits, key=lambda n: len(n.entry["name"])).entry, True)
    return None


def _ranked(key: frozenset[str], named: Iterable[_Named]) -> list[_Named]:
    # The fewest extra words first, and the plain and dumbbell versions before the rest.
    first = {"dumbbell": 1, "barbell": 2, "kettlebell": 3}

    def rank(n: _Named) -> tuple[int, int, int, str]:
        extra = n.key - key
        return len(extra), max((first.get(w, 4) for w in extra & EQUIPMENT), default=0), len(n.entry["name"]), n.entry["name"]

    return sorted(named, key=rank)


def search(term: str, limit: int = 25) -> list[Entry]:
    """Garmin's names for a word or two, best first: the entry ``match`` would
    use, then the names with every word asked for, then parts of words."""
    key = _key(term, asked=True)
    if not key:
        return []
    said = " ".join(words(term, asked=True))
    hits = [n for n in _catalogue() if f" {said} " in f" {n.said} "]
    every = [n for way in _other_words(key) for n in _ranked(way, (n for n in _catalogue() if way <= n.key))]
    found = [n.entry for n in _ranked(key, hits) + every] or [
        n.entry for n in _ranked(key, (n for n in _catalogue() if said in n.said))]
    best = match(term)
    listed = ([best.entry] if best else [e for name in _near_names(key) if (e := _garmin(name))]) + found
    return list({e["name"]: e for e in listed}.values())[:limit]


def _near_names(key: frozenset[str]) -> list[str]:
    return [name for way in _other_words(key) for name in _near().get(way) or _near().get(way - {"body_weight"}, ())]


@lru_cache(maxsize=1)
def _vocabulary() -> dict[str, float]:
    """Every word in the catalogue, and how much sharing it says: "pallof" would say more than "raise"."""
    counts: dict[str, int] = {}
    for named in _catalogue():
        for word in named.key:
            counts[word] = counts.get(word, 0) + 1
    return {word: 1 / n ** 0.25 for word, n in counts.items()}


def suggest(asked: str, limit: int = 5) -> Unresolved:
    """The close names for one that has no safe match."""
    key = _key(asked, asked=True)
    key = key - _MANNER or key
    near = _near_names(key)
    versions = [n.entry["name"] for way in _other_words(key) if way
                for n in _ranked(way, (n for n in _catalogue() if way <= n.key))]
    if versions:
        names = list(dict.fromkeys([*near, *versions]))
        return Unresolved(asked, True, names[:limit + 1], len(names) > limit + 1)
    # A misspelling reads as the catalogue's nearest word, for suggestions only.
    known = _vocabulary()
    read = frozenset(w if w in known else next(iter(difflib.get_close_matches(w, known, 1, 0.8)), w) for w in key)
    scored = []
    for named in _catalogue():
        shared = sum(known[w] for way in _other_words(read)[:4] for w in way & named.key) if named.key & read else 0
        if shared:
            scored.append((-shared + 0.3 * len(named.key - read), len(named.entry["name"]), named.entry["name"]))
    names = list(dict.fromkeys([*near, *(name for _, _, name in sorted(scored))]))
    return Unresolved(asked, False, names[:limit], False)
