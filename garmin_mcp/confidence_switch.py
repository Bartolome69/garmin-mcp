"""Who gets the new Goal confidence (goal_confidence.py), and who keeps the one before it (goal_confidence_v1.py).

DAASH_CONFIDENCE: test (the default: only the accounts in DAASH_PRO_TESTERS, the list Daash Pro's test mode uses; with
no list, nobody) | on (everyone) | off (nobody). Read on every answer, so changing it needs no deploy. Pro's own switch
isn't read: DAASH_PRO can be anything.

Someone on the old one gets the old answer, with no `version`, and both apps draw the old screen from it. Nothing
is kept for them, no confidence_assessed event is sent, and a goal or a "feels right" answer is refused.

Once it's on for everyone, take out this file, goal_confidence_v1.py, confidenceViewV1 in app.js, .confv1- in app.css and
the native app's ConfidenceViewV1.tsx.
"""

from __future__ import annotations

import os

from . import pro

MODES = ("test", "on", "off")
NOT_YET = "That isn't available on your account yet."


def mode() -> str:
    found = os.environ.get("DAASH_CONFIDENCE", "").strip().lower()
    return found if found in MODES else "test"


def on_for(person: str | None) -> bool:
    """`person` is server._note_person(): the email fingerprint, or the token without one, as Pro keys its testers."""
    current = mode()
    return current == "on" or (current == "test" and bool(person) and pro._tester(person))
