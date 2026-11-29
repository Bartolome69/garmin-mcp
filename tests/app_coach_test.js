// Ask the coach (Nov 29), in a real browser against a mocked API. For the Chat pilot's
// people, Chat is named Coach, and an Ask on a screen is "Ask the coach": it opens Coach
// with the server's question in the box, focused and not sent, and sends that run's id
// with it only when the person taps Send. "Open in Claude" under it goes the old way (the
// Ask sheet). Without the pilot nothing changes: Ask Claude as before, no Coach anywhere.
// Run: node tests/app_coach_test.js  (needs playwright and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium, devices } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

const OLD = "Use Daash to look at my run 25163176203 (14.2 km easy). How did it go against the plan?";
const ASK = { claude: "https://claude.ai/new?q=" + encodeURIComponent(OLD), chatgpt: "https://chatgpt.com/?q=" + encodeURIComponent(OLD),
  claude_app: "claude://claude.ai/new?q=" + encodeURIComponent(OLD) };
const QUESTION = "How did my run on Sun 22 Nov (14.2 km easy) go against the plan?";
const RUN = {
  activity_id: 25163176203, date: "2026-11-22", kicker: "SUN 22 NOV · 12:34 · EASY", name: "14.2 km easy",
  type: "easy", type_label: "Easy", colour: "easy", verdict: "Easy all the way.",
  stats: [{ v: "14.2", l: "km" }, { v: "1:10:34", l: "time" }, { v: "4:59", l: "/km avg" }, { v: "138", l: "bpm avg" }],
  km: 14.2, assistant: "Claude", ask: ASK,
  coach: { text: QUESTION, context: { activity_id: 25163176203, date: "2026-11-22" } },
};
const BUILD_OLD = "Use Daash to build me a training plan. Ask me my goal and race date first.";
const PLAN_EMPTY = { empty: true, build: true, assistant: "ChatGPT",
  ask: { claude: "https://claude.ai/new?q=" + encodeURIComponent(BUILD_OLD), chatgpt: "https://chatgpt.com/?q=" + encodeURIComponent(BUILD_OLD) },
  coach: { text: "Help me build a training plan. Ask me about my goal and race date first." } };
const sse = (...events) => events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");

async function open(browser, { chat, hash, device = "iPhone 13", answers = {} }) {
  const ctx = await browser.newContext({ ...devices[device], serviceWorkers: "block" });
  await ctx.addInitScript(() => {
    localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y");
    window.__opened = []; window.open = (u) => { window.__opened.push(u); return {}; };
  });
  const seen = { sends: [], events: [], visited: [] };
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") { seen.visited.push(r.request().url()); return r.fulfill({ status: 200, body: "" }); }
    const body = r.request().postData();
    if (u.pathname === "/app/api/features") return r.fulfill({ json: chat ? { chat: true } : {} });
    if (u.pathname === "/app/api/chat") {
      return chat ? r.fulfill({ json: { messages: [], starters: ["How did this week go?"] } }) : r.fulfill({ status: 404, json: { error: "Not found" } });
    }
    if (u.pathname === "/app/api/chat/send") {
      seen.sends.push(JSON.parse(body));
      return r.fulfill({ status: 200, contentType: "text/event-stream", body: sse(
        ["start", { user_id: 1, id: 2 }], ["delta", { text: "Well paced, and close to the plan." }], ["done", { id: 2, status: "done" }]) });
    }
    if (u.pathname === "/app/api/event") {
      const e = JSON.parse(body);
      if (!["ready", "app_opened", "viewed"].includes(e.name)) seen.events.push(e);
      return r.fulfill({ json: { ok: true } });
    }
    const key = u.pathname.replace("/app/api/", "");
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: answers[key] || { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`http://localhost/app/#${hash}`);
  await page.waitForTimeout(1300);
  return { ctx, page, seen, errors };
}

