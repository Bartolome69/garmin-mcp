"""Check the PWA's stylesheet tokens.

garmin_mcp/app/app.css is the PWA's one source of truth for its colours: its
:root block is dark mode, :root[data-theme="light"] is light mode (repeated
inside a prefers-color-scheme media query, which this checks stays identical).
This reads both and checks they pair up and hold only the approved values (APPROVED
below). The native app is dark only and takes its other colours from
mobile/src/theme/calm.ts, which is hand-written and not generated from app.css.

The few colours both apps must share (readiness statuses, and Daash Pro's gold) are in design/shared-colors.json. --write puts
them in app.css and in the native theme; each app's own check fails when it differs (shared_wrong here, and
mobile/scripts/check-tokens.js).

    python3 scripts/build_tokens.py          # exit 1 if app.css drifts from the approved or the shared tokens
    python3 scripts/build_tokens.py --write  # first write design/shared-colors.json's colours into both apps

Standard library only.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = ROOT / "garmin_mcp" / "app" / "app.css"

SHARED = ROOT / "design" / "shared-colors.json"
NATIVE = (ROOT / "mobile" / "src" / "theme" / "calm.ts", ROOT / "mobile" / "src" / "theme" / "widget-colors.json")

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


def shared() -> dict[str, dict[str, str]]:
    """design/shared-colors.json's colours by name: {css, dark, light, for}."""
    return json.loads(SHARED.read_text())["colors"]


def shared_wrong(css: str) -> list[str]:
    """Where app.css doesn't say what the shared tokens do."""
    modes = {"dark": _decls(_block(css, ":root")), "light": _decls(_block(css, ':root[data-theme="light"]'))}
    return [f"--{t['css']} is {found.get(t['css'])} in {mode} mode, design/shared-colors.json has {t[mode]}"
            for t in shared().values() for mode, found in modes.items() if found.get(t["css"]) != t[mode]]


def write_shared() -> None:
    """Put the shared colours in both apps, where each already names them."""
    css = CSS.read_text()
    for t in shared().values():
        # app.css has each one three times: dark, then light twice.
        values = iter((t["dark"], t["light"], t["light"]))
        css = re.sub(rf"(--{t['css']}: )#[0-9A-Fa-f]{{6}}", lambda m: m[1] + next(values, t["light"]), css)
    CSS.write_text(css)
    theme, widgets = NATIVE
    ts, js = theme.read_text(), widgets.read_text()
    for name, t in shared().items():
        ts = re.sub(rf"(?m)^(  {name}: ')#[0-9A-Fa-f]{{6}}'", lambda m: f"{m[1]}{t['dark']}'", ts)
        js = re.sub(rf'("{name}": ")#[0-9A-Fa-f]{{6}}"', lambda m: f'{m[1]}{t["dark"]}"', js)
    theme.write_text(ts)
    widgets.write_text(js)


def main(argv: list[str]) -> int:
    if "--write" in argv:
        write_shared()
    try:
        css = CSS.read_text()
        tokens = read_tokens(css)
        if shared_wrong(css):
            raise TokenError("; ".join(shared_wrong(css)))
    except TokenError as exc:
        print(f"build_tokens: {exc}", file=sys.stderr)
        return 1
    print(f"build_tokens: {len(tokens['colors']['dark'])} colours in app.css, both modes, all on the approved list")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
