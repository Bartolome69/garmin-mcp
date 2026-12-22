// Dec 21: the app kept signing people out on desktop, where every link from the chat opens
// another tab. Each tab kept the sign-in it had renewed in its own memory; once another tab
// renewed after it, the server retired that pair, and the first tab's next renewal was
// refused and signed every tab out. Also: a renewal that Daash didn't answer (a restart)
// signed people out too.
//
// The fake server here rotates like the real one, only stricter: a refresh token works once,
// and a pair's parent is retired as soon as the new access token is used.
//
// Run: node tests/app_tabs_test.js   (needs the playwright package and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 400) : ""}`);
  if (!ok) failed += 1;
}

function fakeServer() {
  const s = {
    n: 0,
    live: new Set(["a0"]),          // access tokens that work
    refresh: new Map([["r0", null]]), // refresh token -> the access token minted with it
    parentOf: new Map(),            // access token -> the refresh token it was renewed from
    renewals: 0, refused: 0,
    tokenAnswer: null,              // force a status from /token
    events: [],
  };
  s.expireAll = () => s.live.clear();
  s.handle = async (r) => {
    const req = r.request();
    const u = new URL(req.url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/sign-in/event") {
      s.events.push(JSON.parse(req.postData() || "{}"));
      return r.fulfill({ json: { ok: true } });
    }
    if (u.pathname === "/token") {
      if (s.tokenAnswer) return r.fulfill({ status: s.tokenAnswer, json: { error: "server_error" } });
      const form = new URLSearchParams(req.postData() || "");
      const old = form.get("refresh_token");
      // Slow enough that two tabs asking at once overlap.
      await new Promise((ok) => setTimeout(ok, 150));
      if (!s.refresh.has(old)) {
        s.refused += 1;
        return r.fulfill({ status: 400, json: { error: "invalid_grant", error_description: "refresh token does not exist" } });
      }
      s.refresh.delete(old);  // once only
      s.n += 1; s.renewals += 1;
      const access = `a${s.n}`, refresh = `r${s.n}`;
      s.live.add(access); s.refresh.set(refresh, access); s.parentOf.set(access, old);
      return r.fulfill({ json: { access_token: access, refresh_token: refresh, token_type: "Bearer", expires_in: 3600 } });
    }
    if (u.pathname.startsWith("/app/api/")) {
      const bearer = (req.headers().authorization || "").replace(/^Bearer /, "");
      if (!s.live.has(bearer)) return r.fulfill({ status: 401, json: { error: "Signed out." } });
      // First use of a renewed pair retires every sibling minted from the same parent's line.
      s.parentOf.delete(bearer);
      return r.fulfill({ json: {} });
    }
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) {
      return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    }
    return r.fulfill({ status: 404, body: "" });
  };
  return s;
}

async function context(browser, server) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, colorScheme: "dark", serviceWorkers: "block" });
  await ctx.addInitScript(() => {
    if (!sessionStorage.getItem("seeded")) {
      sessionStorage.setItem("seeded", "1");
      if (!localStorage.getItem("daash.access")) {
        localStorage.setItem("daash.access", "a0"); localStorage.setItem("daash.refresh", "r0");
        localStorage.setItem("daash.had_session", "1");
      }
    }
  });
  await ctx.route("**/*", server.handle);
  return ctx;
}

async function tab(ctx) {
  const page = await ctx.newPage();
  page.errors = [];
  page.on("pageerror", (e) => page.errors.push(e.message));
  await page.goto("http://localhost/app/#/today", { waitUntil: "load" });
  await page.waitForTimeout(400);
  return page;
}

// Open another screen in the same page, the way a tap does: memory stays. A run not opened
// before, so it is fetched rather than drawn from what the tabs warmed.
let runs = 1000;
async function go(page) {
  runs += 1;
  await page.evaluate((n) => { location.hash = `#/run/${n}`; }, runs);
  await page.waitForTimeout(700);
}
const signedOut = (page) => page.evaluate(() => !!document.getElementById("garmin"));
const stored = (page) => page.evaluate(() => [localStorage.getItem("daash.access"), localStorage.getItem("daash.refresh")]);

