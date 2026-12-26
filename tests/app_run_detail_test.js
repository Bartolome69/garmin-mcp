// The web run screen draws what the server says about a run (1 Dec), in a real browser: the five
// synthetic worlds' answers (tests/fixtures/run_detail/*.expected.json, which
// tests/run_detail_test.py proves against the real route) are served as the API's answer, and
// the page is read back. The page does no analysis of its own, so what is on screen is the
// answer's own figures: the chart's bars stand where the server put them, a run with no heart
// rate has no HR tile, column or label, recoveries are compact rows, an off-target rep is amber
// with its words, and a missing value is a dash, never NaN.
//
// Run: node tests/app_run_detail_test.js   (needs the playwright package and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const FIX = path.join(__dirname, "fixtures", "run_detail");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png" };
const answer = (name) => JSON.parse(fs.readFileSync(path.join(FIX, `${name}.expected.json`), "utf8"));

let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

async function open(browser, run, look = {}) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block", deviceScaleFactor: look.scale || 1,
    colorScheme: look.dark ? "dark" : "light" });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  // A saved copy of the answer, as an older server sent it (look.stale), drawn first while the fresh one is awaited (look.delay ms).
  if (look.stale) {
    await ctx.addInitScript(([id, value]) => { localStorage.setItem(`daash.c.run/${id}`, value); localStorage.setItem("daash.c.#", `run/${id}`); },
      [run.activity_id, JSON.stringify(look.stale)]);
  }
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/event") return r.fulfill({ json: { ok: true } });
    if (u.pathname.startsWith("/app/api/")) {
      if (u.pathname === `/app/api/run/${run.activity_id}`) {
        if (look.delay) await new Promise((done) => setTimeout(done, look.delay));
        return r.fulfill({ json: run });
      }
      return r.fulfill({ json: { error: "not in this test" } });
    }
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  await page.clock.install({ time: new Date("2026-12-01T08:30:00Z") });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.goto(`http://localhost/app/#/run/${run.activity_id}?from=plan`);
  await page.waitForSelector(".verdict");
  return { ctx, page, errors };
}

const texts = (page, sel) => page.$$eval(sel, (xs) => xs.map((x) => x.textContent.trim()));

