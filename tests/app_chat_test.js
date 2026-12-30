// The chat pilot's tab (Nov 27; named Coach from Nov 29, see app_coach_test.js for Ask the coach),
// in a real browser against a mocked API: no Chat or Coach tab unless
// /app/api/features says so, the starter chips send a message, the reply streams in, a proposed
// change is a card that does nothing until Confirm, Decline cancels, and thumbs are kept. And
// (Nov 28) on a phone the keyboard doesn't push the screen up: the title stays, the messages
// scroll in their own column, and the box sits on the keyboard with the tabs out of the way.
// Run: node tests/app_chat_test.js  (needs playwright and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium, devices } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const SHOTS = path.join(__dirname, "..", "garmin-screens");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

const STARTERS = ["How did this week go?", "I'm short on time tomorrow, adjust", "Move my long run to Saturday"];
const sse = (...events) => events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");

async function open(browser, { chat, device = "iPhone 13", history = [], reply = null, build = null, pro = undefined, refuse = null, you = null, pilot = false, locale = undefined }) {
  const ctx = await browser.newContext({ ...devices[device], serviceWorkers: "block", ...(locale ? { locale } : {}) });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  // Coach already known to be on (a returning runner): #/chat and #/coach open straight away.
  if (pilot) await ctx.addInitScript(() => { localStorage.setItem("daash.pilot", "1"); });
  const seen = { sends: [], actions: [], feedback: [], handoffs: [], events: [], chatGets: 0 };
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    const body = r.request().postData();
    if (u.pathname === "/app/api/features") return r.fulfill({ json: chat ? { chat: true } : {} });
    if (u.pathname === "/app/api/chat") {
      seen.chatGets += 1;
      // Daash Pro (Dec 21): the pro object, fixed or by how many times the thread has been asked for.
      const p = typeof pro === "function" ? pro(seen.chatGets) : pro;
      return chat ? r.fulfill({ json: { messages: history, starters: STARTERS, ...(p ? { pro: p } : {}) } }) : r.fulfill({ status: 404, json: { error: "Not found" } });
    }
    if (u.pathname === "/app/api/chat/send") {
      seen.sends.push(JSON.parse(body));
      const n = seen.sends.length * 10;
      if (refuse && refuse(seen.sends.length)) return r.fulfill({ status: 402, json: { error: "You've used your free Coach messages. Daash Pro gives you Coach chat with no free-message limit.", code: "pro_required" } });
      if (reply) return r.fulfill({ status: 200, contentType: "text/event-stream", body: sse(...reply(n)) });
      return r.fulfill({ status: 200, contentType: "text/event-stream", body: sse(
        ["start", { user_id: n + 1, id: n + 2 }], ["tool", { name: "get_plan", label: "Reading your plan" }],
        ["delta", { text: "Saturday is free, so I've proposed moving " }], ["delta", { text: "your **long run** there." }],
        ["pending", { id: n + 3, tool: "move_session", text: "Move “Long run 18 km” from Sunday 29 Nov to Saturday 28 Nov. The watch follows.", status: "pending" }],
        ["done", { id: n + 2, status: "done" }]) });
    }
    if (u.pathname === "/app/api/chat/action") {
      const b = JSON.parse(body);
      seen.actions.push(b);
      return r.fulfill({ json: b.decision === "confirm" ? { id: b.id, status: "done", message: "Moved to Saturday. The watch follows at its next sync.", refresh: true, verified: "yes" }
        : { id: b.id, status: "declined", message: "Cancelled. Nothing changed." } });
    }
    if (u.pathname === "/app/api/chat/handoff") { seen.handoffs.push(JSON.parse(body)); return r.fulfill({ json: { ok: true } }); }
    if (build && u.pathname === "/app/api/build") return r.fulfill({ json: build });
    if (build && u.pathname === "/app/api/build/plan") return r.fulfill({ json: {} });
    if (u.pathname === "/app/api/chat/feedback") { seen.feedback.push(JSON.parse(body)); return r.fulfill({ json: { ok: true } }); }
    if (u.pathname === "/app/api/event") { seen.events.push(JSON.parse(body)); return r.fulfill({ json: { ok: true } }); }
    if (you && u.pathname === "/app/api/you") return r.fulfill({ json: you });
    if (you && u.pathname === "/app/api/chat/memory") return r.fulfill({ json: { lines: [] } });
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message + " " + (e.stack || "").split("\n").slice(1, 3).join(" ")));
  return { ctx, page, seen, errors };
}

