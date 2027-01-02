// The PWA's What the coach knows, and the Coach's way to it (Dec 22), in a real browser against a mocked API: lines
// added and edited on You as well as forgotten, a refusal in the server's words, the Coach's replies and settled notes
// linking to the list, Save on a note's card, and the day over each day's messages.
// Run: node tests/app_coach_notes_test.js  (needs playwright and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const SHOTS = process.env.SHOTS;
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + JSON.stringify(detail).slice(0, 400) : ""}`);
  if (!ok) failed += 1;
}
const NOW = Math.floor(Date.now() / 1000), DAY = 86400;
const YOU = { name: "Alex", initial: "A", assistant: "Claude", watch: { name: "Forerunner 265", synced: "Synced 5 min ago", line: "Daash reads your runs from it." },
  sections: [{ id: "connections", title: "Connections", rows: [] }, { id: "training", title: "Training", rows: [{ l: "What the coach knows", sub: "Your plan and what you've told it", href: "#/you/coach", word: "coach" }] }],
  groups: [{ title: "Account", rows: [{ l: "Sign out", action: "signout" }] }] };

(async () => {
  const browser = await chromium.launch();
  for (const scheme of ["dark", "light"]) {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block", colorScheme: scheme });
    await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
    let lines = [{ id: 1, text: "Spring half in 1:45", kind: "goal" }, { id: 9, text: "Right knee gets sore on long descents", kind: null, updated_at: NOW - 40 * DAY, check: true }];
    let plan = { rows: [{ key: "goal", label: "Goal", text: "Spring Half, Sun 28 Mar, target 1:45" }, { key: "days", label: "Running days", text: "Tue, Thu and Sun" }], failed: false };
    const posts = [];
    const thread = [
      { id: 1, role: "user", text: "Which run is today?", status: "sent", at: NOW - 4 * DAY },
      { id: 2, role: "assistant", text: "Today there is one session, the 6 km easy run.", status: "done", at: NOW - 4 * DAY },
      { id: 3, role: "user", text: "Where can I see my notes?", status: "sent", at: NOW - 60 },
      { id: 4, role: "assistant", text: 'They are on You, under "What the coach knows". You can edit them there.', status: "done", at: NOW - 50 },
      { id: 5, role: "action", tool: "update_coach_notes", text: "Save to what the coach knows: “Mornings only”", status: "pending", at: NOW - 40 },
    ];
    await ctx.route("**/*", (r) => {
      const u = new URL(r.request().url()), method = r.request().method();
      if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
      const body = r.request().postData() && u.pathname.includes("/chat") ? JSON.parse(r.request().postData()) : null;
      if (u.pathname === "/app/api/features") return r.fulfill({ json: { chat: true } });
      if (u.pathname === "/app/api/chat") return r.fulfill({ json: { messages: thread, starters: [] } });
      if (u.pathname === "/app/api/chat/action") return r.fulfill({ json: { id: 5, status: "done", message: "Done, and I checked it.", verified: "yes" } });
      if (u.pathname === "/app/api/chat/memory/plan") return plan ? r.fulfill({ json: plan }) : r.fulfill({ status: 500, json: { error: "x" } });
      if (u.pathname.startsWith("/app/api/chat/memory")) {
        const id = u.pathname.split("/")[5];
        if (method === "POST") {
          posts.push([id, body]);
          if (lines.some((l) => String(l.id) !== id && l.text.toLowerCase() === body.text.toLowerCase())) return r.fulfill({ status: 409, json: { error: "That line is already kept.", code: "duplicate", lines } });
          if (id === "add") lines = [...lines, { id: 50, text: body.text, kind: body.kind || null }];
          else lines = lines.map((l) => (String(l.id) === id ? { ...l, text: body.text, kind: body.kind || l.kind, updated_at: NOW, check: undefined } : l));
        }
        if (method === "DELETE") lines = lines.filter((l) => String(l.id) !== id);
        return r.fulfill({ json: { ok: true, lines, max_lines: 12, max_chars: 140 } });
      }
      if (u.pathname === "/app/api/you") return r.fulfill({ json: YOU });
      if (u.pathname === "/app/api/event") return r.fulfill({ json: { ok: true } });
      if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
      const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
      if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
      return r.fulfill({ status: 404, body: "" });
    });
    const page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const shot = async (name) => { if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${name}-${scheme}.png`) }); };
    await page.goto("http://localhost/app/#/plan");
    await page.waitForSelector("#tabs a[href='#/chat']", { timeout: 15000 });
    await page.click("#tabs a[href='#/chat']");
    await page.waitForSelector(".chat-day");

    console.log(`the Coach (${scheme})`);
    const days = await page.$$eval(".chat-day", (d) => d.map((x) => x.textContent));
    check("each day's messages open with their day, today's with Today", days.length === 2 && /^\w{3} \d+ \w{3}$/.test(days[0]) && days[1] === "Today", days);
    check("a note's card says Save, and that Garmin isn't touched", (await page.textContent('[data-act="confirm"]')) === "Save"
      && /Nothing changes on Garmin\./.test(await page.textContent(".chat-action")));
    await shot("coach");
    await page.click('[data-act="confirm"]');
    await page.waitForSelector('.chat-action[data-status="done"]');
    check("saved, its card links to the list", (await page.getAttribute(".chat-action .chat-link", "href")) === "#/you/coach");
    await page.click(".msg.ai .chat-link");
    await page.waitForSelector("#you-knows [data-edit]");
    await page.waitForTimeout(200);
    check("the reply's link opens the list's own page, with the way back to You", await page.evaluate(() => { const b = document.getElementById("you-knows").getBoundingClientRect(); return b.top >= -1 && b.top < innerHeight && location.hash === "#/you/coach"; })
      && (await page.getAttribute("#screen .back", "href")) === "#/you");
    await shot("you-knows");

    console.log(`the list on You (${scheme})`);
    const planText = await page.textContent("#you-knows-plan");
    check("From your plan: the goal and the running days, changed in Plan", /Goal\s*Spring Half, Sun 28 Mar, target 1:45/.test(planText) && /Running days\s*Tue, Thu and Sun/.test(planText)
      && (await page.getAttribute("#you-knows-plan a", "href")) === "#/plan" && !(await page.$("#you-knows-plan button")), planText);
    check("an old injury line says when it was saved and asks if it still holds", /Saved \d+ \w+( \d{4})?\. Still the case\?/.test(await page.textContent("#you-knows-told")));
    await page.click('[data-keep="9"]');
    await page.waitForSelector("[data-keep]", { state: "detached" });
    check("Yes, keep it saves the same words again, and stops asking", JSON.stringify(posts.at(-1)) === JSON.stringify(["9", { text: "Right knee gets sore on long descents" }])
      && !/Still the case/.test(await page.textContent("#you-knows-told")), posts.at(-1));
    await page.click('[data-edit="9"]');
    check("goal and tone aren't offered", (await page.$$eval("[data-knows-kind]", (b) => b.map((x) => x.dataset.knowsKind).join())) === "days,injury,preferences,travel,note");
    check("Edit opens with the line's words, and no kind picked when it has none", (await page.inputValue("#knows-text")).startsWith("Right knee")
      && (await page.$$('[data-knows-kind][aria-pressed="true"]')).length === 0);
    await page.fill("#knows-text", "");
    check("nothing typed, nothing to save", await page.isDisabled("#knows-save"));
    await page.fill("#knows-text", "spring half in 1:45");
    await page.click("#knows-save");
    await page.waitForFunction(() => document.getElementById("knows-msg").textContent);
    check("a refusal stays in the sheet, in the server's words", (await page.textContent("#knows-msg")) === "That line is already kept.");
    check("each kind's words fit its button", await page.$$eval("[data-knows-kind]", (b) => b.every((x) => x.scrollWidth <= x.clientWidth)));
    await page.fill("#knows-text", "Right knee: fine since October");
    await page.click('[data-knows-kind="injury"]');
    await shot("edit");
    await page.click("#knows-save");
    await page.waitForSelector("#knows-text", { state: "detached" });
    check("saved over the same line, with the kind picked", JSON.stringify(posts.at(-1)) === JSON.stringify(["9", { text: "Right knee: fine since October", kind: "injury" }]), posts);
    check("and drawn", /Injuries you mentioned\s*Right knee: fine since October/.test(await page.textContent("#you-knows")));
    await page.click("[data-knows-add]");
    await page.fill("#knows-text", "Long run on Sunday");
    await page.click('[data-knows-kind="days"]');
    await page.click("#knows-save");
    await page.waitForSelector('[data-edit="50"]');
    check("a line added by hand", JSON.stringify(posts.at(-1)) === JSON.stringify(["add", { text: "Long run on Sunday", kind: "days" }]), posts.at(-1));
    await page.click('[data-forget="50"]');
    await page.waitForSelector('[data-edit="50"]', { state: "detached" });
    check("Forget still forgets", lines.length === 2);
    for (const id of ["1", "9"]) { await page.click(`[data-forget="${id}"]`); await page.waitForSelector(`[data-edit="${id}"]`, { state: "detached" }); }
    await shot("empty");
    await page.click('[data-example="0"]');
    check("an empty list offers examples, and one opens the sheet with its words, nothing kept yet", (await page.inputValue("#knows-text")) === "I can't run on Fridays"
      && (await page.getAttribute('[data-knows-kind="days"]', "aria-pressed")) === "true" && lines.length === 0);
    await page.click(".sheet [data-close]");
    for (const [answer, words] of [[{ rows: [], failed: false }, /No plan yet/], [null, /Couldn't read your plan just now/]]) {
      plan = answer;
      await page.evaluate(() => { location.hash = "#/plan"; }); await page.waitForTimeout(100);
      await page.evaluate(() => { location.hash = "#/you?at=knows"; });
      if (words.source.startsWith("No plan")) check("an older link to the list lands on its page", await page.waitForFunction(() => location.hash === "#/you/coach", null, { timeout: 5000 }).then(() => true, () => false));
      const said = await page.waitForFunction((w) => new RegExp(w).test(document.getElementById("you-knows-plan")?.textContent || ""), words.source, { timeout: 5000 }).then(() => true, () => false);
      check(`the plan section says so: ${words.source}`, said);
    }
    check("the page is no wider than the phone", await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }
  await browser.close();
  console.log(failed ? `\n${failed} check(s) failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
