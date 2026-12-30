// Goal confidence on the web app, drawn on #/confidence from the server's answer for made-up runners
// (tests/fixtures/confidence.json, written by scripts/confidence_eval.py --fixtures). Words come from the
// answer; the screen doesn't invent a probability. Both themes, the order of the screen, and changing the goal.
// Run: node tests/app_confidence_test.js  (needs playwright and Chromium; SHOTS=dir to save screenshots)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const SAID = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "confidence.json"), "utf8"));
// An answer from before the rebuild: accounts the new one isn't on for yet (garmin_mcp/confidence_switch.py).
const SAID_V1 = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "confidence_v1.json"), "utf8"));
const SHOTS = process.env.SHOTS;
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

async function open(browser, answer, { theme = "dark", target, feel, size = { width: 390, height: 844 } } = {}) {
  const ctx = await browser.newContext({ viewport: size, serviceWorkers: "block", colorScheme: theme, deviceScaleFactor: 2 });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  const sent = [], serve = { answer };
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/confidence/target") {
      const body = r.request().postDataJSON();
      sent.push(body);
      return target(body, r);
    }
    if (u.pathname === "/app/api/confidence/feel") {
      sent.push(r.request().postDataJSON());
      return feel(sent.at(-1), r);
    }
    if (u.pathname === "/app/api/confidence") return r.fulfill(serve.answer.error ? { status: 502, json: serve.answer } : { json: serve.answer });
    if (u.pathname === "/app/api/event") return r.fulfill({ json: { ok: true } });
    if (u.pathname === "/app/api/features") return r.fulfill({ json: { chat: false } });
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("http://localhost/app/#/confidence?from=plan");
  await page.waitForSelector(answer.error ? "#screen button" : "h1.headline");
  await page.waitForTimeout(250);
  return { ctx, page, errors, sent, serve };
}

// Contrast of each label and meta line against what's behind it.
const contrast = () => {
  const rgb = (c) => (c.match(/[\d.]+/g) || []).map(Number);
  const lum = ([r, g, b]) => [r, g, b].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }).reduce((t, v, i) => t + v * [0.2126, 0.7152, 0.0722][i], 0);
  const behind = (el) => { for (let e = el; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c.length === 3 || c[3] > 0.99) return c; } return [255, 255, 255]; };
  return Math.min(...[...document.querySelectorAll(".conf-label, .conf-band, #screen .meta")].map((el) => {
    const a = lum(rgb(getComputedStyle(el).color)), b = lum(behind(el));
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  }));
};

