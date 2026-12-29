#!/usr/bin/env python3
"""The welcome email and the fresh-link email as HTML files, to open in a browser. Sends nothing.

    python scripts/welcome_preview.py [FOLDER]     (default: welcome-preview/, which git ignores)

Written with made-up links, in English and Korean, and in each form someone can be sent: with and
without an AI app known, with Coach switched off, and for a watch that isn't Garmin's.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_mcp import welcome  # noqa: E402

LINK = f"https://example.com/app/?{welcome.UTM}#/today?login=preview-only&source=welcome_email&link=open"
STOP = "https://example.com/unsubscribe"
FORMS = {
    "": {"app": "Claude"},
    "-chatgpt": {"app": "ChatGPT"},
    "-no-ai-app": {"app": None},
    "-no-coach": {"app": "Claude", "coach": False},
    "-other-watch": {"app": "Claude", "garmin": False},
}


def main() -> int:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "welcome-preview")
    folder.mkdir(parents=True, exist_ok=True)
    for lang in welcome.WORDS:
        emails = {f"welcome-{lang}{name}": welcome.compose(unsubscribe=STOP, link=LINK, lang=lang, **form)
                  for name, form in FORMS.items()}
        emails[f"fresh-link-{lang}"] = welcome.fresh_link_email(LINK, lang)
        for name, (subject, text, page) in emails.items():
            (folder / f"{name}.html").write_text(page, encoding="utf-8")
            (folder / f"{name}.txt").write_text(f"Subject: {subject}\n\n{text}", encoding="utf-8")
            print(folder / f"{name}.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
