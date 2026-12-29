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

// The app with its API answered by `answer(name, body, headers)`, which returns a fulfil() or nothing for {}.
async function served(browser, hash, { signedIn, answer, search = "", pathname = "/app/", pkce, noStorage } = {}) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, colorScheme: "dark", serviceWorkers: "block" });
  await ctx.addInitScript(({ signedIn, pkce, noStorage }) => {
    if (!localStorage.getItem("seeded")) {
      localStorage.setItem("seeded", "1");
      if (signedIn) { localStorage.setItem("daash.access", "mine"); localStorage.setItem("daash.refresh", "r"); }
    }
    if (pkce && !sessionStorage.getItem("seeded")) { sessionStorage.setItem("seeded", "1"); sessionStorage.setItem("daash.pkce", pkce); }
    if (noStorage) Object.defineProperty(window, "sessionStorage", { get() { throw new Error("denied"); } });
  }, { signedIn, pkce, noStorage });
  const calls = [], errors = [];
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    const api = u.pathname.startsWith("/app/api/");
    if (api || ["/token", "/revoke"].includes(u.pathname)) {
      const name = api ? u.pathname.slice(9) : u.pathname;
      const raw = r.request().postData() || "{}";
      const body = raw[0] === "{" ? JSON.parse(raw) : Object.fromEntries(new URLSearchParams(raw));
      const bearer = (r.request().headers().authorization || "").replace("Bearer ", "");
      calls.push({ name, body, bearer });
      const said = answer && answer(name, body, bearer);
      if (said === "drop") return r.abort();
      if (said) return r.fulfill(said);
      return r.fulfill({ json: name === "today" ? { today: "2026-12-07", kicker: "MON 7 DEC", headline: "TODAY SCREEN", empty: true } : { ok: true } });
    }
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "").replace(/^callback$/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`http://localhost${pathname}${search}${hash}`, { waitUntil: "load" });
  await page.waitForTimeout(700);
  const opened = () => calls.filter((c) => c.name === "event" && c.body.name === "app_opened").map((c) => c.body.properties);
  return { ctx, page, calls, errors, opened, text: () => page.locator("#screen").innerText(),
    of: (name) => calls.filter((c) => c.name === name) };
}
const CODE = "c".repeat(32);
const LINK = `#/today?login=${CODE}&ai=claude&source=chat&tool=get_plan`;

