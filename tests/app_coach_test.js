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
const BUILD_Q = "Help me build a training plan. Ask me about my goal and race date first.";
// What the server sends with no plan: Get your plan (get_plan) for every signed-in person.
const PLAN_EMPTY = { empty: true, build: true, assistant: "ChatGPT",
  get_plan: { first: "app", assistant: "ChatGPT", build: true },
  ask: { claude: "https://claude.ai/new?q=" + encodeURIComponent(BUILD_OLD), chatgpt: "https://chatgpt.com/?q=" + encodeURIComponent(BUILD_OLD) },
  coach: { text: BUILD_Q } };
// An answer without get_plan (no signed-in person on the server): the older Or talk it through card.
const PLAN_EMPTY_OLD = { ...PLAN_EMPTY, get_plan: undefined };
const TODAY_EMPTY = { today: "2026-11-29", kicker: "SUN 29 NOV", headline: "No plan on the calendar", empty: true, build: true,
  assistant: "Claude", get_plan: { first: "chat", assistant: "Claude", build: true }, ask: PLAN_EMPTY.ask, coach: { text: BUILD_Q } };
const TOP_Q = "How is my training going this week, and is anything worth changing?";
// The crew (Nov 29): the questions app.py words (CREW_START_COACH, CREW_JOIN_COACH, CREW_WEEK_COACH).
const CREW_OLD = "Use Daash to start a crew for me and the friends I run with, or to join one with the code a friend sent me.";
const CREW_ASK = { claude: "https://claude.ai/new?q=" + encodeURIComponent(CREW_OLD), chatgpt: "https://chatgpt.com/?q=" + encodeURIComponent(CREW_OLD),
  claude_app: "claude://claude.ai/new?q=" + encodeURIComponent(CREW_OLD) };
const CREW_START_Q = "Help me start a crew with my friends.";
const CREW_JOIN_Q = "I have a crew code from a friend. Can you help me join?";
const CREW_WEEK_Q = "Who in my crew is running this week, and when could we run together?";
const CREW_NONE_COACH = { none: true, assistant: "Claude", ask: CREW_ASK, coach: { text: CREW_START_Q }, join: { coach: { text: CREW_JOIN_Q } } };
const WEEK_ASK = { claude: "https://claude.ai/new?q=" + encodeURIComponent("Use Daash to show my crew this week."),
  chatgpt: "https://chatgpt.com/?q=" + encodeURIComponent("Use Daash to show my crew this week.") };
const blank = () => ({ segs: [{}, {}, {}] });
const CREW_WEEK_COACH = {
  kicker: "SUNDAY CLUB · 2 PEOPLE · 30 NOV TO 6 DEC", headline: "No runs together yet", showing: "this",
  days: [30, 1, 2, 3, 4, 5, 6].map((n, i) => ({ letter: "MTWTFSS"[i], n })),
  people: [{ name: "You", you: true, cells: Array.from({ length: 7 }, blank) }, { name: "Tom", c: 0, cells: Array.from({ length: 7 }, blank) }],
  invite: { code: "DC-7Q4M" }, assistant: "Claude", ask: WEEK_ASK,
  coach: { text: CREW_WEEK_Q, context: { week: "2026-11-30" } },
};
const sse = (...events) => events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");

