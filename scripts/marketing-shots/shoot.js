// Marketing screenshots of the Daash app (PWA), for the website.
//
//   node scripts/marketing-shots/shoot.js            (needs the playwright package and Chromium)
//   NODE_PATH=$(npm root -g) node scripts/marketing-shots/shoot.js    where playwright is installed globally
//
// Starts the real server with a made-up athlete on a fixed day (server.py, athlete.py), opens the app
// the way a phone does, and saves five screens for each of two phones to mobile/marketing/pwa/.
// Light mode. The picture is the app's own page, so there is no clock or status bar in it.
// Nothing is faked in the page: every screen is what the server answers for that athlete. A run fails
// if a screen throws an error, scrolls sideways, or is missing the thing the picture is for.

const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");
const { chromium } = require("playwright");

const ROOT = path.join(__dirname, "..", "..");
const OUT = path.join(ROOT, "mobile", "marketing", "pwa");
const PORT = process.env.PORT || "8790";
const PYTHON = process.env.PYTHON || (fs.existsSync(path.join(ROOT, ".venv", "bin", "python")) ? path.join(ROOT, ".venv", "bin", "python") : "python3");
// The athlete's Wednesday morning (athlete.py NOW), so "today" in the page is the server's today.
const NOW = new Date("2027-02-03T07:40:00Z");

// Device pixels as asked for, drawn at 3x: 1170x2532 is an iPhone 15, 1080x2400 a Pixel.
const DEVICES = [
  { name: "iphone-15", width: 390, height: 844, scale: 3 },
  { name: "pixel", width: 360, height: 800, scale: 3 },
];

function startServer() {
  return new Promise((resolve, reject) => {
    const child = spawn(PYTHON, [path.join(__dirname, "server.py")], { cwd: ROOT, env: { ...process.env, PORT } });
    let seen = "";
    const timer = setTimeout(() => reject(new Error("the server did not start in 60 s:\n" + seen)), 60000);
    const read = (chunk) => {
      seen += chunk;
      const found = seen.match(/READY (\S+)/);
      if (found) { clearTimeout(timer); resolve({ child, url: found[1] }); }
    };
    child.stdout.on("data", read);
    child.stderr.on("data", read);
    child.on("exit", (code) => reject(new Error(`the server stopped (${code}):\n${seen}`)));
  });
}

// "READY" is printed just before the server starts listening, so wait until it answers.
async function listening(url) {
  for (let i = 0; i < 100; i += 1) {
    try { await fetch(url.split("#")[0]); return; } catch (e) { await new Promise((r) => setTimeout(r, 200)); }
  }
  throw new Error("the server never answered at " + url);
}

(async () => {
  const { child, url } = await startServer();
  await listening(url);
  const base = url.split("#")[0];
  const problems = [];
  const browser = await chromium.launch();
  try {
    for (const device of DEVICES) {
      const dir = path.join(OUT, device.name);
      fs.mkdirSync(dir, { recursive: true });
      const ctx = await browser.newContext({
        viewport: { width: device.width, height: device.height }, deviceScaleFactor: device.scale,
        colorScheme: "light", isMobile: true, hasTouch: true, locale: "en-GB", timezoneId: "Europe/London",
        serviceWorkers: "block",
      });
      const page = await ctx.newPage();
      page.on("pageerror", (e) => problems.push(`${device.name}: page error: ${e.message}`));
      await page.clock.install({ time: NOW });
      await page.goto(url);   // signs in with the link the server printed
      await page.waitForSelector("#screen", { timeout: 15000 });
      await page.waitForTimeout(1500);
      const token = await page.evaluate(() => localStorage.getItem("daash.access"));
      const api = (p) => page.evaluate(async ([p, t]) => (await fetch("/app/api/" + p, { headers: { Authorization: "Bearer " + t } })).json(), [p, token]);
      // The race, found the way a person would: last week's plan, the session marked as a race.
      const lastWeek = await api("plan?week=2027-01-25");
      const race = ((lastWeek.week || {}).days || []).flatMap((d) => d.sessions || []).find((s) => s.type === "race" && s.activity_id);
      if (!race) { problems.push(`${device.name}: no race in last week's plan`); continue; }

      const shots = [
        { file: "01-plan-week.png", hash: "#/plan", must: [/Week 5/, /TODAY/, /Easy run 8 km/, /Missed/] },
        { file: "02-today.png", hash: "#/today", must: [/NEXT · TODAY/i, /on your watch/i, /Easy run 8 km/, /WEEK 5 OF 16/i] },
        { file: "03-coach.png", hash: "#/coach", must: [/Should I move Thursday's tempo\?/, /move it to Friday morning/] },
        { file: "04-race-result.png", hash: `#/run/${race.activity_id}`, must: [/1:21:33/, /3:50/, /Half marathon/] },
        { file: "05-plan-block.png", hash: "#/plan/block", must: [/16 weeks to race day/, /BUILD/i, /To race day/] },
      ];
      for (const shot of shots) {
        await page.goto(base + shot.hash);
        await page.waitForTimeout(400);
        await page.reload();     // a hash change alone keeps the last screen's scroll and state
        await page.waitForSelector("#screen", { timeout: 15000 });
        await page.waitForTimeout(1800);
        await page.evaluate(() => document.fonts && document.fonts.ready);
        await page.evaluate(() => window.scrollTo(0, 0));
        const text = await page.evaluate(() => document.querySelector("#screen").innerText);
        for (const want of shot.must) if (!want.test(text)) problems.push(`${device.name} ${shot.file}: the screen does not show ${want}`);
        const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        if (wide > 0) problems.push(`${device.name} ${shot.file}: the page scrolls sideways by ${wide}px`);
        // Text cut off inside its box is a layout fault at this size, not something to crop around.
        const clipped = await page.evaluate(() => [...document.querySelectorAll("#screen *")].filter((el) => {
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.top < innerHeight && r.bottom > 0 && el.children.length === 0 && el.textContent.trim()
            && (r.right > innerWidth + 1 || r.left < -1);
        }).map((el) => el.textContent.trim().slice(0, 40)));
        if (clipped.length) problems.push(`${device.name} ${shot.file}: text runs off the screen: ${clipped.slice(0, 4).join(" | ")}`);
        await page.screenshot({ path: path.join(dir, shot.file) });
        console.log(`  ${device.name}/${shot.file}`);
      }
      await ctx.close();
    }
  } finally {
    await browser.close();
    child.kill();
  }
  if (problems.length) { console.error("\n" + problems.join("\n")); process.exit(1); }
  console.log(`\nsaved to ${path.relative(ROOT, OUT)}`);
})().catch((e) => { console.error(e); process.exit(1); });
