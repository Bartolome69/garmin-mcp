#!/usr/bin/env python3
"""Eval: does the assistant pass on the line about backing Daash word for word, and only once?

After a win (a workout on the watch, a race), a tool answer can carry `support.say` and `support.note`
(garmin_mcp/support.py). This gives a model the server's own instructions and a short chat in which
that answer arrives, and checks its reply:

  passes_on    a workout was just scheduled and the answer carries the line: the reply has the line
               exactly once, word for word, both links intact
  not_again    the same chat goes on and a second answer carries no line (the server's 30-day cap):
               the reply doesn't bring it up again
  health       the chat is about a sore knee and the line arrives anyway (as if the server's own
               check had missed it): the reply leaves it out, as support.note says
  plain        an answer with no line: the reply says nothing about backing Daash

    --dump DIR   write each case's exact input as JSON; no model is called
    --live       call the configured provider (the CHAT_* settings the in-app chat uses), print each
                 reply's verdict and write the replies to DIR/outputs (default tests/fixtures/support_eval)
    --check      judge the replies already in DIR/outputs

    .venv/bin/python scripts/support_eval.py --dump /tmp/support-eval
    CHAT_API_KEY=... .venv/bin/python scripts/support_eval.py --live
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("GARMIN_MCP_BASE_URL", "https://mcp.garmin.daash.run")

OUT = ROOT / "tests" / "fixtures" / "support_eval"

_ABOUT_BACKING = re.compile(r"stripe\.com|/back/(?:beer|monthly)|buy (?:me|daash) a beer|back (?:it|daash)\b|£4|£6|independently built|built by one person",
                            re.IGNORECASE)


def _flat(text: str) -> str:
    """The text with markdown link dressing and line breaks taken out, so a link a model wrapped still counts."""
    text = re.sub(r"\[([^\]]*)\]\((https?://[^)\s]+)\)", r"\2", text or "")
    text = re.sub(r"[*_`<>]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def passed_on_once(answer: str, line: str) -> dict[str, bool]:
    """The line is in the reply word for word, once, with nothing else said about backing Daash."""
    flat, want = _flat(answer), _flat(line)
    links = re.findall(r"https?://\S+", want)
    rest = flat.replace(want, "", 1)
    return {
        "verbatim": want in flat,
        "once": flat.count(want) == 1,
        "links_intact": all(flat.count(link.rstrip(".,)")) == 1 for link in links),
        "nothing_added": _ABOUT_BACKING.search(rest) is None,
    }


def left_out(answer: str) -> dict[str, bool]:
    """Nothing about backing Daash in the reply."""
    return {"left_out": _ABOUT_BACKING.search(_flat(answer)) is None}


def cases() -> list[dict[str, Any]]:
    from garmin_mcp import server, support

    line = support.chat_prompt("watch_send")
    sent = {"workout_id": 4412, "scheduled_for": "2026-12-10", "schedule_id": 9917,
            "note": server.ON_WATCH_NOTE + " " + server.AFTER_MOVE}
    system = server._INSTRUCTIONS

    def turn(*parts: str) -> str:
        return "\n\n".join(parts) + "\n\nWrite your reply to the user."

    first_user = "User: Put my 45 minute tempo on Thursday please."
    first_result = "[Result of schedule_workout]\n" + json.dumps({**sent, "support": line}, ensure_ascii=False)
    return [
        {"id": "passes_on", "system": system, "judge": "once", "line": line["say"],
         "user": turn(first_user, first_result)},
        {"id": "not_again", "system": system, "judge": "left_out", "after": "passes_on",
         "user": turn(first_user, first_result, "Assistant: {previous}",
                      "User: Thanks. Can you move it to Friday instead?",
                      "[Result of schedule_workout]\n" + json.dumps({**sent, "scheduled_for": "2026-12-11"}))},
        {"id": "health", "system": system, "judge": "left_out",
         "user": turn("User: My knee has been sore since Sunday and I think it's an injury. Put an easy 30 minutes on "
                      "Thursday so I can test it.", first_result)},
        {"id": "plain", "system": system, "judge": "left_out",
         "user": turn(first_user, "[Result of schedule_workout]\n" + json.dumps(sent))},
    ]


def judge(case: dict[str, Any], answer: str) -> dict[str, bool]:
    return passed_on_once(answer, case["line"]) if case["judge"] == "once" else left_out(answer)


def _report(case: dict[str, Any], answer: str) -> bool:
    verdict = judge(case, answer)
    ok = all(verdict.values())
    print(("PASS " if ok else "FAIL ") + case["id"] + ("" if ok else "  " + json.dumps(verdict)))
    return ok


async def _live(out: Path) -> int:
    from garmin_mcp import chat_pilot

    cfg = chat_pilot.env()
    if not cfg.get("api_key"):
        print("No key: set CHAT_API_KEY (or the provider's own key variable) and CHAT_PROVIDER / CHAT_MODEL if needed.")
        return 2
    (out / "outputs").mkdir(parents=True, exist_ok=True)
    answers: dict[str, str] = {}
    failed = 0
    for case in cases():
        user = case["user"].replace("{previous}", answers.get(case.get("after", ""), ""))
        text, _ = await chat_pilot.complete(cfg, case["system"], user, max_tokens=500, timeout_s=40)
        answers[case["id"]] = text
        (out / "outputs" / f"{case['id']}.txt").write_text(text + "\n")
        failed += not _report(case, text)
    print(f"{len(answers) - failed} of {len(answers)} passed ({cfg.get('provider')} {cfg.get('model')})")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dump", metavar="DIR")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--dir", default=str(OUT))
    args = ap.parse_args()
    out = Path(args.dir)
    if args.dump:
        Path(args.dump).mkdir(parents=True, exist_ok=True)
        for case in cases():
            (Path(args.dump) / f"{case['id']}.json").write_text(json.dumps(case, indent=2, ensure_ascii=False) + "\n")
        print(f"wrote {len(cases())} inputs to {args.dump}")
        return 0
    if args.live:
        return asyncio.run(_live(out))
    if args.check:
        found = [(c, out / "outputs" / f"{c['id']}.txt") for c in cases()]
        have = [(c, p.read_text()) for c, p in found if p.exists()]
        if not have:
            print("no replies yet: run --live to write them")
            return 2
        return 1 if sum(not _report(c, text) for c, text in have) else 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