(async () => {
  const browser = await chromium.launch();
  try {
    console.log("pilot on: a run");
    {
      const { ctx, page, seen, errors } = await open(browser, { chat: true, hash: `/run/${RUN.activity_id}?from=today`,
        answers: { [`run/${RUN.activity_id}`]: RUN } });
      const tabs = await page.$$eval("#tabs a", (as) => as.map((a) => a.textContent.trim()));
      check("the tab is called Coach", tabs.join(",") === "Today,Plan,Crew,Coach,You", tabs);
      const screen = await page.textContent("#screen");
      check("the run's Ask is Ask the coach, with no Ask Claude", (await page.textContent("[data-coach]")).trim() === "Ask the coach"
        && !screen.includes("Ask Claude"), screen.slice(-200));
      check("Open in Claude sits under it, going where Ask Claude went",
        (await page.textContent(".ask-coach .ask-open")).trim() === "Open in Claude"
        && (await page.getAttribute(".ask-coach .ask-open", "href")) === ASK.claude);
      await page.click("[data-coach]");
      await page.waitForTimeout(900);
      check("Ask the coach opens Coach", page.url().endsWith("#/chat") && (await page.textContent("h1.headline")).trim() === "Coach", page.url());
      check("with the question in the box", (await page.inputValue("#chat-input")) === QUESTION, await page.inputValue("#chat-input"));
      check("the box has the cursor", await page.evaluate(() => document.activeElement && document.activeElement.id === "chat-input"));
      check("and nothing is sent until Send", seen.sends.length === 0, JSON.stringify(seen.sends));
      const shown = await page.textContent("#screen");
      check("no id or Use Daash shows on the screen", !shown.includes("25163176203") && !(await page.inputValue("#chat-input")).includes("25163176203")
        && !shown.includes("Use Daash"));
      check("the tap is counted with where it was", seen.events.some((e) => e.name === "ask_coach_clicked" && e.properties.where === "run"),
        JSON.stringify(seen.events));
      await page.fill("#chat-input", QUESTION + " Be brief.");
      await page.dispatchEvent("#chat-input", "input");
      await page.click("#chat-send");
      await page.waitForTimeout(800);
      const sent = seen.sends[0] || {};
      check("Send sends the edited words, marked as from Ask, with where and the run's id as context",
        sent.text === QUESTION + " Be brief." && sent.starter === false && sent.source === "ask" && sent.where === "run"
        && sent.context && sent.context.activity_id === RUN.activity_id, JSON.stringify(sent));
      check("the reply comes in", (await page.textContent("#chat-log")).includes("Well paced"));
      await page.fill("#chat-input", "And next week?");
      await page.press("#chat-input", "Enter");
      await page.waitForTimeout(800);
      check("the next message typed is plain, with no ask or context", seen.sends[1] && !seen.sends[1].source && !seen.sends[1].context,
        JSON.stringify(seen.sends[1]));
      check("the Coach screen says nothing about Chat", !(await page.textContent(".chat-wrap > .section-head")).includes("Chat")
        && (await page.getAttribute("#chat-input", "aria-label")).includes("Coach"));
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot on: emptied box drops the run");
    {
      const { ctx, page, seen, errors } = await open(browser, { chat: true, hash: `/run/${RUN.activity_id}`, answers: { [`run/${RUN.activity_id}`]: RUN } });
      await page.click("[data-coach]");
      await page.waitForTimeout(900);
      await page.fill("#chat-input", "");
      await page.dispatchEvent("#chat-input", "input");
      await page.fill("#chat-input", "Something else");
      await page.dispatchEvent("#chat-input", "input");
      await page.press("#chat-input", "Enter");
      await page.waitForTimeout(800);
      check("a question typed after emptying the box isn't sent as the run's", seen.sends[0] && seen.sends[0].text === "Something else"
        && !seen.sends[0].source && !seen.sends[0].context, JSON.stringify(seen.sends));
      check("#/coach opens the same screen", await (async () => {
        await page.goto("http://localhost/app/#/coach"); await page.waitForTimeout(700);
        return (await page.textContent("h1.headline")).trim() === "Coach";
      })());
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot on: Open in Claude goes the old way");
    {
      const { ctx, page, seen, errors } = await open(browser, { chat: true, hash: `/run/${RUN.activity_id}`, answers: { [`run/${RUN.activity_id}`]: RUN } });
      await page.click(".ask-coach .ask-open");
      await page.waitForTimeout(400);
      check("it opens the Ask sheet, not Coach, with the old question", !!(await page.$(".sheet #ask-mine")) && !!(await page.$(".sheet #ask-new"))
        && (await page.textContent(".sheet")).includes(OLD) && page.url().includes("#/run/"));
      await page.click("#ask-new");
      await page.waitForTimeout(500);
      check("New chat goes to a new chat with the question, as before", seen.visited.includes(ASK.claude), JSON.stringify(seen.visited));
      check("counted as Ask always was", seen.events.some((e) => e.name === "ask_clicked") && seen.events.some((e) => e.name === "ask_chosen" && e.properties.choice === "new_chat")
        && !seen.events.some((e) => e.name === "ask_coach_clicked"), JSON.stringify(seen.events));
      check("nothing went to Coach", seen.sends.length === 0);
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot on: no plan, ChatGPT");
    {
      const { ctx, page, errors } = await open(browser, { chat: true, hash: "/plan", answers: { plan: PLAN_EMPTY } });
      const card = await page.textContent(".b-entry:last-of-type");
      check("Or talk it through names Coach, with Ask the coach and Open in ChatGPT", card.includes("Coach asks the same questions")
        && card.includes("Ask the coach") && card.includes("Open in ChatGPT") && !card.includes("ChatGPT asks"), card);
      await page.click("[data-coach]");
      await page.waitForTimeout(900);
      check("its question is in Coach's box", (await page.inputValue("#chat-input")) === PLAN_EMPTY.coach.text);
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot on: the goal on You");
    {
      const YOU = { initial: "R", name: "Runner", watch: { name: "Forerunner", line: "Workouts go to your watch." },
        groups: [{ title: "Training", rows: [{ l: "Goal race", v: "Change", sub: "Half · 14 Mar", ask: "change" }] }],
        assistant: "Claude", ask: ASK, coach: { text: "I'd like to change my goal race." }, privacy: "https://example.com/privacy" };
      const { ctx, page, errors } = await open(browser, { chat: true, hash: "/you", answers: { you: YOU } });
      const row = await page.textContent(".you-coach");
      check("the goal row has Ask the coach with Open in Claude under it", row.includes("Ask the coach") && row.includes("Open in Claude"), row);
      await page.click(".you-coach [data-coach]");
      await page.waitForTimeout(900);
      check("and opens Coach with its question", (await page.inputValue("#chat-input")) === YOU.coach.text);
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot on, on a computer");
    {
      const { ctx, page, errors } = await open(browser, { chat: true, device: "Desktop Chrome", hash: "/plan", answers: { plan: PLAN_EMPTY } });
      const bar = await page.textContent("#topbar");
      check("the top bar has the Coach tab, Ask the coach and Open in Claude (its assistant until an answer says otherwise)", bar.includes("Coach") && bar.includes("Ask the coach")
        && bar.includes("Open in Claude") && !bar.includes("Ask Claude"), bar);
      await page.click("#topbar [data-coach]");
      await page.waitForTimeout(900);
      check("its question waits in Coach's box", (await page.inputValue("#chat-input")).startsWith("How is my training going this week"));
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot off");
    {
      // The server sends no coach without the pilot; even if an answer had one, the app shows Ask Claude.
      const { ctx, page, seen, errors } = await open(browser, { chat: false, hash: `/run/${RUN.activity_id}`, answers: { [`run/${RUN.activity_id}`]: RUN } });
      const tabs = await page.$$eval("#tabs a", (as) => as.map((a) => a.textContent.trim()));
      check("four tabs, nothing about Coach or Chat", tabs.join(",") === "Today,Plan,Crew,You", tabs);
      const screen = await page.textContent("#screen");
      check("the run still says Ask Claude about it, as a link", screen.includes("Ask Claude about it") && !screen.includes("Coach")
        && !(await page.$("[data-coach]")) && !(await page.$(".ask-open")), screen.slice(-200));
      await page.click("text=Ask Claude about it");
      await page.waitForTimeout(400);
      check("and it opens the Ask sheet as before", !!(await page.$(".sheet #ask-mine")));
      check("nothing was counted as the coach", !seen.events.some((e) => e.name === "ask_coach_clicked"));
      await ctx.close();
      const q = await open(browser, { chat: false, hash: "/plan", answers: { plan: { ...PLAN_EMPTY, coach: undefined } } });
      const card = await q.page.textContent(".b-entry:last-of-type");
      check("no plan: ChatGPT asks the same questions, and Build a plan with ChatGPT", card.includes("ChatGPT asks the same questions")
        && card.includes("Build a plan with ChatGPT") && !card.includes("Coach"), card);
      const desk = await open(browser, { chat: false, device: "Desktop Chrome", hash: "/plan", answers: { plan: PLAN_EMPTY } });
      const bar = await desk.page.textContent("#topbar");
      check("on a computer the top bar still says Ask Claude, no Coach", bar.includes("Ask Claude") && !bar.includes("Coach"), bar);
      check("no page threw an error", !errors.length && !q.errors.length && !desk.errors.length, [...errors, ...q.errors, ...desk.errors]);
      await q.ctx.close();
      await desk.ctx.close();
    }
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
