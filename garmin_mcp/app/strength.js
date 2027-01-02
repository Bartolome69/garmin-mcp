// Strength workouts in the web app: the logger, a saved workout, an exercise's history, and what Today, Plan and You show
// of them. The rules (what a tick does, the rest, the numbers, what is sent) are the native app's own, in strength-core.js,
// which is made from its files; this file draws them and keeps the log in the browser. app.js loads both once the first
// screen is up and calls start() with what it shares.
//
// A tick is drawn and written at once, in this browser. Saved workouts are also kept with the account (sync), so both apps
// have them; the one in progress stays where it was started, and so do the settings.

let C, H;                      // the shared rules, and app.js's own helpers
let esc, $;

const KEY = { active: "daash.strength.active", saved: "daash.strength.saved", settings: "daash.strength.settings", sync: "daash.strength.sync" };
const FEELS = ["easy", "right", "hard"];
const S = { active: null, saved: [], settings: null, sync: null };
let unsaved = false;           // the last write didn't take: the workout is only in memory
let cutOff = false;            // the last sync didn't reach Daash

const here = () => (H.desktop() ? "on this computer" : "on this phone");
const unit = () => C.weightUnitFor(H.miles() ? "mi" : "km");
const offline = () => !navigator.onLine || cutOff;
const planId = (sid) => `g${sid}`;     // the native app's id for a planned session, so one started here is done there too

// -- kept in the browser ------------------------------------------------------------------------------------------------

const newestFirst = (a, b) => b.date.localeCompare(a.date) || b.startedAt - a.startedAt;
const defaults = () => ({ defaultRest: C.DEFAULT_REST, step: C.DEFAULT_STEP, alert: "vibrate", keepAwake: true });
function read(key) { try { return JSON.parse(H.store.get(key) || "null"); } catch { return null; } }

function load() {
  const kept = read(KEY.active);
  S.saved = (Array.isArray(read(KEY.saved)) ? read(KEY.saved) : []).sort(newestFirst);
  S.settings = { ...defaults(), ...read(KEY.settings) };
  S.sync = C.adopt({ ...C.newSync(), ...read(KEY.sync) }, S.saved);
  S.active = kept ? kept.workout : null;
  return kept ? kept.seen : null;
}
function putActive(w) {
  S.active = w;
  if (!w) { H.store.drop(KEY.active); unsaved = false; return; }
  unsaved = !H.keep(KEY.active, JSON.stringify({ workout: w, seen: Date.now() }));
}
function putSaved(list) {
  S.saved = [...list].sort(newestFirst);
  unsaved = !H.keep(KEY.saved, JSON.stringify(S.saved));
}
// Never ahead of the workouts themselves: one that wasn't written here is asked for again next time.
function putSync(s) { S.sync = s; if (!unsaved) H.store.set(KEY.sync, JSON.stringify(s)); }
const marked = (id) => putSync(C.markChanged(S.sync, id, Date.now()));

function change(f) {
  if (!S.active) return;
  const next = f(S.active);
  if (next === S.active) return;
  putActive(next);
  paint();
}

// -- the account --------------------------------------------------------------------------------------------------------

const AGAIN_MS = [30000, 60000, 300000];
let asked = false;             // this sign-in's own first sync has been started
let going = null, more = false, account = 0, tries = 0, timer = null;

function syncNow() {
  if (!H.signedIn()) return Promise.resolve();
  if (going) { more = true; return going; }
  clearTimeout(timer);
  const mine = account;
  const round = async () => {
    try {
      let again = true, touched = false;
      for (let i = 0; again && i < 200; i += 1) {
        more = false;
        const sent = C.requestFor(S.sync, S.saved);
        const reply = await H.api(C.SYNC_PATH.replace("/app/api/", ""), { method: "POST", body: JSON.stringify(sent), read: true });
        if (mine !== account) return;
        const done = C.applyReply(S.sync, S.saved, sent, reply);
        // Someone else signed in here: the other runner's workout goes with the rest of theirs.
        if (reply.other && S.active) { putActive(null); touched = true; }
        if (done.put.length || done.drop.length) {
          const gone = new Set([...done.drop, ...done.put.map((w) => w.id)]);
          putSaved([...S.saved.filter((w) => !gone.has(w.id)), ...done.put]);
          touched = true;
        }
        putSync(done.state);
        again = done.again || more;
      }
      tries = 0;
      const was = cutOff;
      cutOff = false;
      if (touched || was) paint(true);
    } catch (e) {
      if (mine !== account || e instanceof H.SignedOut) return;
      // An answer that says no won't change by asking again; no answer, or a server in trouble, might.
      if (e.status && e.status < 500 && e.status !== 429) return;
      const was = cutOff;
      cutOff = true;
      if (!was) paint(true);
      if (!C.pendingCount(S.sync)) return;
      timer = setTimeout(syncNow, AGAIN_MS[Math.min(tries, AGAIN_MS.length - 1)]);
      tries += 1;
    }
  };
  // Signing out lets go of this one, and whoever signs in next starts their own.
  const mineGoing = round().finally(() => { if (going === mineGoing) going = null; });
  going = mineGoing;
  return going;
}

// -- what can be done ---------------------------------------------------------------------------------------------------

function begin(p) {
  if (S.active) change((w) => C.run(w, Date.now()));
  else putActive(C.startWorkout(p, { now: Date.now(), date: H.today(), defaultRest: S.settings.defaultRest, last: (m) => C.lastOf(S.saved, m) }));
  location.hash = "#/strength";
  ticking();
}
/** The workout to add a watch recording's sets to; the one in progress first, when there is one. */
function beginAdding() {
  if (S.active) { begin(null); return; }
  putActive(C.addingTo(recorded, S.saved, { today: H.today(), defaultRest: S.settings.defaultRest }));
  location.hash = "#/strength";
  ticking();
}
const beginEmpty = () => begin({ title: C.NEW_TITLE, sessionId: null, exercises: [] });

function save(feel) {
  const w = C.finish(S.active, Date.now(), feel);
  putSaved([w, ...S.saved]);
  // Kept first, then let go of: a browser that refused it still has the one in progress.
  if (unsaved) { putActive(S.active); S.saved = S.saved.filter((x) => x.id !== w.id); unsaved = true; return null; }
  putActive(null);
  marked(w.id);
  syncNow();
  return w.id;
}
function update(w) { putSaved(S.saved.map((x) => (x.id === w.id ? w : x))); marked(w.id); syncNow(); }
function remove(id) { putSaved(S.saved.filter((x) => x.id !== id)); marked(id); syncNow(); }
function setSettings(c) { S.settings = { ...S.settings, ...c }; H.store.set(KEY.settings, JSON.stringify(S.settings)); }

// -- drawing ------------------------------------------------------------------------------------------------------------

const svg = (body, size = 18) => H.svg(body, size);
const I = {
  down: (s) => svg('<path d="m6 9 6 6 6-6"/>', s || 22), up: (s) => svg('<path d="m18 15-6-6-6 6"/>', s || 20),
  more: () => svg('<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>', 22),
  close: () => svg('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>', 18), add: (s) => svg('<path d="M5 12h14"/><path d="M12 5v14"/>', s || 18),
  minus: () => svg('<path d="M5 12h14"/>'), swap: () => svg('<path d="M8 3 4 7l4 4"/><path d="M4 7h16"/><path d="m16 21 4-4-4-4"/><path d="M20 17H4"/>'),
  list: () => svg('<path d="M8 6h13"/><path d="M8 12h13"/><path d="M8 18h13"/><path d="M3 6h.01"/><path d="M3 12h.01"/><path d="M3 18h.01"/>'),
  timer: () => svg('<path d="M10 2h4"/><path d="m12 14 3-3"/><circle cx="12" cy="14" r="8"/>'),
  note: () => svg('<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v5h5"/><path d="M8 13h8"/><path d="M8 17h5"/>'),
  trash: () => svg('<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M10 11v6"/><path d="M14 11v6"/>'),
  search: () => svg('<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>'), back: () => svg('<path d="M21 5H9l-7 7 7 7h12a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1Z"/><path d="m18 9-6 6"/><path d="m12 9 6 6"/>', 22),
  off: (s) => svg('<path d="m2 2 20 20"/><path d="M5.8 5.8A7 7 0 0 0 9 19h8.5a4.5 4.5 0 0 0 1.3-.2"/><path d="M21.5 16.5A4.5 4.5 0 0 0 17.5 10h-1.8A7 7 0 0 0 10 5.1"/>', s || 18),
  bell: () => svg('<path d="M6.5 6.5v11"/><path d="M17.5 6.5v11"/><path d="M3 9.5v5"/><path d="M21 9.5v5"/><path d="M6.5 12h11"/>'),
  warn: () => svg('<path d="m21.7 18-8-14a2 2 0 0 0-3.4 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/>'),
kit: () => svg('<path d="M6 7v10"/><path d="M18 7v10"/><path d="M3 9.5v5"/><path d="M21 9.5v5"/><path d="M6 12h12"/>'),
  tick: (s) => svg('<path d="M20 6 9 17l-5-5"/>', s || 16),
};
const go = (size = 16) => H.ICON.right(size, "var(--muted)");
const exName = (m) => `${esc(m.name)}${m.equipment ? ` <span class="st-kit">(${esc(m.equipment)})</span>` : ""}`;
const typeTag = `<span class="type-label c-strength">Strength</span>`;
const figures = (items) => `<div class="st-figs">${items.map((x) => `<div><span class="meta">${esc(x.label)}</span><span class="st-fig">${esc(x.value)}</span></div>`).join("")}</div>`;
/** A row in a card that opens something. */
const openRow = ({ icon = "", title, html, sub, value, attrs, tone = "" }) => `<button type="button" class="st-row ${tone}" ${attrs}>${icon}<span class="grow"><span class="${sub ? "strong" : "st-row-t"}">${html || esc(title)}</span>${sub ? `<span class="st-sub">${esc(sub)}</span>` : ""}</span>${value ? `<span class="st-row-v">${esc(value)}</span>` : ""}${tone ? "" : go()}</button>`;
const banner = (icon, text) => `<div class="st-banner">${icon}<span>${esc(text)}</span></div>`;