async function links(browser) {
  console.log("a link opened where someone is signed in already (Dec 28)");
  let p = await served(browser, LINK, { signedIn: true });
  let asked = p.of("sign-in/handoff");
  check("the server is asked once, with this browser's own sign-in, not just told",
    asked.length === 1 && asked[0].bearer === "mine" && asked[0].body.ai === "claude" && asked[0].body.standalone === false
    && !("signed_in" in asked[0].body), JSON.stringify(asked));
  check("the same account: straight to the screen, still signed in as they were", (await p.text()).includes("TODAY SCREEN")
    && await p.page.evaluate(() => localStorage.getItem("daash.access")) === "mine", await p.text());
  check("app_opened says the chat app and the tool", p.opened()[0] && p.opened()[0].ai_client === "claude" && p.opened()[0].source === "chat"
    && p.opened()[0].tool === "get_plan", JSON.stringify(p.opened()));
  check("nothing of the link is left in the address", (await p.page.evaluate(() => location.hash)) === "#/today", p.page.url());
  await p.ctx.close();

  const other = (state) => (name, body) => {
    if (name === "sign-in/handoff") {
      return body.switch ? { json: { access_token: "theirs", refresh_token: "r2" } }
        : { status: 409, json: { error: "x", result: "different", state, signed_in_as: "b***@example.com", said: state === "used" ? "That link has already been used." : undefined,
          link_for: state === "unused" ? "k***@example.com" : undefined } };
    }
    return name === "sign-in/fresh" ? { json: { ok: true, said: "Done. A fresh link is on its way to your email." } } : null;
  };
  p = await served(browser, LINK, { signedIn: true, answer: other("unused") });
  check("another account's link asks before anything else, naming both", /Switch Daash account/.test(await p.text())
    && /b\*\*\*@example/.test(await p.text()) && /k\*\*\*@example/.test(await p.text()) && !p.of("today").length, await p.text());
  if (SHOT) await p.page.screenshot({ path: path.join(SHOT, "switch-account.png") });
  await p.page.click("#stay");
  await p.page.waitForTimeout(400);
  check("Stay signed in: the screen, as they were, and the code never sent to be spent", (await p.text()).includes("TODAY SCREEN")
    && p.of("sign-in/handoff").length === 1 && await p.page.evaluate(() => localStorage.getItem("daash.access")) === "mine");
  await p.ctx.close();

  p = await served(browser, LINK, { signedIn: true, answer: other("unused") });
  await p.page.evaluate(() => { localStorage.setItem("daash.c.today", "{}"); localStorage.setItem("daash.build", "{}"); });
  await p.page.click("#switch");
  await p.page.waitForTimeout(1500);
  asked = p.of("sign-in/handoff");
  check("Switch: sent again with switch, and signed in as the other account", asked.length === 2 && asked[1].body.switch === true && asked[1].bearer === "mine"
    && await p.page.evaluate(() => localStorage.getItem("daash.access")) === "theirs" && (await p.text()).includes("TODAY SCREEN"),
    JSON.stringify(asked) + await p.text());
  check("nothing of the first account is read or kept after it, and its token is revoked",
    p.of("today").every((c) => c.bearer === "theirs") && p.of("/revoke").some((c) => c.body.token === "mine")
    && await p.page.evaluate(() => localStorage.getItem("daash.build")) === null);
  check("the open still says where it came from", p.opened().length === 1 && p.opened()[0].source === "chat" && p.opened()[0].ai_client === "claude", JSON.stringify(p.opened()));
  check("no page threw", !p.errors.length, p.errors.join("; "));
  await p.ctx.close();

  p = await served(browser, `#/today?login=${CODE}&source=weekly_email&link=day_row`, { signedIn: true, answer: other("used") });
  check("another account's used link: no switch, a fresh link instead", /already been used/.test(await p.text()) && /Email a fresh link/.test(await p.text()), await p.text());
  await p.page.click("#switch");
  await p.page.waitForTimeout(300);
  check("asked for with where the old one was from", p.of("sign-in/fresh")[0] && p.of("sign-in/fresh")[0].body.source === "weekly_email"
    && /on its way/.test(await p.text()));
  await p.ctx.close();

  // A sign-in that lapsed while the app was closed: renewed, then asked again.
  p = await served(browser, LINK, { signedIn: true, answer: (name, body, bearer) => (name === "sign-in/handoff" && bearer === "mine"
    ? { status: 401, json: { error: "Signed out.", result: "session" } } : name === "/token" ? { json: { access_token: "renewed", refresh_token: "r3" } } : null) });
  check("a lapsed sign-in is renewed first", p.of("sign-in/handoff").map((c) => c.bearer).join() === "mine,renewed" && (await p.text()).includes("TODAY SCREEN"));
  await p.ctx.close();
  p = await served(browser, LINK, { signedIn: true, answer: (name, body, bearer) => {
    if (name === "sign-in/handoff") return bearer ? { status: 401, json: { error: "Signed out.", result: "session" } } : { json: { access_token: "linked", refresh_token: "r4" } };
    return name === "/token" ? { status: 400, json: { error: "invalid_grant" } } : null;
  } });
  check("one refused for good: the link signs them in", await p.page.evaluate(() => localStorage.getItem("daash.access")) === "linked" && (await p.text()).includes("TODAY SCREEN"), await p.text());
  await p.ctx.close();
  p = await served(browser, LINK, { signedIn: true, answer: (name) => (name === "sign-in/handoff" ? "drop" : null) });
  check("no answer: the screen opens as they are", (await p.text()).includes("TODAY SCREEN"));
  await p.ctx.close();

  for (const [source, said] of [["weekly_email", "email"], ["welcome_email", "email"], ["fresh_email", "email"], ["app_line", "chat"]]) {
    p = await served(browser, `#/today?login=${CODE}&source=${source}`, { signedIn: true });
    check(`${source} opens count as ${said}`, p.opened()[0] && p.opened()[0].source === said, JSON.stringify(p.opened()));
    await p.ctx.close();
  }
  p = await served(browser, `#/today?login=${CODE}&source=weekly_email`, { answer: (name) => (name === "sign-in/handoff"
    ? { status: 401, json: { error: "That link has expired: links in the weekly email work for 7 days.", result: "expired", fresh: true } }
    : name === "sign-in/fresh" ? { json: { ok: true, said: "On its way." } } : null) });
  await p.page.click("#fresh");
  await p.page.waitForTimeout(300);
  check("an expired weekly link offers a fresh one, and says it was the weekly email's", p.of("sign-in/fresh")[0]
    && p.of("sign-in/fresh")[0].body.source === "weekly_email", JSON.stringify(p.calls));
  await p.ctx.close();
}

