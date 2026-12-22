// Dec 7: a new visitor sees Garmin first; a device that already has Daash sees the email code first.
// The note under Garmin's button is the official sign-in only.
//
// Run: node tests/app_signin_test.js   (needs the playwright package and Chromium)
// Screenshots: SHOT=/opt/cursor/artifacts node tests/app_signin_test.js

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
const NOTE = "Connects your Garmin account through Garmin’s own sign-in. Daash never sees your password. You can add Claude or ChatGPT later.";
// Dec 22: Garmin leads; other watches are the smaller button under it.
const OTHER = "Use another device (COROS, Wahoo, Polar…)";
const SHOT = process.env.SHOT || "";
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 400) : ""}`);
  if (!ok) failed += 1;
}

// The rule, on its own. The page cleans the link first, then asks this.
function rule() {
  const src = fs.readFileSync(path.join(DIR, "app.js"), "utf8");
  const block = src.slice(src.indexOf("function cleanUtm("), src.indexOf("// SIGNIN_VARIANT_END"));
  return new Function(block + "\nreturn { cleanUtm, signInVariant };")();
}

{
  console.log("which order");
  const { cleanUtm, signInVariant } = rule();
  const gone = ["", "  ", "hello there", "a@b.com", "please email me", "x".repeat(41), "Home App", "daash.run?x=1"];
  check("a campaign token is kept, lowercased and trimmed",
    cleanUtm(" daash.run ") === "daash.run" && cleanUtm("HOME_APP") === "home_app" && cleanUtm("ok_1.2-3") === "ok_1.2-3"
    && cleanUtm("a".repeat(40)) === "a".repeat(40));
  check("a sentence, an address or anything else is dropped whole", gone.every((v) => cleanUtm(v) === ""), JSON.stringify(gone.map(cleanUtm)));
  const v = (utmMedium, hasSession, knownEmail) => signInVariant({ utmMedium, hasSession, knownEmail });
  check("from the homepage, or a device with no session and no email code, Garmin leads",
    v("home_app", true, true) === "new_first" && v("home_app", false, false) === "new_first"
    && v("", false, false) === "new_first" && v("email", false, false) === "new_first");
  check("a device that has signed in, or used the email code, keeps the email first",
    v("", true, false) === "returning_first" && v("", false, true) === "returning_first"
    && v("", true, true) === "returning_first" && v("other", true, false) === "returning_first");
}

const EVENTS = Symbol("events");

async function open(browser, { url, storage }) {
  const ctx = await browser.newContext({
    viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, colorScheme: "dark", serviceWorkers: "block",
  });
  if (storage) await ctx.addInitScript((pairs) => { for (const [k, v] of pairs) localStorage.setItem(k, v); }, storage);
  const events = [];
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/sign-in/event") {
      events.push(JSON.parse(r.request().postData() || "{}"));
      return r.fulfill({ json: { ok: true } });
    }
    if (u.pathname.startsWith("/app/api/") || u.pathname === "/authorize" || u.pathname === "/token") {
      return r.fulfill({ status: 400, json: { error: "not in this test" } });
    }
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) {
      return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    }
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(url, { waitUntil: "load" });
  await page.waitForSelector("#garmin", { timeout: 5000 });
  page[EVENTS] = events;
  return { ctx, page, events, errors };
}

async function layout(page) {
  return page.evaluate(() => {
    const garmin = document.getElementById("garmin");
    const form = document.getElementById("email-form");
    const note = garmin.nextElementSibling;
    const box = garmin.getBoundingClientRect();
    return {
      garminFirst: !!(garmin.compareDocumentPosition(form) & Node.DOCUMENT_POSITION_FOLLOWING),
      garminRed: garmin.classList.contains("red"),
      emailRed: !!form.querySelector("button.red"),
      label: form.querySelector("label").textContent,
      button: garmin.textContent,
      divider: (document.querySelector(".or span") || {}).textContent || "",
      note: note ? note.textContent : "",
      other: (document.getElementById("other-watch") || {}).textContent || "",
      otherAfterNote: !!(note && note.nextElementSibling && note.nextElementSibling.id === "other-watch"),
      text: document.querySelector(".signin").innerText,
      wide: box.width > 300,
    };
  });
}

(async () => {
  const browser = await chromium.launch();
  try {
    console.log("a new visitor from the homepage");
    let p = await open(browser, { url: "http://localhost/app/?utm_source=daash.run&utm_medium=home_app" });
    let lay = await layout(p.page);
    check("Garmin's button is first and red", lay.garminFirst && lay.garminRed && !lay.emailRed, JSON.stringify(lay));
    check("the email code sits under Already use Daash?", lay.label === "Your email" && lay.divider === "Already use Daash?");
    check("no watch known: Garmin's own button and note, other watches the smaller button under it",
      lay.button === "Sign in with Garmin Connect™" && lay.note === NOTE && lay.other === OTHER && lay.otherAfterNote,
      lay.button + " / " + lay.note + " / " + lay.other);
    check("the page does not describe typing a Garmin password here",
      !/type your Garmin email|sent to Garmin|either Daash|Garmin email and password/i.test(lay.text)
      && (lay.text.match(/password/gi) || []).length === 1, lay.text);
    check("Daash stays independent of Garmin", /Daash is independent and not made or endorsed by Garmin or any other device maker\./.test(lay.text));
    check("the button is the width of the page", lay.wide);
    if (SHOT) await p.page.screenshot({ path: path.join(SHOT, "signin-after-new.png"), fullPage: true });
    const viewed = p.events.find((e) => e.name === "app_signin_viewed");
    check("the view is recorded as new_first with the visit, and no address",
      viewed && viewed.variant === "new_first" && viewed.utm_source === "daash.run" && viewed.utm_medium === "home_app"
      && !JSON.stringify(p.events).includes("@") && !JSON.stringify(p.events).includes("email"), JSON.stringify(viewed));
    const cookies = await p.page.evaluate(() => document.cookie);
    check("the visit is in cookies before anyone taps",
      /(?:^|; )daash_utm_source=daash\.run/.test(cookies) && /(?:^|; )daash_utm_medium=home_app/.test(cookies)
      && /(?:^|; )daash_vid=[A-Za-z0-9-]{8,64}/.test(cookies), cookies);
    await p.page.click("#garmin");
    await p.page.waitForTimeout(300);
    const clicked = p.events.find((e) => e.name === "app_signin_clicked");
    check("tapping Garmin records garmin, still with the visit and no address",
      clicked && clicked.method === "garmin" && clicked.variant === "new_first"
      && clicked.utm_source === "daash.run" && clicked.utm_medium === "home_app"
      && !JSON.stringify(clicked).includes("@"), JSON.stringify(clicked));
    check("... and tells the Connect page Garmin, so there's no list to pass",
      /(?:^|; )daash_watch=garmin/.test(await p.page.evaluate(() => document.cookie)));
    check("the page threw nothing", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();

    console.log("a device that already has Daash");
    p = await open(browser, {
      url: "http://localhost/app/",
      storage: [["daash.initial", "B"], ["daash.had_session", "1"]],
    });
    lay = await layout(p.page);
    check("the email code is first and red", !lay.garminFirst && !lay.garminRed && lay.emailRed, JSON.stringify(lay));
    check("Garmin's button sits under New to Daash?, with the same note and the other-watch button",
      lay.label === "Already use Daash? Your email" && lay.divider === "New to Daash?" && lay.note === NOTE && lay.other === OTHER);
    check("this visit is recorded as returning_first, with no campaign",
      p.events[0] && p.events[0].name === "app_signin_viewed" && p.events[0].variant === "returning_first"
      && !p.events[0].utm_source && !p.events[0].utm_medium, JSON.stringify(p.events[0]));
    if (SHOT) await p.page.screenshot({ path: path.join(SHOT, "signin-after-returning.png"), fullPage: true });
    await p.page.fill("#email", "runner@example.com");
    await p.page.click("#email-form button");
    await p.page.waitForTimeout(300);
    const mailed = p.events.find((e) => e.method === "email_code");
    check("email me a code records email_code and not the address",
      mailed && mailed.name === "app_signin_clicked" && mailed.variant === "returning_first"
      && !JSON.stringify(p.events).includes("runner@example.com") && !JSON.stringify(p.events).includes("@"),
      JSON.stringify(p.events));
    check("the address stays on the device as a flag, not in the event",
      await p.page.evaluate(() => localStorage.getItem("daash.had_email")) === "1");
    check("the page threw nothing", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();

    console.log("the homepage link wins over a device that already has Daash");
    p = await open(browser, {
      url: "http://localhost/app/?utm_medium=home_app",
      storage: [["daash.had_session", "1"], ["daash.had_email", "1"]],
    });
    lay = await layout(p.page);
    check("Garmin still leads", lay.garminFirst && lay.garminRed && p.events[0] && p.events[0].variant === "new_first");
    await p.ctx.close();

    console.log("a watch named by daash.run (?device=)");
    p = await open(browser, { url: "http://localhost/app/?device=coros&utm_source=daash.run&utm_medium=coros" });
    lay = await layout(p.page);
    check("COROS: the button names it, and says Daash never sees the password",
      lay.button === "Connect your COROS" && /right sign-in for your COROS/.test(lay.note) && /never sees your password/.test(lay.note)
      && lay.other === "Use another device", lay.button + " / " + lay.note + " / " + lay.other);
    check("COROS is kept on the device and in the cookie the Connect page reads",
      await p.page.evaluate(() => localStorage.getItem("daash.device")) === "coros"
      && /(?:^|; )daash_watch=coros/.test(await p.page.evaluate(() => document.cookie)));
    check("the page threw nothing", p.errors.length === 0, p.errors.join("; "));
    await p.page.click("#other-watch");
    await p.page.waitForTimeout(300);
    const other = p.events.find((e) => e.name === "app_signin_clicked");
    check("Use another device records other_watch and forgets COROS, so the Connect page asks",
      other && other.method === "other_watch" && await p.page.evaluate(() => localStorage.getItem("daash.device")) === ""
      && /(?:^|; )daash_watch=list/.test(await p.page.evaluate(() => document.cookie)), JSON.stringify(other));
    await p.ctx.close();
    p = await open(browser, { url: "http://localhost/app/", storage: [["daash.device", "wahoo"]] });
    lay = await layout(p.page);
    check("a later visit remembers it", lay.button === "Connect your Wahoo", lay.button);
    await p.ctx.close();
    p = await open(browser, { url: "http://localhost/app/?device=garmin" });
    lay = await layout(p.page);
    check("Garmin: Garmin's own button and note, as before", lay.button === "Sign in with Garmin Connect™" && lay.note === NOTE,
      lay.button + " / " + lay.note);
    await p.ctx.close();
    p = await open(browser, { url: "http://localhost/app/?device=%3Cb%3Ex" });
    lay = await layout(p.page);
    check("anything else is ignored, and nothing is kept",
      lay.button === "Sign in with Garmin Connect™" && await p.page.evaluate(() => localStorage.getItem("daash.device")) === null
      && !/daash_watch/.test(await p.page.evaluate(() => document.cookie)));
    await p.ctx.close();

    console.log("building a plan still leads with Garmin, and says which visit it was");
    p = await open(browser, { url: "http://localhost/app/#/build", storage: [["daash.had_session", "1"]] });
    lay = await layout(p.page);
    check("the build page leads with Garmin", lay.garminFirst && lay.garminRed && /built in two minutes/.test(lay.text));
    check("the event is the device's order, returning_first", p.events[0] && p.events[0].variant === "returning_first");
    await p.ctx.close();

    console.log("no plan yet");
    const ctx = await browser.newContext({
      viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, colorScheme: "dark", serviceWorkers: "block",
    });
    const coach = "Help me build a training plan. Ask me about my goal and race date first.";
    await ctx.addInitScript((q) => {
      localStorage.setItem("daash.access", "x");
      localStorage.setItem("daash.refresh", "y");
      localStorage.setItem("daash.pilot", "1");
      localStorage.setItem("daash.coach_q", q);
    }, coach);
    const today = {
      today: "2026-12-07", kicker: "MON 7 DEC", headline: "No plan on the calendar", empty: true,
      assistant: "Claude", build: true, get_plan: { first: "chat", assistant: "Claude", build: true },
      ask: { claude: "https://claude.ai/new?q=x", chatgpt: "https://chatgpt.com/?q=x" },
      coach: { text: coach },
    };
    await ctx.route("**/*", async (r) => {
      const u = new URL(r.request().url());
      if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
      if (u.pathname === "/app/api/today") return r.fulfill({ json: today });
      if (u.pathname === "/app/api/features") return r.fulfill({ json: { chat: true, coach: { text: coach } } });
      if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: {} });
      const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
      if (fs.existsSync(fp) && fs.statSync(fp).isFile()) {
        return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
      }
      return r.fulfill({ status: 404, body: "" });
    });
    const page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto("http://localhost/app/#/today", { waitUntil: "load" });
    await page.waitForSelector(".gp-title", { timeout: 5000 });
    const empty = await page.locator("#screen").innerText();
    check("an empty calendar offers a first workout",
      /No plan on the calendar/.test(empty) && /Get your plan/.test(empty)
      && /Build it with Coach/.test(empty) && /Quick plan in the app/.test(empty)
      && /Or build it in Claude/.test(empty) && /watch/.test(empty), empty.slice(0, 500));
    check("the page threw nothing", errors.length === 0, errors.join("; "));
    if (SHOT) await page.screenshot({ path: path.join(SHOT, "signin-after-empty-plan.png"), fullPage: true });
    await ctx.close();

    console.log("a welcome email's link that was used offers a fresh one (BAR-69)");
    {
      const fctx = await browser.newContext({
        viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, colorScheme: "dark", serviceWorkers: "block",
      });
      const asked = [];
      await fctx.route("**/*", async (r) => {
        const u = new URL(r.request().url());
        if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
        if (u.pathname === "/app/api/sign-in/handoff") {
          asked.push(["handoff", JSON.parse(r.request().postData() || "{}")]);
          return r.fulfill({ status: 401, json: { error: "That link has already been used: each one works once.", result: "used", fresh: true } });
        }
        if (u.pathname === "/app/api/sign-in/fresh") {
          asked.push(["fresh", JSON.parse(r.request().postData() || "{}")]);
          return r.fulfill({ json: { ok: true, said: "Done. A fresh link is on its way to your email. It works for 24 hours." } });
        }
        if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { ok: true } });
        const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
        if (fs.existsSync(fp) && fs.statSync(fp).isFile()) {
          return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
        }
        return r.fulfill({ status: 404, body: "" });
      });
      const fpage = await fctx.newPage();
      const ferrors = [];
      fpage.on("pageerror", (e) => ferrors.push(e.message));
      const code = "a".repeat(32);
      await fpage.goto(`http://localhost/app/#/today?login=${code}&source=welcome_email&link=open`, { waitUntil: "load" });
      await fpage.waitForSelector("#fresh", { timeout: 5000 });
      const shown = await fpage.locator(".signin").innerText();
      check("it says the link was used and offers to email a fresh one, with another way to sign in",
        /already been used/.test(shown) && /Email me a fresh link/.test(shown) && /Sign in another way/.test(shown), shown);
      check("the code is gone from the address bar", !fpage.url().includes(code), fpage.url());
      if (SHOT) await fpage.screenshot({ path: path.join(SHOT, "fresh-link-offer.png"), fullPage: true });
      await fpage.click("#fresh");
      await fpage.waitForSelector("text=Check your email", { timeout: 5000 });
      const done = await fpage.locator(".signin").innerText();
      check("one tap asks for a fresh link with the old code, and says it is on its way",
        asked.some(([k, b]) => k === "fresh" && b.code === code) && /on its way to your email/.test(done), JSON.stringify(asked));
      if (SHOT) await fpage.screenshot({ path: path.join(SHOT, "fresh-link-sent.png"), fullPage: true });
      await fpage.click("#other");
      await fpage.waitForSelector("#garmin", { timeout: 5000 });
      check("Sign in another way opens the usual sign-in", true);
      check("the page threw nothing", ferrors.length === 0, ferrors.join("; "));
      await fctx.close();
    }
  } finally {
    await browser.close();
  }
  if (failed) {
    console.log(`\n${failed} check(s) failed`);
    process.exit(1);
  }
  console.log("\nall checks passed");
})().catch((err) => { console.error(err); process.exit(1); });