/** Redraws in place, so the scroll, the focus and what a screen reader is on stay where they are. */
function morph(el, html) {
  const t = document.createElement("template");
  t.innerHTML = html;
  kids(el, t.content);
}
const keyOf = (n) => (n.nodeType === 1 ? n.getAttribute("data-k") : null);
function kids(to, from) {
  const next = [...from.childNodes];
  next.forEach((n, i) => {
    const o = to.childNodes[i];
    if (!o) { to.appendChild(n); return; }
    if (o.nodeType !== n.nodeType || o.nodeName !== n.nodeName || keyOf(o) !== keyOf(n)) { to.replaceChild(n, o); return; }
    if (n.nodeType !== 1) { if (o.data !== n.data) o.data = n.data; return; }
    for (const a of [...o.attributes]) if (!n.hasAttribute(a.name)) o.removeAttribute(a.name);
    for (const a of [...n.attributes]) if (o.getAttribute(a.name) !== a.value) o.setAttribute(a.name, a.value);
    kids(o, n);
  });
  while (to.childNodes.length > next.length) to.lastChild.remove();
}

// -- the workout in progress --------------------------------------------------------------------------------------------

const clockLine = (w) => `${C.mmss(C.elapsed(w, Date.now()))} · ${C.doneCount(w)} of ${C.allSets(w).length} sets`;

function setRow(e, s, i, last, current) {
  const u = unit(), done = C.isDone(s), now = current === s.id, name = C.setName(e, i), count = C.amountText(e, s.amount), prev = C.previousText(e, last && last.sets[i], u);
  const at = `data-e="${e.id}" data-s="${s.id}"`;
  const weight = e.load === "body" ? `<button type="button" class="st-bw" data-st="kit" ${at} aria-label="${esc(`${name}, bodyweight. Change the equipment`)}">BW</button>`
    : `<button type="button" class="st-val" data-st="edit" data-f="weight" ${at} aria-label="${esc(`${name}, weight, ${C.loadText(e, s.kg, u) || "not set"}`)}">${s.kg == null ? "–" : esc(C.weightText(s.kg, u))}</button>`;
  // An exercise's only set stays: Remove exercise takes the lot.
  const more = e.sets.length > 1;
  return `<div class="st-swipe" data-k="${s.id}" id="set-${s.id}" ${more ? at : ""} ${swiped === s.id ? `style="--x: ${SWIPE_OPEN}px;"` : ""}><div class="st-set ${done ? "done" : now ? "now" : ""}">
    <span class="st-n">${i + 1}</span><span class="st-prev">${prev === "—" ? `<span aria-hidden="true">—</span><span class="sr-only">No previous set</span>` : `<span class="sr-only">Previous, </span>${esc(prev)}`}</span>
    ${weight}<button type="button" class="st-val" data-st="edit" data-f="amount" ${at} aria-label="${esc(`${name}, ${e.measure === "time" ? "time" : "reps"}, ${count}`)}">${esc(count)}</button>
    <button type="button" class="st-tick" role="checkbox" aria-checked="${done}" data-st="tick" ${at} aria-label="${esc(`${name}, ${C.setText(e, s, u)}`)}"><span>${I.tick()}</span></button></div>
    ${more ? `<button type="button" class="pill red st-del" data-st="del-set" ${at} aria-label="Delete ${esc(name)}"><span>Delete</span></button>` : ""}</div>`;
}

function exerciseCard(w, e, current) {
  const u = unit(), last = C.lastOf(S.saved, e), heads = C.columnHeads(e, u), pair = C.supersetWords(w, e);
  const fresh = e.added && !e.sets.some(C.isDone);
  return `<section class="card st-ex ${fresh ? "fresh" : ""}" data-k="${e.id}" id="ex-${e.id}" aria-labelledby="exn-${e.id}">
    <div class="st-ex-head"><h2 class="st-ex-name" id="exn-${e.id}">${exName(e)}</h2>
      <button type="button" class="st-icon" data-st="ex-menu" data-e="${e.id}" aria-label="${esc(e.name)} options">${I.more()}</button></div>
    <div class="st-meta">${C.metaParts(w, e, u).map((p) => `<span>${esc(p)}</span>`).join("")}</div>
    <div class="st-notes">${pair ? `<p class="st-pair">${esc(pair)}</p>` : ""}${e.note ? `<p class="st-note">${esc(e.note)}</p>` : ""}</div>
    <div class="st-set st-heads" aria-hidden="true"><span>Set</span><span>Previous</span><span>${esc(heads.weight)}</span><span class="${e.perSide ? "wide" : ""}">${esc(heads.amount)}</span><span></span></div>
    <div class="st-sets">${e.sets.map((s, i) => setRow(e, s, i, last, current)).join("")}</div>
    <button type="button" class="st-add" data-st="add-set" data-e="${e.id}" aria-label="Add a set of ${esc(e.name)}">${I.add()}Add set</button></section>`;
}

function restBar(w) {
  const left = C.restLeft(w, Date.now());
  if (left == null) return "";
  const next = C.currentSet(w), what = next ? `${next.exercise.name}, set ${next.index + 1}` : null;
  if (left <= 0) {
    return `<div class="st-rest over" data-k="over"><span class="st-dot-ok">${I.tick(14)}</span><span class="grow"><span class="strong">Rest done</span>${what ? `<span class="st-sub">Next: ${esc(what)}</span>` : ""}</span>
      <button type="button" class="st-text" data-st="rest-end" aria-label="Close rest">Close</button></div>`;
  }
  return `<div class="st-rest" data-k="rest"><i class="st-rest-line" id="st-rest-line" style="width:${Math.min(100, left / Math.max(1, w.rest.total) * 100)}%"></i>
    <span class="st-rest-t" role="timer"><span class="mono-label">REST</span><span class="st-rest-n" id="st-rest-n">${C.mmss(left)}</span></span>
    <button type="button" class="pill" data-st="rest-less" aria-label="${C.REST_STEP} seconds less rest">−${C.REST_STEP} s</button>
    <button type="button" class="pill" data-st="rest-more" aria-label="${C.REST_STEP} seconds more rest">+${C.REST_STEP} s</button>
    <button type="button" class="pill light" data-st="rest-end" aria-label="Skip rest">Skip</button></div>`;
}

function activeHtml(w) {
  const at = C.currentSet(w), current = at && at.set.id;
  const notes = [w.past && w.exercises.length ? banner("", C.ADDING_NOTE) : "", offline() ? banner(I.off(), `Offline. Sets save ${here()} and sync when you’re back online.`) : "",
    unsaved ? banner(I.warn(), "This browser isn’t saving your sets. Free up some space and keep this page open.") : "",
    !w.past && !S.saved.length && w.exercises.length ? banner("", w.sessionId ? "First workout. Sets and reps come from your plan. Add the weight you lift and it’s here next time." : "First workout. Add the weight you lift and it’s here next time.") : ""];
  return `<header class="st-bar"><div class="st-in"><button type="button" class="st-icon" data-st="minimise" aria-label="Minimise workout">${I.down()}</button>
      <div class="grow" style="gap:0"><h1 class="st-title">${esc(w.title)}</h1><span class="st-clock" id="st-clock">${esc(clockLine(w))}</span></div>
      <button type="button" class="st-icon" data-st="menu" aria-label="Workout options">${I.more()}</button>
      <button type="button" class="pill" data-st="finish">Finish</button></div></header>
    <div class="st-scroll" id="st-scroll"><div class="st-in st-list">
      <div class="stack" data-k="notes">${notes.join("")}</div>
      <div class="st-none">${w.exercises.length ? "" : `<h2 class="section-title" style="font-size:20px">No exercises yet</h2><p class="meta" style="font-size:15px">${w.past ? "Your watch has the time. Add the first one here." : "Add the first one, then tick each set as you do it."}</p>`}</div>
      <div class="st-exs">${w.exercises.map((e) => exerciseCard(w, e, current)).join("")}</div>
      <button type="button" class="pill" data-st="add">${I.add()}Add exercise</button></div></div>
    <div class="st-dock" id="st-dock"><div class="st-in">${restBar(w)}</div></div>`;
}

let placed = false, known = null, leftAt = null;
/**
 * Where the list is, is the runner's: ticking a set or a rest ending never moves it. Only opening it part way through does,
 * to the set to do next, and adding an exercise, to that.
 */