(async () => {
  const browser = await chromium.launch();
  try {
    // -- the 1 Dec sharpener ------------------------------------------------------------------
    console.log("the 1 Dec sharpener");
    const S = answer("sharpener_4x1km");
    const p = await open(browser, S);
    check("the verdict is the server's sentence", (await p.page.textContent(".verdict")) === "Hit all four reps on target. The last one drifted 7 bpm higher.");
    const tiles = await p.page.$$eval(".stats4 > div", (xs) => xs.map((x) => [...x.children].map((c) => c.textContent)));
    check("four tiles, the rep pace with its planned range under it",
      JSON.stringify(tiles) === JSON.stringify([["8.8", "km", ""], ["42:49", "time", ""], ["3:50", "/km reps", "3:45–3:55 planned"], ["160", "bpm reps", ""]]), JSON.stringify(tiles));
    const chart = await p.page.$eval(".run-chart svg", (svg) => {
      const reps = [...svg.querySelectorAll("rect")].filter((r) => r.getAttribute("rx") === "3" && !r.getAttribute("stroke-dasharray") && r.getAttribute("fill") !== "none"
        && !(r.getAttribute("fill") || "").startsWith("var(--band"));
      const dashed = [...svg.querySelectorAll("rect")].filter((r) => r.getAttribute("stroke-dasharray"));
      const band = [...svg.querySelectorAll("rect")].filter((r) => (r.getAttribute("fill") || "").startsWith("var(--band"));
      return { heights: reps.map((r) => Number(r.getAttribute("height"))), tops: reps.map((r) => Number(r.getAttribute("y"))),
        dashed: dashed.length, band: band.map((b) => [Number(b.getAttribute("y")), Number(b.getAttribute("height"))]),
        texts: [...svg.querySelectorAll("text")].map((t) => t.textContent) };
    });
    const work = S.chart.parts.filter((x) => x.k === "work");
    check("each rep bar stands where the server put it (y is a fraction of the chart's height)",
      work.length === 4 && work.every((w, i) => Math.abs(chart.tops[i] - w.y * 150) < 0.2), JSON.stringify(chart.tops));
    check("a dashed planned box for each rep, and the shaded target band between the server's top and bottom",
      chart.dashed === 4 && chart.band.length === 4 && chart.band.every(([y, h]) => Math.abs(y - S.chart.band.top * 150) < 0.2 && Math.abs(y + h - S.chart.band.bottom * 150) < 0.2), JSON.stringify(chart.band));
    check("the pace labels are the server's strings (heart rate labels only where a bar is wide enough)", ["3:52", "3:50", "3:49", "3:48"].every((t) => chart.texts.includes(t)) && !chart.texts.some((t) => /NaN/.test(t)), JSON.stringify(chart.texts));
    check("the caption lists the rep paces", (await p.page.textContent(".chart-caption")) === "All four reps inside the target: 3:52, 3:50, 3:49 and 3:48.");
    const rows = await p.page.$$eval(".cmp:not(.head)", (xs) => xs.map((x) => ({ compact: x.classList.contains("compact"), text: [...x.children].map((c) => c.textContent.replace(/\s+/g, " ").trim()).join(" ") })));
    check("ten rows: warm-up, reps, four compact recoveries, cool-down", rows.length === 10 && rows.filter((r) => r.compact).length === 4, JSON.stringify(rows.map((r) => r.compact)));
    check("a recovery row is its time, pace and heart rate", rows[2].text === "Recovery · 90 s 1:30 7:54 148", rows[2].text);
    check("a rep row has its step, target, pace and heart rate", rows[1].text.includes("Rep 1") && rows[1].text.includes("3:45–3:55") && rows[1].text.includes("3:52") && rows[1].text.includes("156"), rows[1].text);
    // One take (Dec 19, option C): the run's meaning is said once at the top, so no rep-insight list or comparison sentence.
    const titles = await texts(p.page, ".section-title");
    check("no rep insights section, and last time is numbers only", !titles.includes("What it shows") && !titles.includes("Compared with last time")
      && titles.includes("Last time") && (await p.page.textContent("body")).includes("3:50 /km"), JSON.stringify(titles));
    check("last time says when the earlier session was built differently",
      (await p.page.textContent(".compare-note")) === "Threshold 3 × 3 km had longer reps, so the two are not like for like.");
    check("splits are collapsed until asked for", (await p.page.getAttribute("#splits-toggle", "aria-expanded")) === "false" && (await p.page.isHidden("#splits")));
    check("one status line over the verdict: how it went and what it counts for, no next session", (await p.page.textContent(".run-status")) === "On target · Counts as done"
      && (await p.page.$(".effect")) === null && !(await p.page.textContent("body")).includes("Next: Thursday"));
    const body = await p.page.textContent("body");
    check("nothing reads as NaN, undefined or null", !/NaN|undefined|null/.test(body), body.match(/.{20}(NaN|undefined|null).{20}/));
    check("no page threw an error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();

    // -- a saved copy from before the server drew the bars --------------------------------------------
    console.log("a saved copy from an older answer");
    const old = answer("sharpener_4x1km");
    for (const part of old.chart.parts) { delete part.w; delete part.y; }
    delete old.chart.band.top; delete old.chart.band.bottom;
    const s1 = await open(browser, S, { stale: old, delay: 2500 });
    const first = await s1.page.$$eval(".run-chart svg rect", (xs) => xs.map((r) => ["x", "y", "width", "height"].map((a) => r.getAttribute(a))));
    check("it draws no chart rather than a blank one full of NaN, and throws nothing", first.length === 0 && s1.errors.length === 0, JSON.stringify(first.slice(0, 2)) + s1.errors.join("; "));
    check("the rest of the saved copy is there at once", (await s1.page.textContent(".verdict")).startsWith("Hit all four reps"));
    await s1.page.waitForSelector(".run-chart svg rect", { timeout: 15000 });
    const fresh = await s1.page.$$eval(".run-chart svg rect", (xs) => xs.map((r) => ["x", "y", "width", "height"].map((a) => r.getAttribute(a))).flat());
    check("and when the fresh answer arrives the bars are drawn, none of them NaN", fresh.length > 0 && !fresh.some((v) => v === null || /NaN/.test(v)), JSON.stringify(fresh.slice(0, 8)));
    await s1.ctx.close();
    const oldEasy = answer("easy_run");
    for (const part of oldEasy.chart.parts) { delete part.h; delete part.hy; }
    delete oldEasy.chart.band.ylo; delete oldEasy.chart.band.yhi;
    const s2 = await open(browser, answer("easy_run"), { stale: oldEasy, delay: 2500 });
    check("a saved km chart with no heights draws nothing either", (await s2.page.$$eval(".run-chart svg rect", (xs) => xs.length)) === 0 && s2.errors.length === 0, s2.errors.join("; "));
    await s2.ctx.close();

    // -- an off-target rep, and a hand-pressed lap joined into its rep -------------------------------
    console.log("an off-target rep and a joined lap");
    const O = answer("sharpener_4x1km");
    const rep3 = O.planned_and_run.find((r) => r.rep === 3);
    Object.assign(rep3, { note: "17 s/km slower than range", miss_text: "17 s/km slower than range", soft: true, miss: "slow", pace: "4:06" });
    O.alignment = { status: "loose", extra_laps: 0, joined: 1, note: "Two laps were joined to make rep 2." };
    const q = await open(browser, O);
    const amber = await q.page.$$eval(".cmp .soft", (xs) => xs.map((x) => x.textContent.trim()));
    check("the off-target rep is amber, with its words beside the colour", amber.includes("17 s/km slower than range") && amber.includes("4:06"), JSON.stringify(amber));
    check("and the colour is the amber one, never red", await q.page.$eval(".cmp .soft", (e) => getComputedStyle(e).color) !== "rgb(255, 59, 48)");
    check("the alignment note sits under the table", (await q.page.textContent(".align-note")) === "Two laps were joined to make rep 2.");
    await q.ctx.close();

    // -- no heart rate -----------------------------------------------------------------------------
    console.log("a run with no heart rate");
    const N = answer("no_hr_run");
    const n = await open(browser, N);
    const nt = await n.page.$$eval(".stats4 > div", (xs) => xs.map((x) => x.children[1].textContent));
    check("three tiles, no heart-rate tile", JSON.stringify(nt) === JSON.stringify(["km", "time", "/km reps"]) && (await n.page.$eval(".stats4", (e) => e.classList.contains("s3"))), JSON.stringify(nt));
    check("no HR column in the table", (await n.page.$$eval(".cmp.head > span", (xs) => xs.length)) === 3 && (await n.page.$$eval(".cmp:not(.head) .num", (xs) => xs.every((x) => x.textContent.trim() !== ""))));
    check("no heart rate on the chart", !(await n.page.$$eval(".run-chart svg text", (xs) => xs.some((t) => /bpm/.test(t.textContent)))));
    const nb = await n.page.textContent("body");
    check("no heart rate anywhere in the verdict or the comparison, and no stray dashes for it",
      !/bpm/.test(await n.page.textContent(".verdict")) && nb.includes("Rep pace") && !nb.includes("Rep HR") && !/NaN|undefined/.test(nb));
    await n.page.click("#splits-toggle");
    check("its splits show a dash, not a number, where there is no heart rate", (await n.page.$$eval("#splits .splits-row:not(.head) span:last-child", (xs) => xs.every((x) => x.textContent === "—"))));
    check("no page threw an error", n.errors.length === 0, n.errors.join("; "));
    await n.ctx.close();

    // -- an easy run ---------------------------------------------------------------------------------
    console.log("an easy run");
    const E = answer("easy_run");
    const e = await open(browser, E);
    const et = await texts(e.page, ".section-title");
    check("no comparison with earlier easy runs under the stats: the take at the top says it (Dec 25)",
      !et.includes("Against your recent easy runs") && !(await e.page.textContent("body")).includes("easy runs 3 to 7 weeks ago"), JSON.stringify(et));
    check("no comparison with last time, no rep insights", !et.includes("Compared with last time") && !et.includes("What it shows"), JSON.stringify(et));
    // The km chart's bars and heart-rate line stand where the server put them (h and hy are shares of the bar and line regions).
    const kmBars = await e.page.$$eval(".run-chart svg rect[rx='3']", (xs) => xs.map((r) => Number(r.getAttribute("y"))));
    const kms = E.chart.parts.filter((x) => x.k === "km");
    check("each km bar's top is the server's height for it (h)", kms.length > 1 && kmBars.length >= kms.length
      && kms.every((k, i) => Math.abs(kmBars[i] - (110 - k.h * (110 - 26))) < 0.2), JSON.stringify(kmBars.slice(0, 4)));
    const line = await e.page.$eval(".run-chart svg polyline", (l) => l.getAttribute("points").split(" ").map((p) => Number(p.split(",")[1])));
    const withHr = kms.filter((k) => k.hy != null);
    check("the heart-rate line's points are the server's (hy)", line.length === withHr.length && withHr.every((k, i) => Math.abs(line[i] - (174 - k.hy * (174 - 130))) < 0.2), JSON.stringify(line.slice(0, 4)));
    check("the stat row shows the easy range under the heart rate", (await e.page.$$eval(".stats4 .plan", (xs) => xs.map((x) => x.textContent))).includes("120–145 easy range"));
    check("no page threw an error", e.errors.length === 0, e.errors.join("; "));
    await e.ctx.close();

    // -- a session stopped part way ------------------------------------------------------------------
    console.log("a session stopped part way");
    const M = answer("missed_session");
    const m = await open(browser, M);
    check("the verdict says what was done of what was planned", (await m.page.textContent(".verdict")).startsWith("Ran three of four reps, all on target."));
    const mrows = await texts(m.page, ".cmp:not(.head)");
    check("the steps not run say so, in words", mrows.filter((r) => /Not run/.test(r)).length === 2, JSON.stringify(mrows));
    check("the status line says it is part of the session", (await m.page.textContent(".run-status")) === "Part of the session");
    await m.ctx.close();
    // -- a session saved as two runs (Dec 24) -------------------------------------------------
    console.log("a session saved as two runs");
    const two = JSON.parse(JSON.stringify(S));
    two.outing = { text: "2 runs counted together", runs: [{ activity_id: "5003", text: "07:46 · 2.0 km" }] };
    two.planned_and_run[two.planned_and_run.length - 1].activity_id = "5003";
    const t2 = await open(browser, two);
    check("under the title: 2 runs counted together, with the other run", (await t2.page.textContent(".outing")).includes("2 runs counted together 07:46 · 2.0 km"));
    check("the other run's link keeps the way back", (await t2.page.getAttribute(".outing a", "href")) === "#/run/5003?from=plan");
    const box = await t2.page.locator(".outing a").boundingBox();
    check("and is big enough to tap", box.height >= 44, JSON.stringify(box));
    const links = await t2.page.$$eval("a.cmp", (xs) => xs.map((x) => [x.textContent.replace(/\s+/g, " ").trim(), x.getAttribute("href")]));
    check("only the cool-down row is a link", links.length === 1 && links[0][0].startsWith("Cool down") && links[0][1] === "#/run/5003?from=plan", JSON.stringify(links));
    await t2.page.locator("a.cmp").click();
    check("tapping it opens that run", (await t2.page.evaluate(() => location.hash)) === "#/run/5003?from=plan");
    await t2.ctx.close();
    const one = await open(browser, S);
    check("a run saved once has no such line and no linked row", !(await one.page.$(".outing")) && !(await one.page.$("a.cmp")));
    await one.ctx.close();

    // -- a run well short of its session (Dec 26) -----------------------------------------------
    console.log("a run well short of its session");
    const planned12 = answer("easy_run");
    const sr = await open(browser, { ...planned12, effect: { ...planned12.effect, short: { text: "8 of 12 km", on: "Heart rate on target" } } });
    check("the status line says what was on target, how much was run, and that it counts",
      (await sr.page.textContent(".run-status")).trim() === "Heart rate on target · 8 of 12 km · Counts as done", await sr.page.textContent(".run-status"));
    check("how much was run is in amber, the rest is not", await sr.page.evaluate(() => {
      const line = document.querySelector(".run-status"), part = line.querySelector(".run-short");
      return !!part && getComputedStyle(part).color !== getComputedStyle(line).color;
    }));
    await sr.ctx.close();
    const wh = await open(browser, planned12);
    check("a whole run reads as before", (await wh.page.textContent(".run-status")).trim() === "On target · Counts as done", await wh.page.textContent(".run-status"));
    await wh.ctx.close();
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