(async () => {
  const browser = await chromium.launch();
  try {
    if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
    for (const [name, d] of Object.entries(SAID)) {
      const p = await open(browser, d);
      const got = await p.page.evaluate(() => ({ text: document.getElementById("screen").textContent.replace(/\s+/g, " "), h1: document.querySelector("h1").textContent,
        wide: document.documentElement.scrollWidth <= innerWidth, labels: [...document.querySelectorAll(".conf-label:not([class*=conf-way])")].map((x) => x.textContent),
        bars: document.querySelectorAll(".conf-bar > span").length, trend: !!document.querySelector(".conf-trend"),
        ways: [...document.querySelectorAll("#conf-change .conf-label")].map((x) => x.textContent), change: !!document.querySelector("#conf-change"),
        asks: !!document.querySelector("#conf-feel") }));
      const squash = (t) => String(t).replace(/\s+/g, " ");
      const words = [d.headline, d.band_said, ...d.actions.flatMap((a) => [a.text, a.why]), ...d.factors.map((f) => f.line), d.how, d.data_note, d.past_line,
        d.set_target, d.result && d.result.line, d.gap && d.gap.line, d.estimate && d.estimate.range_said, d.trend && d.trend.line,
        ...(d.change ? [d.change.line, d.change.score_line, d.change.week, ...d.change.reasons.flatMap((r) => [r.title, r.text])] : [])].filter(Boolean);
      const missing = words.filter((w) => !got.text.includes(squash(w)));
      check(`${name}: every sentence is the server's`, !missing.length, missing[0]);
      check(`${name}: labels, bars and the trend match the answer`, got.labels.join() === d.factors.map((f) => f.label).join() && got.bars === d.factors.length && got.trend === !!d.trend);
      check(`${name}: what changed this week is there when the server says so`, got.change === !!d.change
        && got.ways.join() === (d.change ? d.change.reasons.map((r) => r.label).filter(Boolean) : []).join(), got.ways.join());
      check(`${name}: asks if it feels right only where there's an estimate`, got.asks === !!(d.state === "ok" && d.estimate));
      check(`${name}: no "undefined", no chance, no sideways scroll, no errors`, !/undefined|null|NaN|% chance/.test(got.text) && got.wide && !p.errors.length, p.errors[0] || got.text.match(/.{30}(undefined|null|NaN).{10}/));
      if (d.race) check(`${name}: the race is named at the top`, got.h1 === d.race.name, got.h1);
      if (SHOTS) await p.page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true });
      await p.ctx.close();
    }

    console.log("the order, and both themes");
    for (const theme of ["dark", "light"]) {
      const p = await open(browser, SAID["marathon-330"], { theme });
      const at = await p.page.evaluate(() => [".conf-times", "#conf-feel", "#conf-change", ".conf-actions", ".conf-bar", ".conf-trend", ".conf-how"].map((s) => document.querySelector(s).getBoundingClientRect().top));
      check(`${theme}: estimate and goal, does it feel right, what changed, actions, factors, trend, how`, at.every((y, i) => !i || y > at[i - 1]), at.join());
      const least = await p.page.evaluate(contrast);
      check(`${theme}: every label and line reads at 4.5:1`, least >= 4.5, least);
      if (SHOTS && theme === "light") await p.page.screenshot({ path: path.join(SHOTS, "marathon-330-light.png"), fullPage: true });
      await p.ctx.close();
    }

    console.log("no goal race");
    for (const [name, d] of [["new", Object.values(SAID).find((x) => x.state === "no_goal")],
      ["old", { ...SAID_V1, state: "no_goal", race: null, estimate: null, garmin: null, factors: [], set_target: null, band: "no_goal", band_said: "No goal race",
        headline: "Add a goal race to your plan to see how training supports it.", next_step: "Set a goal race on your plan. A target time is optional." }]]) {
      let q = await open(browser, d);
      check(`${name}: no way to the builder unless the server says so`, !(await q.page.$("#conf-build")));
      await q.ctx.close();
      q = await open(browser, { ...d, build: true });
      check(`${name}: Build a plan is under what to do next`, (await q.page.getAttribute("#conf-build", "href")) === "#/build?from=confidence"
        && await q.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      if (SHOTS) await q.page.screenshot({ path: path.join(SHOTS, `no-goal-${name}.png`) });
      check(`${name}: no page errors`, !q.errors.length, q.errors.join("; "));
      await q.ctx.close();
    }

    console.log("on a computer");
    for (const [name, d] of Object.entries(SAID)) for (const width of [1024, 1440]) {
      const p = await open(browser, d, { size: { width, height: 900 } });
      const got = await p.page.evaluate(() => {
        const cols = [...document.querySelectorAll(".desk-conf > *")], box = (s) => { const el = document.querySelector(s); return el && el.getBoundingClientRect(); };
        return { text: document.getElementById("screen").textContent.replace(/\s+/g, " "), wide: document.documentElement.scrollWidth <= innerWidth,
          tops: cols.map((c) => Math.round(c.getBoundingClientRect().top)), over: cols.length > 1 && cols[0].getBoundingClientRect().right > cols[1].getBoundingClientRect().left,
          card: box(".desk-conf .card").width, button: (box("#conf-target") || { width: 0 }).width };
      });
      const want = [d.headline, d.band_said, ...d.actions.map((a) => a.text), ...d.factors.map((f) => f.line), d.how, d.trend && d.trend.line, d.change && d.change.line, d.feel && d.feel.question].filter(Boolean);
      const lost = want.filter((x) => !got.text.includes(String(x).replace(/\s+/g, " ")));
      check(`${name}, ${width}: everything is there, side by side, with no stretched card or button`, !lost.length && got.wide && !got.over
        && new Set(got.tops).size === 1 && got.card <= 640 && got.button < 240 && !p.errors.length, lost[0] || p.errors[0] || JSON.stringify({ ...got, text: "" }));
      await p.ctx.close();
    }
    const big = await open(browser, SAID["marathon-330"], { size: { width: 1440, height: 1000 }, feel: (body, r) => r.fulfill({ json: { feel: { ...SAID["marathon-330"].feel, said: body.answer, why: null } } }) });
    await big.page.evaluate(() => window.scrollTo(0, 400));
    await big.page.waitForTimeout(150);
    const held = await big.page.evaluate(() => { const r = document.querySelector(".desk-conf .conf-band").getBoundingClientRect(); return r.top > 60 && r.bottom < innerHeight; });
    check("where they are stays in view while the reasons scroll", held);
    await big.page.click('[data-conf-feel="too_slow"]');
    await big.page.waitForSelector("#conf-why");
    check("and an answer there is kept without moving the page", await big.page.evaluate(() => window.scrollY > 200));
    if (SHOTS) await big.page.screenshot({ path: path.join(SHOTS, "desktop-scrolled.png") });
    await big.page.setViewportSize({ width: 390, height: 844 });
    await big.page.waitForSelector("#screen:not(:has(.desk-conf))", { timeout: 4000 }).catch(() => {});
    check("a window made narrow goes back to one column", !(await big.page.$(".desk-conf")) && !big.errors.length, big.errors[0]);
    await big.ctx.close();

    console.log("changing the goal");
    const p = await open(browser, SAID["marathon-330"], { target: (body, r) => body.target === "soon"
      ? r.fulfill({ status: 400, json: { error: "Write the target as a finish time like 1:21." } })
      : r.fulfill({ json: body.target === "finish" ? SAID["beginner-finish"] : SAID["conservative-goal"] }) });
    await p.page.click("#conf-target");
    check("the sheet starts from the goal there is, ready to type", await p.page.evaluate(() => document.activeElement.id === "conf-time" && document.activeElement.value === "3:30"));
    if (SHOTS) await p.page.screenshot({ path: path.join(SHOTS, "target-sheet.png") });
    await p.page.fill("#conf-time", "soon");
    await p.page.press("#conf-time", "Enter");
    await p.page.waitForFunction(() => document.getElementById("conf-said").textContent);
    check("a time that can't be read says so and stays open", (await p.page.textContent("#conf-said")).includes("finish time"));
    await p.page.fill("#conf-time", "3:15");
    p.serve.answer = SAID["conservative-goal"];
    await p.page.press("#conf-time", "Enter");
    await p.page.waitForFunction((h) => document.getElementById("screen").textContent.includes(h), SAID["conservative-goal"].headline);
    check("the new answer is drawn at once", p.sent.at(-1).target === "3:15" && !(await p.page.$("#scrim")));
    await p.page.click("#conf-target");
    await p.page.click("#conf-finish");
    await p.page.waitForFunction((h) => document.getElementById("screen").textContent.includes(h), SAID["beginner-finish"].headline);
    check("just finishing is one tap", p.sent.at(-1).target === "finish");
    check("no page errors", !p.errors.length, p.errors.join("; "));
    await p.ctx.close();

    console.log("does it feel right");
    const q = SAID["marathon-330"].feel;
    const w = await open(browser, SAID["marathon-330"], { feel: (body, r) => body.why === "x"
      ? r.fulfill({ status: 400, json: { error: "Keep it to 280 characters." } })
      : r.fulfill({ json: { feel: { ...q, said: body.answer, why: body.why || null } } }) });
    check("no reason is asked for before an answer", !(await w.page.$("#conf-why")));
    await w.page.click('[data-conf-feel="too_fast"]');
    await w.page.waitForSelector("#conf-why");
    check("one tap is kept", w.sent.length === 1 && w.sent[0].answer === "too_fast" && w.sent[0].why === ""
      && await w.page.getAttribute('[data-conf-feel="too_fast"]', "aria-checked") === "true", JSON.stringify(w.sent));
    await w.page.fill("#conf-why", "x");
    await w.page.press("#conf-why", "Enter");
    await w.page.waitForFunction(() => document.getElementById("conf-feel-said").textContent);
    check("what the server refuses is said, and the words stay", (await w.page.inputValue("#conf-why")) === "x");
    await w.page.fill("#conf-why", 'Hilly "course" <b>');
    await w.page.click("#conf-why-form button");
    await w.page.waitForFunction(() => document.getElementById("conf-feel-said").textContent === "");
    check("a reason goes with the answer, as text", w.sent.at(-1).why === 'Hilly "course" <b>' && (await w.page.inputValue("#conf-why")) === 'Hilly "course" <b>' && !w.errors.length);
    if (SHOTS) await w.page.waitForTimeout(400);   // the card is drawn again once it's kept
    if (SHOTS) await w.page.locator("#conf-feel").screenshot({ path: path.join(SHOTS, "feel-said.png") });
    await w.ctx.close();

    console.log("an account the new one isn't on for");
    for (const theme of ["dark", "light"]) {
      const v = await open(browser, SAID_V1, { theme });
      const got = await v.page.evaluate(() => ({ text: document.getElementById("screen").textContent.replace(/\s+/g, " "), h1: document.querySelector("h1").textContent,
        wide: document.documentElement.scrollWidth <= innerWidth, fresh: !!document.querySelector("#conf-target, #conf-feel, #conf-change, .conf-trend, .conf-bar"),
        score: getComputedStyle(document.querySelector(".confv1-n")).fontSize, dots: document.querySelectorAll(".confv1-dot").length }));
      const lost = [`${SAID_V1.score_said} of 100`, SAID_V1.headline, SAID_V1.honest, SAID_V1.estimate.range_said, SAID_V1.next_step, SAID_V1.set_target, SAID_V1.how, ...SAID_V1.factors.map((x) => x.line)].filter((x) => !got.text.includes(x));
      check(`${theme}: the screen is the one they had`, !lost.length && got.h1 === SAID_V1.headline && got.score === "44px" && got.dots === SAID_V1.factors.length, lost[0] || JSON.stringify(got));
      check(`${theme}: with nothing of the new one, and no errors`, !got.fresh && got.wide && !/undefined|null|NaN/.test(got.text) && !v.errors.length, v.errors[0]);
      if (SHOTS) await v.page.screenshot({ path: path.join(SHOTS, `v1-${theme}.png`), fullPage: true });
      await v.ctx.close();
    }

    console.log("a failed read");
    const f = await open(browser, { error: "Couldn't load your training just now. Try again in a moment.", state: "error" });
    const text = await f.page.textContent("#screen");
    check("says so and offers to try again, not an empty goal", /Couldn't load your training/.test(text) && /try again/i.test(text) && !/goal race/i.test(text), text);
    await f.ctx.close();
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall passed");
  process.exit(failed ? 1 : 0);
})();