function keepInView(w) {
  const box = $("st-scroll"), at = C.currentSet(w), added = known && w.exercises.find((e) => e.added && !known.has(e.id));
  const top = (el) => el.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop;
  const first = !placed;
  if (first && leftAt != null) { box.scrollTop = leftAt; leftAt = null; if (!added) { placed = true; known = new Set(w.exercises.map((e) => e.id)); return; } }
  known = new Set(w.exercises.map((e) => e.id));
  placed = true;
  if (added) { box.scrollTo({ top: Math.max(0, top($(`ex-${added.id}`)) - 12), behavior: first || matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); return; }
  if (!first || !at) return;
  const row = $(`set-${at.set.id}`), under = top(row) + row.offsetHeight + 12 - box.clientHeight + (w.rest ? $("st-dock").offsetHeight : 0);
  if (under > box.scrollTop) box.scrollTop = under;
}

// -- swipe a set away ------------------------------------------------------------------------------------------------------

const SWIPE_OPEN = 88;          // how far a set opens to show Delete
let swiped = null;             // the set that is open
/** A set follows the finger to the left: a short swipe leaves Delete showing, one past half its width takes the set out. */
document.addEventListener("pointerdown", (ev) => {
  if (!ev.isPrimary || ev.button || !ev.target.closest) return;
  const row = ev.target.closest(".st-swipe");
  if (swiped && !ev.target.closest(".st-del")) {
    const was = $(`set-${swiped}`), same = was === row;
    swiped = null;
    if (was) was.style.removeProperty("--x");
    // A touch on the open set only closes it.
    if (same) { noClick(); return; }
  }
  if (!row || !row.dataset.s || ev.target.closest(".st-del")) return;
  const { e, s } = row.dataset;
  let on = false, x = 0;
  const move = (m) => {
    if (m.pointerId !== ev.pointerId) return;
    const dx = ev.clientX - m.clientX, dy = Math.abs(m.clientY - ev.clientY);
    if (!on) {
      if (dy > 10 && dy > Math.abs(dx)) { end(m); return; }
      if (dx < 10 || dx < dy * 1.5) return;
      on = true;
      row.setPointerCapture(ev.pointerId);
      row.classList.add("moving");
    }
    x = Math.max(0, Math.min(row.offsetWidth, dx));
    row.style.setProperty("--x", `${x}px`);
  };
  const end = (m) => {
    if (m.pointerId !== ev.pointerId) return;
    ["pointermove", "pointerup", "pointercancel"].forEach((n) => row.removeEventListener(n, n === "pointermove" ? move : end));
    if (!on) return;
    noClick();
    row.classList.remove("moving");
    if (m.type === "pointerup" && x > row.offsetWidth / 2) { act["del-set"]({ e, s }); return; }
    swiped = m.type === "pointerup" && x > SWIPE_OPEN / 2 ? s : null;
    if (swiped) row.style.setProperty("--x", `${SWIPE_OPEN}px`); else row.style.removeProperty("--x");
  };
  row.addEventListener("pointermove", move);
  row.addEventListener("pointerup", end);
  row.addEventListener("pointercancel", end);
});
/** The click a finger's lifting makes is part of the swipe, not a press. */
function noClick() {
  const stop = (ev) => { ev.preventDefault(); ev.stopPropagation(); };
  document.addEventListener("click", stop, { capture: true, once: true });
  document.addEventListener("pointerup", () => setTimeout(() => document.removeEventListener("click", stop, { capture: true }), 50), { once: true });
  setTimeout(() => document.removeEventListener("click", stop, { capture: true }), 600);
}

// -- after it: finish -----------------------------------------------------------------------------------------------------

let feel = null;
const feels = (value, act) => `<div class="st-feels" role="radiogroup" aria-label="How did it feel?">${FEELS.map((f) => `<button type="button" class="pill ${f === value ? "light" : ""}" role="radio" aria-checked="${f === value}" data-st="${act}" data-f="${f}">${C.FEEL_WORDS[f]}</button>`).join("")}</div>`;
const backTo = (href, label) => `<a class="back" href="${esc(href)}">${H.ICON.left()}${esc(label)}</a>`;

function finishHtml(w) {
  return `<div class="st-scroll" id="st-scroll"><div class="st-in st-page">
      <button type="button" class="back" data-st="to-workout">${H.ICON.left()}Workout</button>
      <header class="stack-tight"><span class="kicker">Strength · ${esc(C.dayDate(w.date))}</span><h1 class="title-xl">${esc(w.title)}</h1></header>
      <div class="card st-card" id="st-finish-figs">${figures(C.workoutFigures(w, C.elapsed(w, Date.now())))}</div>
      <div class="card st-card"><div class="section-head"><h2 class="section-title">How did it feel?</h2><span class="meta">Optional</span></div>${feels(feel, "feel")}</div>
      <p class="st-note" style="padding:0 4px">${w.sessionId ? "Saving marks this strength session as done in your plan." : "Saving adds it to your workouts and exercise history."}</p>
      <div>${unsaved ? banner(I.warn(), "This browser couldn’t save the workout. Free up some space, then try again.") : ""}</div></div></div>
    <div class="st-foot"><div class="st-in"><button type="button" class="pill red tall" data-st="save">Save workout</button>
      <button type="button" class="st-text" data-st="to-workout">Back to workout</button></div></div>`;
}

// -- adding or swapping an exercise -------------------------------------------------------------------------------------

let query = "", picks = [];
function pickRow(m, sub, verb, p) {
  picks.push(p);
  return `<button type="button" class="st-row" data-st="pick" data-n="${picks.length - 1}" aria-label="${esc(`${verb} ${m.name}${m.equipment ? `, ${m.equipment}` : ""}. ${sub}`)}"><span class="grow"><span class="strong">${exName(m)}</span><span class="st-sub">${esc(sub)}</span></span><span class="st-plus">${I.add(16)}</span></button>`;
}
function pickList(verb) {
  picks = [];
  const typed = query.trim(), all = C.exercisesDone(S.saved), done = all.filter((x) => !typed || C.matches(typed, x.movement));
  const recent = typed ? done : done.slice(0, 5), shown = new Set(recent.map((x) => x.key)), had = new Set(all.map((x) => x.key));
  const staples = C.STAPLES.filter((s) => !shown.has(C.movementKey(s)) && (typed ? C.matches(typed, s) : !had.has(C.movementKey(s)))).slice(0, typed ? undefined : C.SHOWN_STAPLES);
  const more = C.searchCatalogue(typed, had);
  const own = typed ? C.movementFor(typed) : null;
  const listed = own && C.isAmong(typed, [...done.map((x) => x.movement), ...C.STAPLES, ...more.found]);
  const group = (title, rows) => (rows.length ? `<section class="stack" data-k="${title}"><h2 class="kicker">${title}</h2><div class="card st-rows">${rows.join("")}</div></section>` : "");
  return [
    group("Recent", recent.map((x) => pickRow(x.movement, C.lastLine(x.last), verb, { ...C.repeatOf(x.last.workout).exercises.find((e) => C.movementKey(e) === x.key), note: null, superset: undefined }))),
    group("Runner staples", staples.map((s) => pickRow(s, s.group, verb, C.plannedStaple(s)))),
    group("More exercises", more.found.map((m) => pickRow(m, m.group, verb, C.plannedListed(m)))),
    more.total > more.found.length ? `<p class="meta" data-k="more" style="font-size:15px">${more.found.length} of ${more.total}. Type another word to narrow it down.</p>` : "",
    own && !listed ? group("Your own", [pickRow(own, own.measure === "time" ? "Timed, 3 sets" : own.load === "body" ? "Bodyweight, 3 sets" : own.load === "each" ? "A weight in each hand, 3 sets" : "With a weight, 3 sets", verb,
      { ...own, sets: 3, amount: own.measure === "time" ? 30 : 10, kg: null, rest: null, note: null })]) : "",
  ].join("");
}
function addHtml(w, swapping) {
  return `<div class="st-scroll" id="st-scroll"><div class="st-in st-page">
      <button type="button" class="back" data-st="to-workout">${H.ICON.left()}Workout</button>
      <h1 class="title-xl">${swapping ? "Swap exercise" : "Add exercise"}</h1>
      ${swapping ? `<p class="meta" style="font-size:15px">In place of ${esc(swapping.name)}. Sets you’ve ticked stay.</p>` : ""}
      <label class="st-search">${I.search()}<input id="st-search" type="search" aria-label="Search exercises" placeholder="Search exercises" maxlength="60" autocomplete="off" autocorrect="off" spellcheck="false" enterkeyhint="search" value="${esc(query)}"></label>
      <div class="stack" id="st-picks" style="gap:14px">${pickList(swapping ? "Swap to" : "Add")}</div></div></div>`;
}

// -- the sheets ---------------------------------------------------------------------------------------------------------

let closeSheet = () => {};
/** app.js's sheet, with somewhere to put the focus back and a word when it is left. */
function openSheet(html, { asked = false, label = "", onLeave = null } = {}) {
  const from = document.activeElement, back = from && from.dataset && from.dataset.st ? { ...from.dataset } : null;
  let shut = () => {};
  H.sheet(html, (holder, close) => {
    const box = holder.querySelector(".sheet");
    box.classList.add(asked ? "st-ask" : "st-sheet");
    if (asked) { holder.querySelector(".scrim").classList.add("st-mid"); box.setAttribute("role", "alertdialog"); }
    if (label) { box.removeAttribute("aria-labelledby"); box.setAttribute("aria-label", label); }
    shut = () => {
      if (!holder.contains(box)) return;
      if (onLeave) onLeave();
      close();
      if (!back) return;
      const again = [...document.querySelectorAll(`[data-st="${back.st}"]`)].find((x) => ["e", "s", "f"].every((k) => x.dataset[k] === back[k]));
      if (again) again.focus({ preventScroll: true });
    };
    const trap = holder.querySelector(".scrim").onkeydown;
    holder.querySelector(".scrim").onclick = (e) => { if (e.target.id === "scrim") shut(); };
    holder.querySelector(".scrim").onkeydown = (e) => { if (e.key === "Escape") { e.preventDefault(); shut(); } else trap(e); };
    const main = holder.querySelector("[data-first]");
    if (main) main.focus();
  });
  closeSheet = shut;
}
const inSheet = (html) => { const box = document.querySelector("#sheet .sheet"); if (box) morph(box, html); };

const question = (title, text, buttons) => openSheet(`<h2 class="st-q" id="sheet-title">${esc(title)}</h2><p class="st-note">${esc(text)}</p><div class="stack-8">${buttons.join("")}</div>`, { asked: true });
const btn = (label, act, cls = "", more = "") => `<button type="button" class="pill ${cls}" data-st="${act}" ${more}>${esc(label)}</button>`;

function askDiscard() {
  const w = S.active, n = C.doneCount(w);
  question("Discard this workout?", [n ? `The ${n === 1 ? "set" : C.setsWords(n)} you ticked will be deleted.` : "Nothing is ticked yet.",
    w.sessionId ? "Your plan keeps the session, so you can start it again." : ""].filter(Boolean).join(" "),
  [btn("Discard workout", "discard", "st-red"), btn("Keep going", "shut", "light", "data-first")]);
}
function askFinish() {
  const w = S.active;
  if (!C.doneCount(w)) return question("No sets ticked", "Tick the sets you did, then finish. To drop the workout, discard it.", [btn("Discard workout", "ask-discard"), btn("Go back", "shut", "light", "data-first")]);
  const { count, words } = C.openSetWords(w);
  if (!count) { location.hash = "#/strength/finish"; return undefined; }
  return question(count === 1 ? "1 set isn’t ticked" : `${count} sets aren’t ticked`, `${words}. Discard ${count === 1 ? "it" : "them"}, or go back and tick the ones you did.`,
    [btn("Discard and finish", "to-finish", "red"), btn("Go back", "shut", "", "data-first")]);
}

const sheetHead = (title, { kicker = "", back = "" } = {}) => `<div class="st-sheet-head">${back ? `<button type="button" class="st-icon" data-st="${back}" aria-label="Back to options">${H.ICON.left()}</button>` : ""}<div class="grow">${kicker ? `<span class="kicker">${kicker}</span>` : ""}<h2 class="st-q" id="sheet-title">${title}</h2></div></div>`;
const restRows = (value, act, inherit) => {
  const options = [...(inherit == null ? [] : [{ s: null, label: `Workout default, ${C.restWords(inherit)}` }]),
    ...[...new Set([...C.RESTS, ...(value == null ? [] : [value])])].sort((a, b) => a - b).map((s) => ({ s, label: C.restWords(s) }))];
  return `<div class="card st-rows" role="radiogroup" aria-label="Rest time">${options.map((o) => `<button type="button" class="st-row" role="radio" aria-checked="${value === o.s}" data-st="${act}" data-n="${o.s == null ? "" : o.s}"><span class="grow">${esc(o.label)}</span>${value === o.s ? I.tick(18) : ""}</button>`).join("")}</div>`;
};
let menuOf = null;
const menuEx = () => S.active && S.active.exercises.find((e) => e.id === menuOf);
function exMenuHtml() {
  const w = S.active, e = menuEx(), last = e.sets[e.sets.length - 1];
  return `${sheetHead(exName(e), { kicker: "Exercise options" })}<div class="card st-rows">
      ${openRow({ icon: I.swap(), title: "Swap exercise", attrs: 'data-st="swap"' })}
      ${openRow({ icon: I.kit(), title: "Equipment", value: C.kitWords(e), attrs: 'data-st="ex-kit"' })}
      ${w.exercises.length > 1 ? openRow({ icon: I.list(), title: "Reorder", attrs: 'data-st="order"' }) : ""}
      ${openRow({ icon: I.timer(), title: "Rest time", value: C.restWords(C.restFor(w, e)), attrs: 'data-st="ex-rest"' })}
      ${openRow({ icon: I.note(), title: e.note ? "Edit note" : "Add note", attrs: 'data-st="ex-note"' })}
      ${e.sets.length > 1 && !C.isDone(last) ? openRow({ icon: I.minus(), title: "Remove last set", attrs: 'data-st="less-set"', tone: "plain" }) : ""}
      ${openRow({ icon: I.trash(), title: "Remove exercise", attrs: 'data-st="ex-remove"', tone: "danger" })}</div>${btn("Close", "shut")}`;
}
const kitHtml = () => { const e = menuEx(); return `${sheetHead(exName(e), { kicker: "Equipment", back: "ex-menu-back" })}<div class="card st-rows" role="radiogroup" aria-label="Equipment">${C.KITS.map((k) => { const on = k === C.kitOf(e); return `<button type="button" class="st-row" role="radio" aria-checked="${on}" data-st="ex-kit-set" data-n="${k.id}"><span class="grow">${esc(k.label)}</span>${on ? I.tick(18) : ""}</button>`; }).join("")}</div>`; };
/** The handle drags; on a keyboard its arrows move the row, and a screen reader has a button for each way. */
function orderHtml() {
  const all = S.active.exercises;
  return `${sheetHead("Reorder", { back: "ex-menu-back" })}<p class="meta" style="font-size:15px">Drag an exercise by its handle.</p><div class="card st-rows" id="st-order">${all.map((e, i) => `<div class="st-row" data-k="${e.id}"><span class="grow ${e.id === menuOf ? "strong" : ""}">${esc(e.name)}</span>
      ${i ? `<button type="button" class="sr-only" tabindex="-1" data-st="move" data-e="${e.id}" data-n="-1">Move ${esc(e.name)} up</button>` : ""}${i < all.length - 1 ? `<button type="button" class="sr-only" tabindex="-1" data-st="move" data-e="${e.id}" data-n="1">Move ${esc(e.name)} down</button>` : ""}
      <button type="button" class="st-icon st-grip" data-grip="${e.id}" aria-label="${esc(e.name)}, ${i + 1} of ${all.length}. Arrow keys move it">${H.ICON.grip()}</button></div>`).join("")}</div>${btn("Done", "shut", "light")}`;
}
function place(id, to) {
  if (!S.active.exercises[to]) return;
  change((w) => C.placeExercise(w, id, to));
  inSheet(orderHtml());
  const e = S.active.exercises[to];
  say(`${e.name}, ${to + 1} of ${S.active.exercises.length}`);
}
const placeOf = (id) => S.active.exercises.findIndex((e) => e.id === id);
document.addEventListener("keydown", (ev) => {
  const id = ev.target.dataset && ev.target.dataset.grip, by = { ArrowUp: -1, ArrowDown: 1 }[ev.key];
  if (!id || !by) return;
  ev.preventDefault();
  place(id, placeOf(id) + by);
  const grip = document.querySelector(`[data-grip="${id}"]`);
  if (grip) grip.focus();
});
/** The row follows the pointer and the others make room; letting go puts it there, and a gesture cut off puts it back. */
document.addEventListener("pointerdown", (ev) => {
  const grip = ev.target.closest && ev.target.closest("[data-grip]");
  if (!grip || ev.button || document.querySelector(".st-row.held")) return;
  const row = grip.closest(".st-row"), rows = [...row.parentElement.children], from = rows.indexOf(row), heights = rows.map((r) => r.offsetHeight), scroller = grip.closest(".sheet"), top = scroller.scrollTop;
  let to = from;
  grip.setPointerCapture(ev.pointerId);
  row.classList.add("held");
  const move = (e) => {
    if (e.pointerId !== ev.pointerId) return;
    const dy = e.clientY - ev.clientY + scroller.scrollTop - top;
    to = C.dropIndex(heights, from, dy);
    rows.forEach((r, i) => { r.style.transform = i === from ? `translateY(${dy}px)` : i > from && i <= to ? `translateY(${-heights[from]}px)` : i < from && i >= to ? `translateY(${heights[from]}px)` : ""; });
  };
  const end = (e) => {
    if (e.pointerId !== ev.pointerId) return;
    ["pointermove", "pointerup", "pointercancel"].forEach((n) => grip.removeEventListener(n, n === "pointermove" ? move : end));
    rows.forEach((r) => { r.style.transform = ""; });
    row.classList.remove("held");
    if (e.type === "pointerup" && to !== from && row.isConnected) place(grip.dataset.grip, to);
  };
  grip.addEventListener("pointermove", move);
  grip.addEventListener("pointerup", end);
  grip.addEventListener("pointercancel", end);
});
function menuHtml() {
  const w = S.active;
  return `${sheetHead(esc(w.title))}<div class="card st-rows">${openRow({ icon: I.note(), title: "Rename workout", attrs: 'data-st="name"' })}
      ${openRow({ icon: I.timer(), title: "Default rest", value: C.restWords(w.defaultRest), attrs: 'data-st="w-rest"' })}
      ${openRow({ icon: I.trash(), title: "Discard workout", attrs: 'data-st="ask-discard"', tone: "danger" })}</div>${btn("Close", "shut")}`;
}

function newWorkout(onRun) {
  const seen = new Set();
  const recent = S.saved.filter((w) => w.exercises.length && !seen.has(w.title) && seen.add(w.title)).slice(0, 3);
  runBuilder = onRun;
  openSheet(`<h2 class="st-q" id="sheet-title">New workout</h2><h3 class="kicker">Strength</h3><div class="card st-rows">
      ${S.active ? openRow({ title: "Resume workout", sub: S.active.title, attrs: 'data-st="resume"' }) : openRow({ title: "Log a strength workout", sub: "Start empty and add exercises as you go", attrs: 'data-st="log"' })}</div>
    ${recent.length && !S.active ? `<div class="card st-rows"><span class="meta st-rows-t">Repeat a recent one</span>${recent.map((w) => openRow({ title: w.title, sub: C.savedLine(w), attrs: `data-st="repeat" data-id="${esc(w.id)}"` })).join("")}</div>` : ""}
    <h3 class="kicker">Run</h3><div class="card st-rows">${openRow({ title: "Build a run", sub: "Describe it and send it to your watch", attrs: 'data-st="run"' })}</div>${btn("Cancel", "shut")}`);
}
let runBuilder = null;

// -- the keypad ---------------------------------------------------------------------------------------------------------

let pad = null;                // { e, s, field, typed, log }
function padEntry() {
  const e = S.active && S.active.exercises.find((x) => x.id === pad.e), i = e ? e.sets.findIndex((x) => x.id === pad.s) : -1;
  return i < 0 ? null : { entry: { e, s: e.sets[i], field: e.load === "body" ? "amount" : pad.field, unit: unit(), typed: pad.typed }, e, i };
}
function padHtml() {
  const { entry, e, i } = padEntry(), weight = entry.field === "weight", time = !weight && e.measure === "time";
  const by = C.entryStep(entry, S.settings.step[unit()]), suffix = C.entrySuffix(entry), shown = C.entryText(entry), before = C.lastOf(S.saved, e), last = before && before.sets[i];
  const key = (k) => `<button type="button" class="st-key" data-st="key" data-n="${k}" ${k === "." && !weight ? "disabled" : ""} aria-label="${k === "back" ? "Delete" : k === "." ? "Point" : k}">${k === "back" ? I.back() : k}</button>`;
  const step = (sign) => `<button type="button" class="pill" data-st="nudge" data-n="${sign * by}" aria-label="${sign < 0 ? "Take" : "Add"} ${by}${weight ? ` ${unit()}` : time ? " seconds" : by === 1 ? " rep" : " reps"}">${sign < 0 ? "−" : "+"}${by}${time ? " s" : ""}</button>`;
  const seg = (f, label) => `<button type="button" role="radio" aria-checked="${entry.field === f}" class="${entry.field === f ? "on" : ""}" data-st="field" data-f="${f}">${label}</button>`;
  return `<div class="st-pad-head"><h2 class="strong grow" id="sheet-title">${esc(`${e.name} · set ${i + 1}`)}</h2><button type="button" class="st-text" data-st="pad-done">Done</button></div>
    <div>${e.load === "body" ? "" : `<div class="st-seg" role="radiogroup" aria-label="What to change">${seg("weight", "Weight")}${seg("amount", e.measure === "time" ? "Time" : "Reps")}</div>`}</div>
    <div class="st-value" role="status"><span class="st-value-n">${esc(shown || "0")}</span><i aria-hidden="true"></i><span class="meta" style="font-size:15px">${esc(suffix)}</span></div>
    <div class="st-steps">${step(-1)}${step(1)}<span class="meta">${last ? esc(`Last time ${C.previousText(e, last, unit())}`) : ""}</span></div>
    <div class="st-keys">${["1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "0", "back"].map(key).join("")}</div>
    <button type="button" class="pill light tall" data-st="pad-next" data-first>${weight ? (e.measure === "time" ? "Next: time" : "Next: reps") : pad.log ? "Log set" : "Save set"}</button>`;
}
function openPad(e, s, field, log = false) {
  pad = { e, s, field, typed: null, log };
  openSheet(padHtml(), { onLeave: () => { commit(); pad = null; } });
}
function commit() {
  const at = pad && padEntry(), c = at && C.entryChange(at.entry);
  if (pad) pad.typed = null;
  if (c) change((w) => C.editSet(w, pad.e, pad.s, c));
}
document.addEventListener("keydown", (ev) => {
  if (!pad || !$("sheet").innerHTML || ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const k = ev.key === "Backspace" ? "back" : ev.key === "," ? "." : ev.key;
  if (!/^(\d|\.|back)$/.test(k)) return;
  ev.preventDefault();
  act.key({ n: k });
});

// -- a saved workout, and an exercise over time -------------------------------------------------------------------------

const TABS = { today: ["#/today", "Today"], plan: ["#/plan", "Plan"], progress: ["#/progress", "Progress"], you: ["#/you/runs", "Your activities"] };
const tabOf = (from) => (from === "plan" || from === "progress" ? from : "today");
const savedHref = (id, from) => `#/strength/workout/${encodeURIComponent(id)}?from=${tabOf(from)}`;
const exHref = (key, from, w) => `#/strength/exercise?key=${encodeURIComponent(key)}&from=${tabOf(from)}${w ? `&w=${encodeURIComponent(w)}` : ""}`;

/** Rows of exercises, a superset's under its name. */
const grouped = (list, row) => C.inGroups(list).map((g) => (g.length > 1 ? `<div class="st-super-rows" role="group" aria-label="Superset"><span class="kicker">Superset</span>${g.map(row).join("")}</div>` : row(g[0]))).join("");

/** An exercise's sets, one line where they are all the same. */
const setLines = (e, u) => { const lines = C.doneLines(e, u); return `<span class="st-done-sets">${lines.map((t, i) => `<span>${lines.length > 1 ? `<i>${i + 1}</i>` : ""}${esc(t)}</span>`).join("")}</span>`; };
const pageHead = (kicker, title, state) => `<header class="stack-tight"><span class="kicker">${esc(kicker)}</span><h1 class="title-xl">${esc(title)}</h1>${state}</header>`;
const okState = (words) => `<span class="st-state ok"><span class="st-dot-ok small">${I.tick(10)}</span>${words}</span>`;

// The day's strength recordings from the watch, by date: asked for each time a saved workout opens, as a watch can sync later.
const recordings = new Map();
async function askWatch(date) {
  try {
    const { activities } = await H.api(`strength/watch?date=${date}`);
    const was = JSON.stringify(recordings.get(date));
    recordings.set(date, activities || []);
    if (was !== JSON.stringify(activities || []) && page && page.screen === "workout") drawPage();
  } catch { /* the workout reads without them */ }
}
/** What the watch measured, with whose watch it was. */
function watchCard(a, credit) {
  const items = a ? C.watchFigures(a) : [];
  return items.length ? `<section class="card st-card" id="st-watch" aria-label="From your watch"><div class="section-head"><span class="kicker">From your watch</span><span class="meta">${esc(credit || "Garmin")}</span></div>${figures(items)}</section>` : "";
}

function savedHtml(w, from) {
  const u = unit(), waiting = offline() && C.isPending(S.sync, w.id), beside = C.recordingFor(w, recordings.get(w.date) || []);
  return `${backTo(...TABS[tabOf(from)])}${pageHead(`Strength · ${C.dayDate(w.date)} · ${C.startClock(w.startedAt)}`, w.title,
      waiting ? `<span class="st-state">${I.off(16)}<span>Saved ${here()}. It syncs when you’re back online.</span></span>` : okState(w.sessionId ? "Done · counts in your plan" : "Done · saved"))}
    <div class="card st-card">${figures(C.workoutFigures(w, w.clock))}</div>
    ${watchCard(beside, beside && beside.credit)}
    ${w.feel ? `<p class="st-note" style="padding:0 4px">Felt ${esc(C.FEEL_WORDS[w.feel].toLowerCase())}.</p>` : ""}
    ${w.exercises.length ? `<div class="card st-rows">${grouped(w.exercises, (e) => `<a class="st-row" href="${esc(exHref(C.movementKey(e), from, w.id))}"><span class="grow" style="gap:4px"><span class="strong">${exName(e)}</span>
        ${setLines(e, u)}${e.note ? `<span class="meta">${esc(e.note)}</span>` : ""}</span>${go()}</a>`)}</div>` : ""}
    <div class="pills"><a class="pill tall" href="#/strength/edit/${encodeURIComponent(w.id)}?from=${tabOf(from)}">Edit</a>${S.active ? btn("Resume workout", "resume", "light tall") : btn("Repeat", "repeat", "light tall", `data-id="${esc(w.id)}"`)}</div>`;
}

let recorded = null;           // the watch recording on screen, for its Add your sets
/** A strength session only the watch has: its sets on the same page, or its time and heart rate and a way to add them. */
function activity(d, from, panel = false) {
  recorded = d;
  const u = unit(), w = C.workoutOf(d, H.today()), sets = w.exercises.length;
  const head = okState(w.sessionId ? "Done · counts in your plan" : "Done · recorded on your watch");
  return `<div class="st-page">${panel ? `<header class="stack-tight"><h2 class="title-xl" style="font-size:32px">${esc(d.name)}</h2>${head}</header>` : `${backTo(...TABS[tabOf(from)])}${pageHead(d.kicker, d.name, head)}`}
    <div class="card st-card">${figures(sets ? C.workoutFigures(w, w.clock) : [{ label: "Time", value: C.mmss(w.clock) }])}</div>
    ${watchCard(d.strength, d.credit)}
    ${sets ? `<div class="card st-rows">${w.exercises.map((e) => `<div class="st-row"><span class="grow" style="gap:4px"><span class="strong">${exName(e)}</span>${setLines(e, u)}</span></div>`).join("")}</div>`
      : `<div class="card st-card"><h2 class="strong">No sets recorded</h2><p class="st-note">${w.sessionId && C.fromPlan(d, S.saved) ? "Your planned sets are ready to check and save." : "Add what you did and it shows here, and as your last time next workout."}</p></div>`}
    ${S.active ? btn("Resume workout", "resume", "light tall") : btn(sets ? "Correct the sets" : "Add your sets", "add-sets", sets ? "tall" : "red tall")}</div>`;
}
/** The page of the workout logged here during a watch's recording, when there is one. */
const loggedHref = (d, from) => { const w = C.loggedDuring(d.strength, S.saved); return w ? savedHref(w.id, from) : null; };

let draft = null;              // { w, title, minutes }: the saved workout being corrected
function editHtml(from) {
  const u = unit(), { w } = draft;
  const box = (label, value, attrs, mode = "decimal") => `<input class="field st-box" aria-label="${esc(label)}" value="${esc(value)}" inputmode="${mode}" maxlength="6" autocomplete="off" ${attrs}>`;
  return `${backTo(savedHref(w.id, from), "Workout")}<h1 class="headline">Edit workout</h1>
    <input class="field" aria-label="Workout name" maxlength="60" autocomplete="off" data-in="title" value="${esc(draft.title)}">
    <div class="card st-card"><div class="st-edit-row"><span class="grow">Minutes</span>${box("Minutes", draft.minutes, 'data-in="minutes"')}</div>${feels(w.feel, "edit-feel")}</div>
    <div class="stack" style="gap:12px">${w.exercises.map((e) => `<div class="card st-card" data-k="${e.id}"><h2 class="strong">${exName(e)}</h2>${e.sets.map((s, i) => `<div class="st-edit-row" data-k="${s.id}"><span class="st-n">${i + 1}</span>
        ${e.load === "body" ? "" : `${box(`${e.name}, set ${i + 1}, weight in ${u}`, s.kg == null ? "" : C.weightText(s.kg, u), `data-in="kg" data-e="${e.id}" data-s="${s.id}"`)}<span class="meta">${e.load === "each" ? `${u} each` : u}</span>`}
        ${box(`${e.name}, set ${i + 1}, ${e.measure === "time" ? "time" : "reps"}`, C.amountText(e, s.amount), `data-in="amount" data-e="${e.id}" data-s="${s.id}"`, e.measure === "time" ? "text" : "numeric")}<span class="meta grow">${e.measure === "time" ? "min:s" : "reps"}</span>
        <button type="button" class="st-icon" data-st="edit-take" data-e="${e.id}" data-s="${s.id}" aria-label="Remove ${esc(e.name)}, set ${i + 1}">${I.close()}</button></div>`).join("")}</div>`).join("")}</div>
    <div class="stack-8">${btn("Save changes", "edit-save", "light tall")}${btn("Delete workout", "ask-delete", "st-red tall")}</div>`;
}
document.addEventListener("input", (ev) => {
  const t = ev.target, what = t.dataset && t.dataset.in;
  if (t.id === "st-search") { query = t.value; morph($("st-picks"), pickList(swapOf ? "Swap to" : "Add")); return; }
  if (!what || !draft) return;
  if (what === "title" || what === "minutes") { draft[what] = t.value; return; }
  const e = draft.w.exercises.find((x) => x.id === t.dataset.e), n = what === "amount" && e.measure === "time" ? C.readTime(t.value) : C.readNumber(t.value);
  const c = what === "kg" ? { kg: n == null ? null : C.toKg(n, unit()) } : n && n >= 1 ? { amount: Math.round(n) } : null;
  if (c) draft.w = withSets(draft.w, e.id, (sets) => sets.map((s) => (s.id === t.dataset.s ? { ...s, ...c } : s)));
});
const withSets = (w, id, f) => ({ ...w, exercises: w.exercises.map((e) => (e.id === id ? { ...e, sets: f(e.sets) } : e)).filter((e) => e.sets.length) });

function chart(h) {
  const u = unit(), W = Math.min(window.innerWidth, 560) - 62, T = 170, L = 40, top = 12, foot = 26;
  const values = h.points.map((p) => (h.counts === "weight" ? C.fromKg(p.value, u) : p.value)), grid = C.gridFor(values), low = grid[0], high = grid[2];
  const said = (v) => (h.counts === "time" ? C.mmss(v) : String(v)), n = values.length, words = h.counts === "weight" ? ` ${u}` : h.counts === "reps" ? " reps" : "";
  const x = (i) => L + i / (n - 1) * (W - L - 18), y = (v) => top + (1 - (v - low) / (high - low || 1)) * (T - top - foot);
  return `<svg class="st-chart" viewBox="0 0 ${W} ${T}" role="img" aria-label="${esc(`${n} sessions, from ${said(values[0])}${words} on ${C.shortDate(h.points[0].date)} to ${said(values[n - 1])}${words} on ${C.shortDate(h.points[n - 1].date)}`)}">
    ${grid.map((v) => `<line x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${said(v)}</text>`).join("")}
    <polyline points="${values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ")}"/>
    ${values.map((v, i) => `<circle cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="${i === n - 1 ? 5 : 3}" class="${i === n - 1 ? "now" : ""}"/>`).join("")}
    <text x="${L}" y="${T - 6}">${C.shortDate(h.points[0].date)}</text><text x="${W - 2}" y="${T - 6}" text-anchor="end">${C.shortDate(h.points[n - 1].date)}</text></svg>`;
}
function historyHtml(key, from, w) {
  const u = unit(), h = C.historyOf(S.saved, key), back = w ? backTo(savedHref(w, from), "Workout") : backTo(`#/strength/exercises${tabOf(from) === "progress" ? "?from=progress" : ""}`, "Exercises");
  if (!h) return `${back}<p class="meta" style="font-size:15px">Nothing logged for this exercise yet.</p>`;
  const each = h.movement.load === "each" ? " each" : "", n = h.points.length;
  const top = h.counts === "weight" ? `Heaviest set, ${u}${each}` : h.counts === "time" ? "Longest set" : "Most reps in a set";
  return `${back}<header class="stack-tight"><span class="kicker">Exercise history</span><h1 class="title-xl">${exName(h.movement)}</h1></header>
    <div class="card st-card" style="gap:4px"><span class="kicker">${h.counts === "time" ? "Longest hold" : "Best set"}</span><span class="st-best">${esc(C.setText(h.movement, h.best.set, u))}</span><span class="st-sub">${esc(C.dayDate(h.best.date))}</span></div>
    ${n > 1 ? `<div class="card st-card"><div class="section-head"><span class="kicker">${esc(top)}</span><span class="meta">${n} sessions</span></div>${chart(h)}</div>` : ""}
    <div class="card st-rows"><h2 class="kicker st-rows-t">By date${h.counts === "weight" ? `, ${u}${each} × reps` : ""}</h2>${h.sessions.map(({ workout, exercise }) => `<a class="st-row st-date" href="${esc(savedHref(workout.id, from))}"><span class="strong">${esc(C.dayDate(workout.date))}</span><span class="st-row-v">${esc(exercise.sets.map((s) => C.previousText(exercise, s, u)).join(" · "))}</span></a>`).join("")}</div>`;
}
function exercisesHtml(from) {
  const u = unit(), list = C.exercisesDone(S.saved);
  return `${backTo(...TABS[from])}<header class="stack-tight"><span class="kicker">Strength</span><h1 class="title-xl">Exercises</h1></header>
    ${list.length ? `<div class="card st-rows">${list.map((x) => { const h = C.historyOf(S.saved, x.key); return `<a class="st-row" href="${esc(exHref(x.key, from))}"><span class="grow"><span class="strong">${exName(x.movement)}</span>${h ? `<span class="st-sub">${esc(C.bestLine(h, u))}</span>` : ""}</span>${go()}</a>`; }).join("")}</div>`
      : `<p class="meta" style="font-size:15px">Exercises show here once you save a strength workout.</p>`}`;
}

// -- on the app's own screens -------------------------------------------------------------------------------------------

const sessionOf = (x) => ({ id: planId(x.schedule_id), type: "strength", date: x.date, title: x.name, done: x.state === "done" || !!x.done });
/** The saved workout of a planned session, by what the server says of it: { schedule_id, date, name }. */
function logged(x) { return x.schedule_id ? C.loggedFor(sessionOf(x), S.saved) : null; }
const plannedOf = (x) => C.plannedFrom({ ...sessionOf(x), detail: { steps: x.strength || [] } }, S.saved);
let offered = null;            // the planned session on screen, for its Start

const logLink = () => `<button type="button" class="st-log" data-st="log">${I.bell()}Log a strength workout${go()}</button>`;
const cardLine = (w) => (w.past ? C.dayDate(w.date) : w.runningSince == null ? `Paused at ${C.mmss(C.elapsed(w, Date.now()))}` : C.mmss(C.elapsed(w, Date.now())));

/** Today's parts. next: the session card's middle, when it is strength; replaces: that card isn't drawn. */
function today(d) {
  const w = S.active, n = d.next && Array.isArray(d.next.strength) ? d.next : null, now = H.today();
  const log = n ? logged(n) : null, done = log || S.saved.find((x) => x.date === now) || null, doneToday = done && done.date === now ? done : null;
  const out = { progress: "", done: "", next: null, replaces: !!log || !!(w && n && w.sessionId === planId(n.schedule_id)), log: "" };
  if (w) {
    const k = C.doneCount(w);
    out.progress = `<section class="card pad stack st-prog" aria-label="${w.past ? "Adding your sets" : "Workout in progress"}"><div class="section-head"><span class="kicker">${w.past ? "Adding your sets" : "Workout in progress"}</span><span class="meta" id="st-card-clock">${esc(cardLine(w))}</span></div>
      <div class="stack-tight">${typeTag}<h2 class="next-title">${esc(w.title)}</h2></div><p class="st-note">${k ? `${k} of ${C.allSets(w).length} sets ticked. Everything you ticked is saved ${here()}.` : "No sets ticked yet."}</p>
      <div class="stack-tight">${btn("Resume workout", "resume", "red tall")}<button type="button" class="st-text left" data-st="ask-discard">Discard workout</button></div></section>`;
  }
  if (doneToday) {
    out.done = `<a class="row-button" href="${esc(savedHref(doneToday.id, "today"))}"><span class="tick st-ok">${H.ICON.check()}</span><span class="grow">${typeTag}<span class="strong">${esc(doneToday.title)}</span><span class="st-sub">Done · ${esc(C.loggedLine(doneToday))}</span></span>${H.ICON.right(18, "var(--muted)")}</a>`;
  }
  if (n && !out.replaces) {
    offered = plannedOf(n);
    const line = (e) => `<div><span>${esc(e.name)}</span><span>${esc(C.planScheme(e, true))}</span></div>`;
    const rows = C.inGroups(offered.exercises).map((g) => (g.length > 1 ? `<div class="st-super" role="group" aria-label="Superset">${g.map(line).join("")}</div>` : line(g[0]))).join("");
    out.next = `<p class="st-note">${esc(C.aboutLine(offered, S.saved, S.settings.defaultRest))} · no watch needed</p>${rows ? `<div class="st-lines">${rows}</div>` : ""}
      ${n.date === now && !w ? btn("Start workout", "start", "red tall") : ""}`;
    out.starts = n.date === now && !w;
  }
  if (!w && !doneToday && !d.done_today && !(d.next && d.next.date === now)) out.log = logLink();
  return out;
}

/** The session screen's list and Start, for a strength session that is still to do. */
function session(d) {
  if (!Array.isArray(d.strength) || d.done || !d.schedule_id) return null;
  const p = plannedOf(d), u = unit();
  if (!p.exercises.length) return null;
  offered = p;
  let n = 0;
  const last = C.sessionLastDone(S.saved, p.title);
  return { about: [C.aboutLine(p, S.saved, S.settings.defaultRest), last].filter(Boolean).join(" · "),
    html: `<section class="stack" aria-label="Exercises"><div class="card st-rows">${grouped(p.exercises, (e) => {
      const before = C.lastOf(S.saved, e), kg = before && before.sets[0] && before.sets[0].kg != null ? before.sets[0].kg : e.kg;
      const right = e.load === "body" ? null : C.loadText(e, kg, u);
      return `<div class="st-row st-plan"><span class="st-num">${n += 1}</span><span class="grow"><span class="strong">${exName(e)}</span><span class="st-sub">${esc(C.planScheme(e))}</span>${e.note ? `<span class="meta">${esc(e.note)}</span>` : ""}</span>${right ? `<span class="st-row-v">${esc(right)}</span>` : ""}</div>`;
    })}</div><p class="meta" style="padding:0 2px;line-height:1.45">${esc(C.plannedNote(p, S.saved, S.settings.defaultRest))}</p></section>
    ${btn(S.active ? "Resume workout" : "Start workout", "start", "red tall")}` };
}

/** Plan's Strength card: the last four weeks, the latest workouts, and the way to every exercise. The server sends one week at a time, so only this week's planned sessions are counted. */
function card(d) {
  const w = d && d.week && d.week.current && d.week.days.length ? d.week : null;
  const weeks = w ? [{ start: w.days[0].date, days: w.days.map((day) => ({ date: day.date, sessions: day.sessions.filter((r) => r.colour === "strength" && r.schedule_id && r.state !== "skipped").map((r) => sessionOf({ ...r, date: day.date })) })) }] : [];
  return cardHtml(C.strengthCard(S.saved, { weeks }, H.today(), unit()), "plan");
}
/** The same card on Progress, from the native app's plan, whose weeks are all there. */
const progressCard = (plan) => cardHtml(C.strengthCard(S.saved, plan ? C.withLogged(plan, S.saved) : null, H.today(), unit()), "progress");

function cardHtml(vm, from) {
  if (!vm) return "";
  return `<section class="card st-card st-strength" aria-label="Strength"><div class="section-head"><span class="kicker">Strength</span><span class="meta">Last 4 weeks</span></div><h2 class="st-q">${esc(vm.headline)}</h2>
    ${figures([{ label: "This week", value: vm.week }, { label: "Avg time", value: vm.avgMinutes ? `${vm.avgMinutes} min` : "–" }, { label: "Sets", value: String(vm.sets) }])}
    <div class="st-recent"><h3 class="kicker">Recent workouts</h3>${vm.recent.map((x) => `<a class="st-row" href="${esc(savedHref(x.id, from))}"><span class="grow"><span class="strong">${esc(x.title)}</span><span class="st-sub">${esc(C.savedLine(x))}</span></span>${go()}</a>`).join("")}
      <a class="st-text left" href="#/strength/exercises${from === "progress" ? "?from=progress" : ""}">All exercises ${go(14)}</a></div></section>`;
}

let opened = "";
function settingsHtml() {
  const s = S.settings, u = unit();
  const opens = (id, title, sub, value, picks2) => `<button type="button" class="you-row" data-st="set-open" data-n="${id}" aria-expanded="${opened === id}"><span class="grow"><span style="font-size:15px;font-weight:500">${title}</span><span class="meta" style="font-size:12.5px">${sub}</span></span><span class="you-v">${esc(value)}</span>${opened === id ? I.up(16) : I.down(16)}</button>
    ${opened === id ? `<div class="st-picks" role="radiogroup" aria-label="${title}">${picks2.map(([n, label, on]) => `<button type="button" class="pill ${on ? "light" : ""}" role="radio" aria-checked="${on}" data-st="set-${id}" data-n="${n}">${esc(label)}</button>`).join("")}</div>` : ""}`;
  const flip = (act2, title, sub, on) => `<button type="button" class="you-row" role="switch" aria-checked="${on}" data-st="${act2}"><span class="grow"><span style="font-size:15px;font-weight:500">${title}</span><span class="meta" style="font-size:12.5px">${sub}</span></span><span class="st-switch" aria-hidden="true"></span></button>`;
  return `<span class="kicker" style="font-size:11.5px;letter-spacing:0.08em;padding-left:2px">STRENGTH WORKOUTS</span><div class="card st-settings" style="overflow:hidden">
      ${opens("rest", "Default rest", "Used when an exercise has none", C.restWords(s.defaultRest), C.RESTS.map((n) => [n, C.restWords(n), s.defaultRest === n]))}
      ${opens("step", "Weight steps", "For the − and + keys", `${s.step[u]} ${u}`, C.WEIGHT_STEPS[u].map((n) => [n, `${n} ${u}`, s.step[u] === n]))}
      ${"vibrate" in navigator ? flip("set-alert", "Rest timer alert", "Vibrates when the rest is over, while Daash is open", s.alert === "vibrate") : ""}
      ${"wakeLock" in navigator ? flip("set-awake", "Keep screen on", "During a workout", s.keepAwake) : ""}</div>
    <span class="meta" style="font-size:12.5px;line-height:1.4;padding:0 2px">For this ${H.desktop() ? "browser" : "phone"} only. Your workouts and exercise history are in Plan.</span>`;
}
const settings = () => `<section class="stack-8" id="st-settings">${settingsHtml()}</section>`;

// -- the bar over the tabs, the second hand, the rest ending ------------------------------------------------------------

let bar, full, live;
const barLine = (w) => { const left = C.restLeft(w, Date.now()); return [C.mmss(C.elapsed(w, Date.now())), w.runningSince == null ? "Paused" : left ? `Rest ${C.mmss(left)}` : left === 0 ? "Rest done" : ""].filter(Boolean).join(" · "); };
function returnBar() {
  const w = S.active, show = !!w && !at && H.signedIn() && !["build", "plan-chat"].includes(document.body.dataset.screen);
  bar.hidden = !show;
  document.body.classList.toggle("st-has-bar", show);
  if (show) morph(bar, `<button type="button" class="st-return" data-st="resume" aria-label="Back to ${esc(w.title)}"><i class="dot bg-strength"></i><span class="grow" style="gap:0"><span class="strong">${esc(w.title)}</span><span class="st-clock" id="st-bar-clock">${esc(barLine(w))}</span></span>${I.up()}</button>`);
}

let hand = null, over = null, spoken = null;
const say = (text) => { live.textContent = text; };
/** Once a second, only the figures that move; the rest ending redraws, once. */
function ticking() {
  clearInterval(hand);
  over = S.active ? C.restLeft(S.active, Date.now()) === 0 : null;
  if (!S.active) { spoken = null; return; }
  hand = setInterval(() => {
    const w = S.active;
    if (!w) { clearInterval(hand); return; }
    if (document.hidden) return;
    const left = C.restLeft(w, Date.now()), put = (id, text) => { const el = $(id); if (el && el.textContent !== text) el.textContent = text; };
    const ended = left === 0;
    // Not for one that ended while the phone was away.
    if (ended && over === false && w.rest && Date.now() - w.rest.endsAt < 5000 && S.settings.alert === "vibrate" && navigator.vibrate) navigator.vibrate([200, 100, 200]);
    if (ended !== over && over != null) paint();
    over = ended;
    announce(w, left);
    put("st-clock", clockLine(w));
    put("st-bar-clock", barLine(w));
    put("st-card-clock", cardLine(w));
    if (left) { put("st-rest-n", C.mmss(left)); const line = $("st-rest-line"); if (line) line.style.width = `${Math.min(100, left / Math.max(1, w.rest.total) * 100)}%`; }
  }, 500);
}
function announce(w, left) {
  const mark = left == null ? null : left === 0 ? 0 : left <= 10 ? 10 : left <= 30 ? 30 : 999;
  if (mark === spoken) return;
  const first = spoken == null;
  spoken = mark;
  if (mark == null || (first && mark === 0)) return;
  const next = C.currentSet(w);
  say(mark === 0 ? `Rest done.${next ? ` Next: ${next.exercise.name}, set ${next.index + 1}` : ""}` : `Rest, ${C.secondsWords(left)}`);
}

let lock = null;
async function awake() {
  const want = at === "workout" && !!S.active && S.settings.keepAwake && !document.hidden && "wakeLock" in navigator;
  if (!want) { if (lock) { lock.release().catch(() => {}); lock = null; } return; }
  if (lock && !lock.released) return;
  try { lock = await navigator.wakeLock.request("screen"); } catch { lock = null; /* a low battery refuses it */ }
}

// -- where we are -------------------------------------------------------------------------------------------------------

let at = null;                 // "workout", "finish" or "add" while one of the full screens is open
let page = null;               // the hash's own parts while one of the pages under the tabs is
let swapOf = null, cameFrom = null, lastTab = "#/today", inApp = false;

function paint(quiet = false) {
  const w = S.active;
  if (at === "workout" && w) { morph(full, activeHtml(w)); keepInView(w); }
  else if (at === "finish" && w) morph(full, finishHtml(w));
  else if (at) { if (!w) { leaveTo(lastTab); return; } }
  else if (page) drawPage();
  else H.repaint();
  returnBar();
  if (!quiet) ticking();
}
function leaveTo(hash) { location.replace(hash); }

const inPage = (html) => `<div class="st-page">${html}</div>`;
function drawPage() {
  const { screen, id, params } = page, from = params.get("from"), w = id && S.saved.find((x) => x.id === id);
  if (screen === "edit" && w && draft && draft.w.id === id) { morph($("screen"), inPage(editHtml(from))); return; }
  $("screen").innerHTML = inPage(screen === "exercises" ? exercisesHtml(tabOf(params.get("from") || "plan")) : screen === "exercise" ? historyHtml(params.get("key") || "", from, params.get("w"))
    : w ? savedHtml(w, from) : `${backTo(...TABS[tabOf(from)])}<p class="meta" style="font-size:15px">This workout isn’t in your log any more.</p>`);
}

/** The sign-in screen is up: nothing of this is, and whoever signs in is asked about first. The log stays, for when it is them. */
function signedOut() {
  asked = false;
  at = null; page = null;
  showFull(false);
  returnBar();
  awake();
}

/** Every change of screen comes through here first. True when it is one of these. */
export function route(screen, rest, params) {
  const wasAt = at;
  if (!asked) { asked = true; syncNow(); }
  const hash = location.hash || "#/today";
  if (screen !== "strength") {
    at = null; page = null; draft = null;
    lastTab = hash;
    inApp = true;
    showFull(false);
    returnBar();
    awake();
    return false;
  }
  H.claim();
  const [what = "", id] = rest, isFull = ["", "finish", "add"].includes(what);
  if (isFull) {
    page = null; draft = null;
    if (!S.active || (what === "finish" && !C.doneCount(S.active))) { leaveTo(S.active ? "#/strength" : lastTab); return true; }
    at = what || "workout";
    if (at === "workout" && !wasAt) { cameFrom = inApp; if (inApp) putActive(C.run(S.active, Date.now())); }
    // Back from adding or swapping an exercise, the list is where it was left.
    if (wasAt === "workout" && at !== "workout" && $("st-scroll")) leftAt = $("st-scroll").scrollTop;
    placed = false; swiped = null;
    if (at !== "add") swapOf = null;
    if (at === "finish") { feel = S.active.feel; unsaved = false; }
    if (at === "add") { query = ""; swapOf = params.get("swap"); if (swapOf && !S.active.exercises.some((e) => e.id === swapOf)) swapOf = null; }
    if (at !== "workout") known = known || new Set(S.active.exercises.map((e) => e.id));
    else if (!wasAt) known = null;
    full.innerHTML = "";
    showFull(true);
    if (at === "add") full.innerHTML = addHtml(S.active, S.active.exercises.find((e) => e.id === swapOf));
    if (at === "workout" && !wasAt) leftAt = null;
    paint();
    if (at === "add") full.focus();
  } else {
    at = null; inApp = true;
    showFull(false);
    H.tabs(tabOf(params.get("from") || (what === "exercises" ? "plan" : "")));
    page = { screen: what, id: id && decodeURIComponent(id), params };
    const w = page.id && S.saved.find((x) => x.id === page.id);
    draft = what === "edit" && w ? { w, title: w.title, minutes: String(Math.max(1, Math.round(w.clock / 60))) } : null;
    if (what === "edit" && w) $("screen").innerHTML = "";
    drawPage();
    if (what === "workout" && w) askWatch(w.date);
    returnBar();
  }
  awake();
  return true;
}
function showFull(on) {
  full.hidden = !on;
  document.body.classList.toggle("st-on", on);
  if (!on) full.innerHTML = "";
}
/** Back to the workout from a screen over it, without leaving that screen in the history. */
const toWorkout = () => (inApp || cameFrom != null ? history.back() : leaveTo("#/strength"));

// -- every press --------------------------------------------------------------------------------------------------------

const act = {
  start: () => { if (offered) begin(offered); },
  log: () => { closeSheet(); beginEmpty(); },
  "add-sets": beginAdding,
  resume: () => { closeSheet(); if (S.active) begin(null); },
  repeat: ({ id }) => { const w = S.saved.find((x) => x.id === id); closeSheet(); if (w) begin(C.repeatOf(w)); },
  run: () => { closeSheet(); if (runBuilder) runBuilder(); },
  minimise: () => { if (cameFrom) history.back(); else leaveTo("#/today"); },
  finish: askFinish,
  "to-finish": () => { closeSheet(); location.hash = "#/strength/finish"; },
  "to-workout": toWorkout,
  feel: ({ f }) => { feel = feel === f ? null : f; paint(true); },
  save: () => { const id = save(feel); if (id) { ticking(); at = null; leaveTo(savedHref(id, lastTab.startsWith("#/plan") || /from=plan/.test(lastTab) ? "plan" : "today")); } else paint(true); },
  tick: ({ e, s }) => {
    const x = S.active.exercises.find((y) => y.id === e), set = x.sets.find((y) => y.id === s);
    if (C.isDone(set)) { change((w) => C.untickSet(w, e, s)); return; }
    // A weight that was never given: asked for once, before the set is logged without one.
    if (x.load !== "body" && set.kg == null) { openPad(e, s, "weight", true); return; }
    change((w) => C.tickSet(w, e, s, Date.now()));
  },
  edit: ({ e, s, f }) => openPad(e, s, f),
  key: ({ n }) => { pad.typed = C.pressKey(padEntry().entry, n); inSheet(padHtml()); },
  nudge: ({ n }) => { const c = C.nudgeEntry(padEntry().entry, Number(n)); pad.typed = null; change((w) => C.editSet(w, pad.e, pad.s, c)); inSheet(padHtml()); },
  field: ({ f }) => { commit(); pad.field = f; inSheet(padHtml()); },
  "pad-done": () => closeSheet(),
  "pad-next": () => {
    if (padEntry().entry.field === "weight") { act.field({ f: "amount" }); return; }
    const { e, s, log } = pad;
    closeSheet();
    if (log) change((w) => C.tickSet(w, e, s, Date.now()));
  },
  "add-set": ({ e }) => change((w) => C.addSet(w, e)),
  add: () => { location.hash = "#/strength/add"; },
  pick: ({ n }) => {
    const p = picks[Number(n)], next = C.exerciseFrom(p, C.lastOf(S.saved, p), true);
    putActive(swapOf ? C.swapExercise(S.active, swapOf, next) : C.addExercise(S.active, next));
    say(`${p.name} added`);
    toWorkout();
  },
  "rest-less": () => change((w) => C.nudgeRest(w, -C.REST_STEP, Date.now())),
  "rest-more": () => change((w) => C.nudgeRest(w, C.REST_STEP, Date.now())),
  "rest-end": () => change(C.endRest),
  shut: () => closeSheet(),
  menu: () => openSheet(menuHtml()),
  "menu-back": () => inSheet(menuHtml()),
  name: () => { inSheet(`${sheetHead("Rename workout", { back: "menu-back" })}<input class="field" id="st-words" aria-label="Workout name" maxlength="60" autocomplete="off" value="${esc(S.active.title)}">${btn("Save name", "name-save", "light")}`); $("st-words").focus(); },
  "name-save": () => { const t = $("st-words").value; closeSheet(); change((w) => C.rename(w, t)); },
  "w-rest": () => inSheet(`${sheetHead("Default rest", { back: "menu-back" })}<p class="meta" style="font-size:15px">For this workout, where an exercise has no rest of its own. The one for every workout is in You, under Training settings.</p>${restRows(S.active.defaultRest, "w-rest-set")}`),
  "w-rest-set": ({ n }) => { closeSheet(); change((w) => ({ ...w, defaultRest: Number(n) })); },
  "ex-menu": ({ e }) => { menuOf = e; openSheet(exMenuHtml()); },
  "ex-menu-back": () => inSheet(exMenuHtml()),
  swap: () => { closeSheet(); location.hash = `#/strength/add?swap=${menuOf}`; },
  order: () => inSheet(orderHtml()),
  move: ({ e, n }) => place(e, placeOf(e) + Number(n)),
  "ex-kit": () => inSheet(kitHtml()),
  kit: ({ e }) => { menuOf = e; openSheet(kitHtml()); },
  "ex-kit-set": ({ n }) => { const kit = C.KITS.find((k) => k.id === n), e = menuEx(); closeSheet(); change((w) => C.setEquipment(w, e.id, kit, C.lastOf(S.saved, { ...e, equipment: kit.equipment }))); },
  "ex-rest": () => inSheet(`${sheetHead(exName(menuEx()), { kicker: "Rest time", back: "ex-menu-back" })}${restRows(menuEx().rest, "ex-rest-set", S.active.defaultRest)}`),
  "ex-rest-set": ({ n }) => { closeSheet(); change((w) => C.setExerciseRest(w, menuOf, n === "" ? null : Number(n))); },
  "ex-note": () => { inSheet(`${sheetHead(exName(menuEx()), { kicker: "Note", back: "ex-menu-back" })}<textarea class="field st-area" id="st-words" aria-label="Note for ${esc(menuEx().name)}" maxlength="300" placeholder="Slow on the way down">${esc(menuEx().note || "")}</textarea>${btn("Save note", "ex-note-save", "light")}`); $("st-words").focus(); },
  "ex-note-save": () => { const t = $("st-words").value; closeSheet(); change((w) => C.setNote(w, menuOf, t)); },
  "del-set": ({ e, s }) => { swiped = null; change((w) => C.removeSet(w, e, s)); say("Set deleted"); },
  "less-set": () => { const e = menuEx(); closeSheet(); change((w) => C.removeSet(w, e.id, e.sets[e.sets.length - 1].id)); },
  "ex-remove": () => { closeSheet(); change((w) => C.removeExercise(w, menuOf)); },
  "ask-discard": () => { closeSheet(); if (S.active) askDiscard(); },
  discard: () => { closeSheet(); putActive(null); if (at) { at = null; leaveTo(lastTab); } else paint(); ticking(); },
  "edit-feel": ({ f }) => { draft.w = { ...draft.w, feel: draft.w.feel === f ? null : f }; drawPage(); },
  "edit-take": ({ e, s }) => { draft.w = withSets(draft.w, e, (sets) => sets.filter((x) => x.id !== s)); drawPage(); },
  "edit-save": () => {
    const mins = C.readNumber(draft.minutes), was = Math.max(1, Math.round(draft.w.clock / 60));
    // The minutes only where they were changed: the seconds of the real clock stay otherwise.
    const w = { ...C.rename(draft.w, draft.title), clock: mins && mins !== was ? Math.round(mins * 60) : draft.w.clock };
    update(w);
    leaveTo(savedHref(w.id, page.params.get("from")));
  },
  "ask-delete": () => question("Delete this workout?", "It goes from your workouts and your exercise history, on every device. It can’t be undone.", [btn("Keep it", "shut", "light", "data-first"), btn("Delete workout", "delete", "st-red")]),
  delete: () => { closeSheet(); const { id } = draft.w, tab = TABS[tabOf(page.params.get("from"))][0]; draft = null; remove(id); leaveTo(tab); },
  "set-open": ({ n }) => { opened = opened === n ? "" : n; morph($("st-settings"), settingsHtml()); },
  "set-rest": ({ n }) => { setSettings({ defaultRest: Number(n) }); morph($("st-settings"), settingsHtml()); },
  "set-step": ({ n }) => { setSettings({ step: { ...S.settings.step, [unit()]: Number(n) } }); morph($("st-settings"), settingsHtml()); },
  "set-alert": () => { const on = S.settings.alert !== "vibrate"; setSettings({ alert: on ? "vibrate" : "off" }); if (on) navigator.vibrate(80); morph($("st-settings"), settingsHtml()); },
  "set-awake": () => { setSettings({ keepAwake: !S.settings.keepAwake }); morph($("st-settings"), settingsHtml()); },
};

// -- from app.js --------------------------------------------------------------------------------------------------------

/** What signing out here would lose, in a sentence; empty when nothing. */
function onlyHere() {
  const n = C.pendingCount(S.sync) + (S.active ? 1 : 0);
  return n ? `${n === 1 ? "A strength workout is" : `${n} strength workouts are`} only ${here()}. Signing out deletes ${n === 1 ? "it" : "them"}.` : "";
}
function reset() {
  account += 1;
  asked = false;
  going = null;
  clearTimeout(timer);
  Object.values(KEY).forEach((k) => H.store.drop(k));
  load();
  at = null; page = null; draft = null; recorded = null; unsaved = false; cutOff = false;
  recordings.clear();
  showFull(false);
  ticking();
  returnBar();
  awake();
}

export function start(core, host) {
  C = core; H = host; ({ esc, $ } = host);
  const seen = load();
  const away = (since) => { if (S.active && since != null && Date.now() - since > C.AWAY_PAUSE_MS) putActive(C.pause(S.active, since)); };
  away(seen);
  const el = (cls, attrs = {}) => { const x = document.createElement("div"); x.className = cls; Object.assign(x, attrs); document.body.appendChild(x); return x; };
  bar = el("st-bar-wrap", { hidden: true });
  full = el("st-full", { hidden: true, tabIndex: -1 });
  live = el("sr-only");
  live.setAttribute("role", "status");
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest && ev.target.closest("[data-st]");
    if (!b || b.disabled) return;
    ev.preventDefault();
    act[b.dataset.st](b.dataset);
  });
  let left = null;
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { left = Date.now(); if (S.active) putActive(S.active); return; }
    away(left);
    left = null;
    // A rest that ended while the phone was away is over; the bar says so without a buzz.
    if (S.active) paint();
    awake();
    syncNow();
  });
  window.addEventListener("online", () => { paint(true); syncNow(); });
  window.addEventListener("offline", () => paint(true));
  // Another tab of this browser changed the log.
  window.addEventListener("storage", (ev) => { if (Object.values(KEY).includes(ev.key) || ev.key === null) { load(); paint(); } });
  ticking();
  returnBar();
}

export const views = { today, session, card, progressCard, settings, logged, loggedLine: (w) => C.loggedLine(w), savedHref, loggedHref, activity, logLink, newWorkout, onlyHere, reset, syncNow, signedOut };
