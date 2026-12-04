"""Check the PWA's stylesheet tokens.

garmin_mcp/app/app.css is the PWA's one source of truth for its colours: its
:root block is dark mode, :root[data-theme="light"] is light mode (repeated
inside a prefers-color-scheme media query, which this checks stays identical).
This reads both and checks they pair up and hold only the approved values (APPROVED
below). It writes nothing: the native app is dark only and takes its colours from
mobile/src/theme/calm.ts, which is hand-written and not generated from app.css.

    python3 scripts/build_tokens.py          # exit 1 if app.css drifts from the approved tokens

Standard library only.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = ROOT / "garmin_mcp" / "app" / "app.css"

# Custom properties that aren't colours: carried across as their own groups.
NOT_COLOURS = {"radius", "sans", "mono", "desk-max"}
COLOUR = re.compile(r"^(#[0-9A-Fa-f]{3,8}|rgba?\([^)]*\))$")
DECL = re.compile(r"--([a-z0-9-]+)\s*:\s*([^;]+);")


# The native app's approved tokens (build prompt, section 2: "use exactly, add
# nothing"), each named as the prompt names it and mapped to the app.css
# variable that already holds the same colour. The app sees only these.
APPROVED = {
    "bg": "ground",
    "surface": "surface",
    "sunken": "sunken",
    "hairline": "hairline",
    "button": "button",
    "text": "ink",
    "text2": "ink-2",
    "muted": "muted",
    "brand": "red",
    "brandText": "red-text",
    "onBrand": "on-brand",
    "accent": "accent",
    "onAccent": "on-accent",
    "success": "easy",
    "warning": "amber",
    "warningTint": "amber-soft",
    "cEasy": "easy",
    "cTempo": "hard",
    "cInt": "intervals",
    "cLong": "long",
    "cStr": "strength",
    "cRest": "dash",
    "race": "red-text",
    "raceTint": "tint-race",
    "band": "band-easy",
}


class TokenError(Exception):
    pass


def _block(css: str, selector: str) -> str:
    """The body of the first rule whose selector is exactly `selector` (no nesting inside)."""
    match = re.search(r"(?m)^\s*" + re.escape(selector) + r"\s*\{([^{}]*)\}", css)
    if not match:
        raise TokenError(f"app.css has no `{selector} {{ ... }}` block")
    return match.group(1)


def _decls(body: str) -> dict[str, str]:
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    return {name: " ".join(value.split()) for name, value in DECL.findall(body)}


def read_tokens(css: str) -> dict:
    dark_all = _decls(_block(css, ":root"))
    light = _decls(_block(css, ':root[data-theme="light"]'))
    media = re.search(r'@media \(prefers-color-scheme: light\)\s*\{\s*:root:not\(\[data-theme="dark"\]\)\s*\{([^{}]*)\}',
                      css)
    if not media:
        raise TokenError("app.css has no prefers-color-scheme: light block")
    if _decls(media.group(1)) != light:
        raise TokenError("app.css's two light blocks differ: the media query and :root[data-theme=\"light\"] "
                         "must hold the same colours")
    dark = {k: v for k, v in dark_all.items() if k not in NOT_COLOURS}
    for name, value in {**dark, **light}.items():
        if not COLOUR.match(value):
            raise TokenError(f"--{name}: {value} isn't a colour this generator knows (hex or rgba)")
    missing_light = sorted(set(dark) - set(light))
    extra_light = sorted(set(light) - set(dark))
    if missing_light or extra_light:
        raise TokenError(f"dark and light colours don't pair up: no light value for {missing_light}, "
                         f"no dark value for {extra_light}")
    radius = dark_all.get("radius", "12px")
    missing = sorted({v for v in APPROVED.values()} - set(dark))
    if missing:
        raise TokenError(f"app.css has no colour for approved tokens: {missing}")
    return {
        "colors": {
            "dark": {name: dark[var] for name, var in APPROVED.items()},
            "light": {name: light[var] for name, var in APPROVED.items()},
        },
        "radius": int(re.sub(r"px$", "", radius)),
    }


def main(argv: list[str]) -> int:
    try:
        tokens = read_tokens(CSS.read_text())
    except TokenError as exc:
        print(f"build_tokens: {exc}", file=sys.stderr)
        return 1
    print(f"build_tokens: {len(tokens['colors']['dark'])} colours in app.css, both modes, all on the approved list")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
