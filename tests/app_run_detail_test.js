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
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/event") return r.fulfill({ json: { ok: true } });
    if (u.pathname.startsWith("/app/api/")) {
      if (u.pathname === `/app/api/run/${run.activity_id}`) return r.fulfill({ json: run });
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
    const told = await texts(p.page, ".insight");
    check("the rep insights, each a sentence with its number", told.length === 3 && told[0].includes("Heart rate rose from 156 on rep 1 to 165 on rep 4, up 9 bpm.")
      && told[1].includes("Rep paces within 4 s/km of each other (3:48 to 3:52)."), JSON.stringify(told));
    const titles = await texts(p.page, ".section-title");
    check("compared with last time is its own section, one sentence", titles.includes("Compared with last time")
      && told.includes("3:50 at 160 bpm vs 3:52 at 166 on 25 Nov: quicker for a lower heart rate".replace(/^/, "↺")), JSON.stringify(told));
    check("splits are collapsed until asked for", (await p.page.getAttribute("#splits-toggle", "aria-expanded")) === "false" && (await p.page.isHidden("#splits")));
    check("what it counts for, and the next session", (await p.page.textContent(".effect")).includes("Counts as done")
      && (await p.page.textContent(".effect")).includes("Next: Thursday, Easy run 8 km."));
    const body = await p.page.textContent("body");
    check("nothing reads as NaN, undefined or null", !/NaN|undefined|null/.test(body), body.match(/.{20}(NaN|undefined|null).{20}/));
    check("no page threw an error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();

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
      !/bpm/.test(await n.page.textContent(".verdict")) && nb.includes("3:50 vs 3:52 on 25 Nov: quicker") && !/NaN|undefined/.test(nb));
    await n.page.click("#splits-toggle");
    check("its splits show a dash, not a number, where there is no heart rate", (await n.page.$$eval("#splits .splits-row:not(.head) span:last-child", (xs) => xs.every((x) => x.textContent === "—"))));
    check("no page threw an error", n.errors.length === 0, n.errors.join("; "));
    await n.ctx.close();

    // -- an easy run ---------------------------------------------------------------------------------
    console.log("an easy run");
    const E = answer("easy_run");
    const e = await open(browser, E);
    const et = await texts(e.page, ".section-title");
    check("pace at heart rate against the easy runs before: its own section, one line",
      et.includes("Against your recent easy runs") && (await e.page.textContent("body")).includes("Your 4 easy runs 3 to 7 weeks ago averaged 5:24 at 142 bpm: the same pace, 5 bpm lower."), JSON.stringify(et));
    check("no comparison with last time, no rep insights", !et.includes("Compared with last time") && !et.includes("What it shows"), JSON.stringify(et));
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
    check("what it counts for says it is part of the session", (await m.page.textContent(".effect")).includes("Part of the session")
      && (await m.page.textContent(".effect")).includes("The plan still shows it as not done."));
    await m.ctx.close();
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
