"""Who gets the new Goal confidence (goal_confidence.py), and who keeps the one before it (goal_confidence_v1.py).

DAASH_CONFIDENCE: test (the default) | on (everyone) | off (nobody). In test it is the accounts in DAASH_PRO_TESTERS,
and whoever Daash Pro's offer covers (pro.sells_confidence): the pilot's members while DAASH_PRO=pilot,
whoever the daash-pro flag chose while DAASH_PRO=flag, everyone while it is on, and subscribers.
Nobody else is shown the new one free and then asked to pay for it (Bart, Dec 29). So opening the pilot needs no change
here, and DAASH_PRO=off puts members who don't pay back on the old one. Read on every answer, so changing it needs no deploy.

Someone on the old one gets the old answer, with no `version`, and both apps draw the old screen from it. Nothing
is kept for them, no confidence_assessed event is sent, and a goal or a "feels right" answer is refused.

Once it's on for everyone, take out this file, goal_confidence_v1.py, confidenceViewV1 in app.js, .confv1- in app.css and
the native app's ConfidenceViewV1.tsx.
"""

from __future__ import annotations

import os

from . import official, pro

MODES = ("test", "on", "off")
NOT_YET = "That isn't available on your account yet."


def mode() -> str:
    found = os.environ.get("DAASH_CONFIDENCE", "").strip().lower()
    return found if found in MODES else "test"


def on_for(person: str | None) -> bool:
    """`person` is server._note_person(): the email fingerprint, or the token without one, as Pro keys its people.
    Blocking (it reads the store): from async code, through store.store_async."""
    current = mode()
    if current != "test":
        return current == "on"
    return bool(person) and (pro._tester(person) or pro.sells_confidence(official.current(), person))
