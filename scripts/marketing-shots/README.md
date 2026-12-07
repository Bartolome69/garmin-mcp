# Marketing screenshots of the Daash app (PWA)

    NODE_PATH=$(npm root -g) node scripts/marketing-shots/shoot.js

Needs the repo's Python environment (`.venv`, with `time-machine`), and Node with Playwright and Chromium.
It writes five screens for each of two phones to `mobile/marketing/pwa/`:

| File | Screen |
|---|---|
| `01-plan-week.png` | Plan, this week, today highlighted |
| `02-today.png` | Today, the next workout, "on your watch" |
| `03-coach.png` | Coach chat |
| `04-race-result.png` | Race result: half marathon, 1:21:33 |
| `05-plan-block.png` | Plan, the block's 16 weeks |

`iphone-15/` is 1170x2532 and `pixel/` is 1080x2400, both light mode. The picture is the app's own page, so
there is no clock or status bar in it.

## The athlete

Nobody real. `athlete.py` makes up one runner: a 16-week block, "London Marathon, sub-3", seen on the
Wednesday of week 5. The server (`server.py`) is the real one with that athlete in place of Garmin and the
clock held on that day, so the pictures are the same whenever they are taken. The Coach chat is written in
`athlete.py`, stored the way a real chat is, and drawn by the real Coach screen. No model is called.

To look around in a browser: `.venv/bin/python scripts/marketing-shots/server.py`, then open the link it prints.

## When a picture looks wrong

Fix the app, not the picture. `shoot.js` fails if a screen throws an error, scrolls sideways, has text
running off the edge, or is missing what the picture is for.