(async () => {
  const browser = await chromium.launch();
  try {
    console.log("two tabs, renewing one after the other");
    let s = fakeServer();
    let ctx = await context(browser, s);
    const a = await tab(ctx);
    s.expireAll();
    await go(a);                 // tab A renews: a1/r1
    const b = await tab(ctx);            // a new tab from a chat link: reads a1
    s.expireAll();
    await go(b);                 // tab B renews r1: a2/r2, r1 is gone
    s.expireAll();
    await go(a);                  // tab A's turn again
    check("the first tab renews with the pair the other tab left, not its own spent one",
      !(await signedOut(a)) && s.refused === 0, `refused=${s.refused} stored=${await stored(a)}`);
    await go(b);
    check("and the other tab is still signed in", !(await signedOut(b)), JSON.stringify(await stored(b)));
    check("one renewal per expiry, each from the pair the last tab left", s.renewals === 3, `renewals=${s.renewals}`);
    await ctx.close();

    console.log("two tabs, both finding the token expired at once (waking a laptop)");
    s = fakeServer();
    ctx = await context(browser, s);
    const c = await tab(ctx);
    const d = await tab(ctx);
    s.expireAll();
    await Promise.all([go(c), go(d)]);
    await c.waitForTimeout(600);
    check("only one tab spends the refresh token; neither is signed out",
      s.refused === 0 && !(await signedOut(c)) && !(await signedOut(d)), `refused=${s.refused} renewals=${s.renewals}`);
    await ctx.close();

    console.log("Daash doesn't answer the renewal (a restart)");
    s = fakeServer();
    ctx = await context(browser, s);
    const e = await tab(ctx);
    s.expireAll();
    s.tokenAnswer = 503;
    await go(e);
    check("still signed in, and the sign-in is still kept", !(await signedOut(e)) && (await stored(e))[1] === "r0",
      JSON.stringify(await stored(e)));
    s.tokenAnswer = null;
    await go(e);
    check("once Daash is back, the next screen renews and opens", !(await signedOut(e)) && s.renewals === 1,
      `renewals=${s.renewals}`);
    check("nothing recorded as a sign-out", !s.events.some((x) => x.name === "app_signed_out"), JSON.stringify(s.events));
    await ctx.close();

    console.log("the renewal is refused for good");
    s = fakeServer();
    ctx = await context(browser, s);
    const f = await tab(ctx);
    s.expireAll();
    s.refresh.clear();
    await go(f);
    check("the sign-in page shows, and the dead pair is gone", (await signedOut(f)) && (await stored(f))[0] === null,
      JSON.stringify(await stored(f)));
    const out = s.events.find((x) => x.name === "app_signed_out");
    check("recorded as app_signed_out renewal_refused, with no token in it",
      out && out.reason === "renewal_refused" && out.tabs === "locked" && !/\b[ar]\d\b/.test(JSON.stringify(out)), JSON.stringify(s.events));
    await ctx.close();

    console.log("a browser that won't store anything (private window)");
    s = fakeServer();
    ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, serviceWorkers: "block" });
    await ctx.route("**/*", s.handle);
    // Storage that refuses every write, after the seed is read.
    await ctx.addInitScript(() => {
      localStorage.setItem("daash.access", "a0"); localStorage.setItem("daash.refresh", "r0");
      Storage.prototype.setItem = function () { throw new DOMException("full", "QuotaExceededError"); };
    });
    const g = await tab(ctx);
    s.expireAll();
    await go(g);
    s.expireAll();
    await go(g);
    check("the tab carries on from memory: two renewals, none refused, still signed in",
      !(await signedOut(g)) && s.renewals === 2 && s.refused === 0, `renewals=${s.renewals} refused=${s.refused}`);
    await ctx.close();
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} FAILED` : "\nall passed");
  process.exit(failed ? 1 : 0);
})();
