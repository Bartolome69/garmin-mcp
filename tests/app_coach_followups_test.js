// The PWA's Coach follow-ups and How did that feel? (Dec 18), in a real browser against a mocked API: chips only under
// the latest finished reply, a chip sent as a starter with its kind, the feel form under a run review and on a run's page
// (Coach on only), saved with what was chosen, the note capped at 140. The native app does the same (mobile/).
// Run: node tests/app_coach_followups_test.js  (needs playwright and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const FIX = path.join(__dirname, "fixtures", "run_detail");
const SHOTS = process.env.SHOTS;
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}
const sse = (...events) => events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");
const CHIPS = [{ kind: "tomorrow", text: "What should I do tomorrow?" }, { kind: "next_key", text: "What's my next key session?" },
  { kind: "review_week", text: "Review my week" }];
const RUN = { ...JSON.parse(fs.readFileSync(path.join(FIX, fs.readdirSync(FIX).find((f) => f.endsWith(".expected.json"))), "utf8")) };

async function open(browser, { chat = true, history = [], run = null, felt = null }) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block", colorScheme: "dark" });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  const seen = { sends: [], feels: [] };
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    const body = r.request().postData();
    if (u.pathname === "/app/api/features") return r.fulfill({ json: chat ? { chat: true } : {} });
    if (u.pathname === "/app/api/chat") return r.fulfill({ json: { messages: history, starters: ["Review my week", "Move my long run to Saturday"] } });
    if (u.pathname === "/app/api/chat/send") {
      const b = JSON.parse(body);
      seen.sends.push(b);
      const n = 100 + seen.sends.length * 10;
      const review = /run/i.test(b.text);
      return r.fulfill({ status: 200, contentType: "text/event-stream", body: sse(["start", { user_id: n + 1, id: n + 2 }],
        ["delta", { text: review ? "Easy 8 km at 5:31, heart rate 141, in your easy range." : "Saturday is free." }],
        ["done", { id: n + 2, status: "done", followups: CHIPS.filter((c) => c.kind !== b.followup),
          ...(review ? { feel_for: { activity_id: RUN.activity_id, level: null, note: null } } : {}) }]) });
    }
    if (u.pathname === "/app/api/chat/feel" && r.request().method() === "GET") return r.fulfill({ json: { feel: { activity_id: RUN.activity_id, level: null, note: null, ...felt } } });
    if (u.pathname === "/app/api/chat/feel" && seen.refuse) return r.fulfill({ status: 503, json: { error: "Try again in a minute." } });
    if (u.pathname === "/app/api/chat/feel") {
      const b = JSON.parse(body);
      seen.feels.push(b);
      return r.fulfill({ json: { ok: true, feel: { activity_id: b.activity_id, level: b.level, note: b.note || null } } });
    }
    if (run && u.pathname === `/app/api/run/${run.activity_id}`) return r.fulfill({ json: run });
    if (u.pathname === "/app/api/event") return r.fulfill({ json: { ok: true } });
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  return { ctx, page, seen, errors };
}

// The Coach tab is there once /features has answered: opened from it, as a runner does.
const openCoach = async (page) => { await page.goto("http://localhost/app/#/plan"); await page.waitForSelector("#tabs a[href='#/chat']", { timeout: 15000 }); await page.click("#tabs a[href='#/chat']"); await page.waitForSelector("#chat-input"); };
const send = async (page, text) => { await page.fill("#chat-input", text); await page.click("#chat-send"); await page.waitForTimeout(700); };