async function open(browser, { chat, hash, device = "iPhone 13", answers = {} }) {
  const ctx = await browser.newContext({ ...devices[device], serviceWorkers: "block" });
  await ctx.addInitScript(() => {
    localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y");
    window.__opened = []; window.open = (u) => { window.__opened.push(u); return {}; };
  });
  const seen = { sends: [], events: [], visited: [], picks: [] };
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") { seen.visited.push(r.request().url()); return r.fulfill({ status: 200, body: "" }); }
    const body = r.request().postData();
    if (u.pathname === "/app/api/features") return r.fulfill({ json: chat ? { chat: true, coach: { text: TOP_Q } } : {} });
    if (u.pathname === "/app/api/plan-choice") { seen.picks.push(JSON.parse(body)); return r.fulfill({ json: { ok: true } }); }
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
      check("the tab is called Coach", tabs.join(",") === "Today,Plan,Progress,Coach,You", tabs);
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
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot on: a different question pasted over the asked one drops the run");
    {
      const { ctx, page, seen, errors } = await open(browser, { chat: true, hash: `/run/${RUN.activity_id}`, answers: { [`run/${RUN.activity_id}`]: RUN } });
      await page.click("[data-coach]");
      await page.waitForTimeout(900);
      // One input event that replaces the whole box, as select-all then paste does.
      await page.fill("#chat-input", "What shoes should I wear for my long run on Sunday?");
      await page.press("#chat-input", "Enter");
      await page.waitForTimeout(800);
      check("it goes as a typed message, with no run, no where", seen.sends[0] && seen.sends[0].text.startsWith("What shoes")
        && !seen.sends[0].source && !seen.sends[0].context && !seen.sends[0].where, JSON.stringify(seen.sends));
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot on: #/coach");
    {
      const { ctx, page, errors } = await open(browser, { chat: true, hash: "/today", answers: { today: TODAY_EMPTY } });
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

    console.log("pilot on: no plan, Get your plan (Plan, ChatGPT)");
    {
      const { ctx, page, seen, errors } = await open(browser, { chat: true, hash: "/plan", answers: { plan: PLAN_EMPTY } });
      const gp = await page.textContent(".gp");
      check("Get your plan offers Build it with Coach, not Claude or ChatGPT", gp.includes("Build it with Coach")
        && !gp.includes("Build it with Claude or ChatGPT") && gp.includes("Quick plan in the app") && !/\bAI\b/.test(gp), gp);
      check("with Or build it in ChatGPT under the choices, to the three steps as before",
        (await page.textContent(".gp-open")).trim() === "Or build it in ChatGPT"
        && (await page.getAttribute(".gp-open", "href")) === "#/plan-chat?from=plan");
      await page.click(".gp-opt[data-coach]");
      await page.waitForTimeout(900);
      check("Build it with Coach opens Coach with the build question, not sent", page.url().endsWith("#/chat")
        && (await page.inputValue("#chat-input")) === BUILD_Q && seen.sends.length === 0, page.url());
      check("counted as Ask the coach from the plan, and as the chat choice in its place",
        seen.events.some((e) => e.name === "ask_coach_clicked" && e.properties.where === "plan")
        && seen.picks.length === 1 && seen.picks[0].option === "chat" && seen.picks[0].position === 2 && seen.picks[0].screen === "plan",
        JSON.stringify([seen.events, seen.picks]));
      await page.goto("http://localhost/app/#/plan");
      await page.waitForTimeout(900);
      await page.click(".gp-open");
      await page.waitForTimeout(700);
      check("Or build it in ChatGPT opens the three steps", page.url().includes("#/plan-chat?from=plan") && !!(await page.$(".b-progress")), page.url());
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot on: no plan, Get your plan (Today, Claude)");
    {
      const { ctx, page, seen, errors } = await open(browser, { chat: true, hash: "/today", answers: { today: TODAY_EMPTY } });
      const gp = await page.textContent(".gp");
      check("Today's Get your plan has Build it with Coach first, and Or build it in Claude",
        (await page.textContent(".gp-opt[data-position='1']")).includes("Build it with Coach") && gp.includes("Or build it in Claude"), gp);
      await page.click(".gp-opt[data-coach]");
      await page.waitForTimeout(900);
      check("and opens Coach with the build question", (await page.inputValue("#chat-input")) === BUILD_Q
        && seen.events.some((e) => e.name === "ask_coach_clicked" && e.properties.where === "today"), JSON.stringify(seen.events));
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot on: no plan, the older card (no get_plan)");
    {
      const { ctx, page, errors } = await open(browser, { chat: true, hash: "/plan", answers: { plan: PLAN_EMPTY_OLD } });
      const card = await page.locator(".b-entry", { hasText: "Or talk it through" }).textContent();
      check("Or talk it through names Coach, with Ask the coach and Open in ChatGPT", card.includes("Coach asks the same questions")
        && card.includes("Ask the coach") && card.includes("Open in ChatGPT") && !card.includes("ChatGPT asks"), card);
      await page.click("[data-coach]");
      await page.waitForTimeout(900);
      check("its question is in Coach's box", (await page.inputValue("#chat-input")) === BUILD_Q);
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot on: the goal on You");
    {
      const YOU = { initial: "R", name: "Runner", watch: { name: "Forerunner", line: "Workouts go to your watch." },
        groups: [], sections: [{ id: "connections", title: "Connections", rows: [] }, { id: "goal_race", title: "Goal race", rows: [{ l: "Spring Half", v: "Change", sub: "Half · 14 Mar", ask: "change", word: "goal_race" }] }],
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

    console.log("no goal race: the builder is on the row");
    for (const chat of [true, false]) {
      const YOU = { initial: "R", name: "Runner", watch: { name: "Forerunner", line: "Workouts go to your watch." },
        groups: [], sections: [{ id: "connections", title: "Connections", rows: [] }, { id: "goal_race", title: "Goal race", rows: [{ l: "No goal race", v: "Set one", ask: "set", tone: "red", build: "#/build?from=you", word: "goal_race" }] }],
        assistant: "Claude", ask: ASK, coach: { text: "Help me set a goal race and build a plan to it." }, privacy: "https://example.com/privacy" };
      const { ctx, page, errors } = await open(browser, { chat, hash: "/you", answers: { you: YOU } });
      const link = page.locator('#screen a[href="#/build?from=you"]');
      const words = await page.textContent('[data-row="goal_race"]');
      check(chat ? "Build a plan comes first, with Ask the coach and Open in Claude under it" : "without the Coach, Set one opens the builder",
        (await link.count()) === 1 && (chat ? /Build a plan\s*Ask the coach\s*Open in Claude/.test(words) : words.includes("Set one")), words);
      if (process.env.SHOTS) await page.screenshot({ path: path.join(process.env.SHOTS, `you-no-race-${chat ? "coach" : "no-coach"}.png`) });
      await link.click();
      await page.waitForTimeout(400);
      check("it goes to the builder", page.url().includes("#/build"), page.url());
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
      check("its question, from the server, waits in Coach's box", (await page.inputValue("#chat-input")) === TOP_Q);
      const onCoach = await page.textContent("#topbar");
      check("on Coach itself the top bar has no Ask the coach, only Open in Claude", !(await page.$("#topbar [data-coach]"))
        && onCoach.includes("Open in Claude"), onCoach);
      await page.fill("#chat-input", "Half typed");
      await page.dispatchEvent("#chat-input", "input");
      await page.goto("http://localhost/app/#/coach");
      await page.waitForTimeout(600);
      check("so nothing there can replace what's being typed", (await page.inputValue("#chat-input")) === "Half typed");
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot on: the crew is Ask the coach too (Nov 29: the Coach has the crew's tools)");
    {
      const { ctx, page, seen, errors } = await open(browser, { chat: true, hash: "/crew", answers: { crew: CREW_NONE_COACH } });
      const screen = await page.textContent("#screen");
      const buttons = await page.$$eval("#screen [data-coach]", (bs) => bs.map((b) => b.textContent.trim()));
      check("no crew: Start a crew is Ask the coach, and joining with a code is Ask the coach to join with it",
        buttons.join("|") === "Ask the coach|Ask the coach to join with it" && !screen.includes("Start a crew with Claude")
        && !screen.includes("Ask Claude to join"), `${buttons} ${screen.slice(0, 300)}`);
      const opens = await page.$$eval("#screen .ask-coach .ask-open", (as) => as.map((a) => [a.textContent.trim(), a.getAttribute("href")]));
      check("each with Open in Claude under it, going where Ask Claude went",
        opens.length === 2 && opens.every(([t, h]) => t === "Open in Claude" && h === CREW_ASK.claude), JSON.stringify(opens));
      await page.click("text=Ask the coach to join with it");
      await page.waitForTimeout(900);
      check("joining opens Coach with the join question in the box, not sent",
        page.url().endsWith("#/chat") && (await page.inputValue("#chat-input")) === CREW_JOIN_Q && seen.sends.length === 0,
        await page.inputValue("#chat-input"));
      check("counted as asked from the crew", seen.events.some((e) => e.name === "ask_coach_clicked" && e.properties.where === "crew"),
        JSON.stringify(seen.events));
      await page.goto("http://localhost/app/#/crew");
      await page.waitForTimeout(900);
      await page.click("#screen [data-coach] >> nth=0");
      await page.waitForTimeout(900);
      check("and Ask the coach to start one puts the start question there", (await page.inputValue("#chat-input")) === CREW_START_Q,
        await page.inputValue("#chat-input"));
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }
    {
      const { ctx, page, seen, errors } = await open(browser, { chat: true, hash: "/crew", answers: { crew: CREW_WEEK_COACH } });
      const screen = await page.textContent("#screen");
      check("the crew's week has Ask the coach about the crew", screen.includes("Ask about your crew")
        && (await page.textContent("#screen [data-coach]")).trim() === "Ask the coach"
        && (await page.textContent("#screen .ask-coach .ask-open")).trim() === "Open in Claude", screen.slice(0, 400));
      await page.click("#screen [data-coach]");
      await page.waitForTimeout(900);
      check("it opens Coach with the week's question", (await page.inputValue("#chat-input")) === CREW_WEEK_Q, await page.inputValue("#chat-input"));
      await page.click("#chat-send");
      await page.waitForTimeout(800);
      const sent = seen.sends[0] || {};
      check("sent from the crew with the week as context", sent.source === "ask" && sent.where === "crew"
        && sent.context && sent.context.week === "2026-11-30", JSON.stringify(sent));
      check("no page threw an error", !errors.length, errors);
      await ctx.close();
    }

    console.log("pilot off");
    {
      // The server sends no coach without the pilot; even if an answer had one, the app shows Ask Claude.
      const { ctx, page, seen, errors } = await open(browser, { chat: false, hash: `/run/${RUN.activity_id}`, answers: { [`run/${RUN.activity_id}`]: RUN } });
      const tabs = await page.$$eval("#tabs a", (as) => as.map((a) => a.textContent.trim()));
      check("four tabs, nothing about Coach or Chat", tabs.join(",") === "Today,Plan,Progress,You", tabs);
      const screen = await page.textContent("#screen");
      check("the run still says Ask Claude about it, as a link", screen.includes("Ask Claude about it") && !screen.includes("Coach")
        && !(await page.$("[data-coach]")) && !(await page.$(".ask-open")), screen.slice(-200));
      await page.click("text=Ask Claude about it");
      await page.waitForTimeout(400);
      check("and it opens the Ask sheet as before", !!(await page.$(".sheet #ask-mine")));
      check("nothing was counted as the coach", !seen.events.some((e) => e.name === "ask_coach_clicked"));
      await ctx.close();
      const q = await open(browser, { chat: false, hash: "/plan", answers: { plan: { ...PLAN_EMPTY_OLD, coach: undefined } } });
      const card = await q.page.locator(".b-entry", { hasText: "Or talk it through" }).textContent();
      check("no plan: ChatGPT asks the same questions, and Build a plan with ChatGPT", card.includes("ChatGPT asks the same questions")
        && card.includes("Build a plan with ChatGPT") && !card.includes("Coach"), card);
      const gpOff = await open(browser, { chat: false, hash: "/today", answers: { today: { ...TODAY_EMPTY, coach: undefined } } });
      const gp = await gpOff.page.textContent(".gp");
      check("Get your plan still offers Build it with Claude or ChatGPT, with no Coach", gp.includes("Build it with Claude or ChatGPT")
        && gp.includes("No AI chat needed.") && !gp.includes("Coach") && !(await gpOff.page.$(".gp-open")), gp);
      await gpOff.page.click('.gp-opt[data-plan-option="chat"]');
      await gpOff.page.waitForTimeout(600);
      check("and it opens the three steps", gpOff.page.url().includes("#/plan-chat?from=today"), gpOff.page.url());
      await gpOff.ctx.close();
      const desk = await open(browser, { chat: false, device: "Desktop Chrome", hash: "/plan", answers: { plan: PLAN_EMPTY } });
      const bar = await desk.page.textContent("#topbar");
      check("on a computer the top bar still says Ask Claude, no Coach", bar.includes("Ask Claude") && !bar.includes("Coach"), bar);
      check("no page threw an error", !errors.length && !q.errors.length && !desk.errors.length, [...errors, ...q.errors, ...desk.errors]);
      await q.ctx.close();
      await desk.ctx.close();
      // The crew, as before: Start a crew with Claude, Ask Claude to join with it, and no Ask on the week.
      const none = await open(browser, { chat: false, hash: "/crew", answers: { crew: { none: true, assistant: "Claude", ask: CREW_ASK } } });
      const noneText = await none.page.textContent("#screen");
      check("no crew: Start a crew with Claude and Ask Claude to join with it, no Coach",
        noneText.includes("Start a crew with Claude") && noneText.includes("Ask Claude to join with it")
        && !noneText.includes("Coach") && !(await none.page.$("#screen [data-coach]")) && !(await none.page.$(".ask-open")), noneText.slice(0, 400));
      await none.ctx.close();
      const { coach: _c, ...weekOff } = CREW_WEEK_COACH;
      const wk = await open(browser, { chat: false, hash: "/crew", answers: { crew: weekOff } });
      const wkText = await wk.page.textContent("#screen");
      check("the crew's week is as it was: no Ask, no Coach", wkText.includes("Who runs when") && !wkText.includes("Ask about your crew")
        && !wkText.includes("Coach") && !(await wk.page.$("#screen [data-coach]")), wkText.slice(0, 300));
      // Even an answer with the crew's coach questions shows nothing new without the pilot.
      const leak = await open(browser, { chat: false, hash: "/crew", answers: { crew: CREW_NONE_COACH } });
      check("and a stray coach in an answer changes nothing without the pilot", !(await leak.page.$("#screen [data-coach]"))
        && (await leak.page.textContent("#screen")).includes("Ask Claude to join with it"));
      check("no crew page threw an error", !none.errors.length && !wk.errors.length && !leak.errors.length,
        [...none.errors, ...wk.errors, ...leak.errors]);
      await wk.ctx.close();
      await leak.ctx.close();
    }
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