(async () => {
  const browser = await chromium.launch();
  fs.mkdirSync(SHOTS, { recursive: true });

  console.log("not allowlisted");
  {
    const { ctx, page, errors } = await open(browser, { chat: false });
    await page.goto("http://localhost/app/#/chat");
    await page.waitForTimeout(1200);
    const tabs = await page.$$eval("#tabs a", (as) => as.map((a) => a.textContent.trim()));
    check("no Chat or Coach tab", !tabs.includes("Chat") && !tabs.includes("Coach") && tabs.length === 4, tabs);
    check("#/chat opens Today instead, and the address says so", (await page.evaluate(() => document.body.dataset.screen)) === "today"
      && page.url().endsWith("#/today"), page.url());
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("a reply with a card (Dec 30): nothing jumps, and it is read from the question");
  {
    const { ctx, page, errors } = await open(browser, { pilot: true, chat: true, history: Array.from({ length: 12 }, (_, i) => ({ id: i + 1, role: i % 2 ? "assistant" : "user", text: "An older message with a few words in it.", status: i % 2 ? "done" : "sent" }))
      .concat([{ id: 13, role: "action", tool: "change_several", text: "Make 2 changes", status: "pending" }]) });
    // The stream in pieces, held until the test lets the next one go.
    await page.addInitScript(() => {
      const real = window.fetch;
      window.fetch = (u, o) => {
        if (!String(u.url || u).includes("chat/send")) return real(u, o);
        const body = new ReadableStream({ start(c) { window.piece = (e, d) => c.enqueue(new TextEncoder().encode(`event: ${e}\ndata: ${JSON.stringify(d)}\n\n`)); window.over = () => c.close(); } });
        return Promise.resolve(new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } }));
      };
    });
    await page.goto("http://localhost/app/#/chat");
    await page.waitForSelector("#chat-log .msg");
    await page.fill("#chat-input", "No, Sunday's long run becomes 10k");
    await page.press("#chat-input", "Enter");
    await page.waitForFunction(() => window.piece);
    const piece = async (e, d) => { await page.evaluate(([x, y]) => window.piece(x, y), [e, d]); await page.waitForTimeout(120); };
    const place = () => page.evaluate(() => {
      const log = document.getElementById("chat-log"), mine = [...log.querySelectorAll(".msg.me")].pop();
      return { top: Math.round(mine.getBoundingClientRect().top - log.getBoundingClientRect().top), y: Math.round(log.scrollTop), kept: log.firstElementChild === window.first };
    });
    await piece("start", { user_id: 101, id: 102 });
    await page.evaluate(() => { window.first = document.getElementById("chat-log").firstElementChild; });
    await piece("retired", { id: 13 });
    check("the card it replaces loses its Confirm at once", (await page.$('[data-act=confirm]')) === null);
    for (let i = 0; i < 6; i++) await piece("delta", { text: "Sunday's long run goes down to 10 km, and the rest of the week stays as it was planned. ".repeat(3) + "\n\n" });
    const read = await place();
    check("a long reply stops with the question at the top", read.top >= 0 && read.top < 40, JSON.stringify(read));
    check("and the messages before it aren't drawn again", read.kept, JSON.stringify(read));
    await piece("pending", { id: 103, tool: "change_several", text: "Make 2 changes", status: "pending", diff: [{ label: "Sunday 3 Jan", before: ["Long 16 km"], after: ["Easy 10 km"] }] });
    await piece("done", { id: 102, status: "done" });
    await page.evaluate(() => window.over());
    await page.waitForTimeout(700);
    const after = await place();
    check("the card lands under it and moves nothing", Math.abs(after.top - read.top) <= 1 && after.y === read.y && (await page.$("[data-act=confirm]")) !== null, JSON.stringify([read, after]));
    await page.evaluate(() => { const l = document.getElementById("chat-log"); l.scrollTop = l.scrollHeight; });
    await page.click("[data-act=confirm]");
    await page.waitForTimeout(700);
    check("confirming doesn't take them back up", (await place()).y >= after.y, JSON.stringify(await place()));
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("allowlisted");
  {
    const { ctx, page, seen, errors } = await open(browser, { chat: true });
    await page.goto("http://localhost/app/#/plan");
    await page.waitForTimeout(1000);
    let tabs = await page.$$eval("#tabs a", (as) => as.map((a) => a.textContent.trim()));
    check("the Coach tab appears once the server says so, before You", tabs.join(",") === "Today,Plan,Progress,Coach,You", tabs);
    await page.click("#tabs a[href='#/chat']");
    await page.waitForTimeout(600);
    check("the screen is called Coach, and nothing on it says Chat", (await page.textContent("h1.headline")).trim() === "Coach"
      && !(await page.textContent(".chat-wrap")).includes("Chat")
      && !(await page.textContent(".chat-wrap")).includes("New conversation"), await page.textContent(".chat-wrap > .section-head"));
    const chips = await page.$$eval("[data-starter]", (b) => b.map((x) => x.textContent.trim()));
    check("an empty thread shows the starter chips", chips.join("|") === STARTERS.join("|"), chips);
    await page.screenshot({ path: path.join(SHOTS, "chat-empty.png") });
    await page.click(`[data-starter="${STARTERS[2]}"]`);
    await page.waitForTimeout(800);
    check("a chip sends its words, marked as a starter", seen.sends[0] && seen.sends[0].text === STARTERS[2] && seen.sends[0].starter === true, JSON.stringify(seen.sends));
    const reply = await page.$$eval(".msg.ai", (m) => m.map((x) => x.textContent));
    check("the streamed reply is drawn, bold and all", reply.some((t) => t.includes("Saturday is free, so I've proposed moving your long run there."))
      && (await page.$(".msg.ai strong")) !== null, reply);
    check("the proposed change is a card with Confirm and Decline", (await page.$("[data-act=confirm]")) !== null && (await page.$("[data-act=decline]")) !== null);
    check("and nothing has been confirmed", seen.actions.length === 0);
    await page.screenshot({ path: path.join(SHOTS, "chat-proposed.png") });
    await page.click("[data-act=confirm]");
    await page.waitForTimeout(600);
    check("Confirm sends that change's id", seen.actions.length === 1 && seen.actions[0].id === 13 && seen.actions[0].decision === "confirm", JSON.stringify(seen.actions));
    check("the card says done, and what happened follows", (await page.textContent(".chat-action .kicker")).trim() === "Done"
      && (await page.textContent("#chat-log")).includes("Moved to Saturday"));
    check("the buttons are gone, so it can't be confirmed twice", (await page.$("[data-act=confirm]")) === null);
    check("the toast says Done because the change was read back and matched", (await page.textContent("#toast")).startsWith("Done. Your plan is updated."), await page.textContent("#toast"));
    check("the latest reply asks Did this help? with Yes and No", (await page.$$eval(".msg-tools.asks", (x) => x.map((y) => y.innerText.replace(/\s+/g, " ").trim()))).join("|")
      === "Did this help? Yes No" && (await page.$eval(".asks .thumb", (b) => b.getBoundingClientRect().height)) >= 44);
    await page.screenshot({ path: path.join(SHOTS, "chat-helped.png") });
    await page.click("[data-fb=up]");
    await page.waitForTimeout(300);
    check("thumbs up is sent and shown", seen.feedback[0] && seen.feedback[0].id === 12 && seen.feedback[0].value === "up"
      && (await page.getAttribute("[data-fb=up]", "aria-pressed")) === "true", JSON.stringify(seen.feedback));
    check("once rated it stops asking", (await page.$(".msg-tools.asks")) === null);
    await page.screenshot({ path: path.join(SHOTS, "chat-done.png") });

    // Typed, then declined.
    await page.fill("#chat-input", "Move it back");
    await page.press("#chat-input", "Enter");
    await page.waitForTimeout(800);
    check("a typed message sends on Enter, not as a starter", seen.sends[1] && seen.sends[1].text === "Move it back" && seen.sends[1].starter === false, JSON.stringify(seen.sends[1]));
    await page.click("[data-act=decline]");
    await page.waitForTimeout(500);
    check("Decline cancels it", seen.actions[1] && seen.actions[1].decision === "decline"
      && (await page.$$eval(".chat-action .kicker", (k) => k.map((x) => x.textContent.trim()))).includes("Cancelled"));
    tabs = await page.$$eval("#tabs a", (as) => as.map((a) => a.textContent.trim()));
    check("five tabs fit on a phone", tabs.length === 5 && await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  // The box under a thumbs-down (Dec 23): it says who reads it, and words meant for Coach can go to Coach. Invented examples only.
  console.log("the box under a thumbs-down");
  for (const [locale, title, askWords, thanks] of [["en-GB", "What was wrong with this reply?", "Ask Coach this instead", "Thanks, that helps."],
    ["ko-KR", "이 답변의 어떤 점이 아쉬웠나요?", "코치에게 요청하기", "고마워요. 도움이 돼요."]]) {
    const history = [{ id: 1, role: "user", text: "How was my run?", status: "sent", at: 1 }, { id: 2, role: "assistant", text: "Even splits, steady heart rate.", status: "done", at: 2 }];
    const { ctx, page, seen, errors } = await open(browser, { chat: true, history, locale });
    page.setDefaultTimeout(8000);
    await page.goto("http://localhost/app/#/plan");
    await page.waitForTimeout(1000);
    await page.click("#tabs a[href='#/chat']");
    await page.click("[data-fb=down]");
    await page.waitForSelector("form.reason");
    const words = await page.textContent("form.reason");
    check(`${locale}: it says what it is for, and has a way to Coach`, words.includes(title) && words.includes(askWords), words);
    check(`${locale}: it fits the phone`, await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth
      && [...document.querySelectorAll(".reason-acts .pill")].every((b) => b.scrollWidth <= b.clientWidth && b.getBoundingClientRect().right <= window.innerWidth)));
    await page.fill("form.reason textarea", " Move my tempo to Wednesday ");
    await page.screenshot({ path: path.join(SHOTS, `chat-reason-${locale}.png`) });
    await page.click("[data-reason-ask]");
    await page.waitForTimeout(700);
    check(`${locale}: Ask Coach sends the words as a message, not as feedback`, seen.sends.length === 1 && seen.sends[0].text === "Move my tempo to Wednesday"
      && seen.sends[0].starter === false && seen.feedback.length === 1 && !seen.feedback[0].note && !(await page.$("form.reason")), JSON.stringify(seen));
    await page.click('[data-fb=down][data-id="12"]');
    await page.click("[data-reason-ask]");
    check(`${locale}: with nothing typed it goes to Coach's own box`, seen.sends.length === 1 && await page.evaluate(() => document.activeElement.id === "chat-input"));
    await page.click('[data-fb=up][data-id="12"]');
    await page.click('[data-fb=down][data-id="12"]');
    await page.fill("form.reason textarea", "Too long");
    await page.click("form.reason [type=submit]");
    await page.waitForTimeout(400);
    check(`${locale}: Send feedback still sends the note`, seen.feedback.at(-1).note === "Too long" && (await page.textContent("#chat-log")).includes(thanks), JSON.stringify(seen.feedback));
    check(`${locale}: no page threw an error`, !errors.length, errors);
    await ctx.close();
  }

  // Several changes on one card (Dec 22): one Confirm, and a half-made list never reads as Done. Invented examples only.
  console.log("several changes on one card");
  {
    const text = "Make 2 changes:\n1. Move “Tempo” from Tuesday 8 Dec to Thursday 10 Dec\n2. Move “Easy 8 km” from Thursday 10 Dec to Tuesday 8 Dec";
    const made = "1 of 2 changes made:\n1. Move “Tempo” from Tuesday 8 Dec to Thursday 10 Dec: done\n2. Move “Easy 8 km” from Thursday 10 Dec to Tuesday 8 Dec: didn't go through";
    const { ctx, page, seen, errors } = await open(browser, { chat: true, reply: (n) => [["start", { user_id: n + 1, id: n + 2 }], ["delta", { text: "I've proposed swapping them." }],
      ["pending", { id: n + 3, tool: "change_several", text, status: "pending", diff: [{ date: "2026-12-08", label: "Tuesday 8 Dec", before: ["Tempo"], after: ["Easy 8 km"] }, { date: "2026-12-10", label: "Thursday 10 Dec", before: ["Easy 8 km"], after: ["Tempo"] }] }],
      ["done", { id: n + 2, status: "done" }]] });
    await ctx.route("**/app/api/chat/action", (r) => {
      seen.actions.push(JSON.parse(r.request().postData()));
      return r.fulfill({ json: { id: 13, status: "done", partial: true, verified: "yes", refresh: true, text: made, message: "1 of 2 changes were made, and I stopped there." } });
    });
    await page.goto("http://localhost/app/#/plan");
    await page.waitForTimeout(1000);
    await page.click('#tabs a[href="#/chat"]');
    await page.waitForSelector("#chat-input");
    await page.fill("#chat-input", "Swap Tuesday and Thursday");
    await page.press("#chat-input", "Enter");
    await page.waitForSelector("[data-act=confirm]");
    check("one card with one Confirm lists both changes, a line each", (await page.$$("[data-act=confirm]")).length === 1 && (await page.innerText(".chat-action-text")).split("\n").length === 3);
    check("and both days, before and after", (await page.$$(".chat-diff-day")).length === 2);
    await page.screenshot({ path: path.join(SHOTS, "chat-several.png") });
    await page.click("[data-act=confirm]");
    await page.waitForTimeout(600);
    check("half made says Partly done, and which", (await page.textContent(".chat-action .kicker")).trim() === "Partly done" && (await page.innerText(".chat-action-text")) === made, await page.innerText(".chat-action"));
    check("the toast doesn't say Done", (await page.textContent("#toast")).startsWith("Some of the changes were made"), await page.textContent("#toast"));
    await page.screenshot({ path: path.join(SHOTS, "chat-several-partly.png") });
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  // A quick reschedule inside the week (Dec 22): made straight away, with Undo instead of Confirm. Invented examples only.
  console.log("a quick reschedule made straight away");
  {
    const text = "Moved “Tempo” from Tuesday 8 Dec to Thursday 10 Dec\nMoved “Easy 8 km” from Thursday 10 Dec to Tuesday 8 Dec";
    const made = (n, more) => ["made", { id: n + 3, tool: "change_several", text, direct: true, ...more }];
    const { ctx, page, seen, errors } = await open(browser, { chat: true, reply: (n) => n === 20
      ? [["start", { user_id: n + 1, id: n + 2 }], made(n, { status: "running" })]
      : [["start", { user_id: n + 1, id: n + 2 }], made(n, { status: "running" }), made(n, { status: "done", undo: true }), ["delta", { text: "Swapped." }], ["done", { id: n + 2, status: "done" }]] });
    let plans = 0;
    page.on("request", (r) => { if (new URL(r.url()).pathname === "/app/api/plan") plans += 1; });
    let refuse = true;
    await ctx.route("**/app/api/chat/action", (r) => {
      const b = JSON.parse(r.request().postData());
      seen.actions.push(b);
      if (refuse) return r.fulfill({ status: 502, json: { error: "Garmin didn't take that. Try Undo again.", status: "done", undo: true } });
      return r.fulfill({ json: { id: b.id, status: "declined", undone: true, undo: false, partial: false, message: "Undone. Your plan is back as it was.", refresh: true } });
    });
    await page.goto("http://localhost/app/#/plan");
    await page.waitForTimeout(1000);
    await page.click('#tabs a[href="#/chat"]');
    await page.waitForSelector("#chat-input");
    const before = plans;
    await page.fill("#chat-input", "Swap Tuesday and Thursday");
    await page.press("#chat-input", "Enter");
    await page.waitForSelector("[data-act=undo]");
    check("the app says it can show a change already made", seen.sends[0].direct === true);
    check("one card, made, with Undo and no Confirm", (await page.$$(".chat-action")).length === 1 && (await page.$("[data-act=confirm]")) === null
      && (await page.textContent(".chat-action .kicker")).trim() === "Change made" && (await page.innerText(".chat-action-text")).split("\n").length === 2, await page.innerText("#chat-log"));
    check("Undo is big enough to tap", (await page.$eval("[data-act=undo]", (b) => b.getBoundingClientRect().height)) >= 44);
    await page.waitForTimeout(300);
    check("the plan is asked for again", plans > before, plans);
    await page.screenshot({ path: path.join(SHOTS, "chat-made.png") });
    await page.click("[data-act=undo]");
    await page.waitForTimeout(400);
    check("a refused Undo says why and stays", (await page.textContent("#toast")).startsWith("Garmin didn't take that") && (await page.$("[data-act=undo]")) !== null, await page.textContent("#toast"));
    refuse = false;
    await page.click("[data-act=undo]");
    await page.waitForTimeout(400);
    check("Undo sends that change's id", seen.actions[1].id === 13 && seen.actions[1].decision === "undo", JSON.stringify(seen.actions));
    check("the card says Undone, the button is gone, and what happened follows", (await page.textContent(".chat-action .kicker")).trim() === "Undone"
      && (await page.$("[data-act=undo]")) === null && (await page.textContent("#chat-log")).includes("back as it was"));
    await page.screenshot({ path: path.join(SHOTS, "chat-undone.png") });

    // The stream ends while a change is still being made: the thread is asked how it ended.
    await ctx.route("**/app/api/chat", (r) => r.fulfill({ json: { messages: [{ id: 23, role: "action", tool: "change_several", text, status: "done", direct: true, undo: true }], starters: [] } }));
    await page.fill("#chat-input", "Swap them again");
    await page.press("#chat-input", "Enter");
    await page.waitForSelector("[data-act=undo]", { timeout: 9000 }).catch(() => {});
    check("a cut-off stream still ends with how the change went", (await page.$$("[data-act=undo]")).length === 1, await page.innerText("#chat-log"));
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  // One running conversation (Dec 26): it opens on the last message with the days before above it, and nothing
  // on the screen starts another or clears it.
  console.log("one conversation: opens at the end, with no way to start another or clear it");
  {
    const day = 86400, start = Math.floor(Date.now() / 1000) - 4 * day;
    const history = Array.from({ length: 40 }, (_, i) => ({ id: i + 1, role: i % 2 ? "assistant" : "user", status: i % 2 ? "done" : "sent",
      text: `Message ${i + 1}. An invented line long enough to wrap on a phone, so the thread is taller than the screen.`, at: start + Math.floor(i / 10) * day + i }));
    const { ctx, page, errors } = await open(browser, { chat: true, history });
    await page.goto("http://localhost/app/#/plan");
    await page.waitForTimeout(1000);
    await page.click("#tabs a[href='#/chat']");
    await page.waitForTimeout(700);
    check("every day is there, none folded away", (await page.$$("#chat-log .msg")).length === 40 && (await page.$$(".chat-day")).length === 4, await page.$$eval(".chat-day", (d) => d.map((x) => x.textContent)));
    const seenLast = () => page.evaluate(() => { const b = [...document.querySelectorAll("#chat-log .msg")].pop().getBoundingClientRect(); return b.top < innerHeight && b.bottom > 0; });
    check("it opens on the latest message", await seenLast());
    await page.screenshot({ path: path.join(SHOTS, "chat-one-thread.png") });
    check("nothing clears it or starts another", !/clear|new conversation/i.test(await page.textContent(".chat-wrap")) && (await page.$$(".section-head button")).length === 0);
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  // Coach's planning scope (Dec 8): a plan it doesn't build gets two buttons, and a change shows its days
  // before and after. Invented examples only.
  console.log("a plan Coach hands on, and a change's before and after");
  {
    const raceDay = "2027-04-25";
    const handoff = (n, extra = {}) => ({ id: n + 3, reason: "race", has_plan: false, prefill: { dist: "marathon", km: 42.2, name: "Marathon", date: raceDay },
      primary: { target: "plan_builder", label: "Build it in Plan", replace: false },
      secondary: { target: "llm", label: "Ask Claude or ChatGPT", connected: false, assistant: null, url: "https://daash.run/", note: "For a custom or unusual block: connect Daash to Claude or ChatGPT, then ask there." }, ...extra });
    const build = { starts: "2026-12-14", today: "2026-12-08", window: { from: "2026-12-14", to: "2027-07-11" }, avg_km: 30, longest_km: 16, level: "regular",
      days: 4, long_day: 6, bars: [{ v: 28, l: "W1" }, { v: 30, l: "W2" }, { v: 32, l: "W3" }, { v: 30, l: "W4" }], races: [{ key: "g1", id: "g1", name: "Riverside Marathon", date: raceDay, km: 42.2, tier: "B", meta: "Marathon · on Garmin" }] };
    let turn = 0;
    const { ctx, page, seen, errors } = await open(browser, { chat: true, build, reply: (n) => {
      turn += 1;
      if (turn === 1) {
        return [["start", { user_id: n + 1, id: n + 2 }], ["handoff", handoff(n)],
          ["delta", { text: "Plan builds a marathon block for you. For something unusual, ask Claude or ChatGPT." }], ["done", { id: n + 2, status: "done" }]];
      }
      return [["start", { user_id: n + 1, id: n + 2 }], ["delta", { text: "I've proposed 6 x 800 m for Thursday." }],
        ["pending", { id: n + 3, tool: "create_workout", text: "Create the workout “6 × 800 m” and put it on Thursday 10 Dec.", status: "pending",
          diff: [{ date: "2026-12-10", label: "Thursday 10 Dec", before: ["Easy 8 km"], after: ["Easy 8 km", "6 × 800 m"] }] }],
        ["done", { id: n + 2, status: "done" }]];
    } });
    await page.goto("http://localhost/app/#/plan");
    await page.waitForTimeout(1000);
    await page.click("#tabs a[href='#/chat']");
    await page.waitForTimeout(700);
    check("the box says what Coach is for", (await page.getAttribute("#chat-input", "placeholder")) === "Move a session, add a one-off, or check your data");
    check("empty, the box shows all of its placeholder (a phone width wraps it to two lines)", await page.$eval("#chat-input", (e) => {
      const h = e.clientHeight; e.value = e.placeholder; const need = e.scrollHeight; e.value = ""; return need > 50 && h >= need;
    }));
    await page.fill("#chat-input", "make me a marathon plan for April");
    await page.press("#chat-input", "Enter");
    await page.waitForTimeout(800);
    const links = await page.$$eval(".chat-handoff a", (as) => as.map((a) => [a.textContent.trim(), a.getAttribute("href")]));
    check("two buttons under the reply: Build it in Plan first, then Ask Claude or ChatGPT",
      links.length === 2 && links[0][0] === "Build it in Plan" && links[1][0] === "Ask Claude or ChatGPT" && links[1][1] === "https://daash.run/", JSON.stringify(links));
    check("Build it in Plan opens the builder with the race and its day", links[0][1].startsWith("#/build?") && links[0][1].includes("from=coach")
      && links[0][1].includes("dist=marathon") && links[0][1].includes(`date=${raceDay}`), links[0][1]);
    check("and no card: nothing to confirm", (await page.$("[data-act=confirm]")) === null);
    await page.screenshot({ path: path.join(SHOTS, "chat-handoff.png") });
    await page.click(".chat-handoff a[data-handoff-target=plan_builder]");
    await page.waitForTimeout(1200);
    check("the tap is counted with its target", seen.handoffs.length === 1 && seen.handoffs[0].target === "plan_builder", JSON.stringify(seen.handoffs));
    check("the builder opens", (await page.evaluate(() => document.body.dataset.screen)) === "build", await page.evaluate(() => document.body.dataset.screen));
    const goal = await page.evaluate(() => (JSON.parse(localStorage.getItem("daash.build") || "{}").answers?.races || []).filter((r) => r.tier === "A").map((r) => r.date));
    check("the race Garmin already has on that day is the goal", goal.join() === raceDay, JSON.stringify(goal) + (await page.evaluate(() => localStorage.getItem("daash.build") + location.hash)));

    await page.evaluate(() => { location.hash = "#/chat"; });
    await page.waitForTimeout(900);
    await page.fill("#chat-input", "add a 6x800m session Thursday");
    await page.press("#chat-input", "Enter");
    await page.waitForTimeout(800);
    const days = await page.$$eval(".chat-diff-day", (d) => d.map((x) => x.textContent.replace(/\s+/g, " ").trim()));
    const before = await page.$$eval(".chat-diff-before", (d) => d.map((x) => x.textContent));
    const after = await page.$$eval(".chat-diff-after", (d) => d.map((x) => x.textContent));
    check("a one-off shows its day before and after, with Confirm", days.length === 1 && days[0].startsWith("Thursday 10 Dec")
      && before.join() === "Easy 8 km" && after.join() === "Easy 8 km, 6 × 800 m" && (await page.$("[data-act=confirm]")) !== null, JSON.stringify([days, before, after]));
    await page.screenshot({ path: path.join(SHOTS, "chat-oneoff-diff.png") });
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("keyboard on a phone");
  {
    const history = [];
    for (let i = 1; i <= 14; i += 1) {
      history.push({ id: i * 2 - 1, role: "user", text: `Question ${i} about this week's running?` });
      history.push({ id: i * 2, role: "assistant", status: "done", text: `Answer ${i}. Your easy runs were around 5:10 to 5:20/km at 120 to 126 bpm, which looks well controlled. What's left is Sunday's 18 km long run.` });
    }
    const { ctx, page, errors } = await open(browser, { chat: true, device: "Pixel 7", history });
    await page.goto("http://localhost/app/#/plan");
    await page.waitForTimeout(1000);
    await page.click("#tabs a[href='#/chat']");
    await page.waitForTimeout(800);
    const layout = () => page.evaluate(() => {
      const r = (sel) => { const e = document.querySelector(sel); if (!e) return null; const b = e.getBoundingClientRect(); return { top: b.top, bottom: b.bottom, shown: getComputedStyle(e).display !== "none" && b.height > 0 }; };
      const log = document.getElementById("chat-log");
      const msgs = [...document.querySelectorAll("#chat-log .msg")];
      const last = msgs[msgs.length - 1].getBoundingClientRect();
      return { h: window.innerHeight, scrollY: window.scrollY, head: r(".chat-wrap > .section-head"), bar: r("#chat-form"), tabs: r("#tabs"),
        logScrolls: log.scrollHeight > log.clientHeight, lastBottom: last.bottom, kb: document.body.classList.contains("kb") };
    });
    let l = await layout();
    check("a long thread scrolls inside its column, not the page", l.logScrolls && l.scrollY === 0, JSON.stringify(l));
    check("the title is at the top", l.head && l.head.shown && l.head.top >= 0 && l.head.top < 40, JSON.stringify(l.head));
    check("the box sits on the tabs", l.bar && l.tabs && l.tabs.shown && Math.abs(l.bar.bottom - l.tabs.top) <= 2, JSON.stringify({ bar: l.bar, tabs: l.tabs }));
    check("it opens at the newest message, just above the box", l.lastBottom <= l.bar.top + 1 && l.lastBottom > l.bar.top - 140, JSON.stringify(l));
    await page.screenshot({ path: path.join(SHOTS, "chat-phone.png") });

    // The keyboard comes up: Android shrinks the page (interactive-widget=resizes-content).
    const full = page.viewportSize();
    await page.focus("#chat-input");
    await page.setViewportSize({ width: full.width, height: full.height - 330 });
    await page.waitForTimeout(400);
    l = await layout();
    check("with the keyboard up the page doesn't move", l.scrollY === 0, JSON.stringify(l));
    check("the title stays in view", l.head && l.head.shown && l.head.top >= 0 && l.head.top < 40, JSON.stringify(l.head));
    check("the tabs step aside", l.kb && l.tabs && !l.tabs.shown, JSON.stringify(l.tabs));
    check("the box sits on the keyboard", l.bar && Math.abs(l.bar.bottom - l.h) <= 2, JSON.stringify({ bar: l.bar, h: l.h }));
    check("the newest message stays in view above the box", l.lastBottom <= l.bar.top + 1 && l.lastBottom > l.head.bottom, JSON.stringify(l));
    await page.screenshot({ path: path.join(SHOTS, "chat-phone-keyboard.png") });

    // Typing a long message grows the box; the newest message stays in view.
    await page.fill("#chat-input", "One\ntwo\nthree\nfour lines of a longer question about Sunday");
    await page.dispatchEvent("#chat-input", "input");
    await page.waitForTimeout(200);
    l = await layout();
    check("a growing box keeps the newest message in view", l.lastBottom <= l.bar.top + 1 && Math.abs(l.bar.bottom - l.h) <= 2, JSON.stringify(l));

    // Turned sideways with the keyboard still up: still the keyboard, the tabs stay aside. A phone's
    // screen keeps its size when the page shrinks (the test browser's doesn't), so it's pinned here.
    await page.evaluate(([w, h]) => {
      Object.defineProperty(screen, "width", { get: () => (innerWidth > innerHeight ? h : w), configurable: true });
      Object.defineProperty(screen, "height", { get: () => (innerWidth > innerHeight ? w : h), configurable: true });
    }, [full.width, full.height]);
    await page.setViewportSize({ width: full.height, height: full.width - 250 });
    await page.waitForTimeout(400);
    l = await layout();
    check("turning the phone with the keyboard up keeps the tabs aside", l.kb && !l.tabs.shown && Math.abs(l.bar.bottom - l.h) <= 2, JSON.stringify(l));
    check("and on its side the box keeps to a third, so the newest message still shows",
      l.bar.bottom - l.bar.top <= l.h * 0.3 + 24 && l.lastBottom > 0 && l.lastBottom <= l.bar.top + 1, JSON.stringify(l));
    await page.setViewportSize({ width: full.width, height: full.height - 330 });
    await page.waitForTimeout(300);

    // The keyboard goes down: the tabs come back under the box.
    await page.fill("#chat-input", "");
    await page.evaluate(() => document.activeElement.blur());
    await page.setViewportSize(full);
    await page.waitForTimeout(500);
    l = await layout();
    check("with the keyboard down the tabs are back under the box", !l.kb && l.tabs.shown && Math.abs(l.bar.bottom - l.tabs.top) <= 2, JSON.stringify(l));

    // Other screens: the tabs step aside for the keyboard there too, and come back.
    await page.goto("http://localhost/app/#/plan");
    await page.waitForTimeout(600);
    check("off the chat the page scrolls normally again", await page.evaluate(() => getComputedStyle(document.body).overflowY !== "hidden"));
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("keyboard on a phone, early in a thread");
  {
    const history = [{ id: 1, role: "user", text: "How did this week go?" },
      { id: 2, role: "assistant", status: "done", text: "Four runs, all easy. What's left is Sunday's 18 km long run." }];
    const { ctx, page, errors } = await open(browser, { chat: true, device: "Pixel 7", history });
    await page.goto("http://localhost/app/#/plan");
    await page.waitForTimeout(1000);
    await page.click("#tabs a[href='#/chat']");
    await page.waitForTimeout(800);
    const full = page.viewportSize();
    await page.focus("#chat-input");
    await page.setViewportSize({ width: full.width, height: full.height - 330 });
    await page.waitForTimeout(400);
    const l = await page.evaluate(() => {
      const box = (sel) => document.querySelector(sel).getBoundingClientRect();
      return { scrollY: window.scrollY, h: window.innerHeight, head: box(".chat-wrap > .section-head"),
        first: box("#chat-log .msg"), bar: box("#chat-form") };
    });
    check("a short thread stays just under the title with the keyboard up, not pushed off the top",
      l.scrollY === 0 && l.head.top >= 0 && l.first.top >= l.head.bottom && l.first.top < l.head.bottom + 40, JSON.stringify(l));
    check("and the box is on the keyboard", Math.abs(l.bar.bottom - l.h) <= 2, JSON.stringify(l));
    await page.screenshot({ path: path.join(SHOTS, "chat-phone-keyboard-short.png") });
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  // Daash Pro (Dec 21): the free messages left, the Pro card on a refusal, the checkout buttons, and Stripe's return.
  const PRO_LINKS = { monthly: "https://buy.stripe.com/test_m?client_reference_id=abc", yearly: "https://buy.stripe.com/test_y?client_reference_id=abc" };
  const taste = (left, source = "official") => ({ status: left ? "taste" : "free", left, free: 10, plan: null, links: PRO_LINKS, portal: "https://billing.stripe.com/p/login/x", source });
  const PRO_SHOTS = path.join(SHOTS, "pro");
  fs.mkdirSync(PRO_SHOTS, { recursive: true });

  console.log("Daash Pro: no pro object");
  {
    const { ctx, page, errors } = await open(browser, { pilot: true, chat: true });
    await page.goto("http://localhost/app/#/chat");
    await page.waitForTimeout(900);
    check("without a pro object there is no left line", await page.$eval("#chat-left", (e) => e.hidden));
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("Daash Pro: the taste, then the card");
  {
    const { ctx, page, seen, errors } = await open(browser, { pilot: true, chat: true, device: "iPhone 13", pro: taste(4),
      refuse: (n) => n >= 5 });
    await page.goto("http://localhost/app/#/chat");
    await page.waitForTimeout(900);
    check("with 4 free messages left there is no line yet", await page.$eval("#chat-left", (e) => e.hidden));
    await page.fill("#chat-input", "First one");
    await page.press("#chat-input", "Enter");
    await page.waitForTimeout(700);
    const line = await page.$eval("#chat-left", (e) => (e.hidden ? "" : e.textContent.trim()));
    check("after a message, \"3 free Coach messages left\" shows above the box", line === "3 free Coach messages left", line);
    const above = await page.evaluate(() => document.getElementById("chat-left").getBoundingClientRect().bottom
      <= document.getElementById("chat-input").getBoundingClientRect().top);
    check("the line sits above the composer", above);
    await page.screenshot({ path: path.join(PRO_SHOTS, "coach-left-line.png") });
    for (const t of ["Two", "Three", "Four"]) { await page.fill("#chat-input", t); await page.press("#chat-input", "Enter"); await page.waitForTimeout(500); }
    check("the last one says the singular, then nothing at 0", (await page.$eval("#chat-left", (e) => e.hidden)), await page.textContent("#chat-left"));
    await page.fill("#chat-input", "Move my long run to Sunday please");
    await page.press("#chat-input", "Enter");
    await page.waitForTimeout(800);
    check("on pro_required the Pro card shows in place of the error", (await page.$(".pro-card")) !== null && (await page.$(".chat-error")) === null);
    const card = await page.textContent(".pro-card");
    const bullets = await page.$$eval(".pro-card .pro-benefits li", (li) => li.map((x) => x.textContent.trim()));
    check("three benefit lines for a Garmin account", JSON.stringify(bullets) === JSON.stringify([
      "Reads your live Garmin runs, sleep, HRV, and training load automatically",
      "Adjusts your week and sends workouts straight to your watch",
      "Keeps your full coaching history in one place (up to 30 messages a day)"]), JSON.stringify(bullets));
    check("then the quiet line that earlier conversations stay", (await page.textContent(".pro-card .pro-quiet")).trim() === "Your earlier conversations stay here.");
    check("the card says what it is, Cancel any time under the buttons, and no free-elsewhere line",
      card.includes("You've used your free Coach messages") && card.includes("Cancel any time")
      && !card.includes("stays free") && !/Runna|password|endorse/i.test(card), card);
    const buttons = await page.$$eval(".pro-card [data-pro-plan]", (as) => as.map((a) => [a.dataset.proPlan, a.textContent.trim(), a.getAttribute("href")]));
    check("two buttons, £4.99/month and £49/year · 2 months free, each its own plan's link", JSON.stringify(buttons) === JSON.stringify([
      ["monthly", "£4.99/month", PRO_LINKS.monthly], ["yearly", "£49/year · 2 months free", PRO_LINKS.yearly]]), JSON.stringify(buttons));
    check("the typed message stays in the composer", (await page.inputValue("#chat-input")) === "Move my long run to Sunday please", await page.inputValue("#chat-input"));
    check("and isn't drawn as sent", !(await page.textContent("#chat-log")).includes("Move my long run to Sunday please"));
    check("pro_paywall_viewed is counted from Coach", seen.events.some((e) => e.name === "pro_paywall_viewed" && e.properties.feature === "coach"), JSON.stringify(seen.events));
    await page.screenshot({ path: path.join(PRO_SHOTS, "coach-pro-card.png") });
    await page.evaluate(() => document.querySelectorAll("[data-pro-plan]").forEach((a) => a.addEventListener("click", (e) => e.preventDefault())));
    await page.click("[data-pro-plan=yearly]");
    await page.waitForTimeout(300);
    check("a checkout button says its plan and where", seen.events.some((e) => e.name === "pro_checkout_started"
      && e.properties.plan === "yearly" && e.properties.feature === "coach"), JSON.stringify(seen.events));
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("Daash Pro: back from Stripe");
  {
    const { ctx, page, seen, errors } = await open(browser, { pilot: true, chat: true, pro: (n) => (n >= 3
      ? { status: "pro", left: null, free: 10, plan: "monthly", links: PRO_LINKS, portal: "https://billing.stripe.com/p/login/x" } : taste(0)) });
    await page.goto("http://localhost/app/?pro=success#/coach");
    await page.waitForTimeout(700);
    check("\"Thanks, setting up Pro…\" shows while the webhook catches up", (await page.textContent("#chat-log")).includes("Thanks, setting up Pro…"));
    check("and the address loses ?pro=success", !page.url().includes("pro=success") && page.url().endsWith("#/coach"), page.url());
    await page.waitForTimeout(4200);
    check("it asks again until Pro shows", seen.chatGets >= 3, seen.chatGets);
    check("then says they're on Pro", (await page.textContent("#chat-log")).includes("You're on Daash Pro"), await page.textContent("#chat-log"));
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("Daash Pro: back from Stripe before the webhook, for good");
  {
    const { ctx, page, seen, errors } = await open(browser, { pilot: true, chat: true, pro: taste(0) });
    await page.goto("http://localhost/app/?pro=success#/coach");
    await page.waitForTimeout(21500);
    check("it stops after about 20 seconds", seen.chatGets <= 8, seen.chatGets);
    check("and says Pro can take a minute", (await page.textContent("#chat-log")).includes("can take a minute"), await page.textContent("#chat-log"));
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  const youBase = { initial: "A", name: "Alex", watch: { name: "Forerunner 265", line: "Runs come from Garmin.", synced: "Synced today" },
    groups: [], privacy: "https://daash.run/privacy", support: null };
  for (const [label, p] of [["free", taste(0, "intervals")], ["pro", { status: "pro", left: null, free: 10, plan: "yearly", links: PRO_LINKS, portal: "https://billing.stripe.com/p/login/x" }]]) {
    console.log(`Daash Pro: the You row, ${label}`);
    const { ctx, page, seen, errors } = await open(browser, { pilot: true, chat: true, you: { ...youBase, pro: p } });
    await page.goto("http://localhost/app/#/you");
    await page.waitForTimeout(900);
    const row = await page.$(".you-row:has-text('Daash Pro')");
    check("a Daash Pro row", row !== null);
    if (row) await row.evaluate((e) => e.scrollIntoView({ block: "center" }));
    if (label === "pro") {
      check("Pro: the plan and Manage subscription, opening the portal", (await row.textContent()).includes("Yearly")
        && (await page.getAttribute("[data-pro-manage]", "href")) === "https://billing.stripe.com/p/login/x");
      await page.screenshot({ path: path.join(PRO_SHOTS, "you-pro.png") });
    } else {
      await page.screenshot({ path: path.join(PRO_SHOTS, "you-free.png") });
      await page.click("[data-you=pro]");
      await page.waitForTimeout(400);
      check("free: the row opens the Pro card", (await page.$(".sheet .pro-card [data-pro-plan=monthly]")) !== null);
      const said = await page.$$eval(".sheet .pro-benefits li", (li) => li.map((x) => x.textContent.trim()));
      check("an Intervals.icu account's card names Intervals.icu, not Garmin or the watch", said.length === 3
        && said[0].includes("Intervals.icu") && said[1].includes("Intervals.icu calendar") && !said.join(" ").includes("Garmin")
        && !said.join(" ").includes("watch"), JSON.stringify(said));
      check("the sheet has no earlier-conversations line and no free-elsewhere line",
        !(await page.$(".sheet .pro-quiet")) && !(await page.textContent(".sheet")).includes("stays free"));
      check("and counts it from You", seen.events.some((e) => e.name === "pro_paywall_viewed" && e.properties.feature === "you"), JSON.stringify(seen.events));
      await page.screenshot({ path: path.join(PRO_SHOTS, "you-free-sheet.png") });
    }
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  await browser.close();
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