(async () => {
  const browser = await chromium.launch();

  console.log("follow-up chips");
  {
    const { ctx, page, seen, errors } = await open(browser, {});
    await openCoach(page);
    check("an empty thread shows Review my week among the starters", (await page.$$eval("[data-starter]", (b) => b.map((x) => x.textContent.trim()))).includes("Review my week"));
    await send(page, "Move my long run to Saturday");
    let chips = await page.$$eval("[data-followup]", (b) => b.map((x) => x.dataset.followup));
    check("three chips under the reply", chips.join(",") === "tomorrow,next_key,review_week", chips);
    check("they come after the latest reply", await page.evaluate(() => { const a = [...document.querySelectorAll(".msg.ai")].pop(); const c = document.querySelector(".chat-followups");
      return !!(a.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING); }));
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "pwa-coach-followups.png") });
    await page.click('[data-followup="review_week"]');
    await page.waitForTimeout(700);
    check("a chip sends its words, as a starter, with its kind", JSON.stringify(seen.sends[1]) === JSON.stringify({ text: "Review my week", starter: true, direct: true, followup: "review_week" }), JSON.stringify(seen.sends[1]));
    chips = await page.$$eval("[data-followup]", (b) => b.map((x) => x.dataset.followup));
    check("one set of chips, now under the newest reply, without the one tapped", (await page.$$(".chat-followups")).length === 1 && !chips.includes("review_week"), chips);
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("an older reply loses its chips once the runner writes");
  {
    const history = [{ id: 1, role: "user", text: "Hi", status: "sent" }, { id: 2, role: "assistant", text: "Hello.", status: "done", followups: CHIPS },
      { id: 3, role: "user", text: "Thanks", status: "sent" }];
    const { ctx, page } = await open(browser, { history });
    await openCoach(page);
    check("no chips when the last message is the runner's", (await page.$$("[data-followup]")).length === 0);
    await ctx.close();
  }

  console.log("how a run felt, under a run review");
  {
    const { ctx, page, seen, errors } = await open(browser, {});
    await openCoach(page);
    await send(page, "How did my run go?");
    check("How did that feel? under the review, with the chips", (await page.$(".chat-feel [data-feel-level]")) !== null && (await page.$$("[data-followup]")).length === 3);
    check("no Save button: a tap is the save", (await page.$(".chat-feel [data-feel-save]")) === null);
    await page.click('.chat-feel [data-feel-level="hard"]');
    await page.waitForSelector(".chat-feel [data-feel-add]");
    check("one tap saved the level and folded the question", JSON.stringify(seen.feels) === JSON.stringify([{ activity_id: RUN.activity_id, level: "hard", where: "coach" }])
      && /Felt hard/.test(await page.textContent(".chat-feel")) && (await page.$(".chat-feel [data-feel-level], .chat-feel [data-feel-note]")) === null, JSON.stringify(seen.feels));
    await page.click(".chat-feel [data-feel-add]");
    await page.fill(".chat-feel [data-feel-note]", "Legs heavy from Sunday");
    check("the note stops at 140 characters", (await page.getAttribute(".chat-feel [data-feel-note]", "maxlength")) === "140");
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "pwa-coach-run-review-feel.png") });
    await page.click(".chat-feel [data-feel-save]");
    await page.waitForTimeout(400);
    check("saved with the run, the level, the note and where", JSON.stringify(seen.feels[1]) === JSON.stringify({ activity_id: RUN.activity_id, level: "hard", where: "coach", note: "Legs heavy from Sunday" }), JSON.stringify(seen.feels));
    check("folded again, with the note under it", /Felt hard/.test(await page.textContent(".chat-feel")) && (await page.textContent(".chat-feel .feel-words")) === "Legs heavy from Sunday"
      && (await page.$(".chat-feel [data-feel-note]")) === null);
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("how a run felt, on the run's page");
  {
    const run = { ...RUN, coach: { text: "How did my run go against the plan?", context: { activity_id: RUN.activity_id } } };
    const on = await open(browser, { run });
    await on.page.goto(`http://localhost/app/#/run/${run.activity_id}?from=plan`);
    await on.page.waitForSelector(".verdict");
    await on.page.waitForTimeout(500);
    check("with the Coach on, the run's page asks how it felt", (await on.page.$("#run-feel [data-feel-level]")) !== null);
    await on.page.click('#run-feel [data-feel-level="very_hard"]');
    await on.page.waitForTimeout(400);
    check("saved from the run's page, where run, no empty note", JSON.stringify(on.seen.feels[0]) === JSON.stringify({ activity_id: RUN.activity_id, level: "very_hard", where: "run" }), JSON.stringify(on.seen.feels));
    check("folded to one line", /Felt very hard/.test(await on.page.textContent("#run-feel")) && (await on.page.$("#run-feel [data-feel-level]")) === null);
    if (SHOTS) { await on.page.locator("#run-feel").scrollIntoViewIfNeeded(); await on.page.screenshot({ path: path.join(SHOTS, "pwa-run-feel.png") }); }
    check("no page threw an error", !on.errors.length, on.errors);
    await on.ctx.close();

    // Answered before: a fresh open shows the line, never the question again. Change keeps the note; a refusal says so.
    const back = await open(browser, { run, felt: { level: "ok", note: "Windy" } });
    await back.page.goto(`http://localhost/app/#/run/${run.activity_id}?from=plan`);
    await back.page.waitForSelector("#run-feel [data-feel-change]");
    check("an answered run opens folded, with its note", /Felt OK/.test(await back.page.textContent("#run-feel")) && (await back.page.$("#run-feel [data-feel-level]")) === null);
    await back.page.click("#run-feel [data-feel-change]");
    check("Change shows the pills, the saved one lit", (await back.page.getAttribute('#run-feel [data-feel-level="ok"]', "aria-checked")) === "true");
    await back.page.click('#run-feel [data-feel-level="ok"]');
    check("the same pill just folds, nothing sent", (await back.page.$("#run-feel [data-feel-change]")) !== null && !back.seen.feels.length);
    await back.page.click("#run-feel [data-feel-change]");
    back.seen.refuse = true;
    await back.page.click('#run-feel [data-feel-level="easy"]');
    await back.page.waitForSelector("#run-feel [role=alert]");
    check("a refusal keeps the pills and the saved answer", (await back.page.getAttribute('#run-feel [data-feel-level="ok"]', "aria-checked")) === "true");
    back.seen.refuse = false;
    await back.page.click('#run-feel [data-feel-level="easy"]');
    await back.page.waitForSelector("#run-feel [data-feel-change]");
    check("a new level keeps the note", JSON.stringify(back.seen.feels) === JSON.stringify([{ activity_id: RUN.activity_id, level: "easy", where: "run", note: "Windy" }]), JSON.stringify(back.seen.feels));
    await back.page.click("#run-feel [data-feel-add]");
    check("Edit note puts the cursor in the box", await back.page.evaluate(() => document.activeElement.matches("[data-feel-note]")));
    await back.page.fill("#run-feel [data-feel-note]", "Windy, then fine");
    await back.page.keyboard.press("Enter");
    await back.page.waitForSelector("#run-feel .feel-words");
    check("Enter saves the note", back.seen.feels[1] && back.seen.feels[1].note === "Windy, then fine", JSON.stringify(back.seen.feels));
    check("no page threw an error", !back.errors.length, back.errors);
    await back.ctx.close();

    const off = await open(browser, { chat: false, run });
    await off.page.goto(`http://localhost/app/#/run/${run.activity_id}?from=plan`);
    await off.page.waitForSelector(".verdict");
    check("with the Coach off, it doesn't", (await off.page.$("#run-feel")) === null);
    await off.ctx.close();
  }

  await browser.close();
  console.log(failed ? `\n${failed} failed` : "\nall passed");
  process.exit(failed ? 1 : 0);
})();
