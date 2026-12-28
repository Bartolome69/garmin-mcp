#!/usr/bin/env node
// The web app's strength screens, one for each design, from the made-up runner in tests/strength_fixture.js; and a check that
// nothing on any of them is wider than the screen.
//   node scripts/strength_shots.js <out dir>     web-<name>-390.png, -360.png (dark), and -light and -desk for a few

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");
const { open, account } = require("../tests/strength_fixture.js");

const OUT = path.resolve(process.argv[2] || "shots"), only = process.argv[3];
const press = (st, n = 0) => async (p) => { await p.locator(`[data-st="${st}"]`).nth(n).click({ timeout: 8000 }); await p.waitForTimeout(350); };
const all = (...steps) => async (p) => { for (const s of steps) await s(p); };
const GOBLET = "#/strength/exercise?key=goblet%20squat%7Cdumbbell&from=today&w=today";

const SHOTS = [
  { name: "00-today", scene: "planned", hash: "#/today", tall: true, also: true },
  { name: "01-planned", scene: "planned", hash: "#/session/2026-12-28?from=today", tall: true, also: true },
  { name: "36-supersets-today", scene: "supersets", hash: "#/today", tall: true, also: true },
  { name: "37-supersets-planned", scene: "supersets", hash: "#/session/2026-12-28?from=today", tall: true, also: true },
  { name: "38-supersets-workout", scene: "supersets", hash: "#/today", step: press("start"), tall: true },
  { name: "39-swiped", scene: "mid", hash: "#/strength", also: true, step: async (p) => {
    const b = await p.locator(".st-swipe").nth(2).boundingBox();
    await p.mouse.move(b.x + b.width - 20, b.y + 20); await p.mouse.down(); await p.mouse.move(b.x + b.width - 60, b.y + 20); await p.mouse.move(b.x + b.width - 110, b.y + 20); await p.mouse.up();
  } },
  { name: "02-started", scene: "started", hash: "#/strength" },
  { name: "03-keypad", scene: "started", hash: "#/strength", step: press("edit") },
  { name: "04-resting", scene: "mid", hash: "#/strength", also: true },
  { name: "05-rest-done", scene: "rested", hash: "#/strength" },
  { name: "06-exercise-menu", scene: "mid", hash: "#/strength", step: press("ex-menu", 1) },
  { name: "07-add-exercise", scene: "mid", hash: "#/strength/add", tall: true },
  { name: "08-exercise-added", scene: "late", hash: "#/strength", step: all(press("add"), press("pick", 2)) },
  { name: "09-unticked", scene: "late", hash: "#/strength", step: press("finish") },
  { name: "10-finish", scene: "late", hash: "#/strength/finish", step: press("feel", 1) },
  { name: "11-saved", scene: "saved", hash: "#/strength/workout/today?from=today", tall: true, also: true },
  { name: "12-history", scene: "saved", hash: GOBLET, tall: true, also: true },
  { name: "13-workout-menu", scene: "mid", hash: "#/strength", step: press("menu") },
  { name: "14-discard", scene: "mid", hash: "#/strength", step: all(press("menu"), press("ask-discard")) },
  { name: "20-first-ever", scene: "first", hash: "#/today", step: press("start") },
  { name: "21-pounds", scene: "mid", hash: "#/strength", miles: true },
  { name: "22-minimised", scene: "mid", hash: "#/plan" },
  { name: "23-offline", scene: "mid", hash: "#/strength", offline: true },
  { name: "23b-saved-offline", scene: "late", hash: "#/strength/finish", offline: true, step: all(press("feel", 1), press("save")), tall: true },
  { name: "24-resume", scene: "paused", hash: "#/today" },
  { name: "25-new-workout", scene: "planned", hash: "#/plan", step: async (p) => { await p.locator("[data-new-workout]").click(); } },
  { name: "26-rest-day", scene: "rest", hash: "#/today" },
  { name: "27-plan-week", scene: "planned", hash: "#/plan", tall: true },
  { name: "28-plan-done", scene: "saved", hash: "#/plan", tall: true, also: true },
  { name: "30-exercises", scene: "saved", hash: "#/strength/exercises" },
  { name: "31-training", scene: "planned", hash: "#/you/training", tall: true },
  { name: "33-reorder", scene: "mid", hash: "#/strength", step: all(press("ex-menu", 1), press("order"), async (p) => {
    const b = await p.locator("[data-grip]").nth(1).boundingBox(), x = b.x + b.width / 2, y = b.y + b.height / 2;
    await p.mouse.move(x, y); await p.mouse.down(); await p.mouse.move(x, y + 74, { steps: 6 }); await p.waitForTimeout(250);
  }) },
  { name: "34-equipment", scene: "mid", hash: "#/strength", step: press("kit") },
  { name: "35-search", scene: "mid", hash: "#/strength/add", tall: true, step: async (p) => { await p.locator("#st-search").fill("calf raise"); } },
  { name: "40-watch-beside", scene: "saved", hash: "#/strength/workout/today?from=today", watch: "free", tall: true, also: true },
  { name: "41-watch-sets", scene: "planned", hash: "#/run/9001?from=today", watch: "sets", tall: true, also: true },
  { name: "42-watch-free", scene: "planned", hash: "#/run/9001?from=today", watch: "free", tall: true, also: true },
  { name: "43-watch-adding", scene: "planned", hash: "#/run/9001?from=today", watch: "free", step: press("add-sets"), also: true },
  { name: "44-watch-extra-adding", scene: "planned", hash: "#/run/9001?from=today", watch: "extra", step: press("add-sets") },
  { name: "32-edit", scene: "saved", hash: "#/strength/edit/today?from=today", tall: true },
];

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch();
  let wide = 0;
  // A few at a time.
  const todo = SHOTS.filter((x) => !only || x.name.startsWith(only));
  await Promise.all([1, 2, 3, 4].map(async () => { for (let s = todo.shift(); s; s = todo.shift()) await shoot(s); }));
  async function shoot(s) {
    const sizes = [["390", 390, "dark"], ["360", 360, "dark"], ...(s.also ? [["light", 390, "light"], ["desk", 1280, "dark"]] : [])];
    for (const [tag, width, theme] of sizes) {
      const acct = account();
      acct.up = !s.offline;
      const { ctx, page, unexpected } = await open(browser, { scene: s.scene, hash: s.hash, width, height: width === 1280 ? 860 : undefined, theme, miles: s.miles, watch: s.watch, acct, scale: 2 });
      if (s.step) await s.step(page);
      if (s.tall && width < 1000) {
        const need = await page.evaluate(() => { const b = document.querySelector(".st-full:not([hidden]) .st-scroll"); return b ? b.scrollHeight : document.documentElement.scrollHeight; });
        await page.setViewportSize({ width, height: Math.max(width === 360 ? 800 : 844, need) });
      }
      await page.waitForTimeout(350);
      const over = await page.evaluate(() => [...document.querySelectorAll("body *")].filter((e) => { const r = e.getBoundingClientRect(); return r.width && (r.right > innerWidth + 1 || r.left < -1) && !e.closest("svg,.sr-only,#ptr,.st-del,.st-swipe[style]"); }).map((e) => `${e.tagName}.${e.className}`).slice(0, 3)
        .concat([...document.querySelectorAll(".st-full .strong,.st-ex-name,.st-val,.st-heads span,.pill,.st-fig")].filter((e) => e.offsetParent && !e.closest(".st-del") && e.scrollWidth > e.clientWidth + 1).map((e) => `cut: ${e.textContent}`)));
      if (over.length || unexpected.length) { wide += 1; console.log(`FAIL ${s.name} ${tag}`, over, unexpected); }
      await page.screenshot({ path: path.join(OUT, `web-${s.name}-${tag}.png`) });
      await ctx.close();
    }
  }
  await browser.close();
  console.log(wide ? `${wide} with something wrong` : "nothing wider than the screen");
  process.exit(wide ? 1 : 0);
})();
