// Backing Daash in the app (Dec 7): the "Back Daash 🍺" row on You with its sheet of two options, and the
// card that follows a workout reaching the watch. Who may be shown the card, and how often, is the
// server's to decide and is tested in tests/support_test.py; here the page is told yes, once.
//
// The app is the real server with the marketing screenshots' made-up athlete (scripts/marketing-shots).
//
// Run: node tests/app_support_test.js   (needs the playwright package, Chromium, and time-machine in .venv)

const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");
const { chromium } = require("playwright");

const ROOT = path.join(__dirname, "..");
const PYTHON = process.env.PYTHON || (fs.existsSync(path.join(ROOT, ".venv", "bin", "python")) ? path.join(ROOT, ".venv", "bin", "python") : "python3");
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

function startServer() {
  return new Promise((resolve, reject) => {
    const child = spawn(PYTHON, [path.join(ROOT, "scripts", "marketing-shots", "server.py")], { cwd: ROOT, env: { ...process.env, PORT: "8794" } });
    let seen = "";
    const timer = setTimeout(() => reject(new Error("the server did not start:\n" + seen)), 60000);
    const read = (chunk) => { seen += chunk; const found = seen.match(/READY (\S+)/); if (found) { clearTimeout(timer); resolve({ child, url: found[1] }); } };
    child.stdout.on("data", read); child.stderr.on("data", read);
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
  const browser = await chromium.launch();
  try {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, serviceWorkers: "block", timezoneId: "Europe/London" });
    const page = await ctx.newPage();
    const errors = [], events = [], asked = [];
    let show = true;
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => { if (r.method() === "POST" && r.url().endsWith("/app/api/event")) events.push(JSON.parse(r.postData() || "{}")); });
    // Stripe is never opened from a test.
    await ctx.route("https://buy.stripe.com/**", (r) => r.fulfill({ status: 200, contentType: "text/html", body: "<title>stripe</title>" }));
    // The server decides whether the card shows (tests/support_test.py); here it says yes once, with the real options.
    const options = (placement) => ({ line: "Daash is independently built.", placement, options: [
      { type: "beer", label: "🍺 Buy Daash a beer · £6", url: `https://buy.stripe.com/9B628k5Unb900J46UV24000?utm_source=app&utm_medium=${placement}` },
      { type: "monthly", label: "Back Daash · £4/month, cancel any time", url: `https://buy.stripe.com/00wdR21E74KC63o0wx24002?utm_source=app&utm_medium=${placement}` }] });
    await page.route("**/app/api/support", (r) => {
      const body = JSON.parse(r.request().postData() || "{}");
      asked.push(body.action);
      if (body.action === "dismiss") return r.fulfill({ json: { ok: true } });
      const answer = show ? { show: true, ...options("watch_send") } : { show: false };
      show = false;
      return r.fulfill({ json: answer });
    });
    await page.clock.install({ time: new Date("2027-02-03T07:40:00Z") });
    await page.goto(url);
    await page.waitForTimeout(1500);

    // -- You: the row and its sheet -----------------------------------------------------
    await page.goto(url.split("#")[0] + "#/you");
    await page.reload();
    await page.waitForSelector('[data-you="back"]', { timeout: 15000 });
    await page.clock.runFor(4000);
    check("an ordinary open shows no card", (await page.$("#back-card")) === null && !asked.includes("claim"), JSON.stringify(asked));
    const row = page.locator('[data-you="back"]');
    check("You has a Back Daash 🍺 row, with the line under it",
      /Back Daash 🍺/.test(await row.textContent()) && /Daash is independently built\./.test(await row.textContent()));
    // Dec 23: You is short, in this order, and the longer parts are pages of their own.
    const wordsOf = () => page.$$eval("#screen [data-row]", (xs) => [...new Set(xs.map((x) => x.dataset.row))]);
    const known = () => page.$$eval("#screen .you-row", (xs) => xs.every((x) => !(x.matches("a, button") || x.querySelector("a, button")) || (x.closest("[data-row]") && x.closest("[data-row]").dataset.row !== "other")));
    const shot = async (name) => { if (process.env.SHOTS) await page.screenshot({ path: path.join(process.env.SHOTS, `${name}.png`), fullPage: true }); };
    const order = await wordsOf();
    const ends = ["coach", "training", "crew", "settings"].filter((w) => w !== "coach" || order.includes("coach"));
    check("You: the watch, the goal race and its confidence, their runs, Back Daash and feedback, notifications, then the ways to the rest",
      order.filter((w) => w !== "notifications").join() === ["refresh", "goal_race", "goal_confidence", "activities", "back", "feedback", ...ends].join(), order.join(" "));
    check("every row that can be tapped has a word the server knows", await known());
    check("You doesn't hold the account, and no Delete account", (await page.$('[data-you="delete"], [data-you="signout"]')) === null);
    await shot("pwa-you");
    const views = () => viewed.length;
    const viewed = [];
    page.on("request", (r) => { if (r.method() === "GET" && r.url().endsWith("/app/api/you")) viewed.push(r.url()); });
    await page.click('[data-row="training"]');
    await page.waitForFunction(() => document.querySelector("#screen h1").textContent === "Training settings");
    check("Training settings opens on its own page, with units and zones", /Units/.test(await page.textContent("#screen")) && /Heart rate zones/.test(await page.textContent("#screen")));
    check("Training settings says where the zones and threshold pace are changed",
      /Change your zones and threshold pace in Garmin Connect\./.test(await page.textContent("#screen")));
    await shot("pwa-training");
    await page.click("#screen .back");
    await page.click('[data-row="settings"]');
    await page.waitForSelector('[data-you="delete"]');
    const last = await wordsOf();
    check("Settings and account: assistants and theme first, Sign out and Delete account last", last[0] === "assistants" && last.includes("theme")
      && last.slice(-2).join() === "sign_out,delete" && await known(), last.join(" "));
    check("Delete account sits in a card of its own", await page.$eval('[data-you="delete"]', (x) => x.parentElement.children.length === 1 && !x.closest("section").querySelector(".kicker")));
    await shot("pwa-settings");
    await page.click('[data-you="theme"]');
    await page.click('#sheet [data-theme-pick="light"]');
    check("a change made there stays on that page", (await page.textContent("#screen h1")) === "Settings and account" && (await page.evaluate(() => location.hash)) === "#/you/settings");
    check("opening You's own pages isn't another view of You: one more, for coming back to it", views() === 1, views());
    await page.click("#screen .back");
    await page.waitForSelector('[data-you="back"]');
    events.length = 0;
    const rowBox = await row.boundingBox();
    check("the row is a full-size tap target", rowBox.height >= 44, JSON.stringify(rowBox));
    await row.click();
    await page.waitForSelector("#sheet [data-back]");
    const sheet = await page.$$eval("#sheet [data-back]", (xs) => xs.map((x) => ({ type: x.dataset.back, text: x.textContent.trim(), href: x.href, h: x.getBoundingClientRect().height })));
    check("the sheet has both options, as worded, each at least 44 px tall",
      JSON.stringify(sheet.map((o) => [o.type, o.text])) === JSON.stringify([["beer", "🍺 Buy Daash a beer · £6"], ["monthly", "Back Daash · £4/month, cancel any time"]])
      && sheet.every((o) => o.h >= 44), JSON.stringify(sheet));
    // Signed in, the server adds the person's opaque id as client_reference_id (Dec 14).
    const youLink = (base) => new RegExp("^" + base.replace(/[.?]/g, "\\$&") + "\\?utm_source=app&utm_medium=you&client_reference_id=[0-9a-f]{32}$");
    check("its links are the Stripe links with utm_source=app, utm_medium=you and the opaque client_reference_id",
      youLink("https://buy.stripe.com/9B628k5Unb900J46UV24000").test(sheet[0].href)
      && youLink("https://buy.stripe.com/00wdR21E74KC63o0wx24002").test(sheet[1].href), JSON.stringify(sheet.map((o) => o.href)));
    check("and the line", /Daash is independently built\./.test(await page.textContent("#sheet")));
    check("nothing scrolls sideways with the sheet open", await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const [popup] = await Promise.all([ctx.waitForEvent("page"), page.click('#sheet [data-back="monthly"]')]);
    await popup.close();
    await page.waitForTimeout(300);
    check("opening the sheet is counted as support_prompt_shown, placement you",
      JSON.stringify(events.filter((e) => e.name === "support_prompt_shown").map((e) => e.properties)) === JSON.stringify([{ placement: "you" }]));
    check("the row's tap is counted once, by its word",
      JSON.stringify(events.filter((e) => e.name === "you_row_tapped").map((e) => e.properties)) === JSON.stringify([{ row: "back" }]));
    check("the tap is support_link_clicked with its type and placement, and opens Stripe in a new tab",
      JSON.stringify(events.filter((e) => e.name === "support_link_clicked").map((e) => e.properties)) === JSON.stringify([{ type: "monthly", placement: "you" }]));
    await page.click("#sheet [data-close]");
    check("Close closes it", (await page.innerHTML("#sheet")) === "");

    // -- the card, when the app is opened from the chat answer that put a workout on the watch --------
    events.length = 0;
    await page.goto(url.split("#")[0] + "#/today?source=chat&tool=schedule_workout");
    await page.reload();
    await page.waitForSelector(".tabbar, nav", { timeout: 15000 });
    await page.clock.runFor(5000);
    await page.waitForSelector("#back-card", { timeout: 10000 });
    const card = await page.$$eval("#back-card [data-back]", (xs) => xs.map((x) => ({ type: x.dataset.back, href: x.href })));
    check("after a send, a card with both options appears, its links marked watch_send",
      card.length === 2 && card.every((o) => /utm_source=app&utm_medium=watch_send$/.test(o.href)), JSON.stringify(card));
    check("the card says the line", /Daash is independently built\./.test(await page.textContent("#back-card")));
    const cardBox = await page.locator("#back-card").boundingBox();
    check("it sits inside the screen, above the tab bar", cardBox.x >= 0 && cardBox.x + cardBox.width <= 390 && cardBox.y + cardBox.height <= 844 - 56, JSON.stringify(cardBox));
    const x = page.locator("#back-card [data-back-close]");
    const xBox = await x.boundingBox();
    check("its close button is named and 44 px", (await x.getAttribute("aria-label")) === "Close" && xBox.width >= 44 && xBox.height >= 44, JSON.stringify(xBox));
    const [pop2] = await Promise.all([ctx.waitForEvent("page"), page.click('#back-card [data-back="beer"]')]);
    await pop2.close();
    await page.waitForTimeout(300);
    check("a tap on the card is support_link_clicked, beer, watch_send",
      JSON.stringify(events.filter((e) => e.name === "support_link_clicked").map((e) => e.properties)) === JSON.stringify([{ type: "beer", placement: "watch_send" }]));
    await x.click();
    await page.waitForTimeout(300);
    check("closing it removes it and tells the server", (await page.$("#back-card")) === null && asked[asked.length - 1] === "dismiss", JSON.stringify(asked));
    check("no page threw an error", errors.length === 0, errors.join("; "));
    await ctx.close();
  } finally {
    await browser.close();
    child.kill();
  }
  console.log(failed ? `\n${failed} check(s) failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