async function callbacks(browser) {
  console.log("coming back from Garmin's sign-in");
  const pkce = JSON.stringify({ verifier: "v", state: "good", back: "#/plan", at: Date.now() - 42000 });
  const run = (search, o = {}) => served(browser, "", { pathname: "/app/callback", search, pkce, ...o });
  const cases = [
    ["access_denied", "?error=access_denied&state=good", {}],
    ["token_failed", "?error=server_error&state=good", {}],
    ["missing_state", "?code=c-secret&state=good", { pkce: null }],
    ["missing_state", "?state=good", {}],
    ["state_mismatch", "?code=c-secret&state=bad", {}],
    ["storage_unavailable", "?code=c-secret&state=good", { noStorage: true }],
    ["token_failed", "?code=c-secret&state=good", { answer: (n) => (n === "/token" ? { status: 400, json: { error: "invalid_grant" } } : null) }],
    ["token_failed", "?code=c-secret&state=good", { answer: (n) => (n === "/token" ? { status: 200, body: "<html>" } : null) }],
    ["network_error", "?code=c-secret&state=good", { answer: (n) => (n === "/token" ? "drop" : null) }],
  ];
  for (const [reason, search, o] of cases) {
    const p = await run(search, o);
    const said = p.of("sign-in/event").map((c) => c.body).filter((b) => b.name === "app_signin_callback_failed");
    const shown = await p.page.locator("#garmin").count();
    check(`${reason} (${search.split("&")[0]}): counted once, back on the sign-in screen, no code or state sent`,
      said.length === 1 && said[0].reason === reason && shown === 1 && !JSON.stringify(said).includes("secret") && !p.errors.length
      && !p.page.url().includes("secret"), JSON.stringify(said) + p.errors.join());
    await p.ctx.close();
  }
  const p = await run("?code=c-secret&state=good", { answer: (n) => (n === "/token" ? { json: { access_token: "new", refresh_token: "r" } } : null) });
  const signed = p.of("event").map((c) => c.body).find((b) => b.name === "signed_in");
  check("one that works says how long it took, and opens where it was going", signed && signed.properties.took >= 42 && signed.properties.took < 60
    && (await p.page.evaluate(() => location.hash)) === "#/plan", JSON.stringify(signed));
  await p.ctx.close();
}

async function visits(browser) {
  console.log("which visit came from the website");
  const site = "?utm_source=daash.run&utm_medium=home_app&device=garmin";
  let p = await served(browser, "#/today", { signedIn: true, search: site });
  check("signed in already, arriving from the website: app_opened says so", p.opened()[0] && p.opened()[0].utm_source === "daash.run"
    && p.opened()[0].utm_medium === "home_app", JSON.stringify(p.opened()));
  check("the campaign leaves the address, the rest stays", p.page.url().includes("device=garmin") && !p.page.url().includes("utm_"), p.page.url());
  check("and is forgotten once counted", !/daash_utm/.test(await p.page.evaluate(() => document.cookie))
    && await p.page.evaluate(() => sessionStorage.getItem("daash.utm")) === null);
  await p.page.reload();
  await p.page.waitForTimeout(600);
  check("so the next open isn't the website's", p.opened().length === 2 && !("utm_source" in p.opened()[1]), JSON.stringify(p.opened()));
  await p.ctx.close();

  p = await served(browser, "", { search: site, answer: (n) => (n === "sign-in/verify" ? { json: { access_token: "a", refresh_token: "r" } } : null) });
  await p.page.fill("#email", "runner@example.com");
  await p.page.click("#email-form button");
  await p.page.waitForSelector("#code");
  await p.page.fill("#code", "123456");
  await p.page.click("#code-form button");
  await p.page.waitForTimeout(600);
  check("email code: the campaign goes with it, and on to app_opened", p.of("sign-in/verify")[0].body.utm_source === "daash.run"
    && p.opened()[0] && p.opened()[0].utm_medium === "home_app", JSON.stringify(p.opened()));
  await p.ctx.close();

  p = await served(browser, "", { search: site });
  await p.page.goto("http://localhost/app/");
  await p.page.waitForTimeout(600);
  const seen = p.of("sign-in/event").map((c) => c.body).filter((b) => b.name === "app_signin_viewed");
  check("the same tab, before signing in, is still that visit (Garmin's page and back)", seen[1] && seen[1].utm_source === "daash.run", JSON.stringify(seen));
  await p.page.evaluate(() => sessionStorage.clear());
  await p.page.reload();
  await p.page.waitForTimeout(600);
  const later = p.of("sign-in/event").map((c) => c.body).filter((b) => b.name === "app_signin_viewed")[2];
  check("a later visit with only the old cookies says it has none", later && later.utm_source === "" && later.utm_medium === "", JSON.stringify(later));
  await p.ctx.close();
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
      await fpage.goto(`http://localhost/app/?utm_source=welcome_email&utm_medium=email#/today?login=${code}&source=welcome_email&link=open`, { waitUntil: "load" });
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

    await links(browser);
    await callbacks(browser);
    await visits(browser);
  } finally {
    await browser.close();
  }
  if (failed) {
    console.log(`\n${failed} check(s) failed`);
    process.exit(1);
  }
  console.log("\nall checks passed");
})().catch((err) => { console.error(err); process.exit(1); });
