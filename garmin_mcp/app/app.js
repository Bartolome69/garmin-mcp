// Daash app: Today and the session screen, over /app/api.
// No AI in here. Ask Claude opens Claude with the context filled in. The one
// exception is the Chat pilot (below), shown only to the people the server allows.

const API = "/app/api/";
// Which build of the app this is, from the address the page loaded it by
// (Nov 15: a phone kept the old screen open after a deploy and drew a ride's
// new figures with the old labels). Every answer says the build that's live;
// when they differ, the app reloads at the next change of screen or return.
const BUILD = new URL(import.meta.url).searchParams.get("v") || "";
let outdated = false;
function reloadIfOutdated() {
  if (!outdated) return false;
  try {
    // Once a minute at most, so a cache that keeps serving the old copy can't loop.
    if (Date.now() - Number(sessionStorage.getItem("daash-reloaded") || 0) < 60000) return false;
    sessionStorage.setItem("daash-reloaded", String(Date.now()));
  } catch { /* storage refused: reload anyway, the guard is a nicety */ }
  location.reload();
  return true;
}
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode: signed in for this tab only */ } },
  drop(k) { try { localStorage.removeItem(k); } catch { /* nothing to drop */ } },
};
const memory = {};
// Dec 19: where this account's runs come from. Garmin, or Intervals.icu, Suunto or Polar for an
// account signed up with one of those (the server sends source_name on Today, Plan and You).
const SRC = () => store.get("daash.src") || "Garmin";
const onGarmin = () => SRC() === "Garmin";
const CAL = () => (SRC() === "Intervals.icu" ? "your Intervals.icu calendar" : "your Garmin calendar");
// Where a change to a session lands: the watch, or (Dec 19) the Intervals.icu calendar, which
// passes it on to the device when that's turned on there. FOLLOWS: the sentence a move ends with.
const WATCH = () => (onGarmin() ? "your watch" : CAL());
const FOLLOWS = () => (onGarmin() ? "The watch follows." : `${CAL().replace(/^y/, "Y")} follows.`);
// How a session on that calendar reaches the wrist.
const TO_WRIST = () => (onGarmin() ? "and your watch" : "which sends it on to your device when that's turned on there");
function noteSource(d) { if (d && typeof d.source_name === "string" && d.source_name) store.set("daash.src", d.source_name); }
// Dec 21: the browser's storage is the one copy of the sign-in, shared by every tab and the
// installed window. It used to be read from this tab's memory first, so a tab that had renewed
// once kept its own pair: when another tab renewed after it, the server retired that pair, and
// this tab's next renewal was refused and signed every tab out (desktop, where links from the
// chat open a new tab each time). Memory is only used when storage won't keep a value.
const token = {
  get access() { return memory.pinned ? memory.access : store.get("daash.access"); },
  get refresh() { return memory.pinned ? memory.refresh : store.get("daash.refresh"); },
  save(t) {
    memory.access = t.access_token;
    if (t.refresh_token) memory.refresh = t.refresh_token;
    const kept = keep("daash.access", t.access_token) && (!t.refresh_token || keep("daash.refresh", t.refresh_token));
    // Storage refused it (private window, or full): this tab carries on from memory alone.
    memory.pinned = !kept;
    // Survives sign-out, so this device keeps the returning sign-in order.
    store.set("daash.had_session", "1");
  },
  clear() { delete memory.access; delete memory.refresh; delete memory.pinned; store.drop("daash.access"); store.drop("daash.refresh"); store.drop("daash.pilot"); store.drop("daash.coach_q"); store.drop("daash.src"); cache.clear(); },
};
// Write one sign-in value and check it stuck. A full storage (screens kept for a quick open
// take most of it) used to drop a renewed token silently and leave the old, retired one behind.
function keep(k, v) {
  store.set(k, v);
  if (store.get(k) === v) return true;
  try { cache.clear(); } catch { /* nothing kept yet */ }
  store.set(k, v);
  return store.get(k) === v;
}

// -- small helpers ------------------------------------------------------------

const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const svg = (body, size = 18, extra = "") => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" ${extra}>${body}</svg>`;
const ICON = {
  right: (s = 18, c = "") => svg('<path d="m9 18 6-6-6-6"/>', s, c ? `style="color:${c}"` : ""),
  left: () => svg('<path d="m15 18-6-6 6-6"/>'),
  down: () => svg('<path d="m6 9 6 6 6-6"/>', 16),
  out: () => svg('<path d="M7 17 17 7"/><path d="M7 7h10v10"/>', 14, 'stroke-width="2.2"'),
  check: (s = 12) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" style="stroke:var(--on-tag)" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>`,
  watch: (s = 18) => svg('<circle cx="12" cy="12" r="6"/><polyline points="12 10 12 12 13 13"/><path d="m16.13 7.66-.81-4.05a2 2 0 0 0-2-1.61h-2.68a2 2 0 0 0-2 1.61l-.78 4.05"/><path d="m7.88 16.36.8 4a2 2 0 0 0 2 1.61h2.72a2 2 0 0 0 2-1.61l.81-4.05"/>', s),
  grip: () => svg('<circle cx="9" cy="6" r="1.4"/><circle cx="15" cy="6" r="1.4"/><circle cx="9" cy="12" r="1.4"/><circle cx="15" cy="12" r="1.4"/><circle cx="9" cy="18" r="1.4"/><circle cx="15" cy="18" r="1.4"/>', 14),
  share: (size = 16) => svg('<path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8"/><polyline points="16 6 12 2 8 6"/><line x1="12" x2="12" y1="2" y2="15"/>', size),
  save: () => svg('<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/>', 16),
  today: () => svg('<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>', 20),
  plan: () => svg('<rect width="18" height="18" x="3" y="4" rx="2"/><path d="M16 2v4"/><path d="M8 2v4"/><path d="M3 10h18"/>', 20),
  crew: () => svg('<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>', 20),
  progress: () => svg('<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="m19 9-5 5-4-4-3 3"/>', 20),
  you: () => svg('<circle cx="12" cy="8" r="5"/><path d="M20 21a8 8 0 0 0-16 0"/>', 20),
  chat: () => svg('<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>', 20),
};
const FACE = ["var(--long)", "var(--easy)", "var(--hard)", "var(--strength)"];

let toastTimer;
// An action (Nov 21: Undo after Not feeling 100%) keeps the toast up long enough to reach it.
function toast(message, action) {
  if (!message) return;  // a change Daash Pro stopped: its card says why
  const el = $("toast");
  el.textContent = message;
  if (action) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "toast-action"; b.textContent = action.label;
    b.onclick = () => { el.hidden = true; clearTimeout(toastTimer); action.run(); };
    el.appendChild(b);
  }
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, action ? 10000 : 2800);
}

function isoToday() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

// -- sign-in: Daash's own OAuth 2.1, the same account the connector uses ------

const CALLBACK = `${location.origin}/app/callback`;

function b64url(bytes) {
  return btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

// Daash's own app is a client of its own on the server (oauth.APP_CLIENT_ID),
// so its sign-ins skip the consent page that third-party apps get.
const CLIENT_ID = "daash-app";

async function signIn() {
  const id = CLIENT_ID;
  const verifier = b64url(crypto.getRandomValues(new Uint8Array(48)));
  const challenge = b64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
  const state = b64url(crypto.getRandomValues(new Uint8Array(16)));
  sessionStorage.setItem("daash.pkce", JSON.stringify({ verifier, state, back: location.hash || "#/today", at: Date.now() }));
  const q = new URLSearchParams({ response_type: "code", client_id: id, redirect_uri: CALLBACK, code_challenge: challenge,
    code_challenge_method: "S256", state, resource: `${location.origin}/mcp` });
  location.assign(`/authorize?${q}`);
}

// Back from Garmin's sign-in. Null when it worked, else what to say on the sign-in screen. Dec 28:
// each way it can go wrong is counted, as one word from a fixed list (app.py CALLBACK_REASONS).
async function finishSignIn() {
  const q = new URLSearchParams(location.search);
  let saved = {}, storage = true;
  try {
    const kept = sessionStorage.getItem("daash.pkce");
    sessionStorage.removeItem("daash.pkce");
    try { saved = JSON.parse(kept || "{}") || {}; } catch { saved = {}; }
  } catch { storage = false; }
  const failed = (reason, said = "That sign-in didn't complete. Try again.") => {
    history.replaceState(null, "", `/app/${saved.back || "#/today"}`);
    noteCallbackFailed(reason);
    return said;
  };
  if (q.get("error") === "access_denied") return failed("access_denied", "Sign-in cancelled.");
  if (q.get("error")) return failed("token_failed");
  if (!storage) return failed("storage_unavailable");
  if (!saved.state || !q.get("state") || !q.get("code")) return failed("missing_state");
  if (q.get("state") !== saved.state) return failed("state_mismatch");
  let res;
  try {
    res = await fetch("/token", {
      method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ grant_type: "authorization_code", code: q.get("code"), redirect_uri: CALLBACK,
        client_id: CLIENT_ID, code_verifier: saved.verifier }),
    });
  } catch {
    return failed("network_error", "Daash didn't answer. Check your connection and try again.");
  }
  const got = res.ok ? await res.json().catch(() => null) : null;
  if (!got || !got.access_token) return failed("token_failed");
  history.replaceState(null, "", `/app/${saved.back || "#/today"}`);
  token.save(got);
  // took: how long the sign-in was, so the server can tell an account made during it from one that was there.
  track("signed_in", { method: "garmin", ...visitUtm, ...(saved.at ? { took: Math.max(0, Math.round((Date.now() - saved.at) / 1000)) } : {}) });
  return null;
}
// No token yet, so it goes the sign-in page's way. A word and the campaign: never the address, code or state.
function noteCallbackFailed(reason) {
  try {
    fetch(API + "sign-in/event", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "app_signin_callback_failed", reason, visitor: visitId(), ...visitUtm }) }).catch(() => {});
  } catch { /* counting only */ }
}

// What only the page sees, for the app's analytics: never what a screen showed.
function track(name, properties = {}) {
  if (!token.access) return;
  fetch(API + "event", {
    method: "POST", keepalive: true,
    headers: { Authorization: `Bearer ${token.access}`, "Content-Type": "application/json", "X-Daash-Layout": desktop() ? "desktop" : "phone",
      ...(homeScreen() ? { "X-Daash-Home": "1" } : {}) },
    body: JSON.stringify({ name, properties }),
  }).catch(() => {});
}

// Ask Claude or ChatGPT, and Share this run, wherever they appear.
document.addEventListener("click", (e) => {
  const link = e.target.closest && e.target.closest("a[href]");
  // The Ask sheet's own links are counted as its choice (ask_chosen), not as another Ask.
  if (!link || link.closest(".sheet")) return;
  const where = (location.hash.replace(/^#\/?/, "").split(/[/?]/)[0]) || "today";
  if (/^https:\/\/(claude\.ai|chatgpt\.com)\//.test(link.href)) {
    track("ask_clicked", { to: link.href.includes("chatgpt") ? "chatgpt" : "claude", where,
      opens: link.dataset.app ? (store.get("daash.opens") || "app") : "web" });
  } else if (link.href.includes("/share/#")) {
    track("share_clicked", { where });
  }
}, true);
window.addEventListener("appinstalled", () => {
  track("installed");
  if (PWA && !store.get(INSTALLED)) track("pwa_installed", { platform: phoneKind() || "desktop", via: "browser" });
  store.set(INSTALLED, "1");
  const card = document.getElementById("nudge");
  if (card) card.remove();
});

// Renew the sign-in after `refused` (the access token a request was turned away with).
// True: there is a working token to try again with. False: the server refused the renewal for
// good, so the person has to sign in again. Throws when Daash didn't answer: a restart or a
// dropped connection is not a reason to sign anyone out (Dec 21: it used to be).
// One renewal at a time across every tab (Web Locks), and none when another tab has already
// renewed, so two tabs never spend the same refresh token against each other.
let renewing = null;
function refreshed(refused) {
  if (!renewing) {
    const run = () => renew(refused);
    renewing = (navigator.locks ? navigator.locks.request("daash-renew", run) : run())
      .finally(() => { renewing = null; });
  }
  return renewing;
}
async function renew(refused) {
  if (token.access && token.access !== refused) return true;  // renewed already, here or in another tab
  const spent = token.refresh;
  if (!spent) return false;
  let res;
  try {
    res = await fetch("/token", {
      method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ grant_type: "refresh_token", refresh_token: spent, client_id: CLIENT_ID }),
    });
  } catch {
    throw new Error("Daash didn't answer. Try again in a moment.");
  }
  if (res.ok) {
    token.save(await res.json());
    return true;
  }
  // Another tab renewed while this one was asking (a browser without Web Locks): use its pair.
  if (token.refresh && token.refresh !== spent) return true;
  if (res.status === 400 || res.status === 401) {
    noteSignedOut("renewal_refused");
    return false;
  }
  throw new Error("Daash didn't answer. Try again in a moment.");
}
// The app signing someone out by itself, so it shows up somewhere (Dec 21). No token by then,
// so it goes the sign-in page's way.
function noteSignedOut(reason) {
  try {
    fetch(API + "sign-in/event", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "app_signed_out", reason, tabs: navigator.locks ? "locked" : "unlocked", visitor: visitId() }) }).catch(() => {});
  } catch { /* counting only */ }
}

class SignedOut extends Error {}
// The screen a pull to refresh is fetching afresh (below), until its request goes.
let pullFresh = null;

// -- units (Nov 30): the server says whether the person's Garmin is set to miles, on every answer.
// Distances arrive in km; D() shows one in the person's unit and U() names it. Remembered, so the
// first screen drawn from a kept copy already says the right one.
const KM_PER_MI = 1.609344;
let MILES = false;
try { MILES = localStorage.getItem("daash-miles") === "1"; } catch (e) { /* private window: km until told */ }
function setUnits(mi) {
  if (mi === MILES) return;
  MILES = mi;
  try { localStorage.setItem("daash-miles", mi ? "1" : "0"); } catch (e) { /* kept for this visit only */ }
}
function U() { return MILES ? "mi" : "km"; }
// A distance in km moved by whole units of the person's own: +5 is five km, or five miles for a person on miles.
// Held in km underneath (to 2 decimals), so a stored plan never knows which they use.
function stepKm(km, delta) {
  if (!MILES) return km + delta;
  return Math.round((Math.round(Number(D(km)) || 0) + delta) * KM_PER_MI * 100) / 100;
}
// What a person typed, in their unit, as whole km.
function typedKm(value) { return MILES ? Math.round(Number(value) * KM_PER_MI) : Math.round(Number(value)); }
// A distance in km, as a number in the person's unit, to one decimal; anything else (a dash, a sentence) as it is.
function D(km) {
  if (!MILES) return km;
  if (km === null || km === undefined || km === "" || (typeof km !== "number" && !/^\d+(\.\d+)?$/.test(String(km)))) return km;
  return Math.round(Number(km) / KM_PER_MI * 10) / 10;
}

// The phone's calendar day, YYYY-MM-DD. The same day the server is told (X-Daash-Today).
function phoneDay(d = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function dayBefore(day) {
  const d = new Date(`${day}T12:00:00`);
  d.setDate(d.getDate() - 1);
  return phoneDay(d);
}

// The phone's own date and time zone, sent with every call so "today" is the runner's day wherever they are
// (the server uses it within a day of its own clock, else the stored zone). Never anything else about the person.
function clockHeaders() {
  const out = {};
  try {
    out["X-Daash-Today"] = phoneDay();
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (zone) out["X-Daash-Timezone"] = zone;
  } catch (e) { /* no Intl: the server falls back to the stored zone */ }
  return out;
}

async function api(path, options = {}, retry = true) {
  // A session moved here is a moment the app earned its place (pwa-v2).
  if (options.method === "POST" && /^session\/[\d-]+\/move$/.test(path)) {
    const done = apiCall(path, options, retry);
    done.then(() => { setTimeout(() => installMoment("edit"), 1500); setTimeout(backMoment, 3200); }, () => {});
    return done;
  }
  return apiCall(path, options, retry);
}

async function apiCall(path, options = {}, retry = true) {
  const from = options.ahead ? null : cameFrom;
  const link = options.ahead ? null : cameLink;
  if (from) cameFrom = null;
  if (link) cameLink = null;
  // One request per pull goes past the server's memory: the pulled screen's own.
  const pulled = !!pullFresh && !options.ahead && path.split(/[/?]/)[0] === pullFresh;
  if (pulled) pullFresh = null;
  const sent = token.access;
  const res = await fetch(API + path, {
    ...options,
    headers: { Authorization: `Bearer ${sent}`, "X-Daash-Layout": desktop() ? "desktop" : "phone", ...clockHeaders(),
      // Opened from the home screen rather than a browser tab (Nov 10: who keeps it).
      ...(homeScreen() ? { "X-Daash-Home": "1" } : {}),
      // Fetched ahead of a tap: not counted as a screen opened.
      ...(options.ahead ? { "X-Daash-Ahead": "1" } : {}),
      ...(from ? { "X-Daash-From": from } : {}),
      // Which link in an email it was (Nov 16: primary_button, day_row).
      ...(link ? { "X-Daash-Link": link } : {}),
      // Pulled down to refresh: Garmin's latest, past the server's memory.
      ...(pulled ? { "X-Daash-Fresh": "1" } : {}),
      ...(options.body ? { "Content-Type": "application/json" } : {}) },
  });
  const live = res.headers.get("X-Daash-Build");
  if (BUILD && live && live !== BUILD) outdated = true;
  const units = res.headers.get("X-Daash-Units");
  if (units) setUnits(units === "mi");
  if (res.status === 401) {
    if (retry && await refreshed(sent)) return api(path, options, false);
    if (!retry) noteSignedOut("refused_after_renewal");
    token.clear();
    throw new SignedOut();
  }
  const body = await res.json().catch(() => ({ error: "Daash didn't answer. Try again in a moment." }));
  if (!res.ok || body.error) {
    const err = new Error(body.error || "Something went wrong.");
    err.status = res.status;
    err.body = body;  // what else the answer said, as Not feeling 100%'s watch_failed (Nov 21)
    throw err;
  }
  // A change on Garmin: what the screens showed of the plan is out of date.
  // (A read sent as a POST, like the plan builder's answers, changes nothing.)
  if (options.method === "POST" && !options.read) { epoch++; inflight.clear(); cache.clear(); }
  return body;
}

// -- snappy: every screen opens on its last copy, then catches up ---------------
// Each answer is kept, in memory and on the phone, and a screen draws from it
// at once while the fresh one is fetched; it redraws only if something
// changed. Asked twice at once (a prefetch, then a tap), one request serves
// both. An edit forgets what it could have changed.
const CACHE_PREFIX = "daash.c.";
const CACHE_MAX = 40;
const cache = {
  mem: new Map(),
  // A kept copy from an earlier visit has no trial card: only the server knows if it was closed since, here or elsewhere.
  get(path) {
    if (this.mem.has(path)) return this.mem.get(path);
    const raw = store.get(CACHE_PREFIX + path);
    if (!raw) return null;
    try { const hit = JSON.parse(raw); if (path === "you" && hit && !hit.sections) return null; if (hit && hit.pro && hit.pro.trial) hit.pro.trial.card = null; this.mem.set(path, hit); return hit; } catch { return null; }
  },
  put(path, value) {
    this.mem.set(path, value);
    store.set(CACHE_PREFIX + path, JSON.stringify(value));
    const keys = (store.get(CACHE_PREFIX + "#") || "").split("\n").filter((k) => k && k !== path);
    keys.push(path);
    while (keys.length > CACHE_MAX) store.drop(CACHE_PREFIX + keys.shift());
    store.set(CACHE_PREFIX + "#", keys.join("\n"));
  },
  drop(test) {
    const keys = (store.get(CACHE_PREFIX + "#") || "").split("\n").filter(Boolean);
    const keep = keys.filter((k) => !test(k));
    keys.filter((k) => test(k)).forEach((k) => { store.drop(CACHE_PREFIX + k); this.mem.delete(k); });
    [...this.mem.keys()].filter(test).forEach((k) => this.mem.delete(k));
    store.set(CACHE_PREFIX + "#", keep.join("\n"));
  },
  clear() { this.drop(() => true); },
};
const inflight = new Map();
// Bumped by every edit, so an answer fetched before it isn't kept after it.
let epoch = 0;
function fresh(path, ahead = false) {
  const going = inflight.get(path);
  if (going) {
    // A tap that lands on a fetch started ahead of it (a finger on the row, the
    // tabs warmed): the server didn't count that fetch as a screen opened, so
    // the page says it was, once.
    if (!ahead && going.ahead && !going.seen) {
      going.seen = true;
      const screen = path.split(/[/?]/)[0];
      going.p.then(() => track("viewed", { screen, ok: true }), () => track("viewed", { screen, ok: false }));
    }
    return going.p;
  }
  const asked = epoch;
  // Kept only while it is still the request for this screen: one given up on (giveUpWaiting) never lands over a newer answer.
  const p = api(path, { ahead }).then((d) => { if (asked === epoch && inflight.get(path)?.p === p) cache.put(path, d); return d; })
    .finally(() => { if (inflight.get(path)?.p === p) inflight.delete(path); });
  inflight.set(path, { p, ahead });
  return p;
}
// Dec 22: a phone that slept, or changed networks, can hold a request that never ends, and every later ask joined it,
// so not even a pull got through. A pull, a Try again and coming back to the app ask anew.
function giveUpWaiting() { inflight.clear(); }
// How long someone waited (Nov 15): from opening the app to its first screen
// drawn, once per open. Opens that went through the sign-in screen aren't
// counted, as that time is typing. Whether the screen came from the saved copy,
// and whether the script came from the phone or the network, say why.
let readyTold = false, signInSeen = false;
const workerAtOpen = !!navigator.serviceWorker?.controller;
function ready(path, saved) {
  if (readyTold || signInSeen) return;
  readyTold = true;
  const script = (performance.getEntriesByType?.("resource") || []).find((r) => /\/app\/app\.js/.test(r.name));
  const size = script && typeof script.transferSize === "number" ? script.transferSize : null;
  track("ready", {
    ms: Math.round(performance.now()), screen: path.split(/[/?]/)[0], saved: !!saved,
    shell: size == null ? undefined : size === 0 ? "phone" : "network",
    worker: workerAtOpen, net: navigator.connection?.effectiveType,
    source: openedFrom || undefined,
    ...visitSaid(),
  });
}
let showing = 0;
// What is drawn now, for the strength log to draw again when it changes (no fetch).
let drawn = null;
// Set by route(true), after an edit: the screen stays put while it catches up.
let calm = false;
// Draw a screen from its last copy, then from Garmin's answer if it differs.
// quiet: with no copy, keep what's on screen rather than the skeleton (after
// an edit, whose result is already drawn).
async function show(path, render, onFail, quiet = false) {
  const mine = ++showing;
  const hit = cache.get(path);
  drawn = null;
  if (hit) { noteSource(hit); notePro(path, hit); render(hit, true); drawn = { mine, again: () => render(hit, true) }; ready(path, true); } else if (!quiet && !calm) loading();
  try {
    const d = await fresh(path);
    noteSource(d);
    notePro(path, d);
    if (mine !== showing) return;
    // The same answer needs no redraw, unless the screen says it is still updating (Dec 22).
    if (hit && !document.querySelector("#screen > .updating") && JSON.stringify(hit) === JSON.stringify(d)) return;
    // Not under a finger mid-drag: the redraw waits for the drop.
    if (dragging) return;
    const y = window.scrollY;
    render(d, false);
    drawn = { mine, again: () => render(d, false) };
    ready(path, false);
    if (hit) window.scrollTo(0, y);
  } catch (e) {
    if (e instanceof SignedOut) return route();
    if (mine !== showing) return;
    if (updatingFailed()) return;
    if (hit) toast(`Couldn't reach ${SRC()} just now. This is the last copy.`);
    else if (!navigator.onLine && cache.get("plan") && !path.startsWith("plan")) {
      // Offline with nothing saved for this screen: the week as it last loaded (Nov 26).
      toast("You're offline. This is your plan as it last loaded.");
      location.hash = "#/plan";
    } else onFail(e);
  }
}
// The other tabs, fetched once the first screen is up, so a tap is instant.
let warmed = false;
function warm() {
  if (warmed) return;
  warmed = true;
  const go = () => {
    // Not Progress: its first answer reads 12 weeks of runs and the whole plan, too much for a screen that may not be opened.
    ["today", "plan", "you"].forEach((p) => { if (!inflight.has(p) && !cache.get(p)) fresh(p, true).catch(() => {}); });
    // And the next few sessions on screen, the ones most likely tapped.
    [...new Set([...document.querySelectorAll('#screen a[href^="#/session/"]')].map((a) => apiPathFor(a.getAttribute("href"))))]
      .filter((p) => p && !cache.get(p)).slice(0, 3).forEach((p) => fresh(p, true).catch(() => {}));
  };
  (window.requestIdleCallback || ((f) => setTimeout(f, 600)))(go);
}
// A finger on a session or a run starts its fetch before the tap lands.
function apiPathFor(href) {
  const m = (href || "").match(/#\/(session|run)\/([^?]+)(?:\?(.*))?/);
  if (!m) return null;
  if (m[1] === "run") return `run/${encodeURIComponent(m[2])}`;
  const sid = new URLSearchParams(m[3] || "").get("sid");
  return `session/${m[2]}${sid ? `?schedule_id=${encodeURIComponent(sid)}` : ""}`;
}
document.addEventListener("pointerdown", (e) => {
  const a = e.target.closest && e.target.closest('a[href^="#/session/"], a[href^="#/run/"]');
  const path = a && apiPathFor(a.getAttribute("href"));
  if (path && !cache.get(path)) fresh(path, true).catch(() => {});
}, { passive: true });

// -- shared parts (also what the chat cards draw) -----------------------------

function shapeBar(segments, height = 22, labels = true) {
  if (!segments || !segments.length) return "";
  const total = segments.reduce((a, s) => a + s.w, 0);
  const bars = segments.map((s) => `<span class="bg-${esc(s.colour)}" style="flex-grow:${s.w};height:${Math.round(s.h * height / 20)}px"></span>`).join("");
  const text = labels ? `<div class="shape-labels" aria-hidden="true">${segments.map((s) => `<span style="flex-grow:${s.w}">${s.w / total > 0.09 ? esc(s.label) : ""}</span>`).join("")}</div>` : "";
  return `<div class="stack-tight"><div class="shape" style="height:${height}px" role="img" aria-label="Shape of the session">${bars}</div>${text}</div>`;
}

function askLink(data, label, coachLabel) {
  const app = data.assistant === "ChatGPT" ? "chatgpt" : "claude";
  const name = data.assistant === "ChatGPT" ? "ChatGPT" : "Claude";
  // No question to ask, no button: an empty link reopens the app on Today.
  if (!data.ask?.[app]) return { href: null, name, html: "" };
  const inApp = app === "claude" && data.ask?.claude_app ? ` data-app="${esc(data.ask.claude_app)}"` : "";
  const href = data.ask?.[app];
  if (coachOn(data)) {
    // The Coach pilot: Ask the coach first, and the way to Claude or ChatGPT, unchanged, under it.
    const open = `<a class="ask-open" href="${esc(href)}" target="_blank" rel="noopener"${inApp}>Open in ${name}${ICON.out()}</a>`;
    return { href, name, coach: true, open, button: coachButton(data.coach, undefined, coachLabel),
      html: `<span class="ask-coach">${coachButton(data.coach, undefined, coachLabel)}${open}</span>` };
  }
  return { href, name, html: `<a class="pill red tall" href="${esc(href)}" target="_blank" rel="noopener"${inApp}>${esc(label || `Ask ${name}`)}${ICON.out()}</a>` };
}

// -- Ask the coach (Nov 29) ----------------------------------------------------
// For the Chat pilot's people only (CHAT below), every Ask is Ask the coach: it
// opens Coach with a question in the box, worded by the server (data.coach), for
// the person to edit and send. Nothing is sent until they tap Send. Open in
// Claude or ChatGPT under it does what Ask always did. Without the pilot, or on
// an answer from before it (no data.coach), the screens are as they were.
const coachOn = (data) => CHAT && !!data?.coach?.text;

function coachButton(q, cls = "pill red tall", label = "Ask the coach") {
  const context = q.context ? ` data-coach-context="${esc(JSON.stringify(q.context))}"` : "";
  return `<button type="button" class="${cls}" data-coach="${esc(q.text)}"${context}>${esc(label)}</button>`;
}

// Whether what's sent is still Ask the coach's question: most of its words are still there.
function stillAsked(sent, asked) {
  const words = (s) => String(s || "").toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
  const said = new Set(words(sent));
  const want = words(asked);
  return want.length > 0 && want.filter((w) => said.has(w)).length / want.length >= 0.6;
}

const screenName = () => (location.hash.replace(/^#\/?/, "").split(/[/?]/)[0]) || "today";

// Where the Coach was opened from, for coach_opened (Dec 5): one of today, plan, run, tab. Set by the
// tap that opens it; "tab" when nothing did. Only the word is sent, never what's typed.
let COACH_ENTRY = "tab";
let coachOpen = false;
const coachEntryFor = (where) => (where === "today" ? "today"
  : /^(plan|block|week|build|plan_chat|plan-chat)/.test(where || "") ? "plan"
  : /^(run|session)/.test(where || "") ? "run" : "tab");

function askCoach(text, context, where) {
  track("ask_coach_clicked", { where });
  COACH_ENTRY = coachEntryFor(where);
  CS.draft = text;
  CS.ask = { where, context: context || null, text };
  CS.focus = true;
  if (/^#\/(chat|coach)\b/.test(location.hash)) route(); else location.hash = "#/chat";
}

document.addEventListener("click", (e) => {
  const entry = e.target.closest && e.target.closest("[data-coach-entry]");
  if (entry) COACH_ENTRY = entry.dataset.coachEntry;
  const b = e.target.closest && e.target.closest("[data-coach]");
  if (!b || !CHAT) return;
  e.preventDefault();
  let context = null;
  try { context = b.dataset.coachContext ? JSON.parse(b.dataset.coachContext) : null; } catch { context = null; }
  askCoach(b.dataset.coach, context, b.dataset.where || screenName());
});

// Ask Claude opens Claude's desktop app when it's there. A page can't ask
// whether an app is installed, so it tries the app's claude:// link and
// watches for the page losing focus, which is what opening an app does. If
// nothing takes it within a second, the web link opens instead, and that
// answer is remembered: You lets the person switch it back.
const OPENS = "daash.opens";
const onComputer = () => !/Android|iPhone|iPad|iPod/i.test(navigator.userAgent) && !window.matchMedia("(pointer: coarse)").matches;

function openAssistant(appUrl, webUrl) {
  if (!appUrl || !onComputer() || store.get(OPENS) === "web") {
    window.open(webUrl, "_blank", "noopener");
    return;
  }
  let left = false;
  const away = () => { left = true; };
  window.addEventListener("blur", away);
  document.addEventListener("visibilitychange", away);
  location.href = appUrl;
  setTimeout(() => {
    window.removeEventListener("blur", away);
    document.removeEventListener("visibilitychange", away);
    if (left) { store.set(OPENS, "app"); return; }
    store.set(OPENS, "web");
    const opened = window.open(webUrl, "_blank", "noopener");
    if (!opened) toast("The Claude app didn't open. Ask Claude again to open it in the browser.");
  }, 1000);
}

document.addEventListener("click", (e) => {
  const link = e.target.closest && e.target.closest("a[data-app]");
  if (!link || e.metaKey || e.ctrlKey || e.shiftKey || e.button > 0) return;
  e.preventDefault();
  openAssistant(link.dataset.app, link.href);
});

// Ask Claude or ChatGPT: back to the chat they already have, or a new one.
// Every Ask used to open a new chat, and people ended up with dozens of
// threads (Nov 6). Daash can't see anyone's chats, so Back to my chat copies
// the question and opens either the chat they saved here or their list of
// chats, to paste it in.
const ASK_LINK = /^https:\/\/(claude\.ai\/new|chatgpt\.com\/)\?q=/;
const CHAT_KEY = (to) => `daash.chat.${to}`;

// A chat's own address, not a share link (that opens a public copy).
function chatAddress(to, text) {
  let u;
  try { u = new URL(String(text || "").trim()); } catch { return { error: "That isn't a link. Paste the chat's address." }; }
  if (/\/share\//.test(u.pathname)) return { error: "That's a share link, which opens a public copy. Paste the chat's own address." };
  const ok = to === "claude"
    ? u.hostname === "claude.ai" && /^\/chat\/[\w-]{8,}$/.test(u.pathname)
    : /^(www\.)?chatgpt\.com$/.test(u.hostname) && /^(\/g\/[\w-]+)?\/c\/[\w-]{8,}$/.test(u.pathname);
  if (!ok) return { error: to === "claude" ? "That isn't a Claude chat. Its address starts claude.ai/chat/." : "That isn't a ChatGPT chat. Its address starts chatgpt.com/c/." };
  return { url: `https://${u.hostname}${u.pathname}` };
}

function copyQuestion(text, then) {
  const done = (ok) => toast(ok ? then : "Couldn't copy the question. Press and hold it above to copy it.");
  try { navigator.clipboard.writeText(text).then(() => done(true), () => done(false)); } catch { done(false); }
}

// Which address opens the assistant's phone app, not the browser. The Claude
// iPhone app claims only some claude.ai addresses (its
// apple-app-site-association, Nov 6): /new is one; /recents and /chat/… are
// not, so those open in Safari. On an iPhone, Back to my chat goes through
// /new: the app opens, and the person picks their chat from its menu.
const iPhone = () => /iPhone|iPad|iPod/i.test(navigator.userAgent)
  || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);

function backTo(to, saved) {
  if (to === "claude" && !onComputer() && iPhone()) return { href: "https://claude.ai/new", inApp: true, saved: false };
  const href = saved || (to === "claude" ? "https://claude.ai/recents" : "https://chatgpt.com/");
  return { href, saved: !!saved };
}

function askSheet(link) {
  const to = link.href.includes("chatgpt") ? "chatgpt" : "claude";
  const name = to === "chatgpt" ? "ChatGPT" : "Claude";
  const question = new URL(link.href).searchParams.get("q") || "";
  const where = (location.hash.replace(/^#\/?/, "").split(/[/?]/)[0]) || "today";
  const saved = store.get(CHAT_KEY(to));
  const back = backTo(to, saved);
  // A saved chat can't open in the iPhone app, so it isn't offered there.
  const canKeep = !(to === "claude" && !onComputer() && iPhone());
  const chose = (choice) => track("ask_chosen", { to, where, choice, saved: back.saved ? "yes" : "no" });
  const how = back.inApp ? `Opens the Claude app with the question copied: pick your Daash chat from the menu and paste it.`
    : back.saved ? `Opens your Daash chat with the question copied: paste it there.`
    : `Copies the question and opens your ${name} chats: pick your Daash chat and paste it.`;
  // Real links, tapped: a phone hands a link to an app only on a tap, not
  // when a page opens a window itself.
  sheet(`<div class="stack-tight"><span class="strong" id="sheet-title">Ask ${name}</span>
      <span class="meta" style="line-height:1.5;user-select:text">“${esc(question)}”</span></div>
    <div class="stack-tight"><a class="pill red tall" id="ask-mine" href="${esc(back.href)}" target="_blank" rel="noopener">Back to my chat</a>
      <span class="small">${how}</span></div>
    <a class="pill tall" id="ask-new" href="${esc(link.href)}" target="_blank" rel="noopener">New chat</a>
    ${canKeep ? `<div class="stack-tight" id="ask-keep">${saved
      ? `<span class="small">Back to my chat opens <b>${esc(saved.replace(/^https:\/\//, "").slice(0, 34))}…</b> · <a href="#" id="ask-change">Change</a> · <a href="#" id="ask-forget">Forget</a></span>`
      : `<a href="#" class="small" id="ask-change">Use one chat every time</a>`}</div>` : ""}`, (holder, close) => {
    $("ask-mine").onclick = (e) => {
      chose("my_chat");
      copyQuestion(question, back.saved ? `Question copied. Paste it into your Daash chat.` : `Question copied. Open your Daash chat and paste it.`);
      // Claude's desktop app on a computer, as Ask Claude has always done.
      if (to === "claude" && onComputer()) { e.preventDefault(); openAssistant(back.href.replace(/^https:\/\//, "claude://"), back.href); }
      setTimeout(close, 0);
    };
    $("ask-new").onclick = (e) => {
      chose("new_chat");
      if (link.dataset.app && onComputer()) { e.preventDefault(); openAssistant(link.dataset.app, link.href); }
      setTimeout(close, 0);
    };
    const forget = $("ask-forget");
    if (forget) forget.onclick = (e) => { e.preventDefault(); store.drop(CHAT_KEY(to)); close(); toast("Forgotten. Back to my chat opens your list of chats."); };
    const change = $("ask-change");
    if (change) change.onclick = (e) => {
      e.preventDefault();
      $("ask-keep").innerHTML = `<label class="field-label" for="ask-url">Your Daash chat's address</label>
        <input id="ask-url" class="field" type="url" inputmode="url" autocomplete="off" autocapitalize="off" spellcheck="false"
          placeholder="${to === "claude" ? "https://claude.ai/chat/…" : "https://chatgpt.com/c/…"}">
        <span class="small">Open the chat in a browser and copy the address bar.</span>
        <div class="pills"><button class="pill" id="ask-cancel">Cancel</button><button class="pill light" id="ask-save">Save</button></div>`;
      const field = $("ask-url");
      field.focus();
      $("ask-cancel").onclick = () => { close(); askSheet(link); };
      $("ask-save").onclick = () => {
        const got = chatAddress(to, field.value);
        if (got.error) { toast(got.error); field.focus(); return; }
        store.set(CHAT_KEY(to), got.url);
        track("ask_chat_saved", { to, where });
        close(); toast("Saved. Back to my chat opens it."); askSheet(link);
      };
    };
  });
}

// Registered after the ask_clicked count above, so that still counts the tap.
document.addEventListener("click", (e) => {
  const link = e.target.closest && e.target.closest("a[href]");
  // data-direct: a link that must start a new chat, with its message (Get your plan's hand-off).
  if (!link || link.closest(".sheet") || link.dataset.direct !== undefined || !ASK_LINK.test(link.href) || e.metaKey || e.ctrlKey || e.shiftKey || e.button > 0) return;
  e.preventDefault();
  e.stopPropagation();
  askSheet(link);
}, true);

// At 1024px and wider the app is laid out for a desktop: a top bar instead
// of tabs, Today as a calendar, and sessions in a side panel.
const WIDE = window.matchMedia("(min-width: 1024px)");
const desktop = () => WIDE.matches;
WIDE.addEventListener("change", () => { base = null; route(); });

// What the top bar shows, kept from the last answers that said it.
const me = { initial: store.get("daash.initial") || "", assistant: store.get("daash.assistant") || "Claude" };
function remember(d) {
  if (d.initial) { me.initial = d.initial; store.set("daash.initial", d.initial); }
  if (d.assistant) { me.assistant = d.assistant; store.set("daash.assistant", d.assistant); }
}

function topbar(current) {
  const bar = $("topbar");
  bar.hidden = false;
  const name = me.assistant === "ChatGPT" ? "ChatGPT" : "Claude";
  const prompt = "Use Daash to look at my training this week. How is it going, and is anything worth changing?";
  const href = (name === "ChatGPT" ? "https://chatgpt.com/?q=" : "https://claude.ai/new?q=") + encodeURIComponent(prompt);
  const inApp = name === "Claude" ? ` data-app="claude://claude.ai/new?q=${encodeURIComponent(prompt)}"` : "";
  // The Coach pilot: Ask the coach, with Open in Claude or ChatGPT beside it. Its question
  // comes from the server (/app/api/features). Not on Coach itself: it would replace what's
  // being typed there.
  const coach = TOP_COACH && current !== "chat"
    ? coachButton({ text: TOP_COACH }, "pill red topbar-ask") : "";
  const ask = CHAT
    ? `<a class="ask-open" href="${esc(href)}" target="_blank" rel="noopener"${inApp}>Open in ${name}${ICON.out()}</a>
      ${coach}`
    : `<a class="pill red" href="${esc(href)}" target="_blank" rel="noopener" style="height:40px"${inApp}>Ask ${name}${ICON.out()}</a>`;
  bar.innerHTML = `<span class="topbar-mark">Daash</span>
    <nav class="topbar-tabs" aria-label="Sections">${tabList()
      .map(([id, label]) => `<a href="#/${id}" ${id === current ? 'aria-current="page"' : ""}>${label}</a>`).join("")}</nav>
    <span style="flex:1"></span>
    ${ask}
    <a class="avatar small" href="#/you" aria-label="You">${esc(me.initial || "Y")}</a>`;
}

// Crew was one until Dec 29: it is a page of You now, and #/crew still opens it.
// The tabs: Coach (the Chat pilot, named Coach from Nov 29) sits before You for the pilot's people only.
function tabList() {
  const list = [["today", "Today"], ["plan", "Plan"], ["progress", "Progress"], ["you", "You"]];
  if (CHAT) list.splice(3, 0, ["chat", "Coach"]);
  return list;
}

function tabs(current) {
  if (current !== "chat") { coachOpen = false; if (CS.proWait === "done") CS.proWait = null; }
  if (desktop()) {
    $("tabs").hidden = true;
    return topbar(current);
  }
  $("topbar").hidden = true;
  const nav = $("tabs");
  nav.hidden = false;
  nav.classList.toggle("five", CHAT);
  nav.innerHTML = tabList()
    .map(([id, label]) => `<a href="#/${id}" ${id === current ? 'aria-current="page"' : ""}><span class="ti">${ICON[id]()}</span>${label}</a>`).join("");
}

function loading() {
  $("screen").innerHTML = `<div class="skeleton" style="min-height:60px;max-width:70%"></div><div class="skeleton" style="min-height:260px"></div><div class="skeleton"></div>`;
}

function failed(message, retry) {
  $("screen").innerHTML = `<div class="empty"><span class="strong">${esc(message)}</span><button class="pill" id="retry">Try again</button></div>`;
  $("retry").onclick = retry;
}

// -- strength workouts (Dec 28): strength.js, with the native app's own rules in strength-core.js ------------------
// Fetched once signed in, beside the first screen rather than before it: ST is null until then, and Today and Plan are
// drawn as they always were. Both files are kept by build like this one (sw.js), so a workout opens with no signal.

let ST = null, stRoute = null, stLoading = null;
function loadStrength() {
  stLoading ||= Promise.all([import(`/app/strength.js?v=${BUILD}`), import(`/app/strength-core.js?v=${BUILD}`)]).then(([m, core]) => {
    m.start(core, { $, esc, svg, ICON, store, keep, api, sheet, tabs, SignedOut, desktop, miles: () => MILES, today: () => phoneDay(),
      signedIn: () => !!token.access, claim: () => { showing += 1; $("panel").hidden = true; $("panel").innerHTML = ""; }, repaint });
    ST = m.views;
    stRoute = m.route;
    const [screen, , params] = whereNow();
    if (screen !== "strength") { stRoute(screen, [], params); repaint(); }
  });
  stLoading.catch(() => { stLoading = null; });
  return stLoading;
}
// The hash, as [screen, the rest of its path, its query].
function whereNow() {
  const [path, query] = (location.hash.replace(/^#\/?/, "") || "today").split("?");
  const [screen, ...rest] = path.split("/");
  return [screen || "today", rest, new URLSearchParams(query || "")];
}
// The screen again from the answer it already has.
function repaint() {
  if (dragging || !token.access) return;
  if (drawn && drawn.mine === showing) {
    const y = window.scrollY;
    // An update that already failed stays failed: drawn again, the bar would start over at "Updating to today".
    const stopped = !!document.querySelector("#screen > .updating.failed");
    drawn.again();
    if (stopped) updatingFailed();
    window.scrollTo(0, y);
  } else if (document.body.dataset.screen === "you" && $("screen").querySelector(".back")) route(true);
}

// -- Today --------------------------------------------------------------------

function todayParts(d) {
  const p = { head: `<header class="stack-tight"><span class="kicker">${esc(d.kicker)}</span><h1 class="headline">${esc(d.headline)}</h1>${credit(d)}</header>` };
  // A strength workout logged here and recorded on the watch is one row: the one with the sets.
  const both = ST && d.done_today && d.done_today.colour === "strength" && ST.today(d).done;
  if (d.done_today && !both) {
    const r = d.done_today;
    const row = (cls) => `<a class="${cls}" href="#/run/${r.activity_id}?from=today">
      <span class="tick bg-${esc(r.colour)}">${ICON.check()}</span>
      <span class="grow"><span class="kicker" style="font-size:11.5px">DONE TODAY${r.at ? ` · ${esc(r.at)}` : ""}</span><span class="strong">${esc(r.line)}</span></span>
      ${ICON.right(18, "var(--muted)")}</a>`;
    // Dec 18: with the Coach, the coach's take on the run is part of the same card (doneTake fills it once the
    // run's analysis is read), not a box of its own. Without it, the row as before.
    p.done = CHAT && r.activity_id
      ? `<section class="card done-unit" aria-label="Done today">${row("row-button in-unit")}<div class="done-take" id="done-take" data-run="${esc(String(r.activity_id))}" hidden></div></section>`
      : row("row-button");
  }
  const st = ST ? ST.today(d) : { progress: "", done: "", next: null, replaces: false, log: "" };
  p.strength = [st.progress, st.done].filter(Boolean).join("");
  if (d.next && !st.replaces) {
    const n = d.next;
    const open = `#/session/${n.date}?from=today`;
    // Red only when the session is today (Nov 13): red is for today and the main action.
    const now = n.date === d.today;
    // Dec 7: sharing is one small icon at the card's top right, for this card's session; the watch
    // line sits with the label on the left. Tomorrow's session is shared from its row in Plan.
    p.next = `<section class="card ${now ? "red" : "pad stack next-plain"}" aria-label="Next session">
      <div class="next-top"><span class="next-label"><span class="kicker ${now ? "red" : ""}" style="font-weight:500;letter-spacing:0.08em">${esc(n.kicker)}</span>
        ${n.on_watch ? `<span class="watch-tag"><span aria-hidden="true">·</span>${ICON.watch(13)}on your watch</span>` : ""}</span>
        ${shIcon("today_card", n.date, n.schedule_id)}</div>
      <a class="next-name" href="${open}"><span class="stack-tight" style="gap:2px;min-width:0">
        <span class="type-label c-${esc(n.colour)}">${esc(n.type_label)}</span><span class="next-title">${esc(n.name)}</span></span>
        ${ICON.right(22, now ? "var(--red-text)" : "var(--ink-2)")}</a>
      ${st.next ?? `<div class="stats3">${(n.stats || []).map((s) => `<div class="stack-tight" style="gap:1px"><span class="stat-v">${esc(s.v)}${s.u ? `<span class="stat-u"> ${esc(s.u)}</span>` : ""}</span><span class="stat-l">${esc(s.l)}</span></div>`).join("")}</div>
      ${shapeBar(n.segments)}`}
      <div class="pills next-pills"><a class="pill ${st.starts ? "" : "light"}" href="${open}">See the session</a>
        ${n.not_100 ? notButton(n, "today") : ""}
        <button class="pill" data-act="move" data-day="${n.date}" data-sid="${n.schedule_id || ""}" data-name="${esc(n.name)}">Move</button></div>
      ${failedLine(n.date)}
    </section>`;
  } else if (!d.empty && !st.replaces) {
    p.next = `<div class="card pad stack-tight"><span class="strong">Nothing else planned</span><span class="meta">The plan on ${CAL()} has no more sessions.</span></div>`;
  }
  if (d.empty && d.get_plan) {
    // Nov 23: no plan in the next two weeks: the two ways to one, side by side.
    p.next = getPlanView(d, "today");
  } else if (d.empty && d.build) {
    // The builder makes a plan here, with no chat; the assistant stays a way to do it too.
    const ask = askLink(d, `Or ask ${d.assistant === "ChatGPT" ? "ChatGPT" : "Claude"}`);
    p.next = `<div class="card pad stack"><span class="strong">No sessions on your Garmin calendar yet.</span>
      <span class="meta">Build a running plan here in a couple of minutes. It goes on your Garmin calendar and your watch.</span>
      <a class="pill light tall" href="#/build?from=today">Build a plan</a>${ask.html}</div>`;
  } else if (d.empty) {
    const ask = askLink(d, `Build a plan with ${d.assistant === "ChatGPT" ? "ChatGPT" : "Claude"}`);
    p.next = `<div class="card pad stack"><span class="strong">No sessions on ${esc(d.calendar || CAL())} yet.</span>
      <span class="meta">${ask.coach ? "Coach can build a plan with you." : `Ask ${esc(ask.name)} to build a plan with Daash.`} ${esc(d.lands || "It lands here and on your watch.")}</span>${ask.html}</div>`;
  }
  if (st.log) p.next = (p.next || "") + st.log;
  p.recent = recentView(d.recent, "today");
  if (d.crew) {
    p.crew = `<div class="card crew-line"><div class="faces">${d.crew.faces.map((f, i) => `<span class="face" style="background:${FACE[i % 4]}">${esc(f)}</span>`).join("")}</div>
      <span class="grow" style="gap:1px"><span style="font-size:14.5px;font-weight:600;line-height:1.3">${esc(d.crew.line)}</span><span class="meta" style="font-size:12.5px">${esc(d.crew.sub)}</span></span>
      <a class="pill" href="#/crew" style="flex-shrink:0;padding:0 14px">Run together</a></div>`;
  }
  p.ready = d.readiness
    // The source once, in the header (Nov 21); each tile is its label, its number and one line.
    ? `<section class="stack" aria-label="Readiness"><div class="section-head"><span class="section-title">Readiness</span><span class="src ready-src">${esc((d.readiness.source || `from ${SRC()}`).replace(/^From /, "from "))}</span></div>
      <div class="card trio">${d.readiness.tiles.map((t) => `<div><span class="l">${esc(t.l)}</span><span class="v">${esc(t.v)}</span><span class="n ${t.low ? "warn" : ""}">${esc(t.note)}</span></div>`).join("")}</div></section>`
    : `<section class="stack"><span class="section-title">Readiness</span><div class="card pad meta">Readiness needs a night of sleep data. Wear the watch overnight and it shows here.</div></section>`;
  if (d.week) {
    // A strength session logged here is done, whichever app it was logged in.
    const w = ST && d.next && ST.logged(d.next) ? { ...d.week, days: d.week.days.map((day) => (day.date === d.next.date && ["next", "plan", "missed"].includes(day.state) && (day.dots || []).length < 2 ? { ...day, state: "done", colour: "strength" } : day)) } : d.week;
    const total = w.planned ? `<span class="meta"><strong style="color:var(--ink);font-weight:600">${esc(w.unit === "km" ? D(w.done ?? 0) : (w.done ?? 0))}</strong> of ${esc(w.unit === "km" ? D(w.planned) : w.planned)} ${esc(w.unit === "km" ? U() : w.unit)}</span>` : "";
    const mark = (day) => day.state === "done" ? `<span class="tick bg-${esc(day.colour)}" style="width:18px;height:18px">${ICON.check(11)}</span>`
      : day.state === "next" ? `<span class="ring"></span>` : day.state === "rest" ? `<span class="dash"></span>`
      : day.state === "missed" ? `<span class="miss-ring" title="Missed"></span>`
      : day.dots.map((c) => `<span class="dot bg-${esc(c)}"></span>`).join("");
    const label = (day) => `${day.n}, ${day.state === "rest" ? "rest day" : day.state}`;
    p.week = `<section class="stack" aria-label="This week"><div class="section-head"><span class="section-title">This week</span>${total}</div>
      <div class="card strip-card"><div class="strip">${w.days.map((day) => `<a href="${day.state === "rest" ? "#/today" : `#/session/${day.date}?from=today`}" aria-label="${esc(label(day))}" ${day.state === "rest" ? 'tabindex="-1" style="pointer-events:none"' : ""}>
        <span class="d">${day.letter}</span><span class="n ${day.today ? "today" : ""}">${day.n}</span><span class="mark">${mark(day)}</span></a>`).join("")}</div>
        ${w.verdict ? `<span class="strip-verdict">${esc(w.verdict)}</span>` : ""}</div></section>`;
    p.verdict = w.verdict ? `<p class="meta" style="font-size:13.5px;line-height:1.45">${esc(w.verdict)}</p>` : "";
  }
  return p;
}

// Dec 20: with no plan, the runs done lately, newest first, on Today and on Plan (they only showed beside a plan's
// sessions before). A run the run screen can open is a link; Intervals.icu's line about runs from Strava goes under them.
function recentView(recent, from) {
  if (!recent) return "";
  const row = (r) => {
    const inner = `<span class="tick bg-${esc(r.colour || "easy")}">${ICON.check()}</span>
      <span class="grow"><span class="kicker" style="font-size:11.5px">${esc((r.when || "").toUpperCase())}</span><span class="strong">${esc(r.name)}</span>${r.line ? `<span class="meta">${esc(r.line)}</span>` : ""}</span>`;
    return r.activity_id
      ? `<a class="row-button recent-run" href="#/run/${encodeURIComponent(r.activity_id)}?from=${from}">${inner}${ICON.right(18, "var(--muted)")}</a>`
      : `<div class="row-button recent-run">${inner}</div>`;
  };
  const list = `${(recent.runs || []).map(row).join("")}${recent.note ? `<div class="card pad meta">${esc(recent.note)}</div>` : ""}`;
  if (from === "you") return `<section class="stack" aria-label="Your activities">${list || `<div class="card pad meta">Nothing here yet. Your runs, rides and workouts show here once they sync.</div>`}</section>`;
  return `<section class="stack" aria-label="Recent runs"><div class="section-head"><span class="section-title">Recent runs</span>${recent.source ? `<span class="src">from ${esc(recent.source)}</span>` : ""}</div>
    ${list}</section>`;
}

// The one way into the Coach on Today, whatever the day holds. Its words are the server's (app_layout.py).
function coachCard(d) {
  if (!CHAT || !d.coach_card) return "";
  return `<a class="card pad coach-card" href="#/chat" data-coach-entry="today"><span class="stack-tight">
    <span class="strong">${esc(d.coach_card.title)}</span><span class="meta">${esc(d.coach_card.line)}</span></span>
    ${ICON.right(16, "var(--muted)")}</a>`;
}

// Today's cards in the server's order (app_layout.TODAY_CARDS). This one is for an answer kept from before it sent any.
const TODAY_CARDS = ["alert", "race", "session", "pro", "confidence", "pro_goal", "coach", "nudge", "recent", "readiness", "week", "crew"];
function todayCards(d, p) {
  const made = {
    alert: () => proNotice("today"), race: () => `<div id="race-slot" hidden></div>`, session: () => [p.strength, p.done, p.next].filter(Boolean).join(""),
    pro: () => proTrialCard("below"), confidence: () => confSlot("today"), pro_goal: proTeaser, coach: () => coachCard(d), nudge: () => p.nudge,
    recent: () => p.recent, readiness: () => p.ready, week: () => p.week, crew: () => p.crew,
  };
  return (d.cards || TODAY_CARDS).map((c) => (made[c] && made[c]()) || "").join("");
}

function todayView(d) {
  const p = todayParts(d);
  return p.head + todayCards(d, { ...p, nudge: nudge() });
}

// Desktop: three weeks as a calendar, the phone's cards on the right.
function calendarView(d) {
  const dows = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"];
  const chip = (given, day) => {
    const log = ST && given.colour === "strength" ? ST.logged({ ...given, date: day.date }) : null;
    const c = log ? { ...given, state: "done", missed: false, movable: false } : given;
    const href = log ? ST.savedHref(log.id, "today") : c.state === "done" && c.activity_id ? `#/run/${c.activity_id}?from=today` : `#/session/${day.date}?sid=${c.schedule_id}&from=today`;
    const now = day.today && c.state !== "done";
    return `<a class="cal-chip tint-${esc(c.colour)} ${now ? "now" : ""}" href="${href}" ${c.movable ? `draggable="true" data-sid="${c.schedule_id}" data-from="${day.date}"` : ""}>
      <span class="cal-name c-${esc(c.colour)}">${c.state === "done" ? `<span class="tick bg-${esc(c.colour)}" style="width:13px;height:13px;margin-top:2px">${ICON.check(8)}</span>` : ""}
        ${c.missed ? `<span class="miss-ring" style="width:10px;height:10px;margin-top:3px" title="Not recorded"></span>` : ""}<span>${esc(c.name)}</span></span>
      ${c.v ? `<span class="cal-v">${esc(c.v)}</span>` : ""}</a>`;
  };
  return `<div class="cal-top"><div class="stack-tight"><span class="kicker">${esc(d.kicker)}</span><h1 class="headline" style="font-size:28px">${esc(d.headline)}</h1>${credit(d)}</div>
      <span class="meta">Drag a session to move it. ${esc(FOLLOWS())}</span></div>
    <div class="cal" id="cal"><div class="cal-row cal-head"><span></span>${dows.map((x) => `<span class="mono-label" style="font-size:11.5px;letter-spacing:0.06em;padding-left:4px">${x}</span>`).join("")}</div>
    ${(d.calendar || []).map((w) => `<div class="cal-row"><div class="cal-week"><span class="strong" style="font-size:13px;${w.current ? "color:var(--ink);font-weight:700" : ""}">${esc(w.label)}</span>
        ${w.km ? `<span class="meta" style="font-size:12.5px">${esc(w.km)}</span>` : ""}</div>
      ${w.days.map((day) => `<div class="cal-day ${day.today ? "today" : ""} ${w.past ? "done-week" : ""}" data-date="${day.date}" ${day.past ? 'data-past="1"' : ""}>
        <span class="cal-n">${day.n}</span>
        ${day.chips.length ? day.chips.map((c) => chip(c, day)).join("") : `<span class="cal-chip rest">Rest</span>`}
        ${day.crew ? `<span class="cal-crew">${esc(day.crew)}</span>` : ""}</div>`).join("")}</div>`).join("")}</div>`;
}

function todayDesk(d) {
  const p = todayParts(d);
  return `<div class="desk-today"><div class="desk-main">${d.empty ? p.head + p.next + (p.recent || "") : calendarView(d)}</div>
    <aside class="desk-side">${todayCards(d, { ...p, next: d.empty ? "" : p.next, recent: "", week: p.verdict })}</aside></div>`;
}

// The calendar and the cards beside it each stop under the top bar while the other scrolls (Dec 22).
// One taller than the window scrolls until its last row shows and stops there, so nothing is out of reach.
const DESK_FOOT = 24;
const HELD = ".desk-today > *, .desk-conf > *";
function holdColumns() {
  for (const col of document.querySelectorAll(HELD)) {
    col.style.setProperty("--stick", `${window.innerHeight - DESK_FOOT - col.offsetHeight}px`);
  }
}
const columnSizes = new ResizeObserver(holdColumns);
window.addEventListener("resize", holdColumns);
function watchColumns() {
  columnSizes.disconnect();
  document.querySelectorAll(HELD).forEach((col) => columnSizes.observe(col));
  holdColumns();
}

// Drag a session's chip to another day: the same move as the Move button.
// Done runs can't be dragged, and nothing drops on a day already past.
function dragToMove(cal) {
  if (!cal) return;
  let from = null;
  cal.addEventListener("dragstart", (e) => {
    const chip = e.target.closest(".cal-chip[draggable]");
    if (!chip) return;
    from = { sid: chip.dataset.sid, date: chip.dataset.from };
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", from.sid);
    cal.classList.add("dragging");
  });
  const target = (e) => {
    const day = e.target.closest(".cal-day");
    return day && from && !day.dataset.past && day.dataset.date !== from.date ? day : null;
  };
  cal.addEventListener("dragover", (e) => {
    const day = target(e);
    cal.querySelectorAll(".cal-day.drop").forEach((x) => { if (x !== day) x.classList.remove("drop"); });
    if (!day) return;
    e.preventDefault();
    day.classList.add("drop");
  });
  cal.addEventListener("dragend", () => {
    cal.classList.remove("dragging");
    cal.querySelectorAll(".cal-day.drop").forEach((x) => x.classList.remove("drop"));
    from = null;
  });
  cal.addEventListener("drop", async (e) => {
    const day = target(e);
    if (!day) return;
    e.preventDefault();
    const moving = from;
    try {
      const r = await api(`session/${moving.date}/move`, { method: "POST", body: JSON.stringify({ to: day.dataset.date, schedule_id: Number(moving.sid) || null, via: "drag" }) });
      store.set(DRAGGED, "1");
      toast(r.message);
      showToday();
    } catch (err) {
      if (err instanceof SignedOut) return route();
      toast(err.message);
    }
  });
}

// -- "Updating to today" (Dec 22) ----------------------------------------------
// The first open of a day draws yesterday's Today while today's is fetched, which can take ten seconds. A small grey line
// said so and was missed: the faded screen looked broken. So a solid bar on top, spinning, says what is happening; it says
// so when it's slow; and when no answer comes it stops and offers Try again (it used to stay faded for good).
const UPDATING_SLOW_MS = 8000, UPDATING_GIVE_UP_MS = 30000;
let updatingTimers = [];

function updatingBar(day) {
  updatingTimers.forEach(clearTimeout);
  const from = dayBefore(serverDay()) === day ? "yesterday" : new Date(`${day}T12:00:00`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
  const bar = document.createElement("div");
  bar.className = "updating";
  bar.dataset.from = from;
  bar.setAttribute("role", "status");
  bar.innerHTML = `<span class="updating-ring" aria-hidden="true"></span><span class="grow"><span class="updating-t">Updating to today…</span><span class="updating-s">Below is from ${esc(from)}. It changes by itself.</span></span>`;
  $("screen").prepend(bar);
  updatingTimers = [
    setTimeout(() => { if (bar.isConnected && !bar.classList.contains("failed")) bar.querySelector(".updating-s").textContent = "Taking longer than usual. No need to pull down."; }, UPDATING_SLOW_MS),
    setTimeout(() => { if (bar.isConnected) updatingFailed(); }, UPDATING_GIVE_UP_MS),
  ];
}

// The bar says it stopped, with Try again. False when there is no bar: the caller says it its own way.
function updatingFailed() {
  const bar = document.querySelector("#screen > .updating");
  if (!bar) return false;
  if (bar.classList.contains("failed")) return true;
  bar.classList.add("failed");
  bar.innerHTML = `<span class="grow"><span class="updating-t">Couldn't update to today</span><span class="updating-s">${navigator.onLine ? "" : "You're offline. "}Below is from ${esc(bar.dataset.from)}.</span></span><button type="button" class="pill updating-retry">Try again</button>`;
  bar.querySelector("button").onclick = () => { giveUpWaiting(); showToday(true); };
  return true;
}

let base = null;  // the desktop screen under the side panel

// The phone's calendar day. Today's answer is for that day, so a Pacific evening is still
// today rather than tomorrow on the server's UTC clock.
const serverDay = () => phoneDay();

async function showToday(quiet = false) {
  tabs("today");
  return show("today", (d, saved) => {
    remember(d);
    if (desktop()) {
      $("screen").innerHTML = todayDesk(d);
      dragToMove($("cal"));
      watchColumns();
    } else {
      $("screen").innerHTML = todayView(d);
      wireNudge($("screen"));
    }
    // Yesterday's copy, drawn while today's is fetched: said so in a bar on top, and
    // dimmed, rather than passed off as today (Nov 13; the bar, Dec 22).
    const old = saved && d.today && d.today !== serverDay();
    $("screen").classList.toggle("stale", !!old);
    if (old) updatingBar(d.today);
    base = "today";
    wire($("screen"));
    if (d.empty && d.get_plan) wireGetPlan($("screen"), d, "today");
    racePrompt();
    doneTake();
    confFill();
    wireTeaser();
    proNoticeWire();
    warm();
  }, (e) => failed(e.message, showToday), quiet || base === "today");
}

// -- a new race on the Garmin calendar: a card offering a plan for it (preview) --

async function racePrompt() {
  const slot = $("race-slot");
  if (!slot) return;
  // The last answer at once, then the fresh one: no flash of nothing on every visit.
  const draw = (r) => {
    const here = $("race-slot");
    if (!here) return;
    if (!r || !r.key) { here.hidden = true; here.innerHTML = ""; return; }
    here.hidden = false;
    here.innerHTML = r.mode === "row"
      ? `<a class="race-row" href="#/build?race=${esc(r.key)}&from=race" data-race="cta"><i></i><span class="stack-tight" style="gap:1px;min-width:0"><span class="race-row-t">${esc(r.name)} · ${esc(r.when)}</span><span class="meta" style="font-size:12.5px">${esc(r.row_sub)}</span></span><span class="race-row-cta">${esc(r.cta)}</span></a>`
      : `<div class="card race-card"><div class="race-kick"><i></i><span>NEW ON YOUR GARMIN CALENDAR</span></div>
          <div class="stack-tight" style="gap:6px"><span class="race-title">${esc(r.title)}</span><span class="race-sub">${esc(r.sub)}</span></div>
          <div class="race-facts">${r.facts.map((f) => `<div><span class="race-fact-v">${esc(f.v)}</span><span class="meta" style="font-size:12px">${esc(f.l)}</span></div>`).join("")}</div>
          <div class="pills"><a class="pill tall light" style="flex:1.4" href="#/build?race=${esc(r.key)}&from=race" data-race="cta">${esc(r.cta)}</a><button type="button" class="pill tall" data-race="snooze">Not now</button></div>
          <button type="button" class="race-not" data-race="not_goal">It's not a goal race</button></div>`;
    here.querySelectorAll("[data-race]").forEach((el) => { el.onclick = (e) => raceAction(r, el.dataset.race, e); });
  };
  const hit = cache.get("race-prompt");
  if (hit) draw(hit);
  try {
    const r = await fresh("race-prompt");
    if (!hit || JSON.stringify(hit) !== JSON.stringify(r)) draw(r);
  } catch (e) {
    if (!(e instanceof SignedOut) && !hit) draw(null);
  }
}

async function raceAction(r, action, e) {
  if (action !== "cta") e.preventDefault();
  const said = api("race-prompt", { method: "POST", body: JSON.stringify({ key: r.key, action, case: r.case }), read: true });
  if (action === "cta") { said.catch(() => {}); return; }
  try {
    const d = await said;
    cache.drop((k) => k === "race-prompt");
    toast(d.message);
    racePrompt();
  } catch (err) {
    if (err instanceof SignedOut) return route();
    toast(err.message);
  }
}

// -- the session: preview before the run --------------------------------------

// Back from a session or run: the tab it was opened from, and in Plan the
// week that was showing.
function backHref(from) {
  // Dec 30: a run opened from Progress's Longest run tile goes back to Progress.
  if (from === "progress") return "#/progress";
  if (from === "you") return "#/you/runs";
  if (from !== "plan") return "#/today";
  const week = new URLSearchParams(location.hash.split("?")[1] || "").get("week");
  return week ? `#/plan?week=${encodeURIComponent(week)}` : "#/plan";
}

// Garmin's credit, "Garmin [device model]", under each screen's title: Garmin's
// API brand guidelines ask for it by the title of every view of its data (Nov 10).
function credit(d) {
  return `<span class="credit">${esc((d && d.credit) || "Garmin")}</span>`;
}

function stepRow(s) {
  const right = s.right || "";
  const line = s.target ? `<span class="target">${esc(s.target)}</span>` : s.sub ? `<span class="sub">${esc(s.sub)}</span>` : "";
  return `<div class="step ${s.head ? "head" : ""}" style="padding-left:${s.indent || 0}px">
    <span class="bar ${s.colour ? `bg-${esc(s.colour)}` : ""}"></span>
    <div class="stack-tight" style="gap:2px;min-width:0"><span class="strong">${esc(s.label)}</span>${line}</div>
    <span class="right">${esc(right)}</span></div>`;
}

// What the run is for (Dec 23, garmin_mcp/purpose.py): a headline and a line, set as a finished run's verdict and take are.
function purposeHtml(p) {
  return p ? `<div class="stack-tight purpose"><p class="verdict">${esc(p.head)}</p><p class="take-text">${esc(p.text)}</p></div>` : "";
}

// A planned run opened, and which purpose it showed, or none: once an open, not once a redraw. A word, never its name.
function purposeSeen(d, seen) {
  if (!d || !d.purpose_label || d.rest || d.done || seen.purpose) return;
  seen.purpose = true;
  track("run_purpose_seen", { kind: d.purpose_label });
}

function previewView(d, from, panel = false) {
  const back = from === "plan" ? "Plan" : "Today";
  const ask = askLink(d);
  const r = d.readiness;
  const lift = ST ? ST.session(d) : null;
  // Share sits level with the way back, so it adds no height; not for a session that is done, missed or past.
  const share = !d.rest && !d.done && !d.missed && d.date >= isoToday() ? shBtn("session", d.date, d.schedule_id) : "";
  const backLink = `<a class="back" href="${backHref(from)}">${ICON.left()}${back}</a>`;
  const parts = [panel ? (share ? `<div class="share-top end">${share}</div>` : "")
      : share ? `<div class="share-top">${backLink}${share}</div>` : backLink,
    `<header class="stack-8">${panel ? "" : `<span class="kicker ${d.today ? "red" : ""}">${esc(d.kicker)}</span>`}<h1 class="title-xl">${esc(d.name)}</h1>${credit(d)}
      ${lift ? `<span class="meta" style="font-size:15px">${esc(lift.about)}</span>` : d.km ? `<span class="size">${esc(D(d.km))} ${U()}<span style="color:var(--muted);font-weight:500"> · ~${esc(d.minutes)} min</span></span>`
        : d.minutes ? `<span class="size">~${esc(d.minutes)} min</span>` : ""}
      ${purposeHtml(d.purpose)}
      ${d.why ? `<p class="why">${esc(d.why)}</p>` : ""}</header>`];
  if (d.missed) parts.push(`<div class="card pad amber stack-tight"><span class="strong">Not recorded</span><span class="meta">${esc(SRC())} has no run for this day. Move it if you still want to run it.</span></div>`);
  if (lift) parts.push(lift.html);
  if (d.segments && !lift) parts.push(shapeBar(d.segments, 24, false));
  if (d.steps && d.steps.length && !lift) {
    parts.push(`<section class="stack"><span class="section-title">${esc(d.structure_title)}</span><div class="card steps">${d.steps.map(stepRow).join("")}</div></section>`);
  }
  if (r && r.score !== null && r.score !== undefined) {
    // The source once, in the card's header (Nov 22), not under the score.
    parts.push(`<div class="card ready-card ${r.low ? "amber" : ""}"><div class="ready-head"><span class="ready-label">Readiness</span><span class="src ready-src">from ${esc(SRC())}</span></div>
      <div class="ready-top"><span class="ready-score">${esc(r.score)}</span>
      <span class="grow"><span class="strong">${esc(r.head)}</span><span class="meta" style="line-height:1.4">${esc(r.sub)}${r.low && d.easier && !d.easier.applied && !d.not_100 ? ` Consider Easier: ${esc(d.easier.preview)} at the same pace.` : ""}</span></span></div>
      ${r.low && d.easier && d.easier.applied ? `<button class="pill amber" data-act="undo" data-day="${d.date}" data-sid="${d.schedule_id || ""}">Back to the original</button>`
        : r.low && d.not_100 ? ""
        : r.low && d.easier ? `<button class="pill amber" data-act="easier" data-day="${d.date}" data-sid="${d.schedule_id || ""}">Make it easier</button>` : ""}</div>`);
  } else if (r) {
    parts.push(`<div class="card pad meta">${esc(r.head)}</div>`);
  }
  const failed = failedLine(d.date);
  if (failed) parts.push(failed);
  parts.push(`<div class="card watch-row"><span class="watch-icon">${ICON.watch()}</span>
    <div class="grow" style="gap:1px"><span class="strong">${esc(d.watch.head)}</span><span class="meta" style="${d.watch.changed ? "color:var(--amber)" : ""}">${esc(d.watch.sub)}</span></div>
    <button class="pill" data-act="resend" data-day="${d.date}" data-sid="${d.schedule_id || ""}" style="flex-shrink:0;padding:0 14px">Send again</button></div>`);
  parts.push(editHint());
  // Nov 21: Move, Not feeling 100%, Ask. Easier lives in the sheet now, with the other ways to lighten a session.
  parts.push(`<div class="actions3 ${d.not_100 ? "" : "two"}"><button class="pill tall" data-act="move" data-day="${d.date}" data-sid="${d.schedule_id || ""}" data-name="${esc(d.name)}">Move</button>
    ${d.not_100 ? notButton(d, "session") : ""}
    ${lift ? ask.html.replace("pill red tall", "pill tall") : ask.html}</div>
    <span class="footnote">${ask.coach ? "Ask the coach opens Coach with a question ready to send."
      : `Ask ${esc(ask.name)} opens ${esc(ask.name)} with this session filled in.`}</span>`);
  // Dec 16: a way to take a session off without Garmin Connect (a duplicate, a day that's gone). Undo on the toast.
  if (!d.rest && !d.done && !d.missed && d.schedule_id && d.date >= isoToday()) {
    parts.push(`<button type="button" class="skip-link" data-act="skip" data-day="${d.date}" data-sid="${d.schedule_id}" data-back="${backHref(from)}">Skip this session</button>`);
  }
  if (d.also) {
    parts.push(`<div class="also"><span class="meta">Also this day:</span>${d.also.map((a) => `<a class="pill" href="#/session/${d.date}?sid=${a.schedule_id}&from=${from || "today"}"><span class="c-${esc(a.colour)}">●</span>${esc(a.name)}</a>`).join("")}</div>`);
  }
  return parts.join("");
}

function restView(d, from) {
  return `<a class="back" href="${backHref(from)}">${ICON.left()}${from === "plan" ? "Plan" : "Today"}</a>
    <header class="stack-8"><span class="kicker">${esc(d.kicker)}</span><h1 class="title-xl">Rest day</h1></header>
    ${d.next ? `<a class="row-button" href="#/session/${d.next.date}?from=${from || "today"}"><span class="grow"><span class="meta">Next</span><span class="strong">${esc(d.next.name)}</span></span>${ICON.right(18, "var(--muted)")}</a>` : ""}`;
}

// The saved workout of a planned strength session: what opens in its place.
// It has the sets, so it opens even when the watch recorded the session too.
const strengthLogged = (d) => (ST && Array.isArray(d.strength) ? ST.logged(d) : null);

async function showSession(day, params) {
  tabs(params.get("from") === "plan" ? "plan" : "today");
  const sid = params.get("sid");
  const seen = {};
  return show(`session/${day}${sid ? `?schedule_id=${encodeURIComponent(sid)}` : ""}`, (d) => {
    const log = strengthLogged(d);
    if (log) { location.replace(ST.savedHref(log.id, params.get("from"))); return; }
    if (d.done && d.activity_id) {
      location.replace(`#/run/${d.activity_id}?from=${params.get("from") || "today"}${params.get("week") ? `&week=${encodeURIComponent(params.get("week"))}` : ""}`);
      return;
    }
    $("screen").innerHTML = d.rest ? restView(d, params.get("from")) : previewView(d, params.get("from"));
    purposeSeen(d, seen);
    if (!d.rest) usefulMoment();
    wireHint($("screen"));
    wire($("screen"));
  }, (e) => failed(e.message, () => showSession(day, params)));
}

// -- share a session as an image ------------------------------------------------
// One upcoming session as a 1080 x 1350 picture (4:5), drawn here on a canvas from
// the session the screen already holds. No server makes it and nothing is sent to
// make it: the only thing that leaves the phone is what the person chooses to share.
// What it carries: the day, the title, the kind, distance and time, the shape and up
// to six lines of structure. Paces and heart rate only while "Include paces" is on.
// No name, account, place or readiness.

const SHARE_W = 1080, SHARE_H = 1350, SHARE_P = 84;
const SHARE_SANS = '"Geist", -apple-system, system-ui, sans-serif';
// The app's own colours, fixed per look: the picture never follows the phone's theme.
// tests/app_share_test.js reads app.css and fails if these drift from it.
const PALETTE = {
  dark: { bg: "#161614", surface: "#222220", sunken: "#2C2B28", hairline: "#3A3936", text: "#F4F3EE", muted: "#A6A59F",
    easy: "#8CC08F", quality: "#E8A15F", long: "#74A3DB", strength: "#B39DDB", race: "#FF6A61", rec: "#4A4844" },
  light: { bg: "#F5F4F0", surface: "#FFFFFF", sunken: "#ECEAE4", hairline: "#DEDCD5", text: "#161614", muted: "#5E5D57",
    easy: "#2A7030", quality: "#9C4D0B", long: "#2563A8", strength: "#6A47B0", race: "#C21F18", rec: "#C9C6BE" },
};
const SHARE_VARS = { bg: "--ground", surface: "--surface", sunken: "--sunken", hairline: "--hairline", text: "--ink", muted: "--muted",
  easy: "--easy", quality: "--hard", long: "--long", strength: "--strength", race: "--red-text", rec: "--button" };

// The words: pure, so the same session always says the same thing.
const shNum = (x) => String(Math.round(x * 10) / 10);
const shCap = (t) => t.slice(0, 1).toUpperCase() + t.slice(1);
const shDay = (iso, n) => {
  const [y, m, d] = iso.split("-").map(Number);
  const t = new Date(y, m - 1, d + n);
  return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
};
function shShort(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return `${DOW[(new Date(y, m - 1, d).getDay() + 6) % 7]} ${d} ${MON[m - 1]}`;
}
// Text arrives in the person's unit already (the server writes "0.6 mi" and "6:34 /mi" for a Garmin set to
// miles, as it does for every screen), so nothing here converts text; only the session's km figure goes through D().
function shAmount(amount) {
  const a = String(amount || "").trim();
  if (!a || /until lap/i.test(a)) return "";
  const clock = a.match(/^(\d+):(\d{2})$/);
  if (clock) return `${Number(clock[1])} min ${Number(clock[2])} s`;
  return a;
}
function shTime(min) {
  if (!min) return null;
  return min < 60 ? `about ${min} min` : `about ${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")} min`;
}
// A pace, heart rate or power written into a title ("Easy 8 km @ 5:30") goes with the paces.
const SH_CLOCK = "\\d{1,2}:\\d{2}(?:\\s*[–-]\\s*\\d{1,2}:\\d{2})?";
const SH_PACE_UNIT = "(?:min\\s*\\/\\s*(?:km|mi)|\\/\\s*(?:km|mi)|per\\s+(?:km|mi|mile))";
const SH_RANGE = "\\d{2,4}(?:\\s*[–-]\\s*\\d{2,4})?";
const SH_OFF = [
  // A pace with its unit, and a bare m:ss only after @ or "at" (so a goal time such as "Sub 3:30" stays).
  new RegExp(`(?:(?:@|\\bat\\b)\\s*)?${SH_CLOCK}\\s*${SH_PACE_UNIT}`, "gi"),
  new RegExp(`(?:@|\\bat\\b)\\s*${SH_CLOCK}(?![\\d:])`, "gi"),
  new RegExp(`(^|[^\\w.:])(?:(?:@|\\bat\\b)\\s*)?${SH_RANGE}\\s*(?:bpm|HR)\\b`, "gi"),
  new RegExp(`(^|[^\\w.:])(?:(?:@|\\bat\\b)\\s*)?HR\\s*${SH_RANGE}(?![\\w:])`, "gi"),
  new RegExp(`(^|[^\\w.:])(?:(?:@|\\bat\\b)\\s*)?${SH_RANGE}\\s*(?:W|[Ww]atts?)\\b`, "g"),
];
function shTitle(name, paces) {
  let t = String(name || "Workout").replace(/^Race:\s*/i, "");
  if (!paces) {
    // Each removed span leaves a space, so neighbouring words never fuse; then the loose ends go.
    // (No look-behind: an iOS 15 Safari PWA does not parse one.)
    for (const re of SH_OFF) t = t.replace(re, (_, lead) => `${typeof lead === "string" ? lead : ""} `);
    t = t.replace(new RegExp(`(^|[^\\w:])${SH_PACE_UNIT}`, "gi"), "$1 ").replace(/\(\s*\)/g, " ");
    t = t.replace(/\s+/g, " ").replace(/(\s[·–-])(?:\s[·–-])+(?=\s|$)/g, "$1").trim();
    let before;
    do {
      before = t;
      t = t.replace(/(?:^|\s)(?:@|at|in|for|with)$/i, "").replace(/\s*[·–,:-]+$/, "").trim();
    } while (t !== before);
    if (!t) t = "Workout";
  }
  return t.replace(/\s+/g, " ").trim();
}
// The flat step rows back into repeat groups: a head row, then the rows indented under it.
function shTree(rows) {
  let i = 0;
  const read = (level) => {
    const out = [];
    while (i < rows.length) {
      const r = rows[i], at = r.indent || 0;
      if (at < level) break;
      i += 1;
      out.push(r.head ? { repeat: r.times || parseInt(r.label, 10) || 1, steps: read(at + 16) } : r);
    }
    return out;
  };
  return read(0);
}
function shRole(s) {
  const k = s.kind || (/^warm/i.test(s.label) ? "warmup" : /^cool/i.test(s.label) ? "cooldown"
    : /^recover/i.test(s.label) ? "recovery" : /^rest/i.test(s.label) ? "rest" : "");
  return k === "warmup" ? "wu" : k === "cooldown" ? "cd" : k === "recovery" ? "rec" : k === "rest" ? "rest" : "work";
}
const shTypeKey = (c) => ({ hard: "quality", race: "race", easy: "easy", long: "long", strength: "strength", rec: "rec" }[c] || "easy");

// The structure in plain words, one grammar for every session.
function shLines(d, paces) {
  const strength = d.type === "strength";
  const effort = d.type === "easy" || d.type === "recovery" ? "easy" : d.type === "intervals" ? "hard" : "";
  const target = (s) => (paces && !strength && s.target ? ` · ${s.target}` : "");
  const work = (s, withTarget) => {
    const t = [shAmount(s.right), effort].filter(Boolean).join(" ") || s.label || "Run";
    return shCap(t) + (withTarget ? target(s) : "");
  };
  const part = (s) => {
    if (s.repeat) return `${s.repeat} × ${s.steps.map(part).join(", ")}`;
    const a = shAmount(s.right), role = shRole(s);
    if (strength) return s.label;
    return role === "wu" ? `warm-up${a ? " " + a : ""}` : role === "cd" ? `cool-down${a ? " " + a : ""}`
      : role === "rec" ? `${a ? a + " " : ""}jog` : role === "rest" ? `${a ? a + " " : ""}rest` : work(s, false).toLowerCase();
  };
  const leaf = (s) => {
    const a = shAmount(s.right), role = shRole(s);
    if (strength) return { t: s.label + (a ? ` · ${a}` : ""), role: "work", plain: false };
    if (role === "wu") return { t: `Warm-up${a ? " " + a : ""} easy`, role: "wu" };
    if (role === "cd") return { t: `Cool-down${a ? " " + a : ""} easy`, role: "cd" };
    if (role === "rec") return { t: shCap(`${a ? a + " " : ""}jog`), role: "rec" };
    if (role === "rest") return { t: shCap(`${a ? a + " " : ""}rest`), role: "rec" };
    return { t: work(s, true), role: "work", plain: !effort && !target(s), raw: s.right };
  };
  const group = (g, expand) => {
    const steps = g.steps, leaves = steps.filter((s) => !s.repeat);
    const hard = leaves.filter((s) => shRole(s) === "work"), soft = leaves.filter((s) => shRole(s) === "rec" || shRole(s) === "rest");
    if (!strength && steps.length === 1 && leaves.length === 1) {
      const one = leaf(steps[0]);
      return [{ ...one, t: `${g.repeat} × ${one.t}`, plain: false }];
    }
    if (!strength && steps.length === 2 && hard.length === 1 && soft.length === 1) {
      const a = shAmount(soft[0].right);
      return [{ t: `${g.repeat} × ${work(hard[0], true)}`, role: "work" },
        { t: shCap(`${a ? a + " " : ""}${shRole(soft[0]) === "rest" ? "rest" : "jog"} between`), role: "rec" }];
    }
    if (expand && !strength && steps.length >= 3 && !steps.some((x) => x.repeat)) {
      // A longer set reads as one line per step, the repeat count leading the first.
      return steps.map((x, i) => {
        const one = leaf(x);
        return i === 0 ? { ...one, t: `${g.repeat} × ${one.t}`, plain: false } : { ...one, t: `Then ${one.t.charAt(0).toLowerCase()}${one.t.slice(1)}`, plain: false };
      });
    }
    return [{ t: `${g.repeat} × ${steps.map(part).join(", ")}`, role: "work" }];
  };
  const build = (expand) => shTree(d.steps || []).flatMap((s) => (s.repeat ? group(s, expand) : [leaf(s)]));
  // The card holds six lines: a long set is spelled out only while it fits, else it folds into one line.
  let lines = build(true);
  if (lines.length > 6) lines = build(false);
  // A single line that only says the total again is no structure at all.
  if (lines.length === 1 && lines[0].plain) {
    const dist = new RegExp(`^([\\d.]+) ${U()}$`).exec(lines[0].raw || ""), min = /^(\d+) min$/.exec(lines[0].raw || "");
    if ((dist && d.km && Math.abs(Number(dist[1]) - Number(D(d.km))) < 0.06) || (min && d.minutes && Number(min[1]) === d.minutes)) return [];
  }
  return lines;
}

// Everything the picture says, for either look: the draw and the alt text both read this.
function shareModel(d, { today, paces }) {
  const day = d.date;
  const ok = !!d && !d.rest && !d.done && !d.missed && !!day && day >= today;
  const when = day === today ? "Today" : day === shDay(today, 1) ? "Tomorrow" : "";
  const short = day ? shShort(day) : "";
  const lines = ok ? shLines(d, paces) : [];
  const shown = lines.length > 6 ? [...lines.slice(0, 5), { t: `+ ${lines.length - 5} more steps`, role: "more" }] : lines;
  const distance = d.km ? `${shNum(D(d.km))} ${U()}` : null;
  const time = shTime(d.minutes);
  const title = shTitle(d.name, paces);
  const segs = (d.segments || []).filter((s) => s.w > 0);
  const m = {
    shareable: ok, when, short, kicker: (when ? `${when} · ${short}` : short).toUpperCase(), title,
    typeLabel: d.type_label || "Run", tcolour: shTypeKey(d.colour), distance, time,
    bar: segs.length >= 2 ? segs.map((s) => ({ w: s.w, h: s.h >= 15 ? 100 : s.h <= 7 ? 25 : 50, c: shTypeKey(s.colour) })) : [],
    lines: shown,
    hasTargets: (d.steps || []).some((s) => !s.head && s.target) || shTitle(d.name, false) !== shTitle(d.name, true),
  };
  m.alt = [when ? `${when}, ${short}` : short, title, m.typeLabel, distance, time ? shCap(time) : null, ...shown.map((l) => l.t)]
    .filter(Boolean).join(". ") + ".";
  return m;
}

// The drawing. Sizes are pixels of the 1080 x 1350 picture.
const shSpacing = () => "letterSpacing" in CanvasRenderingContext2D.prototype;
function shWidth(ctx, text, gap) {
  if (!gap) return ctx.measureText(text).width;
  if (shSpacing()) { ctx.letterSpacing = `${gap}px`; const w = ctx.measureText(text).width; ctx.letterSpacing = "0px"; return w; }
  return ctx.measureText(text).width + gap * text.length;
}
function shPut(ctx, text, x, y, gap = 0) {
  if (!gap) return ctx.fillText(text, x, y);
  if (shSpacing()) { ctx.letterSpacing = `${gap}px`; ctx.fillText(text, x, y); ctx.letterSpacing = "0px"; return undefined; }
  // Browsers without letter-spacing on a canvas: one letter at a time.
  let at = x;
  for (const ch of text) { ctx.fillText(ch, at, y); at += ctx.measureText(ch).width + gap; }
  return undefined;
}
function shFit(ctx, text, max, gap = 0) {
  if (shWidth(ctx, text, gap) <= max) return text;
  let t = text;
  while (t.length > 1 && shWidth(ctx, `${t}…`, gap) > max) t = t.slice(0, -1);
  return `${t.trimEnd()}…`;
}
function shWrap(ctx, text, max, most, gap = 0) {
  const lines = [];
  let cur = "";
  const words = text.split(" ");
  for (let i = 0; i < words.length; i += 1) {
    const next = cur ? `${cur} ${words[i]}` : words[i];
    if (!cur || shWidth(ctx, next, gap) <= max) { cur = next; continue; }
    if (lines.length === most - 1) { cur = [cur, ...words.slice(i)].join(" "); break; }
    lines.push(cur);
    cur = words[i];
  }
  lines.push(cur);
  return lines.map((l) => shFit(ctx, l, max, gap));
}
function shRound(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function shDraw(ctx, m, look) {
  const C = PALETTE[look], P = SHARE_P, inner = SHARE_W - 2 * P;
  const font = (w, px, italic) => `${italic ? "italic " : ""}${w} ${px}px ${SHARE_SANS}`;
  ctx.fillStyle = C.bg; ctx.fillRect(0, 0, SHARE_W, SHARE_H);
  ctx.textBaseline = "alphabetic"; ctx.textAlign = "left";
  // The day.
  ctx.font = font(600, 30); ctx.fillStyle = C.muted;
  shPut(ctx, shFit(ctx, m.kicker, inner, 3), P, 150, 3);
  // The title, at most two lines.
  ctx.font = font(700, 80); ctx.fillStyle = C.text;
  const title = shWrap(ctx, m.title, inner, 2, -2.8);
  title.forEach((t, i) => shPut(ctx, t, P, 250 + 84 * i, -2.8));
  // The kind, with a word as well as a colour.
  const chipTop = 250 + 84 * (title.length - 1) + 34;
  ctx.font = font(600, 30);
  const label = shFit(ctx, m.typeLabel, inner - 96);
  const chipW = 22 + 24 + 14 + ctx.measureText(label).width + 26;
  ctx.fillStyle = C.sunken; shRound(ctx, P, chipTop, chipW, 60, 20); ctx.fill();
  ctx.fillStyle = C[m.tcolour]; shRound(ctx, P + 22, chipTop + 18, 24, 24, 8); ctx.fill();
  ctx.fillStyle = C.text; ctx.fillText(label, P + 22 + 24 + 14, chipTop + 40);
  let y = chipTop + 60;
  // Distance and time.
  if (m.distance || m.time) {
    const base = y + 76;
    let x = P;
    if (m.distance) {
      ctx.font = font(700, 72); ctx.fillStyle = C.text; ctx.fillText(m.distance, x, base);
      x += ctx.measureText(m.distance).width + 24;
    }
    if (m.time) { ctx.font = font(500, 36); ctx.fillStyle = C.muted; ctx.fillText(shFit(ctx, m.time, SHARE_W - P - x), x, base); }
    y = base;
  }
  // The shape of the session.
  if (m.bar.length) {
    const top = y + 40, gap = 6, total = m.bar.reduce((a, s) => a + s.w, 0), room = inner - gap * (m.bar.length - 1);
    let x = P;
    m.bar.forEach((s) => {
      const w = Math.max(8, room * s.w / total);
      ctx.fillStyle = C[s.c]; shRound(ctx, x, top + 100 - s.h, w, s.h, 10); ctx.fill();
      x += w + gap;
    });
    y = top + 100;
  }
  // Up to six lines.
  if (m.lines.length) {
    const top = y + 40, h = 72 + 58 * m.lines.length;
    ctx.fillStyle = C.surface; shRound(ctx, P, top, inner, h, 40); ctx.fill();
    ctx.strokeStyle = C.hairline; ctx.lineWidth = 2; shRound(ctx, P + 1, top + 1, inner - 2, h - 2, 39); ctx.stroke();
    ctx.font = font(500, 36);
    m.lines.forEach((l, i) => {
      const row = top + 36 + 58 * i;
      let x = P + 36;
      if (l.role !== "more") {
        ctx.fillStyle = l.role === "work" ? C[m.tcolour] : l.role === "rec" ? C.rec : C.easy;
        shRound(ctx, x, row, 8, 36, 4); ctx.fill();
      }
      x += 8 + 24;
      ctx.fillStyle = l.role === "more" ? C.muted : C.text;
      ctx.fillText(shFit(ctx, l.t, inner - 36 - 8 - 24 - 36), x, row + 28);
    });
  }
  // The name, quietly. Nothing else: no person, no place, no account.
  ctx.font = font(800, 44, true); ctx.fillStyle = C.muted;
  ctx.fillText("Daash", P, 1266);
}

async function shFonts() {
  if (!document.fonts || !document.fonts.load) return;
  const sample = "Daash 0123456789 ×–·+";
  const loads = ["800 44px", "700 80px", "700 72px", "600 30px", "500 36px"].map((f) => document.fonts.load(`${f} Geist`, sample).catch(() => {}));
  await Promise.race([Promise.all(loads).then(() => document.fonts.ready), new Promise((r) => setTimeout(r, 2500))]);
}
// The picture as a PNG, made on this device.
async function shareRender(model, look) {
  await shFonts();
  const canvas = document.createElement("canvas");
  canvas.width = SHARE_W; canvas.height = SHARE_H;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("no canvas");
  shDraw(ctx, model, look);
  const blob = await new Promise((done) => canvas.toBlob(done, "image/png"));
  if (!blob) throw new Error("no image");
  return blob;
}

// Where the buttons are, and what they read.
const SHARE_LABEL = "Share this session as an image";
// `source` is where it was shared from, and what share_session says: today_card, plan_row or session.
const shBtn = (source, day, sid, text = "Share", label = SHARE_LABEL) =>
  `<button type="button" class="pill share-pill" data-share="${source}" data-day="${esc(day)}" data-sid="${esc(sid || "")}" aria-label="${esc(label)}">${ICON.share()}${esc(text)}</button>`;
// The small one (Dec 7): the glyph alone at 20 px in a 44 px target, on Today's Next card and on a Plan row.
// A span, not a button, because a Plan row is a link and a button can't sit inside one.
const SHARE_ICON_LABEL = "Share this session";
const shIcon = (source, day, sid) =>
  `<span role="button" tabindex="0" class="share-icon" data-share="${source}" data-day="${esc(day)}" data-sid="${esc(sid || "")}" aria-label="${SHARE_ICON_LABEL}">${ICON.share(20)}</span>`;

async function shareSession({ date, sid, source, button }) {
  const path = `session/${date}${sid ? `?schedule_id=${encodeURIComponent(sid)}` : ""}`;
  let d = cache.get(path);
  // A saved copy from before the steps carried their kind is asked for again.
  if (d && (d.steps || []).some((s) => !s.head && !s.kind)) d = null;
  if (button) button.disabled = true;
  try {
    d = d || await fresh(path);
  } catch (e) {
    if (e instanceof SignedOut) return route();
    return toast("Couldn't get that session. Try again.");
  } finally {
    if (button) button.disabled = false;
  }
  if (!shareModel(d, { today: isoToday(), paces: true }).shareable) return toast("That session can't be shared.");
  return shareSheet(d, source);
}

function shareSheet(d, source) {
  const S = { paces: true, look: "dark", seq: 0, url: "", file: null, can: false, name: `daash-session-${d.date}.png` };
  const model = () => shareModel(d, { today: isoToday(), paces: S.paces });
  const first = model();
  sheet(`<div class="stack-tight"><span class="strong" id="sheet-title">Share this session</span></div>
    <figure class="share-preview"><img id="share-img" width="1080" height="1350" alt="${esc(first.alt)}" /></figure>
    ${first.hasTargets ? `<div class="stack-tight"><button type="button" class="pill" id="share-paces" aria-pressed="true">Include paces</button>
      <span class="meta">Off hides every pace and heart-rate number.</span></div>` : ""}
    <div class="stack-tight"><span class="meta" id="share-look">Look</span>
      <div class="b-chips" role="radiogroup" aria-labelledby="share-look">
        <button type="button" class="b-chip on" role="radio" aria-checked="true" data-look="dark">Dark</button>
        <button type="button" class="b-chip" role="radio" aria-checked="false" data-look="light">Light</button></div></div>
    <div class="pills"><button type="button" class="pill tall" id="share-go" disabled>${ICON.share()}Share</button>
      <button type="button" class="pill tall" data-close>Close</button></div>
    <span class="meta" id="share-status" role="status"></span>`, (holder) => {
    holder.querySelector(".sheet").classList.add("share");
    const img = $("share-img"), go = $("share-go"), status = $("share-status");
    const relabel = () => { go.innerHTML = S.can ? `${ICON.share()}Share` : `${ICON.save()}Save image`; };
    const forget = () => { if (S.url) URL.revokeObjectURL(S.url); S.url = ""; };
    // Its picture is let go once the sheet is gone, however it was closed.
    const gone = new MutationObserver(() => { if (!holder.contains(img)) { S.seq += 1; forget(); gone.disconnect(); } });
    gone.observe(holder, { childList: true });
    const redraw = async () => {
      const mine = ++S.seq;
      status.textContent = ""; go.disabled = true;
      try {
        const m = model();
        const blob = await shareRender(m, S.look);
        if (mine !== S.seq) return;
        forget();
        S.url = URL.createObjectURL(blob);
        img.src = S.url; img.alt = m.alt;
        try { S.file = new File([blob], S.name, { type: "image/png" }); } catch { S.file = null; }
        S.can = !!(S.file && typeof navigator.canShare === "function" && navigator.canShare({ files: [S.file] }));
        relabel(); go.disabled = false;
      } catch {
        if (mine === S.seq) status.textContent = "Couldn't make the image on this device.";
      }
    };
    const told = () => track("share_session", { source, include_targets: S.paces && first.hasTargets ? "on" : "off" });
    const save = () => {
      const a = document.createElement("a");
      a.href = S.url; a.download = S.name;
      document.body.appendChild(a); a.click(); a.remove();
      holder.innerHTML = "";
      toast("Image saved");
      told();
    };
    go.onclick = async () => {
      if (!S.url) return;
      if (!S.can) return save();
      try {
        // Straight from the tap, with the picture already made, so the phone still counts it as the person's own.
        await navigator.share({ files: [S.file] });
        told();
      } catch (e) {
        if (e && e.name === "AbortError") return;
        S.can = false; relabel();
        status.textContent = "Sharing didn't work here. Save the image instead.";
      }
    };
    const paces = $("share-paces");
    if (paces) paces.onclick = () => {
      S.paces = !S.paces;
      paces.setAttribute("aria-pressed", String(S.paces));
      redraw();
    };
    holder.querySelectorAll("[data-look]").forEach((b) => {
      b.onclick = () => {
        S.look = b.dataset.look;
        holder.querySelectorAll("[data-look]").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-checked", String(x === b)); });
        redraw();
      };
    });
    redraw();
  });
}

// -- the coach's take on a run (Dec 18) ---------------------------------------------------
// The server's words (run_take.py, Dec 28), the same in the native app: what the run showed that its verdict and
// numbers don't already say, then what to do about it. Sent only with the Coach on, and only when there is something
// worth saying. Inside Today's Done today card and at the top of the run's page.
const runTake = (d) => (d && d.take) || null;
// What it is called wherever the app speaks of it: a run, or an activity for anything that isn't one (Dec 28, Bart).
const askWhat = (d) => (d.ride || d.sport || d.what === "activity" ? "activity" : "run");

// The take's block: its label, the words, How did that feel? and the way into the Coach (ask: that button's html).
// No heading of its own (Dec 18, Bart: heading, text, heading, text looked cobbled together): the take is the run's
// next line, led by "Coach’s take" so it still reads as the coach's insight, and How did that feel? is a quiet question.
// On the run's own page (Dec 19, option C) the words are the verdict's second line instead (runHead), so the block
// carries only How did that feel? and the button (words: false).
function takeHtml(d, ask, words = true) {
  const text = words ? runTake(d) : null;
  const feel = d.activity_id && !d.ride && !d.sport ? `<div class="take-feel" data-take-feel>${feelHtml(d.activity_id, "run", undefined, true)}</div>` : "";
  return `<div class="take stack" data-take>
    ${text ? `<p class="take-text"><b>Coach’s take</b> · ${esc(text)}</p>` : ""}${feel}${ask || ""}</div>`;
}

// The top of a run (Dec 19, option C; the same as the native app's RunView): one status line with one dot (how it went
// against its targets and what it counts for: "On target · Counts as done"), the verdict, and with the Coach on the
// take as the verdict's second line, no label. Everything under it is numbers. A run well short of its session says so
// between the two, in amber, and what was on target (Dec 26): "Heart rate on target · 8 of 12 km · Counts as done".
function runStatusLine(d) {
  const steps = (d.planned_and_run || []).filter((r) => !r.compact && r.target);
  const run = steps.filter((r) => r.pace);
  const status = !run.length || d.view === "plain" ? null
    : run.some((r) => r.soft) ? { tone: "warn", word: "Slightly off" }
    : (d.completion && d.completion.status === "partial") || run.length < steps.length ? null
    : { tone: "good", word: "On target" };
  const easy = d.view === "easy" && d.easy_check ? { tone: "warn", word: d.easy_check.head } : null;
  const head = d.effect ? d.effect.head : null;
  const lead = status || easy;
  const short = d.effect ? d.effect.short : null;
  if (lead) return { tone: lead.tone, word: lead.tone === "good" && short && short.on ? short.on : lead.word, short: short && short.text, head };
  if (!head) return null;
  return { tone: head === "Counts as done" ? "good" : null, word: null, short: short && short.text, head };
}

function runHead(d, size) {
  const line = runStatusLine(d);
  const colour = line && line.tone === "good" ? "var(--easy)" : line && line.tone === "warn" ? "var(--amber)" : "var(--muted)";
  const status = line ? `<p class="run-status" style="display:flex;align-items:center;gap:6px;margin:0;font-size:13px;font-weight:600;color:${colour}">${line.tone ? `<span aria-hidden="true" style="width:8px;height:8px;border-radius:4px;background:${colour};flex:none"></span>` : ""}<span>${[line.word && esc(line.word), line.short && `<span class="run-short" style="color:var(--amber);white-space:nowrap">${esc(line.short)}</span>`, line.head && `<span style="white-space:nowrap">${esc(line.head)}</span>`].filter(Boolean).join(" · ")}</span></p>` : "";
  const take = coachOn(d) ? runTake(d) : null;
  return `<div class="stack-tight run-head" style="gap:6px">${status}<p class="verdict"${size ? ` style="font-size:${size}px"` : ""}>${esc(d.verdict)}</p>${take ? `<p class="take-text run-take-line">${esc(take)}</p>` : ""}</div>`;
}

// The same kind of session last time, as numbers (Dec 19): the earlier day against today, with the server's caveat.
function lastTimeView(c) {
  const now = c && c.this, before = c && c.before;
  if (!now || !before || !now.pace || !before.pace) return "";
  const reps = c.basis === "reps", unit = `/${U()}`;
  const rows = [[reps ? "Rep pace" : "Pace", `${before.pace} ${unit}`, `${now.pace} ${unit}`]];
  if (now.hr != null && before.hr != null) rows.push([reps ? "Rep HR" : "HR", `${before.hr} bpm`, `${now.hr} bpm`]);
  return `<section class="stack"><span class="section-title">Last time</span><div class="card table">
    <div class="splits-row head"><span></span><span>${esc(c.day_text || "")}</span><span>TODAY</span></div>
    ${rows.map((r) => `<div class="splits-row"><span class="meta" style="font-size:14px">${esc(r[0])}</span><span class="meta" style="font-size:14px">${esc(r[1])}</span><span style="font-weight:600">${esc(r[2])}</span></div>`).join("")}
  </div>${c.note ? `<span class="meta compare-note" style="font-size:13px">${esc(c.note)}</span>` : ""}</section>`;
}

// Today's Done today card, with the Coach: the run's analysis (the run page's own, cached, so opening the run is
// instant), then its take, How did that feel? and Ask the coach about it inside the card. Nothing on a failure.
async function doneTake() {
  const slot = $("done-take");
  if (!slot) return;
  const id = slot.dataset.run;
  const path = `run/${encodeURIComponent(id)}`;
  const draw = (d) => {
    const here = $("done-take");
    if (!here || here.dataset.run !== id) return;
    if (!d || !coachOn(d)) { here.hidden = true; here.innerHTML = ""; return; }
    here.hidden = false;
    here.innerHTML = takeHtml(d, coachButton(d.coach, "take-ask", `Ask the coach about this ${askWhat(d)}`));
    if (!here.dataset.wired) { here.dataset.wired = "1"; takeWire(here, d.activity_id); }
  };
  const hit = cache.get(path);
  if (hit) draw(hit);
  try {
    const d = await fresh(path, true);
    if (!hit || JSON.stringify(hit) !== JSON.stringify(d)) draw(d);
  } catch (e) {
    if (!(e instanceof SignedOut) && !hit) draw(null);
  }
}

// How did that feel? inside a take: only its own box is drawn again, the take's words and button stay.
function takeWire(root, run) {
  if (!run) return;
  const redraw = () => { const box = root.querySelector("[data-take-feel]"); if (box) box.innerHTML = feelHtml(run, "run", undefined, true); };
  feelWire(root, redraw);
  feelLoad(run, redraw);
}

// -- the session: analysis after the run --------------------------------------

function analysisView(d, from, panel = false) {
  const back = from === "plan" ? "Plan" : from === "progress" ? "Progress" : from === "you" ? "Your activities" : "Today";
  const ask = d.race ? askLink(d, "Ask about the race", d.race.ask?.label)
    : askLink(d, `Ask ${d.assistant === "ChatGPT" ? "ChatGPT" : "Claude"} about it`);
  if (panel) return analysisPanel(d, ask);
  const parts = [`<a class="back" href="${backHref(from)}">${ICON.left()}${back}</a>`,
    // Nov 22: a run past its plan leads with what was run; the plan in a muted line under it.
    `<header class="stack-8"><span class="kicker">${esc(d.kicker)}</span><h1 class="title-xl">${esc(d.name)}</h1>${d.planned_line ? `<span class="meta planned-line">${esc(d.planned_line)}</span>` : ""}${outingLine(d.outing)}${credit(d)}</header>`,
    runHead(d)];
  // With the Coach on, How did that feel? and Ask the coach under the take (the take itself is in runHead).
  const coached = coachOn(d);
  if (coached) parts.push(`<section class="run-take" id="run-feel" aria-label="How did that feel?">${takeHtml(d, ask.html, false)}</section>`);
  parts.push(statsRow(d.stats));
  if (d.race) parts.push(raceView(d.race));
  const chart = runChart(d.chart, d.colour);
  if (chart && !d.planned_and_run) parts.push(`<section class="stack"><span class="section-title">${esc(d.chart_title || (MILES ? "Mile by mile" : "Km by km"))}</span>${chart}</section>`);
  if (d.zones) parts.push(zonesView(d.zones));
  if (d.planned_and_run) {
    // 1 Dec: no HR column when the run has none (the server says so), a compact row for each
    // recovery and extra lap, and "—" for a value there isn't. Amber rows say so in words too.
    const hr = d.has_hr !== false;
    parts.push(`<section class="stack"><span class="section-title">Planned and run</span>${chart}<div class="card table">
      <div class="cmp head${hr ? "" : " nohr"}"><span>STEP</span><span>TARGET</span><span style="text-align:right">PACE</span>${hr ? `<span style="text-align:right">HR</span>` : ""}</div>
      ${d.planned_and_run.map((c) => runStepRow(c, hr)).join("")}
    </div>${d.alignment && d.alignment.note ? `<span class="meta align-note">${esc(d.alignment.note)}</span>` : ""}</section>`);
  }
  const last = lastTimeView(d.compare);
  if (last) parts.push(last);
  if (d.splits) {
    parts.push(`<div class="card table"><button class="splits-toggle" aria-expanded="false" aria-controls="splits" id="splits-toggle">
      <span class="strong">${splitsTitle(d)}</span>
      <span class="meta" style="display:flex;align-items:center;gap:6px;font-size:13.5px"><span id="splits-word">Show</span>${ICON.down()}</span></button>
      <div id="splits" hidden><div class="splits-row head${d.splits_title ? " laps" : ""}">${(d.split_cols || [MILES ? "MILE" : "KM", "PACE", "HR"]).map((h) => `<span>${esc(h)}</span>`).join("")}</div>
      ${d.splits.map((s) => `<div class="splits-row${d.splits_title ? " laps" : ""}"><span class="meta" style="font-size:14px">${esc(s.rest ? "Jogs" : s.km)}</span><span style="font-weight:600">${esc(s.rest ? s.pace : s.partial ? `${s.time} (${s.pace} /${U()})` : s.pace)}</span><span class="meta" style="font-size:14px">${esc(s.hr || "—")}</span></div>`).join("")}
      </div></div>`);
  }
  const shareLink = d.share_url ? `<a class="pill tall" href="${esc(d.share_url)}" target="_blank" rel="noopener">${ICON.share()}Share this ${askWhat(d)}</a>` : "";
  if (!coached) parts.push(`<div class="actions2">${shareLink || `<span></span>`}${ask.html}</div>`);
  else if (shareLink) parts.push(`<div class="actions2">${shareLink}<span></span></div>`);
  return parts.join("");
}

// A race (Dec 5): goal against actual, how it unfolded, the km against the goal pace, and what to do next.
// Everything is the server's words and numbers (race_result.py); this lays them out. Each part is drawn only
// when the server sent it: no goal, no "Goal vs actual" and no goal-pace rows, never a placeholder.
function raceView(r) {
  if (!r) return "";
  const out = [];
  if (r.goal) {
    const g = r.goal;
    out.push(`<section class="stack race-goal"><span class="section-title">Goal vs actual</span><div class="card table">
      <div class="splits-row head"><span></span><span>GOAL</span><span>ACTUAL</span></div>
      <div class="splits-row"><span class="meta" style="font-size:14px">Time</span><span>${esc(g.goal_time)}</span><span style="font-weight:600">${esc(g.actual_time)}</span></div>
      <div class="splits-row"><span class="meta" style="font-size:14px">Avg pace</span><span>${esc(g.goal_pace)}</span><span style="font-weight:600">${esc(g.actual_pace)}</span></div>
      <div class="splits-row race-delta"><span class="meta" style="font-size:14px">Difference</span><span style="grid-column:span 2;font-weight:600${g.beat ? "" : ";color:var(--hard)"}">${esc(g.time_delta)} · ${esc(g.pace_delta)}</span></div>
      </div></section>`);
  }
  if (r.story) {
    const good = r.story.kind === "negative" || r.story.kind === "even";
    out.push(`<section class="stack race-story"><span class="section-title">How it unfolded</span><div class="card insights"><div class="insight"><span class="ic" style="background:var(--${good ? "easy" : "muted"})" aria-hidden="true">${good ? "✓" : "•"}</span><span>${esc(r.story.text)}</span></div></div></section>`);
  }
  if (r.rows && r.rows.length) {
    out.push(`<div class="card table race-rows"><button class="splits-toggle" aria-expanded="false" aria-controls="race-rows" id="race-rows-toggle">
      <span class="strong">${esc(r.rows_label || "Goal pace")}<span style="font-weight:500;color:var(--muted)"> · by ${esc(r.rows_unit || "km")}</span></span>
      <span class="meta" style="display:flex;align-items:center;gap:6px;font-size:13.5px"><span id="race-rows-word">Show</span>${ICON.down()}</span></button>
      <div id="race-rows" hidden><div class="splits-row head race-row"><span>${esc((r.rows_unit || "km").toUpperCase())}</span><span>TARGET</span><span>ACTUAL</span><span style="text-align:right">VS</span></div>
      ${r.rows.map((x) => `<div class="splits-row race-row"><span class="meta" style="font-size:14px">${esc(x.label)}</span><span class="meta">${esc(x.target)}</span><span style="font-weight:600">${esc(x.pace)}</span><span class="${x.ahead === false ? "soft" : ""}" style="text-align:right;font-size:13px">${esc(x.delta)}</span></div>`).join("")}</div></div>`);
  }
  if (r.recovery) {
    out.push(`<section class="stack race-recovery"><span class="section-title">${esc(r.recovery.head)}</span><div class="card insights"><div class="insight"><span class="ic" style="background:var(--muted)" aria-hidden="true">↺</span><span>${esc(r.recovery.text)}</span></div></div></section>`);
  }
  return out.join("");
}

// race_result_viewed, once per view of a race result (a redraw of the same view, or the same race again within a
// few seconds, is not another): two yes/no answers, never the race, its time or its pace.
const RACE_SEEN = { id: null, at: 0 };
function raceViewed(d, seen) {
  if (!d || !d.race || (seen && seen.done)) return;
  if (seen) seen.done = true;
  const now = Date.now();
  if (RACE_SEEN.id === d.activity_id && now - RACE_SEEN.at < 5000) return;
  RACE_SEEN.id = d.activity_id; RACE_SEEN.at = now;
  track("race_result_viewed", { beat_goal: d.race.beat_goal === true, has_goal: d.race.has_goal === true });
}

// The run's numbers, each with what was planned in small grey under it where the plan set one (Nov 22).
function statsRow(stats) {
  const planned = stats.some((s) => s.plan);
  // Three tiles when the run has no heart rate (the server leaves that tile out), four otherwise.
  return `<div class="stats4${stats.length === 3 ? " s3" : ""}">${stats.map((s) => `<div class="stack-tight" style="gap:2px;min-width:0"><span class="v">${esc(s.v)}</span><span class="l">${esc(s.l)}</span>${planned ? `<span class="plan">${esc(s.plan || "")}</span>` : ""}</div>`).join("")}</div>`;
}

// After a run (Nov 11): the session as planned with what was run inside it,
// and a few lines on what it shows. Worked out on the server (run_view.py);
// this only draws them.
function runChart(c, colour) {
  if (c && c.mode === "time") return rideTimeChart(c, colour);
  if (c && c.mode === "laps") return rideLapsChart(c, colour);
  if (!c || !c.parts || c.parts.length < 2) return "";
  const W = 340;
  const tone = (k) => k === "work" || k === "km" ? `var(--${colour || "easy"})` : k === "stride" ? "var(--hard)" : "var(--rec)";
  const parts = c.parts;
  // A saved copy of the answer from before the server worked out where the bars go has no w, y or h:
  // no chart rather than a blank one full of NaN, until the fresh answer replaces it.
  if (!parts.every((p) => c.mode === "steps" ? Number.isFinite(p.w) && Number.isFinite(p.y)
    : p.k !== "km" || Number.isFinite(p.h))) return "";
  if (c.mode === "steps" && c.band && c.band.kind === "pace" && !(Number.isFinite(c.band.top) && Number.isFinite(c.band.bottom))) return "";
  let body = "";
  let key = "";
  if (c.mode === "steps") {
    // 1 Dec: where each bar goes (its width as a share of the session, the height its top edge
    // sits at, the band's top and bottom) is worked out on the server (run_view.chart_geometry),
    // in fractions of the chart's height. This only turns them into pixels and draws.
    const gap = 2, H = 150, floor = H;
    const room = W - gap * (parts.length - 1);
    const band = c.band && c.band.kind === "pace" && c.band.top != null ? c.band : null;
    const bandTop = band ? band.top * H : 0, bandBot = band ? band.bottom * H : 0;
    let x = 0;
    parts.forEach((p) => {
      const w = Math.max(3, p.w * room);
      const mid = x + w / 2;
      const y = p.y * H;
      if (p.k === "work") {
        if (band) {
          body += `<rect x="${x.toFixed(1)}" y="${bandTop.toFixed(1)}" width="${w.toFixed(1)}" height="${(floor - bandTop).toFixed(1)}" rx="3" fill="none" stroke="var(--button)" stroke-dasharray="3 3"/>`;
          body += `<rect x="${x.toFixed(1)}" y="${bandTop.toFixed(1)}" width="${w.toFixed(1)}" height="${(bandBot - bandTop).toFixed(1)}" fill="var(--band-${colour === "hard" ? "hard" : "easy"})"/>`;
        }
        body += `<rect x="${(x + Math.min(5, w / 6)).toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(2, w - 2 * Math.min(5, w / 6)).toFixed(1)}" height="${(floor - y).toFixed(1)}" rx="3" fill="${tone("work")}" ${p.on === false ? 'opacity="0.55"' : ""}/>`;
        if (w >= 26 && p.pace) body += `<text class="v" x="${mid.toFixed(1)}" y="${((band ? bandTop : y) - 6).toFixed(1)}" text-anchor="middle">${esc(p.pace)}</text>`;
        if (w >= 40 && p.hr_text) body += `<text x="${mid.toFixed(1)}" y="${floor + 16}" text-anchor="middle">${esc(p.hr_text)}</text>`;
      } else if (p.k === "stride") {
        body += `<rect x="${(x + 0.5).toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(2, w - 1).toFixed(1)}" height="${(floor - y).toFixed(1)}" rx="1.5" fill="${tone("stride")}"/>`;
      } else {
        body += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${w.toFixed(1)}" height="${(floor - y).toFixed(1)}" rx="2" fill="${tone("rec")}"/>`;
        if (p.label && w >= 56) body += `<text x="${(x + 2).toFixed(1)}" y="${floor + 16}">${esc(p.label)}</text>`;
      }
      x += w + gap;
    });
    body = `<svg viewBox="0 -4 ${W} ${floor + 26}" role="img" aria-label="${esc(c.caption || "The session as planned and as run")}">${body}</svg>`;
    key = band ? `<span><i style="border:1px dashed var(--button)"></i>Planned</span><span><i style="background:var(--band-${colour === "hard" ? "hard" : "easy"})"></i>Target ${esc(band.text)}</span><span><i style="background:${tone("work")}"></i>Your rep</span>`
      : `<span><i style="background:${tone("work")}"></i>Repeats</span><span><i style="background:var(--rec)"></i>Easy and recoveries</span>`;
  } else {
    const kms = parts.filter((p) => p.k === "km");
    // Nov 24: strides are drawn over the km bars where they happened (at: the
    // km they fell at), not in a block of their own after the run.
    const strides = parts.filter((p) => p.k === "stride" && p.at != null && p.p && Number.isFinite(p.bar));
    const roomKm = W;
    const kmW = (roomKm - 3 * (kms.length - 1)) / kms.length;
    // How tall each bar is (k.h, 0 to 1, quicker taller) is worked out on the server (run_view.km_geometry).
    const top = 26, bot = 110;
    const yKm = (k) => bot - k.h * (bot - top);
    // Nov 22: a run past its plan. The bars after the plan's last km are the extra, tinted apart.
    const ends = c.plan_ends && c.plan_ends < kms.length ? c.plan_ends : 0;
    const past = (i) => ends && i >= ends;
    // The session's own colour, faded, outlined in it: the same run, past what was asked.
    const extraFill = `color-mix(in srgb, ${tone("km")} 32%, transparent)`;
    // Where a stride sits along the bars: the server says which bar (bar) and how far along it (frac).
    const barAt = (p) => [p.bar, p.bar * (kmW + 3) + p.frac * kmW];
    // Each stride a short tick in the strides' colour on top of the bar it
    // happened in: where a stride was, not its pace on another scale. That
    // bar's pace label goes above the ticks, so nothing overlaps.
    const TICK = 9;
    const spikeTop = {};
    let spikes = "";
    strides.forEach((p) => {
      const [i, at] = barAt(p);
      const barTop = yKm(kms[i]);
      const y = barTop - TICK;
      spikeTop[i] = Math.min(spikeTop[i] ?? y, y);
      const x = Math.min(roomKm - 3, Math.max(0, at - 1.5));
      spikes += `<rect class="stride-spike" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="3" height="${(TICK + 3).toFixed(1)}" rx="1.5" fill="${tone("stride")}"/>`;
    });
    kms.forEach((k, i) => {
      const x = i * (kmW + 3), y = yKm(k);
      body += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${kmW.toFixed(1)}" height="${(bot - y).toFixed(1)}" rx="3" fill="${past(i) ? extraFill : tone("km")}" ${past(i) ? `stroke="${tone("km")}" stroke-width="1"` : ""}/>`;
      // A ride's bars are its speed (Nov 15); a run's its pace: the server's text either way.
      const shown = k.pace;
      if (kmW >= 24 && shown) body += `<text class="v" x="${(x + kmW / 2).toFixed(1)}" y="${((spikeTop[i] ?? y) - 5).toFixed(1)}" text-anchor="middle" style="font-size:11px">${shown}</text>`;
    });
    body += spikes;
    // Heart rate straight under the bars, each km's point under its own bar
    // with a faint guide down to it, and the km named once, under both (Nov 12).
    const hrs = kms.filter((k) => k.hr);
    let labelY = 124, height = 130;
    if (hrs.length >= 2 && hrs.every((k) => Number.isFinite(k.hy))) {
      const band = c.band && c.band.kind === "hr" && Number.isFinite(c.band.ylo) ? c.band : null;
      const hTop = bot + 20, hBot = bot + 64;
      // The points' and the easy range's heights (hy, ylo, yhi, 0 to 1) are the server's.
      const yHr = (k) => hBot - k.hy * (hBot - hTop);
      const yBand = (share) => hBot - share * (hBot - hTop);
      const midOf = (i) => i * (kmW + 3) + kmW / 2;
      const peak = Math.max(...hrs.map((k) => k.hr));
      const named = (k, i) => i === 0 || i === kms.length - 1 || (k.hr === peak && hrs.findIndex((h) => h.hr === peak) === hrs.indexOf(k));
      kms.forEach((k, i) => {
        if (!k.hr) return;
        const end = yHr(k) - (named(k, i) ? 17 : 3);
        if (end > bot + 4) body += `<line class="guide" x1="${midOf(i).toFixed(1)}" y1="${(bot + 3).toFixed(1)}" x2="${midOf(i).toFixed(1)}" y2="${end.toFixed(1)}" stroke="var(--hairline)" stroke-width="1" stroke-dasharray="2 3"/>`;
      });
      // The easy range runs the whole width (Nov 24): it still applied after the plan ended.
      if (band) body += `<rect x="0" y="${yBand(band.yhi).toFixed(1)}" width="${roomKm.toFixed(1)}" height="${(yBand(band.ylo) - yBand(band.yhi)).toFixed(1)}" rx="4" fill="var(--band-easy)" stroke="var(--band-easy-line)" stroke-width="0.8"/>`;
      const pts = kms.map((k, i) => k.hr ? `${midOf(i).toFixed(1)},${yHr(k).toFixed(1)}` : "").filter(Boolean).join(" ");
      body += `<polyline points="${pts}" fill="none" stroke="var(--ink-2)" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/>`;
      kms.forEach((k, i) => {
        if (k.hr && named(k, i)) body += `<text x="${midOf(i).toFixed(1)}" y="${(yHr(k) - 5).toFixed(1)}" text-anchor="middle" style="fill:var(--ink-2)">${k.hr}</text>`;
      });
      labelY = hBot + 16;
      height = labelY + 4;
      // Nov 24: no key for the bars past the plan: the dashed "Plan ends" says it.
      key = `<span><i style="background:${tone("km")}"></i>${esc(c.bar_label || (MILES ? "Mile pace" : "Km pace"))}</span>${strides.length ? `<span><i style="background:var(--hard);width:3px"></i>${esc(c.strides || `${strides.length} \u00d7 strides`)}</span>` : ""}<span><i style="background:var(--ink-2);height:2px"></i>Heart rate</span>${band ? `<span><i style="background:var(--band-easy)"></i>Target ${esc(band.text)}</span>` : ""}`;
    }
    // The axis runs from the first km to the whole distance (Nov 22: it ended at the last part km, "Km 0.2").
    body += `<text x="0" y="${labelY}">${MILES ? "Mile" : "Km"} ${esc(kms[0].label)}</text><text x="${(roomKm).toFixed(1)}" y="${labelY}" text-anchor="end">${MILES ? "Mile" : "Km"} ${esc(c.total_km != null ? String(c.total_km) : kms[kms.length - 1].label)}</text>`;
    if (ends) {
      // A dashed line where the plan ended, through the bars and the heart rate under them.
      const lx = ends * (kmW + 3) - 1.5;
      body += `<line x1="${lx.toFixed(1)}" y1="6" x2="${lx.toFixed(1)}" y2="${(labelY - 12).toFixed(1)}" stroke="var(--ink-2)" stroke-width="1.2" stroke-dasharray="4 3"/>`
        + `<text x="${(lx - 4).toFixed(1)}" y="14" text-anchor="end" style="fill:var(--ink-2)">Plan ends</text>`;
    }
    body = `<svg viewBox="0 0 ${W} ${height}" role="img" aria-label="${esc(c.caption || (c.unit === "kmh" ? "Each lap's speed and heart rate" : (MILES ? "Each mile's pace and heart rate" : "Each km's pace and heart rate")))}">${body}</svg>`;
  }
  return `<div class="card run-chart">${body}${key ? `<div class="chart-key">${key}</div>` : ""}${c.caption ? `<span class="chart-caption">${esc(c.caption)}</span>` : ""}</div>`;
}

// An indoor ride over time (Jan 1): power as a filled shape with the heart rate drawn over it on its own scale, or the
// heart rate alone. Each is a list of heights (0 to 1) at equal steps of time, null where nothing was recorded; every
// place and label is the server's (ride_view.py).
function rideTimeChart(c, colour) {
  const W = 340, top = 16, bot = 150;
  const yAt = (h) => bot - h * (bot - top);
  const line = c.power || c.hr;
  if (!line || line.length < 2) return "";
  const xAt = (i, n) => (i + 0.5) * W / n;
  // The stretches with readings: a gap in the recording stays a gap.
  const runs = (values) => values.reduce((out, h, i) => {
    if (h == null) out.push([]); else out[out.length - 1].push([xAt(i, values.length), yAt(h)]);
    return out;
  }, [[]]).filter((r) => r.length > 1);
  const path = (r) => r.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`).join("");
  const tone = `var(--${colour || "easy"})`;
  let body = (c.grid || []).map((g) => `<line x1="0" x2="${W}" y1="${yAt(g.h).toFixed(1)}" y2="${yAt(g.h).toFixed(1)}" stroke="var(--hairline)"/>`).join("");
  if (c.power) body += runs(c.power).map((r) => `<path class="ride-power" d="${path(r)}L${r[r.length - 1][0].toFixed(1)} ${bot}L${r[0][0].toFixed(1)} ${bot}Z" fill="${tone}" fill-opacity="0.45" stroke="none"/><path d="${path(r)}" fill="none" stroke="${tone}" stroke-width="1.4" stroke-linejoin="round"/>`).join("");
  if (c.hr) body += runs(c.hr).map((r) => `<path class="ride-hr" d="${path(r)}" fill="none" stroke="var(--ink)" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/>`).join("");
  body += (c.grid || []).map((g) => `<text class="halo" x="0" y="${(yAt(g.h) - 4).toFixed(1)}">${esc(g.label)}</text>`).join("");
  const peak = c.hr && c.hr_peak;
  if (peak) {
    const x = xAt(peak.i, c.hr.length), y = yAt(peak.h);
    body += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3" fill="var(--ink)"/><text class="v halo" x="${Math.min(W - 24, Math.max(60, x)).toFixed(1)}" y="${(y - 7).toFixed(1)}" text-anchor="middle">${esc(peak.label)}</text>`;
  }
  body += `<line x1="0" x2="${W}" y1="${bot}" y2="${bot}" stroke="var(--button)"/>`;
  body += (c.ticks || []).map((t) => `<text x="${(t.x * W).toFixed(1)}" y="${bot + 16}" text-anchor="middle">${esc(t.label)}</text>`).join("");
  body += `<text x="${W}" y="${bot + 16}" text-anchor="end">${esc(c.end)}</text>`;
  const key = `${c.power ? `<span><i style="background:${tone}"></i>Power</span>` : ""}${c.hr ? `<span><i style="background:var(--ink);height:2px"></i>Heart rate</span>` : ""}`;
  return `<div class="card run-chart ride-time"><svg viewBox="0 0 ${W} ${bot + 20}" role="img" aria-label="${esc(c.words)}">${body}</svg><div class="chart-key">${key}</div></div>`;
}

// A structured ride's laps (Jan 1): each as wide as it was long and as tall as its watts, the intervals in colour.
function rideLapsChart(c, colour) {
  const W = 340, top = 20, bot = 130, gap = 2;
  const parts = c.parts || [];
  if (parts.length < 2) return "";
  const room = W - gap * (parts.length - 1);
  let x = 0, body = "";
  parts.forEach((p) => {
    const w = p.w * room, h = Math.max(2, (p.h || 0) * (bot - top)), y = bot - h, work = p.k === "work";
    body += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(1, w).toFixed(1)}" height="${h.toFixed(1)}" rx="${Math.min(3, w / 3).toFixed(1)}" fill="var(--${work ? colour || "easy" : "rec"})"/>`;
    if (p.v && w >= (work ? 20 : 34)) body += `<text class="${work ? "v" : ""}" x="${(x + w / 2).toFixed(1)}" y="${(y - 5).toFixed(1)}" text-anchor="middle">${esc(p.v)}</text>`;
    x += w + gap;
  });
  return `<div class="card run-chart ride-laps"><svg viewBox="0 0 ${W} ${bot + 2}" role="img" aria-label="${esc(c.words)}">${body}</svg>
    <div class="chart-key"><span><i style="background:var(--${colour || "easy"})"></i>Intervals, in watts</span><span><i style="background:var(--rec)"></i>Easy and recoveries</span></div></div>`;
}

// Time in each zone, as Garmin counted it (Jan 1): an indoor ride's power zones, or its heart rate zones.
function zonesView(z) {
  if (!z || !z.rows || !z.rows.length) return "";
  return `<section class="stack ride-zones"><span class="section-title">${esc(z.title)}</span><div class="card zones">${z.rows.map((r) => `<div class="zone">
      <span class="zn">${esc(r.zone)}</span><span class="zl"><span class="strong">${esc(r.name || r.range || `Zone ${r.zone}`)}</span>${r.name && r.range ? `<span class="meta">${esc(r.range)}</span>` : ""}</span>
      <span class="zt"><span class="strong">${esc(r.time)}</span><span class="meta">${esc(r.percent)}</span></span>
      <span class="zb" aria-hidden="true"><i style="width:${(r.w * 100).toFixed(1)}%"></i></span></div>`).join("")}
    ${z.note ? `<span class="meta zone-note">${esc(z.note)}</span>` : ""}</div></section>`;
}

// What a run shows about itself (1 Dec): the rep insights that apply, each a sentence with its number, worked out on the server.
function insightsView(list) {
  if (!list || !list.length) return "";
  return `<section class="stack"><span class="section-title">What it shows</span><div class="card insights">${list.map((x) =>
    `<div class="insight"><span class="ic" style="background:var(--${x.tone === "good" ? "easy" : "muted"})" aria-hidden="true">${x.tone === "good" ? "✓" : "•"}</span><span><b class="ihead">${esc(x.head)}</b>${esc(x.text)}</span></div>`).join("")}</div></section>`;
}

// Compared with the last session of the same kind: one sentence, from the server.
function compareView(c) {
  if (!c || !c.text) return "";
  return `<section class="stack"><span class="section-title">Compared with last time</span><div class="card insights"><div class="insight"><span class="ic" style="background:var(--muted)" aria-hidden="true">↺</span><span>${esc(c.text)}${c.note ? `<span class="meta compare-note" style="display:block;margin-top:4px;font-size:13px">${esc(c.note)}</span>` : ""}</span></div></div></section>`;
}

// An easy run's pace at heart rate against the easy runs of 3 to 7 weeks before.
function trendView(t) {
  if (!t || !t.text) return "";
  const icon = t.direction === "better" ? "↗" : t.direction === "worse" ? "↘" : "→";
  return `<section class="stack"><span class="section-title">Against your recent easy runs</span><div class="card insights"><div class="insight"><span class="ic" style="background:var(--${t.tone === "easy" ? "easy" : "muted"})" aria-hidden="true">${icon}</span><span><b class="ihead">${esc(t.head)}</b>${esc(t.text)}</span></div></div></section>`;
}

// A session saved as several runs (Dec 24): the other ones, each opening its own page, with the way back kept.
function runHref(id) {
  const query = location.hash.split("?")[1];
  return `#/run/${encodeURIComponent(id)}${query ? `?${query}` : ""}`;
}
function outingLine(o) {
  if (!o || !o.runs || !o.runs.length) return "";
  return `<span class="meta outing">${esc(o.text)} ${o.runs.map((r) => `<a class="outing-run" href="${runHref(r.activity_id)}">${esc(r.text)}${ICON.right(14)}</a>`).join(" ")}</span>`;
}

// One row of the "Planned and run" table. A recovery or extra lap is a small line: its time, pace and heart rate.
function runStepRow(c, hr) {
  // A step recorded on its own opens that run (Dec 24).
  const [tag, own, more] = c.activity_id ? [`a href="${runHref(c.activity_id)}"`, "a", ICON.right(13)] : ["div", "div", ""];
  if (c.compact) {
    return `<${tag} class="cmp compact${hr ? "" : " nohr"}"><span class="lab"><span class="bar bg-${esc(c.colour)}"></span><span class="meta" style="font-size:12.5px">${esc(c.label)}${c.kind === "extra" && c.note ? ` · ${esc(c.note)}` : c.amount ? ` · ${esc(c.amount)}` : ""}${more}</span></span>
      <span class="tgt">${esc(c.duration || "—")}</span><span class="num">${esc(c.pace || "—")}</span>${hr ? `<span class="num">${esc(c.hr || "—")}</span>` : ""}</${own}>`;
  }
  // An off-target rep is amber, with its words beside it (never colour alone, never red).
  return `<${tag} class="cmp${hr ? "" : " nohr"}"><span class="lab"><span class="bar bg-${esc(c.colour)}"></span>
    <span class="stack-tight" style="gap:1px;min-width:0"><span style="font-size:14.5px;font-weight:600">${esc(c.label)}${more}</span><span class="meta ${c.soft ? "soft" : ""}" style="font-size:12.5px">${esc(c.note)}${spark(c)}</span></span></span>
    <span class="tgt">${esc(c.target || "—")}</span><span class="num ${c.soft && c.miss !== "high" ? "soft" : ""}">${esc(c.pace || "—")}</span>${hr ? `<span class="num ${c.miss === "high" ? "soft" : ""}">${esc(c.hr || "—")}</span>` : ""}</${own}>`;
}

// Strides as one row (Nov 11): each one's pace as a little bar, quicker taller.
function spark(c) {
  if (!c.spark_h || c.spark_h.length < 2) return "";
  return `<span class="spark" aria-hidden="true">${c.spark_h.map((h) => `<i class="bg-${esc(c.colour)}" style="height:${h}%"></i>`).join("")}</span>`;
}

// An easy session run harder than its target (Nov 9).
function easyCheck(c) {
  return `<div class="card amber" style="padding:14px"><span class="stack-tight" style="gap:2px"><span class="strong">${esc(c.head)}</span>
    <span class="meta" style="font-size:13.5px;line-height:1.45">${esc(c.sub)}</span></span></div>`;
}

// The panel's analysis: planned and run beside the splits, the splits open.
// "Splits · 10.7 km"; a structured ride's are its laps.
const splitsTitle = (d) => d.splits_title ? esc(d.splits_title) : `Splits<span style="font-weight:500;color:var(--muted)"> · ${esc(d.km)} ${U()}</span>`;

function analysisPanel(d, ask) {
  const rows = (d.planned_and_run || []).map((c) => c.compact ? `<div class="pcmp compact"><span class="bar bg-${esc(c.colour)}"></span>
      <span class="meta" style="font-size:12px">${esc([c.label, c.kind === "extra" ? c.note : c.amount].filter(Boolean).join(" · "))}</span>
      <span class="meta" style="text-align:right;font-size:12px;white-space:nowrap">${esc([c.duration, c.pace, c.hr].filter(Boolean).join(" · "))}</span></div>` : `<div class="pcmp"><span class="bar bg-${esc(c.colour)}"></span>
      <span class="stack-tight" style="gap:1px;min-width:0"><span style="font-size:14px;font-weight:600">${c.activity_id ? `<a class="outing-run" href="${runHref(c.activity_id)}">${esc(c.label)}${ICON.right(13)}</a>` : esc(c.label)}</span>
        <span class="meta ${c.soft ? "soft" : ""}" style="font-size:12px">${esc(c.soft ? c.note : [c.note, c.target].filter(Boolean).join(" · "))}${spark(c)}</span></span>
      <span class="stack-tight" style="gap:1px;align-items:flex-end"><span class="${c.soft && c.miss !== "high" ? "soft" : ""}" style="font-size:14px;font-weight:600">${esc(c.pace || "—")}</span>
        <span class="meta ${c.miss === "high" ? "soft" : ""}" style="font-size:12px">${c.hr ? `${esc(c.hr)} bpm` : ""}</span></span></div>`).join("");
  const splits = (d.splits || []).map((s) => `<div class="psplit"><span class="meta">${esc(s.rest ? "Jogs" : s.km)}</span>
      <span style="font-weight:600;white-space:nowrap">${esc(s.rest ? s.pace.replace(" for ", " · ") : s.partial ? `${s.time} (${s.pace})` : s.pace)}</span><span class="meta" style="text-align:right">${esc(s.hr || "—")}</span></div>`).join("");
  return `<h2 class="title-xl" style="font-size:32px">${esc(d.name)}</h2>${d.planned_line ? `<span class="meta planned-line">${esc(d.planned_line)}</span>` : ""}${outingLine(d.outing)}${credit(d)}
    ${runHead(d, 19)}
    ${coachOn(d) ? `<section class="run-take" id="panel-take" aria-label="How did that feel?">${takeHtml(d, ask.html, false)}</section>` : ""}
    ${statsRow(d.stats)}
    ${d.race ? raceView(d.race) : ""}
    ${d.ride && d.chart ? `<span class="strong">${esc(d.chart_title)}</span>` : ""}${runChart(d.chart, d.colour)}
    ${zonesView(d.zones)}
    ${lastTimeView(d.compare)}
    <div class="panel-two">${rows ? `<section class="stack-8"><span class="strong">Planned and run</span><div class="card table">${rows}</div>${d.alignment && d.alignment.note ? `<span class="meta align-note">${esc(d.alignment.note)}</span>` : ""}</section>` : ""}
      ${splits ? `<section class="stack-8"><span class="strong">${splitsTitle(d)}</span>
        <div class="card table${d.splits_title ? " laps" : ""}"><div class="psplit head">${(d.split_cols || [MILES ? "MILE" : "KM", "PACE", "HR"]).map((h, i) => `<span${i === 2 ? ' style="text-align:right"' : ""}>${esc(h)}</span>`).join("")}</div>${splits}</div></section>` : ""}</div>
    <div class="actions2">${d.share_url ? `<a class="pill tall" href="${esc(d.share_url)}" target="_blank" rel="noopener">${ICON.share()}Share this ${askWhat(d)}</a>` : `<span></span>`}${coachOn(d) ? "<span></span>" : ask.html}</div>`;
}

// Desktop: a session or run opens in a panel over the calendar, and closing
// it leaves you where you were.
async function showPanel(kind, id, params) {
  // A run opened from Progress (its Longest run tile) opens over Progress, as one from Plan opens over Plan, and one from
  // You's activities over those.
  if (!(["progress", "you"].includes(base) && params.get("from") === base) && base !== "today" && base !== "plan") await showToday();
  const holder = $("panel");
  holder.innerHTML = `<div class="panel" role="dialog" aria-modal="false" aria-labelledby="panel-kicker">
    <div class="panel-head"><span class="kicker" id="panel-kicker"></span>
      <button class="pill icon" id="panel-close" aria-label="Close" style="border:0">${svg('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>')}</button></div>
    <div class="panel-body" id="panel-body"><div class="skeleton" style="min-height:300px"></div></div></div>`;
  holder.hidden = false;
  $("panel-close").onclick = closePanel;
  const sid = params.get("sid");
  const seen = { done: false };
  const path = kind === "session" ? `session/${id}${sid ? `?schedule_id=${encodeURIComponent(sid)}` : ""}` : `run/${encodeURIComponent(id)}`;
  const draw = (d) => {
    const log = kind === "session" ? strengthLogged(d) : null;
    if (log) { location.replace(ST.savedHref(log.id, params.get("from"))); return; }
    if (kind === "session" && d.done && d.activity_id) { location.replace(`#/run/${d.activity_id}?from=${params.get("from") || "today"}${params.get("week") ? `&week=${encodeURIComponent(params.get("week"))}` : ""}`); return; }
    const during = kind === "run" && d.strength && ST ? ST.loggedHref(d, params.get("from")) : null;
    if (during) { location.replace(during); return; }
    if (!$("panel-body")) return;
    $("panel-kicker").textContent = d.kicker || "";
    $("panel-kicker").classList.toggle("red", !!d.today);
    if (d.strength && kind === "run") { $("panel-body").innerHTML = strengthDone(d, params.get("from"), true); if (!ST) loadStrength().then(() => draw(d)); return; }
    $("panel-body").innerHTML = kind === "run" ? analysisView(d, "today", true) : d.rest ? restView(d, "today").replace(/<a class="back"[^]*?<\/a>/, "") : previewView(d, "today", true);
    if (kind === "session") purposeSeen(d, seen);
    if (kind === "run") {
      raceViewed(d, seen);
      const rt = $("race-rows-toggle");
      if (rt) rt.onclick = () => {
        const open = rt.getAttribute("aria-expanded") !== "true";
        rt.setAttribute("aria-expanded", String(open));
        $("race-rows").hidden = !open;
        $("race-rows-word").textContent = open ? "Hide" : "Show";
      };
    }
    wire($("panel-body"));
    if (kind === "run" && $("panel-take")) takeWire($("panel-take"), d.activity_id);
  };
  const hit = cache.get(path);
  if (hit) { draw(hit); $("panel-close").focus(); }
  try {
    const d = await fresh(path);
    if (!hit || JSON.stringify(hit) !== JSON.stringify(d)) draw(d);
    if (!hit) $("panel-close").focus();
  } catch (e) {
    if (e instanceof SignedOut) return route();
    if (!hit && $("panel-body")) $("panel-body").innerHTML = `<div class="empty"><span class="strong">${esc(e.message)}</span></div>`;
  }
}

// An edit made in the panel shows on the calendar under it straight away.
function refreshUnderPanel() {
  if (!desktop() || $("panel").hidden) return;
  if (base === "today") showToday();
  else if (base === "plan") showPlan("week", new URLSearchParams());
}

function closePanel() {
  $("panel").hidden = true;
  $("panel").innerHTML = "";
  location.hash = base === "plan" ? backHref("plan") : base === "progress" ? "#/progress" : base === "you" ? "#/you/runs" : "#/today";
}

document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("panel").hidden) closePanel(); });

/** A strength session from the watch (Dec 28); a skeleton until strength.js is in, which draws the screen again. */
const strengthDone = (d, from, panel = false) => (ST ? ST.activity(d, from, panel) : `<h1 class="title-xl">${esc(d.name)}</h1><div class="skeleton" style="min-height:260px"></div>`);

async function showRun(id, params) {
  tabs(["plan", "progress", "you"].includes(params.get("from")) ? params.get("from") : "today");
  const seen = { done: false };
  return show(`run/${encodeURIComponent(id)}`, (d) => {
    if (d.strength) {
      const log = ST && ST.loggedHref(d, params.get("from"));
      if (log) location.replace(log); else $("screen").innerHTML = strengthDone(d, params.get("from"));
      return;
    }
    $("screen").innerHTML = analysisView(d, params.get("from"));
    raceViewed(d, seen);
    usefulMoment();
    if ($("run-feel")) takeWire($("run-feel"), d.activity_id);
    const rt = $("race-rows-toggle");
    if (rt) rt.onclick = () => {
      const open = rt.getAttribute("aria-expanded") !== "true";
      rt.setAttribute("aria-expanded", String(open));
      $("race-rows").hidden = !open;
      $("race-rows-word").textContent = open ? "Hide" : "Show";
    };
    const t = $("splits-toggle");
    if (t) t.onclick = () => {
      const open = t.getAttribute("aria-expanded") !== "true";
      t.setAttribute("aria-expanded", String(open));
      $("splits").hidden = !open;
      $("splits-word").textContent = open ? "Hide" : "Show";
    };
  }, (e) => failed(e.message, () => showRun(id, params)));
}

// -- How did that feel? (Dec 18) ----------------------------------------------------------
// Easy, OK, Hard or Very hard and an optional one-line note, kept per run on the server (POST chat/feel) and read by the
// Coach's run review as the runner's own words. On a run's page with the Coach on, and under the Coach's latest run review.
// The same four words and the 140-character note as the native app (features/coach/FeelInput.tsx).
const FEEL_LEVELS = [["easy", "Easy"], ["ok", "OK"], ["hard", "Hard"], ["very_hard", "Very hard"]];
const FEEL_MAX = 140;
const FEEL_WORDS = { easy: "easy", ok: "OK", hard: "hard", very_hard: "very hard" };
// run id -> {saved: {level, note}, level (the pill just tapped), note (the box's words), open: "level" | "note" | "", ready, saving, error}
const FEELS = new Map();

function feelState(run, seed) {
  const key = String(run);
  if (!FEELS.has(key)) FEELS.set(key, { saved: null, level: "", note: "", open: "", ready: false, saving: false, error: "" });
  const f = FEELS.get(key);
  if (seed && !f.ready) {
    f.ready = true;
    f.saved = seed.level ? { level: seed.level, note: seed.note || "" } : null;
  }
  return f;
}

// One tap (Dec 22): a pill saves and the question folds to "Felt OK · Change · Add a note". The note's box opens only when
// asked for, and Change brings the pills back. Nothing is drawn until the server has said what was answered before, so
// an answered run never asks again.
function feelHtml(run, where, seed, quiet = false) {
  // Feel is kept against Garmin's numeric ids; an Intervals.icu run ("i" and digits) has none yet (Dec 19).
  if (!/^\d+$/.test(String(run))) return "";
  const f = feelState(run, seed);
  if (!f.ready) return "";
  const id = esc(String(run));
  const error = f.error ? `<span class="meta" role="alert">${esc(f.error)}</span>` : "";
  const box = (inner) => `<div class="feel stack-8" data-feel-run="${id}" data-feel-where="${where}">${inner}${error}</div>`;
  if (!f.saved || f.open === "level") {
    const on = f.level || (f.saved && f.saved.level);
    return box(`<span class="${quiet ? "meta feel-q" : "kicker"}" id="feel-h-${id}">How did that feel?</span>
    <div class="pills" role="radiogroup" aria-labelledby="feel-h-${id}">${FEEL_LEVELS.map(([v, l]) =>
      `<button type="button" class="pill feel-level" role="radio" data-feel-level="${v}" aria-checked="${on === v}">${l}</button>`).join("")}</div>`);
  }
  const noting = f.open === "note";
  return box(`<div class="feel-line"><span class="feel-said" role="status">Felt ${FEEL_WORDS[f.saved.level]}</span>
    <button type="button" class="link-plain" data-feel-change aria-label="Change how it felt">Change</button>
    ${noting ? "" : `<button type="button" class="link-plain" data-feel-add>${f.saved.note ? "Edit note" : "Add a note"}</button>`}</div>
    ${noting ? `<input class="field feel-note" type="text" enterkeyhint="done" maxlength="${FEEL_MAX}" placeholder="Anything to add?" aria-label="A note about how it felt, optional" value="${esc(f.note)}" data-feel-note>
    <div class="pills" style="align-items:center"><button type="button" class="pill" data-feel-save ${f.saving ? "disabled" : ""}>${f.saving ? "Saving…" : "Save note"}</button>
      <span class="meta" data-feel-count>${f.note.length}/${FEEL_MAX}</span></div>` : f.saved.note ? `<span class="meta feel-words">${esc(f.saved.note)}</span>` : ""}`);
}

async function feelLoad(run, redraw) {
  const f = feelState(run);
  if (f.ready) return;
  // One read per run, shared by every place that shows it; a run the server can't answer for still gets the pills.
  f.loading = f.loading || api(`chat/feel?activity_id=${encodeURIComponent(run)}`).then((r) => r.feel, () => null);
  const seed = await f.loading;
  feelState(run, seed || { level: null });
  redraw();
}

// One listener for a block that holds feel forms (the run page's section, the chat log); redraw draws them again.
function feelWire(root, redraw) {
  // Drawing again drops the focus: it goes to what replaced the button that was pressed, but is never taken from
  // somewhere else (the Coach's box, typed in while the answer was being saved), except for a note just asked for.
  const again = (focus, asked = false) => {
    const at = document.activeElement;
    const free = asked || !at || at === document.body || !!at.closest("[data-feel-run]");
    redraw();
    const el = free && root.querySelector(`[data-feel-run] ${focus}`);
    if (el) el.focus({ preventScroll: true });
  };
  const save = async (box, f, level, note, from) => {
    f.saving = true; f.error = ""; again(from);
    try {
      const r = await api("chat/feel", { method: "POST", read: true, body: JSON.stringify({ activity_id: Number(box.dataset.feelRun),
        level, where: box.dataset.feelWhere === "coach" ? "coach" : "run", ...(note ? { note } : {}) }) });
      f.saved = { level: r.feel.level, note: r.feel.note || "" };
      f.open = "";
    } catch (err) {
      if (err instanceof SignedOut) { f.saving = false; f.level = ""; return route(); }
      f.error = err.message || "Couldn't save that. Try again.";
    }
    f.saving = false; f.level = "";
    again(f.error ? from : "[data-feel-change]");
  };
  const saveNote = (box, f) => {
    const note = f.note.trim();
    if (note === f.saved.note) { f.open = ""; f.error = ""; return again("[data-feel-add]"); }
    return save(box, f, f.saved.level, note, "[data-feel-note]");
  };
  root.addEventListener("click", (e) => {
    const box = e.target.closest("[data-feel-run]");
    if (!box) return;
    const f = feelState(box.dataset.feelRun);
    if (f.saving) return;
    const pill = e.target.closest("[data-feel-level]");
    if (pill) {
      const level = pill.dataset.feelLevel;
      if (f.saved && f.saved.level === level) { f.open = ""; f.error = ""; return again("[data-feel-change]"); }
      f.level = level;
      // The note already saved goes with the new level: the server keeps the pair.
      save(box, f, level, f.saved ? f.saved.note : "", `[data-feel-level="${level}"]`);
    } else if (e.target.closest("[data-feel-change]")) {
      f.open = "level"; f.error = ""; again(`[data-feel-level="${f.saved.level}"]`);
    } else if (e.target.closest("[data-feel-add]")) {
      f.open = "note"; f.note = f.saved.note; f.error = ""; again("[data-feel-note]", true);
    } else if (e.target.closest("[data-feel-save]")) saveNote(box, f);
  });
  root.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.isComposing || !e.target.closest("[data-feel-note]")) return;
    e.preventDefault();
    const box = e.target.closest("[data-feel-run]"), f = feelState(box.dataset.feelRun);
    if (!f.saving) saveNote(box, f);
  });
  root.addEventListener("input", (e) => {
    const t = e.target.closest && e.target.closest("[data-feel-note]");
    if (!t) return;
    const box = t.closest("[data-feel-run]");
    const f = feelState(box.dataset.feelRun);
    f.note = t.value.replace(/\s*\n\s*/g, " ");
    const count = box.querySelector("[data-feel-count]");
    if (count) count.textContent = `${f.note.length}/${FEEL_MAX}`;
  });
}

// -- edits: the same writes Claude makes --------------------------------------

// The share buttons and icons under a root: Today, a session, and Plan's rows (which wire nothing else here).
function wireShare(root) {
  root.querySelectorAll("[data-share]").forEach((b) => {
    // The icon can sit inside a Plan row, which is a link and can be dragged: neither should happen from it.
    const go = (e) => { e.preventDefault(); e.stopPropagation(); shareSession({ date: b.dataset.day, sid: b.dataset.sid, source: b.dataset.share, button: b }); };
    b.onclick = go;
    if (b.classList.contains("share-icon")) {
      b.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") go(e); };
      ["pointerdown", "touchstart", "mousedown"].forEach((name) => b.addEventListener(name, (e) => e.stopPropagation(), { passive: true }));
    }
  });
}

function wire(root) {
  wireShare(root);
  root.querySelectorAll("[data-act]").forEach((b) => {
    b.onclick = () => act(b.dataset.act, b.dataset.day, b.dataset.sid, b);
  });
  root.querySelectorAll("[data-retry]").forEach((b) => {
    b.onclick = () => { const f = failedOn(b.dataset.retry); if (f) { b.disabled = true; notApply(f.day, f.body, null, f); } };
  });
  root.querySelectorAll("[data-dismiss]").forEach((b) => {
    b.onclick = () => { clearFailed(b.dataset.dismiss); route(true); };
  });
  root.querySelectorAll("[data-not100]").forEach((b) => {
    b.onclick = () => { store.set(EDIT_HINT, "used"); notSheet(b.dataset.not100, b.dataset.sid, b.dataset.from, b.dataset.prominent === "1"); };
  });
}

// Plans change: once, above Move and Easier, say what they do. Gone once
// either is used or it's dismissed (Nov 11: 4 of 25 app users had changed a session).
function editHint() {
  if (desktop() || store.get(EDIT_HINT)) return "";
  shownOnce("edit_hint_shown");
  return `<div class="card pad stack-tight" id="edit-hint" style="gap:8px"><span class="strong">Plans change. Yours can too.</span>
    <span class="meta" style="font-size:13.5px;line-height:1.45"><b>Move</b> it to another day, or tap <b>Not feeling 100%</b> for a lighter or easier version. ${onGarmin() ? "Your watch updates." : `${esc(CAL().replace(/^y/, "Y"))} updates.`}</span>
    <div class="pills"><button class="pill" data-hint="done">Got it</button></div></div>`;
}

function wireHint(root) {
  const b = root.querySelector('[data-hint="done"]');
  if (b) b.onclick = () => { store.set(EDIT_HINT, "dismissed"); track("edit_hint_dismissed"); const h = $("edit-hint"); if (h) h.remove(); };
}

async function act(action, day, sid, button) {
  if (action === "move" || action === "easier") store.set(EDIT_HINT, "used");
  if (action === "move") return moveSheet(day, sid, button.dataset.name);
  if (action === "skip") return skipSession(day, sid, button);
  button.disabled = true;
  try {
    const r = await api(`session/${day}/${action}`, { method: "POST", body: JSON.stringify({ schedule_id: sid ? Number(sid) : null }) });
    toast(r.message);
    refreshUnderPanel();
    route(true);
  } catch (e) {
    if (e instanceof SignedOut) return route();
    toast(e.message);
    button.disabled = false;
  }
}

// Skip: off the Garmin calendar and the watch, the workout kept in the library. Back to where it was opened
// from, the week without it, and Undo puts it back on its day (the same steps Not feeling 100%'s Undo runs).
async function skipSession(day, sid, button) {
  button.disabled = true;
  try {
    const r = await api(`session/${day}/skip`, { method: "POST", body: JSON.stringify({ schedule_id: sid ? Number(sid) : null }) });
    toast(`${r.message} ${r.watch_said || ""}`.trim(), r.undo && r.undo.length ? { label: "Undo", run: () => notUndo(r.undo, []) } : null);
    refreshUnderPanel();
    location.hash = button.dataset.back || "#/plan";
  } catch (e) {
    if (e instanceof SignedOut) return route();
    toast(e.message);
    button.disabled = false;
  }
}

// -- Not feeling 100% (Nov 21) ----------------------------------------------------
// One question about the session being looked at, worded for its own day. Each
// choice says what it will do before anything changes; the change goes to
// Garmin, which sends it to the watch, and one Undo puts the whole week back.

// The same pill on Today's card (where Easier was) and in the middle of the session screen's row; amber on a low-readiness day.
function notButton(d, from) {
  const prominent = !!(d.not_100 && d.not_100.prominent);
  return `<button type="button" class="pill ${from === "session" ? "tall" : ""} n100-pill ${prominent ? "amber" : ""}" data-not100="${d.date}" data-sid="${d.schedule_id || ""}" data-from="${from}" data-prominent="${prominent ? 1 : ""}">Not feeling 100%</button>`;
}

function notOptions(n) {
  // Today's choices first. A few days off is a bigger decision than today's run (Nov 21, 3), so it
  // sits last, behind a quiet "Need a few days off?" link that opens its 2, 3 and 5 days.
  const off = n.options.find((o) => o.spans && !o.unavailable);
  const rows = n.options.filter((o) => o !== off).map((o) => {
    if (o.unavailable) {
      return `<div class="n100-group"><span class="n100-off"><span class="strong">${esc(o.label)}</span><span class="meta">${esc(o.unavailable)}</span></span></div>`;
    }
    if (o.ask && coachOn(o)) {
      // The Coach pilot: Ask the coach, with the old way to Claude or ChatGPT under it.
      const href = o.assistant === "ChatGPT" ? o.ask.chatgpt : o.ask.claude;
      const ctx = o.coach.context ? ` data-coach-context="${esc(JSON.stringify(o.coach.context))}"` : "";
      return `<div class="n100-group"><button type="button" class="n100-ask n100-coach" data-coach="${esc(o.coach.text)}"${ctx} data-where="not_100">
        <span class="strong">Ask the coach</span><span class="meta">Talk it through in Coach. Your question is ready to edit and send.</span></button>
        <a class="ask-open n100-ask-open" href="${esc(href)}" target="_blank" rel="noopener" data-ask-to="${esc(o.assistant || "Claude")}">Open in ${esc(o.assistant === "ChatGPT" ? "ChatGPT" : "Claude")}${ICON.out()}</a></div>`;
    }
    if (o.ask) {
      // A chat with the week filled in: the app only builds the link, it asks no model itself.
      const href = o.assistant === "ChatGPT" ? o.ask.chatgpt : o.ask.claude;
      return `<a class="n100-ask" href="${esc(href)}" target="_blank" rel="noopener" data-ask-to="${esc(o.assistant || "Claude")}">
        <span class="strong">${esc(o.label)} ↗</span><span class="meta">Opens a chat with this week and your next race filled in.</span></a>`;
    }
    return `<div class="n100-group"><button type="button" class="n100-choice" data-choice="${esc(o.choice)}" aria-pressed="false">
      <span class="strong">${esc(o.label)}</span><span class="meta">${esc(o.said || "")}</span></button></div>`;
  });
  if (off) {
    // A group, not a button: its 2, 3 and 5 days are the buttons.
    rows.push(`<button type="button" class="n100-more" aria-expanded="false" aria-controls="n100-days-off">Need a few days off?</button>
      <div class="n100-group" id="n100-days-off" hidden><div class="n100-choice" data-choice="days_off" role="group" aria-labelledby="n100-off-label">
        <span class="strong" id="n100-off-label">${esc(off.label)}</span>
        <span class="n100-spans">${off.spans.map((s) => `<button type="button" class="pill" data-days="${s.days}" aria-pressed="false">${esc(s.label)}</button>`).join("")}</span>
        <span class="n100-detail" data-span-said><span class="meta">Pick how many days to see what comes off.</span></span></div></div>`);
  }
  return rows.join("");
}

// What a few days off takes off, the new weekly totals and the first run back, as soon as the days are picked.
function spanDetail(s) {
  const off = (s.off || []).map((x) => `<li><span>${esc(x.day)}</span><span class="grow-text">${esc(x.name)}</span><span>${x.km ? `${esc(D(x.km))} ${U()}` : ""}</span></li>`).join("");
  const totals = (s.totals || []).map((t) => `<span class="meta">${esc(t.label)}: ${esc(D(t.from))} ${U()} → <strong>${esc(D(t.to))} ${U()}</strong></span>`).join("");
  return `${off ? `<ul class="n100-off-list" aria-label="Comes off">${off}</ul>` : `<span class="meta">${esc(s.said)}</span>`}
    ${totals}${s.back ? `<span class="meta">${esc(s.back)}</span>` : ""}${(s.stays || []).map((x) => `<span class="meta">${esc(x)}</span>`).join("")}
    ${s.note ? `<span class="n100-note">${esc(s.note)}</span>` : ""}`;
}

// What the last change did to the watch, kept on the phone so the week view can say so beside each row.
const WATCH_KEY = "daash.watch";
const WATCH_KEEP_MS = 24 * 3600 * 1000;
function watchChanges() {
  try {
    const kept = JSON.parse(store.get(WATCH_KEY) || "[]");
    return kept.filter((w) => Date.now() - w.at < WATCH_KEEP_MS);
  } catch { return []; }
}
function noteWatch(rows) {
  const now = Date.now();
  const kept = watchChanges().filter((w) => !rows.some((r) => r.date === w.date && r.name === w.name));
  store.set(WATCH_KEY, JSON.stringify([...kept, ...rows.map((r) => ({ ...r, at: now }))]));
}
function forgetWatch(rows) {
  store.set(WATCH_KEY, JSON.stringify(watchChanges().filter((w) => !rows.some((r) => r.date === w.date))));
}
function watchFor(date, name) {
  return watchChanges().find((w) => w.date === date && w.name === name && w.status === "updated");
}
function removedOn(date) {
  return watchChanges().filter((w) => w.date === date && w.status === "removed");
}

// A change Garmin refused: nothing changed, and the screens keep saying so (after a reload too) until it goes through.
const FAILED_KEY = "daash.watchFailed";
function failedChanges() {
  try {
    return JSON.parse(store.get(FAILED_KEY) || "[]").filter((f) => Date.now() - f.at < WATCH_KEEP_MS);
  } catch { return []; }
}
function noteFailed(day, body, what) {
  store.set(FAILED_KEY, JSON.stringify([...failedChanges().filter((f) => f.day !== day),
    { day, body, name: what.name || "", label: what.label || "", at: Date.now() }]));
}
function clearFailed(day) {
  store.set(FAILED_KEY, JSON.stringify(failedChanges().filter((f) => f.day !== day)));
}
function failedOn(day) {
  return failedChanges().find((f) => f.day === day);
}
// Today's card and a session's screen: what didn't go through, with Retry.
function failedLine(day) {
  const f = failedOn(day);
  return f ? `<div class="n100-failed" role="status"><span class="grow"><span class="strong">Couldn't update ${esc(WATCH())}</span>
      <span class="meta">${esc(f.label || "Your change")} didn't reach ${esc(SRC())}, so nothing changed yet.</span></span>
      <span class="pills"><button type="button" class="pill" data-retry="${esc(day)}">Retry</button><button type="button" class="pill" data-dismiss="${esc(day)}">Dismiss</button></span></div>` : "";
}

function notSheet(day, sid, from, prominent) {
  const q = new URLSearchParams({ from: from || "session" });
  if (sid) q.set("schedule_id", sid);
  if (prominent) q.set("prominent", "1");
  sheet(`<div class="stack" id="n100"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">Not feeling 100%?</span>
      <span class="meta">Working out what each choice would do…</span></div>`,
    async (holder, close) => {
      const box = holder.querySelector("#n100");
      let n;
      try {
        n = await api(`not100/${day}?${q}`);
      } catch (e) {
        if (e instanceof SignedOut) { close(); return route(); }
        box.innerHTML = `<span class="strong" id="sheet-title">That didn't load.</span><span class="meta">${esc(e.message)}</span><button type="button" class="pill" data-close>Close</button>`;
        box.querySelector("[data-close]").onclick = close;
        return;
      }
      const spans = (n.options.find((o) => o.spans) || {}).spans || [];
      box.innerHTML = `<div class="stack-tight"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">${esc(n.title)}</span>
          <span class="meta">${esc(n.name)} · ${esc(n.sub)}</span></div>
        <div class="n100-list">${notOptions(n)}</div>
        <div class="n100-foot"><button type="button" class="pill" data-close>Cancel</button><button type="button" class="pill light" id="n100-go" disabled>Change my week</button></div>`;
      box.querySelector("[data-close]").onclick = close;
      const ask = box.querySelector("a.n100-ask, a.n100-ask-open");
      if (ask) ask.addEventListener("click", () => track("ask_chosen", { where: "not_100", to: ask.dataset.askTo }));
      const go = box.querySelector("#n100-go");
      let picked = null;
      const pick = (row, days) => {
        box.querySelectorAll(".n100-choice").forEach((x) => {
          x.classList.toggle("picked", x === row);
          if (x.tagName === "BUTTON") x.setAttribute("aria-pressed", String(x === row));
        });
        box.querySelectorAll(".n100-spans [data-days]").forEach((x) => x.setAttribute("aria-pressed", String(!!days && x.dataset.days === days)));
        if (days) {
          row.dataset.days = days;
          row.querySelector("[data-span-said]").innerHTML = spanDetail(spans.find((x) => String(x.days) === days) || {});
        }
        picked = row;
        go.disabled = false;
      };
      box.querySelectorAll("button.n100-choice").forEach((b) => { b.onclick = () => pick(b); });
      box.querySelectorAll(".n100-spans [data-days]").forEach((p) => { p.onclick = () => pick(p.closest(".n100-choice"), p.dataset.days); });
      const more = box.querySelector(".n100-more");
      if (more) {
        more.onclick = () => {
          const group = box.querySelector("#n100-days-off");
          group.hidden = false;
          more.setAttribute("aria-expanded", "true");
          more.hidden = true;
          group.scrollIntoView({ block: "nearest" });
          group.querySelector("[data-days]").focus();
        };
      }
      go.onclick = () => {
        if (!picked || (picked.dataset.choice === "days_off" && !picked.dataset.days)) return;
        const body = { choice: picked.dataset.choice, schedule_id: sid ? Number(sid) : null };
        if (picked.dataset.days) body.days = Number(picked.dataset.days);
        box.querySelectorAll("button").forEach((x) => { x.disabled = true; });
        go.textContent = "Changing…";
        notApply(day, body, close, { name: n.name, label: (picked.querySelector(".strong") || {}).textContent || "" });
      };
    });
}

// Make the change. On the watch's word: "Updated on your watch" only once Garmin
// has it; if it didn't take, nothing changed and Retry sends it again.
async function notApply(day, body, close, what = {}) {
  try {
    const r = await api(`not100/${day}`, { method: "POST", body: JSON.stringify(body) });
    if (close) close();
    clearFailed(day);
    noteWatch(r.watch || []);
    toast(`${r.message} ${r.watch_said}`, r.undo && r.undo.length ? { label: "Undo", run: () => notUndo(r.undo, r.watch || []) } : null);
    refreshUnderPanel();
    route(true);
  } catch (e) {
    if (close) close();
    if (e instanceof SignedOut) return route();
    if (e.body && e.body.watch_failed) {
      // Kept on the phone, so it still says so after a reload until a retry goes through or it's dismissed.
      noteFailed(day, { ...body, retry: true }, what);
      route(true);
      return toast(`Couldn't update ${WATCH()}.`, { label: "Retry", run: () => notApply(day, { ...body, retry: true }, null, what) });
    }
    toast(e.message);
  }
}

async function notUndo(steps, rows) {
  try {
    const r = await api("not100-undo", { method: "POST", body: JSON.stringify({ undo: steps }) });
    forgetWatch(rows);
    noteWatch(rows.filter((w) => w.status === "removed").map((w) => ({ ...w, status: "updated" })));
    toast(`${r.message} ${r.watch_said || ""}`.trim());
    refreshUnderPanel();
    route(true);
  } catch (e) {
    if (e instanceof SignedOut) return route();
    toast(e.message);
  }
}

function moveSheet(day, sid, name) {
  const holder = $("sheet");
  const start = new Date(`${isoToday()}T12:00:00`);
  const days = [];
  for (let i = 0; days.length < 8 && i < 15; i++) {
    const d = new Date(start); d.setDate(start.getDate() + i);
    const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    if (iso !== day) days.push({ iso, wd: d.toLocaleDateString("en-GB", { weekday: "short" }), n: d.getDate(), today: i === 0 });
  }
  holder.innerHTML = `<div class="scrim" id="scrim"><div class="sheet" role="dialog" aria-modal="true" aria-labelledby="sheet-title">
    <div class="stack-tight"><span class="strong" id="sheet-title">Move ${esc(name || "this session")}</span><span class="meta">Pick a day. ${esc(FOLLOWS())}</span></div>
    <div class="days-grid">${days.map((d) => `<button class="pill" data-to="${d.iso}"><b>${d.today ? "Today" : esc(d.wd)}</b>${d.n}</button>`).join("")}</div>
    <button class="pill" id="sheet-cancel">Cancel</button></div></div>`;
  const close = () => { holder.innerHTML = ""; };
  $("sheet-cancel").onclick = close;
  $("scrim").onclick = (e) => { if (e.target.id === "scrim") close(); };
  holder.querySelector("[data-to]").focus();
  holder.querySelectorAll("[data-to]").forEach((b) => {
    b.onclick = async () => {
      holder.querySelectorAll("button").forEach((x) => { x.disabled = true; });
      try {
        const r = await api(`session/${day}/move`, { method: "POST", body: JSON.stringify({ to: b.dataset.to, schedule_id: sid ? Number(sid) : null }) });
        close();
        toast(r.message);
        refreshUnderPanel();
        location.hash = `#/session/${r.date}?from=today`;
      } catch (e) {
        close();
        if (e instanceof SignedOut) return route();
        toast(e.message);
      }
    };
  });
}

// -- Plan: the week, with hold to move, and the block ---------------------------

// How a done session went against its plan (Nov 13): a dot and, unless it went
// to plan, a word, so the colour is never the only sign.
const OUTCOME = { on: ["On target", ""], over: ["Over", "Over"], short: ["Short", "Short"], missed: ["Missed", "Missed"] };

// One session's lines (Nov 13): type, title, then planned distance, duration and
// target; once done, planned against what was run, with how it went.
function planDetail(r) {
  const plannedLen = [r.plan_km ? `${D(r.plan_km)} ${U()}` : "", r.plan_min ? `~${r.plan_min} min` : ""].filter(Boolean).join(" · ");
  if (r.state === "extra") return `<span class="meta">${esc(r.meta || "")}</span>`;
  if (r.logged) return `<span class="meta">Done · ${esc(ST.loggedLine(r.logged))}</span>`;
  if (r.outcome === "missed") {
    return `<span class="row-line"><span class="dot miss" aria-hidden="true"></span><span class="out-word miss">Missed</span>${plannedLen ? `<span class="meta">${esc(plannedLen)} planned</span>` : ""}</span>`;
  }
  if (r.state === "done") {
    const [label, word] = OUTCOME[r.outcome] || OUTCOME.on;
    // Nov 27 (matching version 2): "7.8 of 12 km", and Over or Short neutral
    // within 15% of the plan, amber beyond it, the same both ways.
    const bits = r.of_line ? [r.of_line, r.done_pace || ""].filter(Boolean)
      : [r.plan_km ? `${D(r.plan_km)} ${U()}` : r.plan_min ? `~${r.plan_min} min` : "",
        r.done_km ? `${D(r.done_km)} done` : r.done_time ? `${r.done_time} done` : "done", r.done_pace || ""].filter(Boolean);
    const tone = r.out_tone && (r.outcome === "over" || r.outcome === "short") ? ` tone-${esc(r.out_tone)}` : "";
    return `<span class="row-line" title="${esc(label)}"><span class="dot ${esc(r.outcome || "on")}${tone}" aria-hidden="true"></span>
      ${word ? `<span class="out-word ${esc(r.outcome)}${tone}">${esc(word)}</span>` : `<span class="sr-only">${esc(label)}.</span>`}<span class="meta">${esc(bits.join(" · "))}</span></span>
      ${r.meta && r.meta.startsWith("Run on") && !r.match_aid ? `<span class="meta">${esc(r.meta)}</span>` : ""}`;
  }
  const bits = [plannedLen, r.target || ""].filter(Boolean);
  return `${bits.length ? `<span class="meta plan-line">${esc(bits.join(" · "))}</span>` : ""}
    ${r.state === "skipped" && r.meta ? `<span class="meta">${esc(r.meta)}</span>` : ""}
    ${r.watch_failed ? `<span class="on-watch failed">${ICON.watch(13)}Couldn't update ${esc(WATCH())} · open to retry</span>`
      : r.watch ? `<span class="on-watch">${ICON.watch(13)}${r.watch_changed ? (onGarmin() ? "Updated on your watch · Arrives at next sync" : `Updated on ${esc(CAL())}`) : `On ${esc(WATCH())}`}</span>` : ""}`;
}

function planRow(given, day, first, week) {
  const log = ST && given.colour === "strength" && given.state !== "extra" ? ST.logged({ ...given, date: day.date }) : null;
  const r = log ? { ...given, state: "done", outcome: null, movable: false, watch: false, twin: null, logged: log } : given;
  // A run not on the plan opens as a run; it has no session of its own to open.
  const wk = week ? `&week=${encodeURIComponent(week)}` : "";
  const href = log ? ST.savedHref(log.id, "plan") : (r.state === "done" || r.state === "extra") && r.activity_id ? `#/run/${r.activity_id}?from=plan${wk}`
    : r.state === "extra" ? `#/plan` : `#/session/${day.date}?sid=${r.schedule_id}&from=plan${wk}`;
  const mark = r.state === "done" || r.state === "extra" ? `<span class="tick bg-${esc(r.colour)}" style="width:15px;height:15px">${ICON.check(9)}</span>`
    : r.state === "next" ? `<span class="ring" style="width:14px;height:14px"></span>` : "";
  return `<a class="plan-row ${first ? "" : "same-day"} ${r.state === "next" ? "is-next" : ""} ${day.today ? "is-today" : ""} ${r.outcome === "missed" ? "is-missed" : ""} ${r.match_aid ? "is-matched" : ""}" href="${href}" data-date="${day.date}" draggable="false"
      data-sid="${r.schedule_id || ""}" ${r.movable ? 'data-movable="1"' : ""} data-name="${esc(r.name)}"
      ${r.match_aid ? `data-aid="${esc(r.match_aid)}" data-decided="${esc(r.decided || "")}" data-what="${askWhat(r)}"${r.parts ? ` data-parts="${esc(JSON.stringify(r.parts))}"` : ""}` : ""}>
    <span class="day ${first ? "" : "hide"}"><span class="d">${esc(day.dow)}</span><span class="n ${day.today ? "today" : ""}">${day.n}</span>${day.today && first ? `<span class="today-tag">Today</span>` : ""}</span>
    <span class="body"><span class="type c-${esc(r.colour)}">${mark}${esc(r.type_label)}${r.optional ? `<span class="opt">Optional</span>` : ""}</span>
      <span class="name ${r.state === "done" || r.state === "extra" || r.outcome === "missed" ? "dim" : ""}">${esc(r.name)}</span>
      ${planDetail({ ...r, watch: r.watch || !!(r.state !== "done" && watchFor(day.date, r.name)), watch_changed: r.state !== "done" && !!watchFor(day.date, r.name),
        watch_failed: r.state !== "done" && !!failedOn(day.date) && failedOn(day.date).name === r.name })}
      ${matchInline(r)}
      ${r.twin ? `<span class="meta twin-line">Also on ${esc(r.twin)}. Open one to skip it.</span>` : ""}
      ${r.segments ? `<span class="mini-shape">${r.segments.map((g) => `<i class="bg-${esc(g.colour)}" style="flex-grow:${g.w};height:${Math.max(3, Math.round(g.h * 0.45))}px"></i>`).join("")}</span>` : ""}</span>
    <span class="grip">${planShare(r, day)}<span aria-hidden="true">${r.movable ? ICON.grip() : ""}</span></span></a>`;
}

// A session still to come is shared from its row (Dec 7: tomorrow's run no longer has a pill on Today).
function planShare(r, day) {
  const ahead = !["done", "extra"].includes(r.state) && r.outcome !== "missed" && r.outcome !== "skipped" && r.schedule_id && day.date >= isoToday();
  return ahead ? shIcon("plan_row", day.date, r.schedule_id) : "";
}

// Nov 27 (matching version 2): one small muted line under the stats, only
// when it adds something (moved, chosen between sessions, extra, or a
// decision the person made), ending in Change. Every matched card also opens
// the same Change menu on a long press. A received top-up says where it came from.
function matchInline(r) {
  const parts = [];
  if (r.match_line) {
    parts.push(`<span class="meta match-inline">${esc(r.match_line)} · <span class="match-change" role="button" tabindex="0"
      data-change="1" aria-label="Change how this ${askWhat(r)} counted">Change</span></span>`);
  }
  if (r.from_note) parts.push(`<span class="meta match-inline from-note">${esc(r.from_note)}</span>`);
  return parts.join("");
}

// What still needs an answer, under its card: which session a run was, or
// what to do with the rest of a partial one.
function matchBox(r) {
  const aid = r.match_aid;
  let html = "";
  if (r.question) {
    html += `<div class="match-q" role="group" aria-label="Which session was this?"><span class="meta">${esc(r.question.text)}</span>
      <div class="match-opts">${r.question.options.map((o) => `<button type="button" class="pill" data-match="session" data-aid="${esc(aid)}" data-sid="${esc(o.schedule_id)}">${esc(o.label)}</button>`).join("")}
      <button type="button" class="pill" data-match="extra" data-aid="${esc(aid)}">Extra ${askWhat(r)}</button></div></div>`;
  }
  if (r.followup) {
    html += `<div class="match-q" role="group" aria-label="The rest of this ${askWhat(r)}"><span class="meta">${esc(r.followup.text)}</span><div class="match-opts">
      <button type="button" class="pill light" data-partial="leave" data-sid="${esc(r.followup.schedule_id)}">Leave it</button>
      <button type="button" class="pill" data-partial="add" data-sid="${esc(r.followup.schedule_id)}">${esc(r.followup.add)}</button>
      <button type="button" class="pill" data-partial="skip" data-sid="${esc(r.followup.schedule_id)}">Skip the rest</button></div></div>`;
  }
  return html ? `<div class="match-box">${html}</div>` : "";
}

// The Change menu for one matched card (from its line, a long press or the keyboard).
let WEEK_NOW = null;
function changeSheet(row) {
  const aid = row.dataset.aid, sid = row.dataset.sid, decided = row.dataset.decided, what = row.dataset.what || "run";
  const pick = ((WEEK_NOW && WEEK_NOW.pick) || []).filter((p) => String(p.schedule_id) !== String(sid));
  // Dec 24: a session saved as several recordings, any but its longest taken out on its own.
  const parts = JSON.parse(row.dataset.parts || "[]");
  const opt = (label, attrs, cls = "") => `<button type="button" class="sheet-opt ${cls}" ${attrs}>${esc(label)}</button>`;
  sheet(`<span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">Change how this ${what} counted</span>
    <div class="sheet-opts">
      ${decided ? opt(decided === "add" ? `Take the added ${U()} back off, and choose again` : "Choose again what to do with the rest",
        `data-partial="reopen" data-sid="${esc(sid)}"`) : ""}
      ${parts.map((p) => opt(p.label, `data-match="extra" data-aid="${esc(p.activity_id)}"`)).join("")}
      ${pick.length ? `<span class="meta sheet-sub">Count it as another session</span>${pick.map((p) => opt(p.label, `data-match="session" data-aid="${esc(aid)}" data-sid="${esc(p.schedule_id)}"`)).join("")}` : ""}
      ${sid ? opt(`Mark as an extra ${what}`, `data-match="extra" data-aid="${esc(aid)}"`) : ""}
      ${opt("Undo how it was counted", `data-match="undo" data-aid="${esc(aid)}"`, "quiet")}
    </div><button type="button" class="pill light" data-close>Cancel</button>`, (holder, close) => {
    holder.querySelectorAll("[data-match],[data-partial]").forEach((b) => b.addEventListener("click", () => setTimeout(close, 0)));
  });
}

document.addEventListener("click", (e) => {
  const c = e.target.closest && e.target.closest("[data-change]");
  if (!c) return;
  e.preventDefault();
  e.stopPropagation();
  changeSheet(c.closest(".plan-row"));
}, true);
document.addEventListener("keydown", (e) => {
  const c = e.target.closest && e.target.closest("[data-change]");
  if (c && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); changeSheet(c.closest(".plan-row")); }
});

document.addEventListener("click", async (e) => {
  const b = e.target.closest && e.target.closest("[data-match],[data-partial]");
  if (!b) return;
  e.preventDefault();
  b.disabled = true;
  const match = b.getAttribute("data-match");
  const path = match ? "match" : "partial";
  const body = match ? { action: match, activity_id: b.getAttribute("data-aid"), schedule_id: b.getAttribute("data-sid") || undefined }
    : { choice: b.getAttribute("data-partial"), schedule_id: b.getAttribute("data-sid") };
  try {
    const r = await api(path, { method: "POST", body: JSON.stringify(body) });
    toast(`${r.message} ${r.watch_said || ""}`.trim(), r.undo ? { label: "Undo", run: () => notUndo(r.undo, []) } : null);
    refreshUnderPanel();
    route(true);
  } catch (err) {
    b.disabled = false;
    if (err instanceof SignedOut) return route();
    toast(err.message);
  }
});

// Until someone has dragged a session once, the week says it can be done (Nov 11).
const DRAGGED = "daash.dragged";
function dragHint(w) {
  return !store.get(DRAGGED) && w.days.some((day) => day.sessions.some((r) => r.movable));
}

// A session taken off by Not feeling 100% stays in its day for a while, struck through, saying it left the watch.
function goneRows(day, first) {
  return removedOn(day.date).filter((g) => !day.sessions.some((r) => r.name === g.name)).map((g, i) => `<div class="plan-row gone ${first && i === 0 ? "" : "same-day"}" data-date="${day.date}">
    <span class="day ${first && i === 0 ? "" : "hide"}"><span class="d">${esc(day.dow)}</span><span class="n ${day.today ? "today" : ""}">${day.n}</span></span>
    <span class="body"><span class="name dim"><s>${esc(g.name)}</s></span><span class="on-watch">${ICON.watch(13)}Removed from your watch</span></span><span></span></div>`).join("");
}

function weekRows(w) {
  WEEK_NOW = w;
  return w.days.map((day) => day.sessions.length
    ? day.sessions.map((r, i) => planRow(r, day, i === 0, w.current ? null : w.days[0].date) + matchBox(r)).join("") + goneRows(day, false)
    : removedOn(day.date).length ? goneRows(day, true)
    : `<div class="plan-row rest ${day.today ? "is-today" : ""}" data-date="${day.date}"><span class="day"><span class="d">${esc(day.dow)}</span><span class="n ${day.today ? "today" : ""}">${day.n}</span>${day.today ? `<span class="today-tag">Today</span>` : ""}</span>
        <span class="body"><span class="name rest-name">Rest day</span>${day.today && w.rest_note ? `<span class="meta rest-note">${esc(w.rest_note)}</span>` : ""}</span><span></span></div>`).join("");
}

// Nov 13: the week's progress, km done against planned and its hard sessions.
// Nov 15: the plan's figure is the target and stays put; past it, the bar
// fills and the part over the plan shows in green, and while sessions remain
// a note says where the week is heading.
function weekProgress(w) {
  const done = w.done || 0;
  const over = w.planned && done > w.planned;
  const share = w.planned ? Math.min(1, done / w.planned) : 0;
  const fill = over
    ? `<span style="width:${Math.round(w.planned / done * 100)}%"></span><span class="wp-over" style="width:${100 - Math.round(w.planned / done * 100)}%"></span>`
    : `<span style="width:${Math.round(share * 100)}%"></span>`;
  return w.planned || w.hard ? `<div class="week-progress">
      ${w.planned ? `<div class="wp-bar${over ? " is-over" : ""}" role="progressbar" aria-label="${MILES ? "Miles" : "Kilometres"} done this week" aria-valuemin="0" aria-valuemax="${esc(w.planned)}" aria-valuenow="${esc(done)}">${fill}</div>` : ""}
      <div class="wp-nums">${w.planned ? `<span><strong>${esc(D(w.done ?? 0))}</strong> of ${esc(D(w.planned))} ${U()}${w.heading ? `<span class="wp-heading"> · on course for ${esc(D(w.heading))}</span>` : ""}</span>` : "<span></span>"}
        ${w.hard ? `<span>${esc(w.hard_line || `${w.hard.planned} hard`)}</span>` : ""}</div></div>` : "";
}

// Next week in short, under this one (Nov 13): its sessions a line each, and a way in.
function nextWeekPreview(n) {
  return `<section class="card next-week" aria-label="Next week"><div class="section-head"><span class="stack-tight" style="gap:1px">
      <span class="section-title">Next week</span><span class="meta">${esc(n.title || "")} · ${esc(n.range || "")}</span></span>
      ${n.planned ? `<span class="meta"><strong style="color:var(--ink)">${esc(D(n.planned))}</strong> ${U()} planned</span>` : ""}</div>
    <div class="nw-list">${(n.sessions || []).map((x) => `<div class="nw-row"><span class="nw-d">${esc(x.dow)}</span><i class="nw-dot bg-${esc(x.colour)}" aria-hidden="true"></i>
      <span class="nw-name">${esc(x.name)}</span><span class="nw-v">${x.km ? `${esc(D(x.km))} ${U()}` : x.min ? `~${esc(x.min)} min` : ""}</span></div>`).join("")}</div>
    <a class="link-plain nw-go" href="#/plan?week=${esc(n.starts)}">See next week ${ICON.right(14)}</a></section>`;
}

function weekView(d) {
  const w = d.week;
  const ask = askLink({ ...d, ask: w.ask, coach: w.coach });
  const rows = weekRows(w);
  const nav = (to, label, icon) => to ? `<a class="pill icon" href="#/plan?week=${to}" aria-label="${label}">${icon}</a>` : `<span class="pill icon" aria-hidden="true" style="visibility:hidden">${icon}</span>`;
  const progress = weekProgress(w);
  return `<div class="week-head"><div class="stack-tight" style="gap:2px;min-width:0"><span class="section-title">${esc(w.title)}</span>
      <span class="meta">${esc(w.range)}</span></div>
      <div class="pills" style="flex:0 0 auto">${nav(w.previous, "Week before", ICON.left())}${nav(w.next, "Week after", ICON.right())}</div></div>
    ${progress}
    ${dragHint(w) ? `<div class="drag-hint">${ICON.grip()}<span>Hold a session, then drag it to another day.</span></div>` : ""}
    <div class="card plan-list" id="plan-list">${rows}</div>
    <div class="week-foot"><span class="meta" style="flex:1;font-size:13.5px;line-height:1.4">${onGarmin() ? "Change anything here and the watch follows." : `Change anything here and ${esc(CAL())} follows.`}${dragHint(w) ? "" : " Hold a row to move it."}</span>${ask.html.replace("pill red tall", "pill red")}</div>
    ${w.current && d.next_week ? nextWeekPreview(d.next_week) : ""}
    ${confSlot("plan", '<a class="take-ask" href="#/confidence?from=plan">Goal confidence</a>')}
    ${d.manage && !desktop() ? `<a class="link-plain" href="#/plan/block" style="align-self:flex-start">Change or remove this plan</a>` : ""}`;
}

function blockView(d) {
  const b = d.block;
  if (!b) {
    const ask = askLink(d, `Build a block with ${d.assistant === "ChatGPT" ? "ChatGPT" : "Claude"}`);
    return `<div class="card pad stack"><span class="strong">No training block on the calendar.</span><span class="meta">A block built with Daash shows here week by week.</span>${ask.html}</div>`;
  }
  const cols = `repeat(${b.bars.length}, minmax(0, 1fr))`;
  const TRACK = 104;
  const px = (f) => Math.round(f * TRACK);
  // Nov 13: weeks run are solid, with a tick at what was planned; weeks ahead are
  // outlined; this week is outlined with what's done so far filled in. A race
  // week carries a flag, large for the goal race (A), small for the others (B).
  const FLAG = (size) => svg('<path d="M5 21V4"/><path d="M5 4h12l-2.5 4L17 12H5z" fill="currentColor"/>', size, 'stroke-width="2.2"');
  // The number above a bar is the server's whole total in the person's unit (the same
  // figure as the line under the chart). Run so far stays one decimal. A week with
  // no label still says its distance in the button's name.
  const shown = (km) => (MILES ? D(km) : Math.round(Number(km) || 0));
  const total = (x) => (x.label ? x.label : shown(x.planned));
  const bars = b.bars.map((x) => {
    const plan = Math.max(4, px(x.h)), run = x.rh ? Math.max(3, px(x.rh)) : 0;
    const top = Math.max(x.past ? run : plan, run);
    const flagSize = x.race ? (x.race.tier === "A" ? 16 : 11) : 0;
    const flag = x.race ? `<span class="race-flag ${x.race.tier === "A" ? "a" : "b"}" style="bottom:${top + 3}px" title="${esc(x.race.name)} · ${esc(x.race.date)}">${FLAG(flagSize)}</span>` : "";
    const label = x.label ? `<span class="bar-label ${x.current ? "now" : ""}" style="bottom:${top + (flagSize ? flagSize + 6 : 4)}px">${esc(x.label)}</span>` : "";
    const shape = x.past
      ? `${run ? `<span class="fill" style="height:${run}px"></span>` : ""}${x.planned ? `<span class="target" style="bottom:${plan}px"></span>` : ""}`
      : `<span class="plan ${x.current ? "now" : ""}" style="height:${plan}px"></span>${run ? `<span class="fill ${x.current ? "now" : ""}" style="height:${run}px"></span>` : ""}`;
    const said = `Week ${x.n}${x.race ? `, ${x.race.name}` : ""}: ${x.past || x.current ? `${shown(x.run)} of ` : ""}${total(x)} ${U()}${x.past || x.current ? "" : " planned"}`;
    return `<button type="button" class="bar-col" data-week="${esc(x.starts)}" aria-label="${esc(said)}">
      <span class="track">${shape}${flag}${label}</span></button>`;
  }).join("");
  // Faint bands behind the bars, one per phase, on the bars' own columns.
  const bands = b.phases ? `<div class="bands" style="grid-template-columns:${cols}" aria-hidden="true">
      ${b.phases.map((p, i) => `<span class="${p.label ? `band b${i % 2}` : ""} ${p.current ? "now" : ""}" style="grid-column:span ${p.weeks}"></span>`).join("")}</div>` : "";
  // The phases' names under the bars, each spanning its weeks.
  const phases = b.phases ? `<div class="phases" style="grid-template-columns:${cols}">
      ${b.phases.map((p, i) => p.label
        ? `<span class="b${i % 2} ${p.current ? "now" : ""}" style="grid-column:span ${p.weeks}" title="${esc(p.label)}" data-label="${esc(p.label.toUpperCase())}">${esc(p.label.toUpperCase())}</span>`
        : `<span class="gap" style="grid-column:span ${p.weeks}"></span>`).join("")}</div>` : "";
  // The block's own ask: the screen has none at its top (Nov 6: with none,
  // the link was empty and opened the app again, on Today).
  const ask = askLink({ ...d, ask: b.ask, coach: b.coach }, "Edit the plan");
  const manage = d.manage ? `<div class="card plan-manage"><a class="pill tall light" href="#/build?replace=1&from=change">Change this plan</a>
      ${ask.coach ? ask.html.replace("pill red tall", "pill tall") : ""}
      <div class="plan-manage-row">${ask.coach ? "" : `<a class="link-plain" href="${esc(ask.href)}" target="_blank" rel="noopener">Ask ${esc(ask.name)} to change it</a>`}
      <button type="button" class="link-plain" data-remove-plan>Remove this plan</button></div></div>` : "";
  return `<div class="card block-card"><div class="section-head"><span class="section-title">${esc(b.title)}</span><span class="meta">${U()} per week</span></div>
      <div class="chart">${bands}<div class="bars" style="grid-template-columns:${cols}" aria-label="Distance for each week of the block. Tap a week to see its sessions.">${bars}</div></div>
      <div class="bar-nums" style="grid-template-columns:${cols}">${b.bars.map((x) => `<span class="${x.current ? "now" : ""}">${x.show_n ? x.n : ""}</span>`).join("")}</div>
      ${phases}
      <div class="legend"><span><i class="run"></i>Run</span><span><i class="tick-l"></i>Was planned</span><span><i class="planned"></i>Planned</span>${b.bars.some((x) => x.race?.tier === "A") ? `<span><i class="flag-l">${FLAG(13)}</i>Goal race</span>` : ""}${b.bars.some((x) => x.race?.tier === "B") ? `<span><i class="flag-l b">${FLAG(10)}</i>Other races</span>` : ""}</div>
      <span class="meta tap-hint">Tap a week to see its sessions.</span>
      <span class="block-verdict">${esc(b.verdict)}</span>
      <a class="take-ask" href="#/confidence?from=plan">Goal confidence</a></div>
    ${b.stats ? `<div class="card block-stats">${b.stats.map((x) => `<div><span class="l">${esc(x.l)}</span><span class="v">${esc(x.v)}</span>${x.sub ? `<span class="n">${esc(x.sub)}</span>` : ""}</div>`).join("")}</div>` : ""}
    ${b.phase_lines ? `<section class="stack-8" aria-label="Phases"><span class="section-title">The phases</span><div class="card phase-list">${b.phase_lines.map((p, i) => `<div class="ph-row ${p.current ? "now" : ""}">
        <span class="ph-head"><span class="ph-swatch b${i % 2}"></span><span class="strong">${esc(p.label)}</span><span class="meta">${esc(p.weeks)}${p.current ? " · now" : ""}</span></span>
        ${p.line ? `<span class="meta ph-line">${esc(p.line)}</span>` : ""}</div>`).join("")}</div></section>` : ""}
    <div class="week-foot"><div class="stack-tight" style="gap:2px;flex:1;min-width:0"><span class="strong">${esc(b.name)}</span><span class="meta">${esc(b.dates)}</span>
      ${(b.blocks || []).map((x) => `<span class="meta" style="font-size:12.5px">${esc(x.name)}${x.dates ? ` · ${esc(x.dates)}` : ""}</span>`).join("")}</div>
      ${d.manage || d.next_block?.none ? "" : ask.html.replace("pill red tall", "pill")}</div>${manage}`;
}

// A week of the block, opened from its bar (Nov 13): its sessions, as the Week view lists them.
function weekSheet(starts) {
  track("block_week_opened", {});
  sheet(`<div class="stack" id="week-sheet"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">Loading the week…</span></div>`,
    async (holder, close) => {
      const box = holder.querySelector("#week-sheet");
      try {
        const d = await api(`plan?week=${encodeURIComponent(starts)}`);
        const w = d.week;
        box.innerHTML = `<div class="week-head"><div class="stack-tight" style="gap:2px;min-width:0"><span class="section-title" id="sheet-title">${esc(w.title)}</span>
            <span class="meta">${esc(w.range)}</span></div><button type="button" class="pill" data-close>Close</button></div>
          ${weekProgress(w)}<div class="card plan-list sheet-list">${weekRows(w)}</div>`;
        box.querySelector("[data-close]").onclick = close;
        box.querySelectorAll("a.plan-row").forEach((a) => a.addEventListener("click", close));
      } catch (e) {
        if (e instanceof SignedOut) { close(); return route(); }
        box.innerHTML = `<span class="strong" id="sheet-title">That week didn't load.</span><span class="meta">${esc(e.message)}</span><button type="button" class="pill" data-close>Close</button>`;
        box.querySelector("[data-close]").onclick = close;
      }
    });
}

// A plan left part way, kept on the phone: one row on Plan to carry on, or to start again.
function resumeRow() {
  const d = buildDraft();
  if (!d) return "";
  const n = STEP_OF[d.step] || d.answers.reached || 1;
  const days = Math.floor((Date.now() - d.at) / 864e5);
  const when = days === 0 ? "today" : days === 1 ? "yesterday" : `${days} days ago`;
  return `<div class="b-resume"><a class="b-resume-go" href="#/build${n > 1 ? `/${d.step}` : ""}${d.replace ? "?replace=1" : "?replace=0"}&from=resume">
      <span class="stack-tight" style="gap:1px;min-width:0"><span class="strong">Pick up your plan</span><span class="meta" style="font-size:12.5px">Step ${n} of 7 · last changed ${when}</span></span>
      <span class="b-resume-cta">Carry on</span></a><button type="button" class="link-plain" data-drop-draft>Start again</button></div>`;
}
function wireResume() {
  const b = document.querySelector("[data-drop-draft]");
  if (b) b.onclick = () => { track("build_action", { action: "restart" }); store.drop(BUILD_KEY); B.inputs = null; B.answers = null; b.closest(".b-resume").remove(); toast("Cleared. Build one fresh whenever you like."); };
}

function removePlanSheet(m) {
  sheet(`<div class="stack-tight"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">Remove this plan?</span>
      <span class="meta" style="font-size:14px;line-height:1.5">Takes ${m.count} session${m.count === 1 ? "" : "s"}, ${esc(m.from)} to ${esc(m.to)}, off ${CAL()}${onGarmin() ? " and watch" : ""}. Runs you've already done stay.</span></div>
    <div class="pills"><button type="button" class="pill tall" data-close>Keep it</button><button type="button" class="pill tall red" data-go>Remove ${m.count} session${m.count === 1 ? "" : "s"}</button></div>`,
  (holder, close) => {
    const go = holder.querySelector("[data-go]");
    go.onclick = async () => {
      go.disabled = true; go.textContent = "Removing…";
      try {
        const r = await api("plan/remove", { method: "POST", body: JSON.stringify({ confirm: "remove" }) });
        close(); toast(r.message); B.inputs = null; route(true);
      } catch (e) {
        if (e instanceof SignedOut) return route();
        close(); toast(e.message);
      }
    };
  });
}

// A phase name too long for its weeks is shortened until it fits: ENDURANCE,
// then ENDUR, then EN, then E (Nov 11: on a phone, Endurance was cut at both ends).
function fitPhases(root) {
  (root || document).querySelectorAll(".phases span[data-label]").forEach((el) => {
    const full = el.dataset.label;
    for (const text of [full, full.slice(0, 5), full.slice(0, 2), full.slice(0, 1)]) {
      el.textContent = text;
      if (el.scrollWidth <= el.clientWidth) break;
    }
  });
}
// Neighbouring week totals ("30" beside "32") sit on bars narrower than the
// number on a long plan. Nudge them apart, each staying as close to its bar
// as it can, and keep the pair on the chart.
function placeBarLabels(root) {
  const chart = (root || document).querySelector(".block-card .bars");
  if (!chart) return;
  const labels = [...chart.querySelectorAll(".bar-label")];
  for (const el of labels) el.style.transform = "translateX(-50%)";
  if (labels.length < 2) return;
  const bounds = chart.getBoundingClientRect();
  const gap = 4;
  const placed = labels.map((el) => {
    const r = el.getBoundingClientRect();
    return { el, x: r.left, origin: r.left, w: r.width, top: r.top, bottom: r.bottom };
  });
  for (let pass = 0; pass < 8; pass++) {
    let moved = false;
    for (let i = 1; i < placed.length; i++) {
      const prev = placed[i - 1], cur = placed[i];
      if (prev.top >= cur.bottom || cur.top >= prev.bottom) continue;
      const need = prev.x + prev.w + gap - cur.x;
      if (need > 0.5) {
        prev.x -= need / 2;
        cur.x += need / 2;
        moved = true;
      }
    }
    if (!moved) break;
  }
  let nudge = 0;
  if (placed[0].x < bounds.left) nudge = bounds.left - placed[0].x;
  const last = placed[placed.length - 1];
  if (last.x + last.w + nudge > bounds.right) nudge -= last.x + last.w + nudge - bounds.right;
  if (placed[0].x + nudge < bounds.left) nudge = bounds.left - placed[0].x;
  for (const p of placed) {
    const dx = p.x + nudge - p.origin;
    if (Math.abs(dx) >= 0.5) p.el.style.transform = `translateX(calc(-50% + ${dx.toFixed(1)}px))`;
  }
}
window.addEventListener("resize", () => { fitPhases(); placeBarLabels(); });

// Plan's way into the builder (Dec 9): one workout, step by step, to the watch.
const NEW_WORKOUT = `<button type="button" class="pill" data-new-workout>New workout</button>`;

// Goal confidence (garmin_mcp/goal_confidence.py): the server's readiness score, estimate, factors and next step.
// The words are the server's. The score is not a chance of hitting the time, and the screen says so.
// The estimate week by week: quicker is higher, the likely range behind it and the goal as a dashed line.
// The sentence under it says the same, so the drawing itself is hidden from a screen reader.
function confTrend(t, goal) {
  const W = 320, H = 84, all = t.weeks.flatMap((w) => [w.low, w.high]).concat(goal ? [goal] : []);
  const lo = Math.min(...all), hi = Math.max(...all), n = t.weeks.length - 1;
  const x = (i) => 6 + (i / n) * (W - 12), y = (s) => 8 + ((s - lo) / (hi - lo || 1)) * (H - 16);
  const at = (key) => t.weeks.map((w, i) => `${x(i).toFixed(1)},${y(w[key]).toFixed(1)}`);
  const last = t.weeks[n];
  return `<svg class="conf-trend" viewBox="0 0 ${W} ${H}" aria-hidden="true">
    <polygon class="conf-band-area" points="${[...at("low"), ...at("high").reverse()].join(" ")}"/>
    ${goal ? `<line class="conf-goal-line" x1="6" x2="${W - 6}" y1="${y(goal).toFixed(1)}" y2="${y(goal).toFixed(1)}"/>` : ""}
    <polyline class="conf-line" points="${at("seconds").join(" ")}"/>
    <circle class="conf-now" cx="${x(n).toFixed(1)}" cy="${y(last.seconds).toFixed(1)}" r="4"/></svg>`;
}

// Does this estimate feel right? A tap keeps the answer; why is asked after it, and is optional.
function confFeel(f) {
  if (!f) return "";
  return `<section class="card pad stack feel" style="gap:12px" id="conf-feel" aria-labelledby="conf-feel-q"><span class="strong" id="conf-feel-q">${esc(f.question)}</span>
      <div class="pills" role="radiogroup" aria-labelledby="conf-feel-q">${f.options.map((o) => `<button type="button" class="pill feel-level" role="radio" aria-checked="${o.key === f.said}" data-conf-feel="${esc(o.key)}">${esc(o.label)}</button>`).join("")}</div>
      ${f.said ? `<form class="stack-8" id="conf-why-form"><label class="stack-tight"><span class="field-label">${esc(f.why_label)}</span>
        <input class="field" id="conf-why" type="text" autocomplete="off" maxlength="${Number(f.why_max)}" value="${esc(f.why || "")}"/></label>
        <button type="submit" class="pill">Save reason</button></form>` : ""}
      <span class="meta conf-error" id="conf-feel-said" role="alert"></span>
      <span class="meta">${esc(f.note)}</span></section>`;
}

function wireConfFeel(d) {
  const box = $("conf-feel");
  if (!box) return;
  const save = async (answer, why, thanks) => {
    const buttons = box.querySelectorAll("button");
    $("conf-feel-said").textContent = "";
    buttons.forEach((b) => { b.disabled = true; });
    try {
      const { feel } = await api("confidence/feel", { method: "POST", body: JSON.stringify({ answer, why }) });
      d.feel = feel;
      cache.put("confidence", d);
      if (!box.isConnected) return;
      box.outerHTML = confFeel(feel);
      wireConfFeel(d);
      const on = document.querySelector(`[data-conf-feel="${feel.said}"]`);
      if (on) on.focus({ preventScroll: true });
      toast(thanks);
    } catch (e) {
      if (e instanceof SignedOut) return route();
      if (!box.isConnected) return;
      $("conf-feel-said").textContent = e.message;
      buttons.forEach((b) => { b.disabled = false; });
    }
  };
  const why = () => ($("conf-why") ? $("conf-why").value.trim() : "");
  box.querySelectorAll("[data-conf-feel]").forEach((b) => {
    b.onclick = () => { if (b.dataset.confFeel !== d.feel.said) save(b.dataset.confFeel, why(), "Thanks, saved."); };
  });
  const form = $("conf-why-form");
  if (form) form.onsubmit = (e) => { e.preventDefault(); save(d.feel.said, why(), "Thanks, reason saved."); };
}

// The way back from it: the screen it was opened from.
const confidenceBack = (from) => ({ you: ["#/you", "You"], today: ["#/today", "Today"], progress: ["#/progress", "Progress"], coach: ["#/coach", "Coach"] }[from] || ["#/plan", "Plan"]);

// With no race ahead, the way to set one (Dec 30): a goal race is part of a plan. The server says when.
const confBuild = (d) => d.build ? `<a class="pill tall light" id="conf-build" href="#/build?from=confidence">Build a plan</a>` : "";

function confidenceView(d, from) {
  const [back, backWord] = confidenceBack(from);
  const race = d.race, e = d.estimate, goal = d.goal || {}, pro = d.pro || PRO;
  const left = !race || race.days_left < 0 ? "" : race.weeks_said === "today" ? "Today" : (race.weeks_said || "").replace(/^with /, "");
  const head = `<a class="back" href="${back}">${ICON.left()}${backWord}</a>
    <header class="stack-tight" style="gap:6px"><span class="pro-head"><span class="kicker">Goal confidence</span>${proHas(pro) ? proBadge() : ""}</span>
      <h1 class="headline">${esc(race ? race.name : d.headline)}</h1>
      ${race ? `<span class="meta">${[race.distance, race.date_said, left].filter(Boolean).map(esc).join(" · ")}</span>` : ""}</header>`;
  const change = d.can_target ? `<button type="button" class="pill" id="conf-target">${goal.status === "ok" ? "Change goal" : "Set a goal time"}</button>` : "";
  const times = e || goal.said ? `<div class="conf-times">
      ${e ? `<div class="stack-tight"><span class="meta">Estimate now</span><span class="conf-est">${esc(e.said)}</span></div>` : ""}
      ${goal.said ? `<div class="stack-tight"><span class="meta">Your goal</span><span class="conf-est">${esc(goal.said)}</span></div>` : ""}</div>` : "";
  const top = `<section class="card pad stack" style="gap:12px" aria-label="Where you are">
      <div class="conf-score"><span class="conf-band ${esc(d.band)}">${esc(d.band_said)}</span>${d.score_said ? `<span class="meta">Readiness <span class="conf-n">${esc(d.score_said)}</span> of 100</span>` : ""}</div>
      ${race ? `<span class="strong conf-head">${esc(d.headline)}</span>` : ""}
      ${times}
      ${d.gap ? `<span class="strong">${esc(d.gap.line)}</span>` : d.teaser && d.teaser.gap_line ? `<span class="strong" id="conf-gap">${esc(d.teaser.gap_line)}</span>` : ""}
      ${e ? `<span class="meta">Likely range ${esc(e.range_said)}.${e.from ? ` ${esc(e.from)}.` : ""}</span>` : ""}
      ${d.result ? `<span class="strong">${esc(d.result.line)}</span>` : ""}
      ${[goal.note, d.set_target].filter((t, i, a) => t && a.indexOf(t) === i).map((t) => `<span class="meta">${esc(t)}</span>`).join("")}
      ${d.data_note ? `<span class="meta">${esc(d.data_note)}</span>` : ""}
      ${d.garmin ? `<span class="meta">${esc(d.garmin.line)}</span>` : ""}
      ${change}
      ${d.score_said ? `<span class="meta">${esc(d.honest)}</span>` : ""}</section>`;
  // On a computer (Dec 30): where they are on the left, and it stays there while the reasons and next steps scroll.
  const two = (side, main) => `${head}<div class="desk-conf${main ? "" : " one"}"><div class="stack conf-col">${side}</div>${main ? `<div class="stack conf-col">${main}</div>` : ""}</div>`;
  if (d.locked) return desktop() ? two(top + confFirst(d) + confFeel(d.feel), confLocked(d)) : `${head}${top}${confFirst(d)}${confLocked(d)}${confFeel(d.feel)}`;
  // What Pro added says so beside its heading. Someone Pro doesn't reach sees plain headings.
  const c = d.change, added = (title, on = proHas(pro)) => `<h2 class="section-title${on ? " pro-label" : ""}">${title}${on ? ' <span class="pro-word">Pro</span>' : ""}</h2>`;
  const changed = c ? `<section class="stack-8" id="conf-change">${added("What changed this week")}
      <div class="card conf-factors"><div class="conf-factor"><span class="strong">${esc(c.line)}</span>
        <span class="meta">${[c.score_line, c.week].filter(Boolean).map(esc).join(" ")}</span></div>
        ${(c.reasons || []).map((r) => `<div class="conf-factor"><div class="conf-row"><span class="strong">${esc(r.title)}</span>${r.label ? `<span class="conf-label conf-way-${esc(r.way)}">${esc(r.label)}</span>` : ""}</div>
        <span class="meta">${esc(r.text)}</span></div>`).join("")}</div></section>` : "";
  const actions = (d.actions || []).length ? `<section class="stack-8">${added(d.state === "ok" && d.actions.length > 1 ? "What would help most" : "What to do next", proHas(pro) && d.state === "ok")}
      <ol class="card conf-factors conf-actions">${d.actions.map((a) => `<li class="conf-factor"><span class="strong">${esc(a.text)}</span>${a.why ? `<span class="meta">${esc(a.why)}</span>` : ""}</li>`).join("")}</ol>${confBuild(d)}</section>` : "";
  const factors = (d.factors || []).length ? `<section class="stack-8">${added("What it's based on")}
      <div class="card conf-factors">${d.factors.map((f) => `<div class="conf-factor"><div class="conf-row"><span class="strong">${esc(f.title)}</span><span class="conf-label ${esc(f.level)}">${esc(f.label)}</span></div>
        <span class="conf-bar" aria-hidden="true"><span class="${esc(f.level)}" style="width:${Math.max(4, Math.min(100, Number(f.score) || 0))}%"></span></span>
        <span class="meta">${esc(f.line)}</span></div>`).join("")}</div>
      ${d.past_line ? `<span class="meta">${esc(d.past_line)}</span>` : ""}</section>` : "";
  // Too little running for a trend: when there will be one and, where past runs can be added from a file, the way to have it now.
  const addRuns = (why) => `<span class="meta">${why}</span><a class="take-ask" href="${esc(d.import_history)}" target="_blank" rel="noopener">Add past runs</a>`;
  const waiting = !d.trend && d.trend_wait && proHas(pro);
  const trend = d.trend ? `<section class="stack-8">${added("Your estimate over time")}
      <div class="card pad stack-tight">${confTrend(d.trend, race && race.target_seconds)}<span class="meta">${esc(d.trend.line)}${goal.said ? " The dashed line is your goal." : ""}</span></div></section>`
    : waiting ? `<section class="stack-8">${added("Your estimate over time")}<div class="card pad stack-tight" id="conf-trend-wait"><span class="strong">${esc(d.trend_wait)}</span>${
      d.import_history ? addRuns("Add a file of your past runs from Garmin Connect to see it now.") : ""}</div></section>` : "";
  const history = d.import_history && !waiting ? `<div class="card pad stack-tight"><span class="strong">Add your past runs</span>${
    addRuns("Garmin only sends runs from the day you connected. A file from Garmin Connect fills in the rest.")}</div>` : "";
  const how = `<details class="card pad conf-how"><summary>How it's calculated, and where the ranges come from</summary>
      <div class="stack-8" style="margin-top:10px"><p class="meta">${esc(d.how)}</p>
      ${d.typical ? `<p class="meta">${esc(d.typical.line)}</p>` : ""}${d.targets_from ? `<p class="meta">${esc(d.targets_from)}</p>` : ""}
      ${(d.sources || []).length ? `<ul class="conf-sources">${d.sources.map((x) => `<li class="meta"><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a></li>`).join("")}</ul>` : ""}</div></details>`;
  if (desktop()) {
    const reasons = actions + changed + factors;
    return two(top + trend + confFeel(d.feel) + history + (reasons ? "" : how), reasons && reasons + how);
  }
  // What Pro has been watching for them comes first there; everyone else's screen is in the order it was.
  if (proHas(pro)) return `${head}${top}${trend}${confFeel(d.feel)}${changed}${actions}${factors}${history}${how}`;
  return `${head}${top}${confFeel(d.feel)}${changed}${actions}${factors}${trend}${history}${how}`;
}

// The goal time, changed where it's judged. The answer that comes back is the new screen.
function confTargetSheet(d, redraw) {
  const race = d.race, now = (d.goal || {}).status === "ok" ? race.target_text || (d.goal || {}).said || "" : "";
  const like = race.km > 30 ? "3:45" : race.km > 15 ? "1:52" : race.km > 7.5 ? "49:30" : "24:30";
  sheet(`<form class="stack" id="conf-form"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">Your goal for ${esc(race.name)}</span>
      <label class="stack-tight"><span class="field-label">Finish time</span>
        <input class="field" id="conf-time" type="text" autocomplete="off" maxlength="40" placeholder="${like}" value="${esc(now)}" aria-describedby="conf-help conf-said"/></label>
      <span class="meta" id="conf-help">A time like ${like}, a range like "${like} to ${race.km > 30 ? "3:50" : race.km > 15 ? "1:55" : race.km > 7.5 ? "51:00" : "25:30"}", or "sub ${like}".</span>
      <span class="meta conf-error" id="conf-said" role="alert"></span>
      <button type="submit" class="pill tall light">Save goal</button>
      <button type="button" class="pill tall" id="conf-finish">I just want to finish</button>
      <button type="button" class="pill tall" data-close>Cancel</button></form>`, (holder, close) => {
    const said = $("conf-said"), buttons = holder.querySelectorAll("button");
    const save = async (target) => {
      said.textContent = "";
      buttons.forEach((b) => { b.disabled = true; });
      try {
        const next = await api("confidence/target", { method: "POST", body: JSON.stringify({ target }) });
        cache.drop((k) => /^(today|plan|you)/.test(k));     // the target shows there too
        cache.put("confidence", next);
        close();
        redraw(next);
        toast(target === "finish" ? "Judged on finishing now." : "Goal saved.");
      } catch (e) {
        if (e instanceof SignedOut) { close(); return route(); }
        said.textContent = e.message;
        buttons.forEach((b) => { b.disabled = false; });
      }
    };
    $("conf-form").onsubmit = (e) => {
      e.preventDefault();
      const target = $("conf-time").value.trim();
      if (target) save(target); else said.textContent = `Write a finish time like ${like}.`;
    };
    $("conf-finish").onclick = () => save("finish");
    $("conf-time").focus();
  });
}

// The screen as it was, for an answer without a version: accounts the new one isn't on for yet (confidence_switch.py).
function confidenceViewV1(d, from) {
  const [back, backWord] = confidenceBack(from);
  const race = d.race;
  const raceLine = race
    ? `${esc(race.name)} · ${esc(race.distance)} · ${esc(race.date_said)}${race.target ? ` · target ${esc(race.target)}` : ""}`
    : "";
  const score = d.state === "ok"
    ? `<div class="confv1-score"><span class="confv1-n">${esc(d.score_said)}<span class="conf-of"> of 100</span></span><span class="confv1-band ${esc(d.band)}">${esc(d.band_said)}</span></div>`
    : `<div class="confv1-score"><span class="confv1-band">${esc(d.band_said)}</span></div>`;
  const estimate = d.estimate
    ? `<div class="card pad stack-tight"><span class="kicker">Daash estimate</span>
        <span class="confv1-est">${esc(d.estimate.said)}</span>
        <span class="meta">Likely range ${esc(d.estimate.range_said)}</span>
        ${d.garmin ? `<span class="meta">${esc(d.garmin.line)}</span>` : ""}</div>`
    : (d.garmin ? `<div class="card pad"><span class="meta">${esc(d.garmin.line)}</span></div>` : "");
  const factors = (d.factors || []).length
    ? `<section class="stack-8"><span class="section-title">What this rests on</span><div class="card confv1-factors">${d.factors.map((f) =>
        `<div class="confv1-factor"><span class="confv1-dot ${esc(f.tone)}"></span><span class="stack-tight" style="gap:2px"><span class="strong">${esc(f.title)}</span><span class="meta">${esc(f.line)}</span></span></div>`).join("")}</div></section>`
    : "";
  return `<a class="back" href="${back}">${ICON.left()}${backWord}</a>
    <header class="stack-tight" style="gap:6px"><span class="kicker">Goal confidence</span>
      <h1 class="headline">${esc(d.headline)}</h1>
      ${raceLine ? `<span class="meta">${raceLine}</span>` : ""}</header>
    <div class="card pad stack" style="gap:10px">${score}<span class="meta">${esc(d.honest)}</span></div>
    ${estimate}
    ${d.locked ? confFirst(d) + confLocked(d) : `${factors}
    ${confNext(d)}`}`;
}

function confNext(d) {
  return `<div class="card pad stack-tight"><span class="kicker">Next step</span><span class="strong">${esc(d.next_step || "")}</span>
      ${d.set_target ? `<span class="meta">${esc(d.set_target)}</span><a class="take-ask" href="#/you">Set a target on You</a>` : ""}${confBuild(d)}</div>
    <details class="card pad confv1-how"><summary>How this is calculated</summary><p class="meta" style="margin:8px 0 0">${esc(d.how)}</p></details>`;
}

// Free's teaser (Jan 2), in the server's words (pro.confidence_teaser): the first thing that would help, given whole, then
// what else Pro has for this runner. Each of those is its real heading and a line about what is there, with a lock. What
// they say isn't in the answer, so there is nothing here to uncover. The offer is straight after them.
const LOCK = (size) => svg('<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>', size);
function confFirst(d) {
  const t = d.teaser || {};
  return t.first ? `<section class="stack-8" id="conf-first"><h2 class="section-title">${esc(t.first_title)}</h2>
      <div class="card conf-factors"><div class="conf-factor"><span class="strong">${esc(t.first.text)}</span>${t.first.why ? `<span class="meta">${esc(t.first.why)}</span>` : ""}</div></div></section>` : "";
}
function confLocked(d) {
  const p = d.pro || PRO, t = d.teaser || {};
  return `<section class="stack-8 conf-locked"><h2 class="section-title">${esc(t.hook || "")}</h2>
      <ul class="card">${(t.locked || []).map((r) => `<li data-lock="${esc(r.key)}"><span class="pro-lock">${LOCK(16)}</span><span class="grow stack-tight" style="gap:2px"><span class="strong">${esc(r.title)}</span><span class="meta">${esc(r.hook)}</span></span>${proBadge()}</li>`).join("")}</ul></section>
    <section class="card pad stack pro-card" aria-labelledby="pro-title">
      <div class="stack-tight" style="gap:6px">${proBadge()}<h2 class="pro-title" id="pro-title">Pro shows why, and what to change</h2>
        <span class="meta">Your score and finish time are free. Pro also gives you up to 30 Coach messages a day.</span></div>
      ${proBuy(p, "confidence")}</section>`;
}

// The score and its band on Today, Plan and You, where Pro is offered or had. Filled after the screen has drawn, from
// the summary alone; `otherwise` stands in its place until there is a score, and for good when there isn't one.
function confSlot(from, otherwise = "") {
  if (!PRO || (!proHas(PRO) && !proLocked("confidence"))) return otherwise;
  return `<div class="conf-slot" data-conf-slot="${from}">${otherwise}</div>`;
}
async function confFill() {
  if (!document.querySelector("[data-conf-slot]")) return;
  const path = "confidence?summary=1";
  const draw = (d) => { proTeaserFill(d.pro_line); document.querySelectorAll("[data-conf-slot]").forEach((slot) => {
    if (d.state !== "ok") return;
    slot.innerHTML = `<a class="card pad conf-teaser${proHas(PRO) ? " pro-edge" : ""}" href="#/confidence?from=${slot.dataset.confSlot}">
      <span class="conf-n">${esc(d.score_said)}<span class="conf-of"> of 100</span></span><span class="grow"><span class="pro-head"><span class="strong">Goal confidence</span>${proHas(PRO) ? proBadge() : ""}</span>
        <span class="conf-band ${esc(d.band)}">${esc(d.band_said)}</span><span class="meta">${esc(d.race ? `${d.race.name} · ${d.race.date_said}` : "")}</span></span>
      ${ICON.right(16, "var(--muted)")}</a>`;
  }); };
  const hit = cache.get(path);
  if (hit) draw(hit);
  try {
    const d = await fresh(path, true);
    if (!hit || JSON.stringify(hit) !== JSON.stringify(d)) draw(d);
  } catch (e) { /* the screens stand without it */ }
}

async function showConfidence(params) {
  const from = ["you", "today", "progress", "coach"].includes(params.get("from")) ? params.get("from") : "plan";
  const counted = new Set();
  const count = (name) => { if (!counted.has(name)) { counted.add(name); track(name, { feature: "confidence" }); } };
  tabs(from === "coach" ? "chat" : from);
  if (CS.proWait === "done") CS.proWait = null; // the thank-you has been read, though the Coach tab stays lit
  const draw = (d) => {
    $("screen").innerHTML = d.version ? confidenceView(d, from) : confidenceViewV1(d, from);
    if (d.locked) {
      proWire($("screen"));
      whenSeen(document.querySelector("#screen .conf-locked"), () => count("goal_confidence_locked_viewed"));
      // The lock is on the first screen; the offer counts as seen once its price and button are.
      whenSeen(document.querySelector("#screen .pro-buy"), () => count("pro_paywall_viewed"));
    }
    const change = $("conf-target");
    if (change) change.onclick = () => confTargetSheet(d, draw);
    wireConfFeel(d);
    watchColumns();
  };
  return show("confidence", draw, (e) => failed(e.message, () => showConfidence(params)));
}

// -- Progress (Dec 29): progress.js, with the native app's own calculations in progress-core.js ---------------------
// Fetched the first time the tab is opened, and kept by build like the strength files (sw.js).

let PG = null, pgLoading = null;
function loadProgress() {
  pgLoading ||= Promise.all([import(`/app/progress.js?v=${BUILD}`), import(`/app/progress-core.js?v=${BUILD}`)]).then(([m, core]) => {
    m.start(core, { esc, ICON, desktop, track, repaint, proBadge, proHas: () => proHas(PRO), proMark: () => (proHas(PRO) ? proBadge() : ""), miles: () => MILES, today: () => phoneDay(),
      lock: () => LOCK(16), proBuy: () => proBuy(PRO, "progress_all"), proOpen: (section) => { if (PRO) proSheet(PRO, `progress_${section}`); } });
    PG = m;
  });
  pgLoading.catch(() => { pgLoading = null; });
  return pgLoading;
}

async function showProgress(params) {
  tabs("progress");
  base = "progress";
  if (!PG) {
    showing += 1;
    loading();
    const mine = showing;
    try { await loadProgress(); } catch { if (mine === showing) failed("Couldn't open Progress. Check your connection.", () => showProgress(params)); return; }
    if (mine !== showing) return;
  }
  // progress_seen, once for each time the screen is opened: when what it draws is known.
  const visit = !calm || !PG.opened();
  let count = visit, last = null;
  if (visit) PG.open(params.get("open"));
  // Goal confidence is its own read, so a slow or failed one never holds the rest back. Read ahead: it isn't the confidence screen being opened.
  const goal = { answer: cache.get("confidence"), settled: false };
  // Each Pro section counts when it comes into view, once a visit (the server keeps it to once a day), and so does the offer.
  const looked = new Set();
  const look = () => {
    proWire($("screen"));
    const once = (key, fn) => () => { if (!looked.has(key)) { looked.add(key); fn(); } };
    document.querySelectorAll("#screen [data-deeper]").forEach((el) => {
      const section = el.dataset.deeper, locked = el.hasAttribute("data-lock");
      if (!looked.has(section)) whenSeen(el, once(section, () => track("progress_section_viewed", { section, locked })));
    });
    if (!looked.has("offer")) whenSeen(document.querySelector("#screen .pro-buy"), once("offer", () => track("pro_paywall_viewed", { feature: "progress_all" })));
  };
  const counted = () => {
    if (!count || !last || !goal.settled) return;
    count = false;
    track("progress_seen", { action: "shown", ...PG.seen(last, { confidence: !!goal.answer, strength: !!(ST && ST.progressCard(null)) }) });
  };
  const draw = (d) => {
    last = PG.model(d);
    $("screen").innerHTML = PG.view(d, last, { goal, strength: ST ? ST.progressCard(d.plan) : "", source: d.sourceName || "Garmin",
      ask: CHAT ? (text) => coachButton({ text }, "take-ask", "Ask the coach about this week") : null });
    PG.draw(last);
    look();
    counted();
  };
  const shown = show("progress", draw, (e) => failed(e.message, () => showProgress(params)));
  const mine = showing;
  // While the server is still reading past sessions, ask again and draw what they add, where the runner is.
  const again = (d, asked) => {
    const wait = d ? PG.askAgainIn(d.plan, asked) : null;
    if (wait != null) setTimeout(async () => {
      if (mine !== showing || document.hidden) return;
      const next = await fresh("progress", true).catch(() => null);
      if (!next || mine !== showing || dragging) return;
      if (JSON.stringify(next) !== JSON.stringify(d)) { drawn = { mine, again: () => draw(next) }; repaint(); }
      again(next, asked + 1);
    }, wait);
  };
  shown.then(() => { if (mine === showing) again(cache.get("progress"), 0); });
  fresh("confidence", true).then((a) => { goal.answer = a; if (a && a.pro) notePro("confidence", a); }, () => {}).then(() => {
    goal.settled = true;
    if (mine === showing) repaint();
  });
  return shown;
}

async function showPlan(view, params, quiet = false) {
  tabs("plan");
  if (!quiet && !calm) planSeen();
  const week = params.get("week");
  return show(`plan${week ? `?week=${encodeURIComponent(week)}` : ""}`, (d) => {
    const seg = (id, label) => `<a href="#/plan${id === "block" ? "/block" : ""}" class="${view === id ? "on" : ""}" ${view === id ? 'aria-current="page"' : ""}>${label}</a>`;
    const head = `<header class="stack" style="gap:12px"><div class="wb-plan-head"><span class="stack-tight"><h1 class="headline">Plan</h1>${credit(d)}</span>${NEW_WORKOUT}</div><nav class="segmented" aria-label="Plan view">${seg("week", "Week")}${seg("block", "Block")}</nav></header>`;
    if (d.empty && d.get_plan) {
      $("screen").innerHTML = `<header class="stack-tight" style="padding-top:4px"><span class="kicker">Plan</span><h1 class="headline">No plan yet</h1></header>
        ${resumeRow()}${getPlanView(d, "plan")}${ST ? ST.card(d) || ST.logLink() : ""}${recentView(d.recent, "plan")}`;
      wireResume();
      wireGetPlan($("screen"), d, "plan");
      return;
    }
    if (d.empty) {
      const ask = askLink(d, `Build a plan with ${d.assistant === "ChatGPT" ? "ChatGPT" : "Claude"}`);
      if (d.build) {
        $("screen").innerHTML = `<header class="stack-tight" style="padding-top:4px"><span class="kicker">Plan</span><h1 class="headline">No plan yet</h1></header>
          ${resumeRow()}
          <div class="card b-entry"><div class="stack-tight" style="gap:6px"><span class="b-entry-t">Build one here</span>
            <span class="b-entry-d">${d.fresh ? "About two minutes. Tell it your usual week and it does the rest." : "About two minutes. Most answers come from Garmin, so most steps are one tap."}</span></div>
            <a class="pill tall light" href="#/build?from=plan">Build one here</a></div>
          <div class="card b-entry"><div class="stack-tight" style="gap:6px"><span class="b-entry-t">Or talk it through</span>
            <span class="b-entry-d">${ask.coach ? "Coach" : esc(d.assistant === "ChatGPT" ? "ChatGPT" : "Claude")} asks the same questions and can handle anything unusual.</span></div>
            ${ask.html.replace("pill red tall", "pill tall")}</div>
          <div class="card b-entry"><div class="stack-tight" style="gap:6px"><span class="b-entry-t">Just one workout</span>
            <span class="b-entry-d">Build a session step by step and send it to your watch.</span></div>
            ${NEW_WORKOUT.replace('class="pill"', 'class="pill tall"')}</div>${ST ? ST.card(d) : ""}${recentView(d.recent, "plan")}`;
        wireResume();
        return;
      }
      $("screen").innerHTML = head + `<div class="card pad stack"><span class="strong">No sessions on ${esc(d.calendar || CAL())} yet.</span>${d.lands ? `<span class="meta">${esc(d.lands)}</span>` : ""}${ask.html}</div>${ST ? ST.card(d) : ""}${recentView(d.recent, "plan")}`;
      return;
    }
    // The plan ends within three weeks: the next block can be planned now.
    const nb = d.next_block?.none ? `<div class="card b-entry"><div class="stack-tight" style="gap:6px"><span class="b-entry-t">Nothing planned from here</span>
        <span class="b-entry-d">Build the next plan here, or talk it through with ${esc(d.assistant === "ChatGPT" ? "ChatGPT" : "Claude")}.</span></div>
        <a class="pill tall light" href="#/build?from=nothing_ahead">Build a plan</a></div>`
      : d.next_block ? `<div class="card b-entry"><div class="stack-tight" style="gap:6px"><span class="b-entry-t">This plan ends ${esc(d.next_block.ends)}</span>
        <span class="b-entry-d">Plan the next block now and it starts the Monday after, with an easy week first.</span></div>
        <div class="pills"><a class="pill tall light" href="#/build?from=next_block" style="flex:1.2">Plan the next block</a>${askLink({ ...d, ask: d.next_block.ask, coach: d.next_block.coach }, "With " + (d.assistant === "ChatGPT" ? "ChatGPT" : "Claude")).html.replace("pill red tall", "pill tall")}</div></div>` : "";
    remember(d);
    base = "plan";
    if (!quiet && !calm) usefulMoment();
    if (desktop()) {
      $("screen").innerHTML = `<header class="wb-plan-head"><h1 class="headline" style="font-size:28px">Plan</h1>${NEW_WORKOUT}</header>${resumeRow()}${nb}
        <div class="desk-plan"><div class="stack">${weekView(d)}${ST ? ST.card(d) : ""}</div><div class="stack">${blockView(d)}</div></div>`;
    } else {
      $("screen").innerHTML = head + resumeRow() + nb + (view === "block" ? blockView(d) : nudge() + weekView(d)) + (ST ? ST.card(d) : "");
      wireNudge($("screen"));
    }
    fitPhases($("screen"));
    placeBarLabels($("screen"));
    confFill();
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => placeBarLabels());
    if (desktop() || view !== "block") holdToMove($("plan-list"), d.today);
    if ($("plan-list")) wireShare($("plan-list"));
    if (desktop() || view !== "block") spotlight(params.get("focus"));
    document.querySelectorAll(".bar-col[data-week]").forEach((b) => { b.onclick = () => weekSheet(b.dataset.week); });
    const rm = document.querySelector("[data-remove-plan]");
    if (rm) rm.onclick = () => removePlanSheet(d.manage);
    wireResume();
    warm();
  }, (e) => failed(e.message, () => showPlan(view, params)), quiet || base === "plan");
}

// A link from a chat card names the run it was about (Nov 15): that day's
// rows picked out on the week, and scrolled to.
function spotlight(day) {
  if (!day || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return;
  const rows = [...document.querySelectorAll(`.plan-row[data-date="${day}"]`)];
  if (!rows.length) return;
  rows.forEach((r) => r.classList.add("is-focus"));
  const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  requestAnimationFrame(() => rows[0].scrollIntoView({ block: "center", behavior: still ? "auto" : "smooth" }));
}

// Hold a row, drag it to another day, let go: the same move as the session's
// Move button. A short tap still opens the session.
const HOLD_MS = 450;
let dragging = null;
document.addEventListener("touchmove", (e) => { if (dragging) e.preventDefault(); }, { passive: false });

function holdToMove(list, today) {
  if (!list) return;
  let timer = null, start = null, justDropped = false, raf = 0, last = null;
  const rows = () => [...list.querySelectorAll(".plan-row")];
  const scroller = (() => {
    for (let el = list.parentElement; el; el = el.parentElement) {
      const o = getComputedStyle(el).overflowY;
      if ((o === "auto" || o === "scroll") && el.scrollHeight > el.clientHeight) return el;
    }
    return document.scrollingElement || document.documentElement;
  })();
  const DAY_NAMES = { Mon: "Monday", Tue: "Tuesday", Wed: "Wednesday", Thu: "Thursday", Fri: "Friday", Sat: "Saturday", Sun: "Sunday" };

  // The week as seven days, each holding its sessions in order. A run moves
  // into a day of its own: onto an empty day it just goes; onto a day with a
  // run, that run makes way one day along, towards the day the dragged one
  // left, into the first free day (Nov 3: people training a few days a week
  // rarely want two runs on one day). Done sessions and past days don't move.
  const plan = (target) => {
    const { from, row, week } = dragging;
    const fresh = () => week.dates.map((d) => ({ date: d, items: week.items[d].filter((r) => r !== row) }));
    let days = fresh();
    const at = (date) => days.findIndex((d) => d.date === date);
    const t = at(target), f = at(from);
    if (t === f || !days[t].items.length) { days[t].items.push(row); return days; }
    // The run there makes way one day at a time, in whichever direction
    // moves fewest sessions (the gap the dragged one left wins a tie), until
    // a free day takes it; with no room either way, the day takes both.
    const push = (step) => {
      const ds = fresh(), can = (d) => d.date >= today && d.items.every((r) => r.dataset.movable);
      let i = t, carry = ds[t].items, moved = carry.length;
      ds[t].items = [row];
      while (true) {
        const j = i + step;
        if (j < 0 || j >= ds.length || !can(ds[j])) return null;
        const next = ds[j].items;
        ds[j].items = carry;
        if (!next.length) return { ds, moved };
        moved += next.length; carry = next; i = j;
      }
    };
    const back = push(f > t ? 1 : -1), on = push(f > t ? -1 : 1);
    const best = !back ? on : !on ? back : on.moved < back.moved ? on : back;
    if (best) return best.ds;
    days[t].items = [row].concat(days[t].items);
    return days;
  };
  // Draw a plan: each day's rows in order, a rest row on an empty day, and
  // the day's name on its first row.
  const draw = (days) => {
    const { week } = dragging;
    days.forEach((d) => {
      const rest = week.rest[d.date];
      if (d.items.length) { if (rest) rest.classList.add("covered"); }
      else if (rest) rest.classList.remove("covered");
      (d.items.length ? d.items : rest ? [rest] : []).forEach((r, k) => {
        list.appendChild(r);
        if (r.classList.contains("rest")) return;
        const day = r.querySelector(".day");
        if (day) { day.innerHTML = week.label[d.date]; day.classList.toggle("hide", k > 0); }
        r.classList.toggle("same-day", k > 0);
        r.dataset.at = d.date;
      });
      if (rest) list.appendChild(rest);
    });
  };
  const glide = (change) => {
    const all = rows().filter((r) => r !== dragging.row);
    const before = new Map(all.map((r) => [r, r.getBoundingClientRect().top]));
    change();
    all.forEach((r) => {
      const was = before.get(r);
      if (was == null || r.classList.contains("covered")) return;
      const by = was - r.getBoundingClientRect().top;
      if (!by) return;
      r.style.transition = "none";
      r.style.transform = `translateY(${by}px)`;
      r.getBoundingClientRect();
      r.style.transition = "transform 200ms cubic-bezier(.2,.7,.3,1)";
      r.style.transform = "";
    });
  };
  // Which day the finger is over: the day of the row under it, or the
  // nearest end of the week.
  // Read against where each day sat when the run was picked up, not where
  // the rows are now: rows making way would otherwise put the day before
  // back under the finger, and the target flicked between the two (Nov 3).
  const dayAt = (x, y) => {
    const { bands } = dragging, at = y - list.getBoundingClientRect().top;
    const hit = bands.find((b) => at >= b.top && at < b.bottom);
    return hit ? hit.date : at < bands[0].top ? bands[0].date : bands[bands.length - 1].date;
  };
  const follow = (x, y) => {
    last = { x, y };
    const { row } = dragging;
    const date = dayAt(x, y);
    const ok = date && date >= today;
    row.classList.toggle("no-drop", !!date && !ok);
    if (ok && date !== dragging.target) {
      const days = plan(date);
      glide(() => draw(days));
      dragging.target = date; dragging.days = days;
      if (navigator.vibrate) navigator.vibrate(5);
    }
    row.classList.toggle("elsewhere", dragging.target !== dragging.from);
    row.style.transform = "none";
    const top = row.getBoundingClientRect().top;
    row.style.transform = `translateY(${y - dragging.grab - top}px) scale(1.02)`;
  };
  const edge = () => {
    raf = 0;
    if (!dragging || !last) return;
    const view = scroller === document.scrollingElement || scroller === document.documentElement
      ? { top: 0, bottom: window.innerHeight } : scroller.getBoundingClientRect();
    const zone = 70, speed = last.y < view.top + zone ? -(view.top + zone - last.y) / 4
      : last.y > view.bottom - zone ? (last.y - (view.bottom - zone)) / 4 : 0;
    if (speed) { scroller.scrollBy(0, Math.max(-18, Math.min(18, speed))); follow(last.x, last.y); }
    raf = requestAnimationFrame(edge);
  };
  const settle = (then) => {
    const { row } = dragging;
    row.style.transition = "transform 170ms cubic-bezier(.2,.7,.3,1)";
    row.style.transform = "";
    setTimeout(() => { row.style.transition = ""; then && then(); }, 180);
  };
  const clear = () => {
    clearTimeout(timer); timer = null;
    cancelAnimationFrame(raf); raf = 0;
    if (dragging) dragging.row.classList.remove("lifted", "no-drop", "elsewhere");
    rows().forEach((r) => { r.classList.remove("drop", "no-drop"); r.style.transform = ""; r.style.transition = ""; });
    list.classList.remove("dragging");
    dragging = null; last = null;
  };
  // The week as it is, read off the list once a row is lifted.
  const readWeek = () => {
    const dates = [], items = {}, rest = {}, label = {};
    rows().forEach((r) => {
      const d = r.dataset.date;
      if (!items[d]) { dates.push(d); items[d] = []; }
      const day = r.querySelector(".day");
      if (day && !day.classList.contains("hide") && !label[d]) label[d] = day.innerHTML;
      if (r.classList.contains("rest")) rest[d] = r; else items[d].push(r);
    });
    // An empty day needs a rest row to show while it's empty.
    dates.forEach((d) => {
      if (rest[d]) return;
      const ghost = document.createElement("div");
      ghost.className = "plan-row rest covered"; ghost.dataset.date = d;
      ghost.innerHTML = `<span class="day">${label[d] || ""}</span><span class="body"><span class="type c-rec">Rest</span><span class="name dim">Rest day</span></span><span></span>`;
      rest[d] = ghost;
    });
    return { dates, items, rest, label };
  };
  list.addEventListener("contextmenu", (e) => {
    if (e.target.closest("[data-movable]")) return e.preventDefault();
    // A matched card's menu (Nov 27): right-click, the keyboard's menu key, or a long press.
    const matched = e.target.closest(".plan-row[data-aid]");
    if (matched) { e.preventDefault(); changeSheet(matched); }
  });
  // A long press on a matched card opens its Change menu, as one on a
  // session to come starts moving it; a tap still opens the run.
  let held = null;
  list.addEventListener("pointerdown", (e) => {
    const row = e.target.closest(".plan-row[data-aid]:not([data-movable])");
    if (!row || e.button > 0 || e.target.closest("[data-change]")) return;
    const at = { x: e.clientX, y: e.clientY };
    held = { at, timer: setTimeout(() => { held.fired = true; if (navigator.vibrate) navigator.vibrate(10); changeSheet(row); }, HOLD_MS) };
  });
  list.addEventListener("pointermove", (e) => {
    if (held && !held.fired && Math.hypot(e.clientX - held.at.x, e.clientY - held.at.y) > 8) { clearTimeout(held.timer); held = null; }
  });
  ["pointerup", "pointercancel"].forEach((t) => list.addEventListener(t, () => { if (held && !held.fired) { clearTimeout(held.timer); held = null; } }));
  // Lifting the finger after the menu opened is a click on whatever is now
  // under it (the menu's backdrop, which would close it at once): swallowed.
  document.addEventListener("click", (e) => {
    if (held && held.fired) { e.preventDefault(); e.stopPropagation(); held = null; }
  }, true);
  // A held link is something the phone drags itself (Android shows the link
  // as a bubble), which cancels this drag, so the row lifted but never
  // dropped (Nov 3). The browser's own drag of a row is stopped here.
  list.addEventListener("dragstart", (e) => { if (e.target.closest && e.target.closest(".plan-row")) e.preventDefault(); });
  list.addEventListener("pointerdown", (e) => {
    const row = e.target.closest(".plan-row[data-movable]");
    if (!row || e.button > 0) return;
    start = { x: e.clientX, y: e.clientY };
    timer = setTimeout(() => {
      dragging = { row, from: row.dataset.date, target: row.dataset.date, pointer: e.pointerId,
        grab: start.y - row.getBoundingClientRect().top };
      dragging.week = readWeek();
      const top = list.getBoundingClientRect().top;
      dragging.bands = dragging.week.dates.map((d) => {
        const own = rows().filter((r) => r.dataset.date === d && !r.classList.contains("covered")).map((r) => r.getBoundingClientRect());
        return { date: d, top: Math.min(...own.map((b) => b.top)) - top, bottom: Math.max(...own.map((b) => b.bottom)) - top };
      });
      dragging.days = null;
      try { row.setPointerCapture(e.pointerId); } catch { /* the move still tracks without it */ }
      row.classList.add("lifted");
      list.classList.add("dragging");
      if (navigator.vibrate) navigator.vibrate(10);
      follow(start.x, start.y);
      raf = requestAnimationFrame(edge);
    }, HOLD_MS);
  });
  list.addEventListener("pointermove", (e) => {
    if (!dragging) {
      if (timer && start && Math.hypot(e.clientX - start.x, e.clientY - start.y) > 8) { clearTimeout(timer); timer = null; }
      return;
    }
    e.preventDefault();
    follow(e.clientX, e.clientY);
  });
  // A phone can still cancel the pointer once a row is lifted (Nov 3: it
  // lifted but never dropped). The touch carries on regardless, so a lifted
  // row follows the finger and drops on the touch's own events too.
  // A row moved in the page stops getting the pointer's events on some
  // phones, so the drop never came (Nov 3); the touch's own events carry on.
  list.addEventListener("touchmove", (e) => {
    if (dragging && e.touches[0]) follow(e.touches[0].clientX, e.touches[0].clientY);
  });
  list.addEventListener("touchend", () => { if (dragging) finish(); });
  const backHome = () => {
    const days = dragging.week.dates.map((d) => ({ date: d, items: dragging.week.items[d] }));
    glide(() => draw(days));
  };
  const finish = async () => {
    if (!dragging) { clearTimeout(timer); timer = null; return; }
    if (dragging.done) return;
    dragging.done = true;
    const { row, from, target, days, week } = dragging;
    justDropped = true;
    setTimeout(() => { justDropped = false; }, 400);
    cancelAnimationFrame(raf); raf = 0;
    if (!days || target === from) { backHome(); settle(clear); return; }
    // Every session whose day changed, the dragged one first.
    const was = new Map(); week.dates.forEach((d) => week.items[d].forEach((r) => was.set(r, d)));
    const moves = [];
    days.forEach((d) => d.items.forEach((r) => { if (was.get(r) !== d.date) moves.push({ r, from: was.get(r), to: d.date }); }));
    moves.sort((a, b) => (b.r === row) - (a.r === row));
    settle(() => { clear(); moves.forEach((m) => m.r.classList.add("moving")); });
    const said = [];
    try {
      for (const m of moves) {
        await api(`session/${m.from}/move`, { method: "POST", body: JSON.stringify({ to: m.to, schedule_id: Number(m.r.dataset.sid) || null, via: "hold" }) });
        store.set(DRAGGED, "1");
        const dow = (week.label[m.to] || "").match(/>(\w{3})</);
        const key = dow ? dow[1].slice(0, 1).toUpperCase() + dow[1].slice(1).toLowerCase() : "";
        said.push(`${m.r.dataset.name} to ${DAY_NAMES[key] || key || m.to}`);
      }
      toast(`Moved ${said.join(", and ")}. ${onGarmin() ? "The watch follows at its next sync." : FOLLOWS()}`);
    } catch (err) {
      if (err instanceof SignedOut) return route();
      toast(said.length ? `Moved ${said.join(", and ")}, then: ${err.message}` : err.message);
    }
    route(true);
  };
  list.addEventListener("pointerup", finish);
  list.addEventListener("pointercancel", (e) => {
    if (dragging && e.pointerType === "touch") { dragging.cancelled = true; return; }
    if (dragging) backHome();
    clear();
  });
  list.addEventListener("click", (e) => { if (justDropped) { e.preventDefault(); e.stopPropagation(); } }, true);
}

// -- Crew: runs to join, and who runs when (view only) --------------------------

function face(f, size = 30, ring = "var(--surface)") {
  const bg = f.you ? "var(--ink-2)" : FACE[f.c ?? 0];
  return `<span class="face" style="width:${size}px;height:${size}px;background:${bg};color:var(--ground);border-color:${ring};font-size:${Math.max(11, Math.round(size * 0.4))}px">${esc(f.i)}</span>`;
}

function crewParts(d, desk = false) {
  // This week or next: the two weeks a crew keeps.
  const next = d.showing === "next";
  const weeks = `<nav class="segmented" aria-label="Crew week"><a href="#/crew" class="${next ? "" : "on"}" ${next ? "" : 'aria-current="page"'}>This week</a>
    <a href="#/crew?week=next" class="${next ? "on" : ""}" ${next ? 'aria-current="page"' : ""}>Next week</a></nav>`;
  const p = { head: `<header class="stack" style="gap:12px"><span class="stack-tight"><span class="kicker">${esc(d.kicker)}</span><h1 class="headline" ${desk ? 'style="font-size:28px"' : ""}>${esc(d.headline)}</h1>${credit(d)}</span>${weeks}</header>` };
  if (d.hero) {
    const h = d.hero;
    p.hero = `<section class="card pad stack" style="gap:12px" aria-label="Your best match this week">
      <div class="next-top"><span class="kicker" style="font-weight:500;letter-spacing:0.08em">${esc(h.kicker)}</span><span class="chip chip-${esc(h.colour)}">${esc(h.type_label)}</span></div>
      <div style="display:flex;align-items:center;gap:12px"><div class="faces">${h.faces.map((f) => face(f, desk ? 38 : 36, "var(--red-soft)")).join("")}</div>
        <span style="font-size:22px;font-weight:700;letter-spacing:-0.025em;line-height:1.15">${esc(h.names)}</span></div>
      <span style="font-size:14px;line-height:1.45;color:var(--ink-2)">${esc(h.line)}</span>
      ${h.whatsapp ? `<a class="pill red" href="${esc(h.whatsapp)}" target="_blank" rel="noopener">Ask the group on WhatsApp</a>` : ""}</section>`;
  } else {
    p.hero = `<div class="card pad stack-tight"><span class="strong">Nothing to run together yet</span><span class="meta" style="line-height:1.45">When two of you have an easy or long run at the same time of day, it shows here.</span></div>`;
  }
  if (d.also) {
    p.also = `<section class="stack"><span class="section-title">Also lining up</span><div class="card plan-list">${d.also.map((m) => `
      <div class="crew-match"><span class="day"><span class="d">${esc(m.dow)}</span><span class="n">${m.n}</span></span>
        <span class="stack-tight" style="gap:2px;min-width:0"><span style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          ${m.slot ? `<span class="strong">${esc(m.slot)}</span>` : ""}<span class="c-${esc(m.colour)}" style="font-size:12px;font-weight:600">${esc(m.type_label)}</span>
          ${m.tag ? `<span style="font-size:12px;font-weight:600;color:var(--ink)">${esc(m.tag)}</span>` : ""}</span>
          <span class="meta ellipsis">${esc(m.names)}</span></span>
        <div class="faces">${m.faces.map((f) => face(f, 28)).join("")}</div></div>`).join("")}</div></section>`;
  }
  const eye = svg('<path d="M2.06 12.35a1 1 0 0 1 0-.7 10.75 10.75 0 0 1 19.88 0 1 1 0 0 1 0 .7 10.75 10.75 0 0 1-19.88 0"/><circle cx="12" cy="12" r="3"/>', 13);
  const seg = (x) => {
    if (!x.kind) return `<i></i>`;
    if (x.kind === "hard") return `<i class="hard"></i>`;
    return `<i class="bg-${x.kind === "long" ? "long" : "easy"} ${x.match ? "match" : ""}"></i>`;
  };
  const key = `<span class="slot-key" aria-hidden="true"><span>AM</span><span>PM</span><span>EVE</span></span>`;
  const who = (person) => desk
    ? `<span class="who desk" role="rowheader">${face({ i: person.name[0], you: person.you, c: person.c }, 26, "transparent")}
        <span class="stack-tight" style="gap:0;flex:1;min-width:0"><span class="name ${person.you ? "you" : ""}">${esc(person.name)}</span>${person.by_hand ? `<span class="hand">by hand</span>` : ""}</span>${key}</span>`
    : `<span class="who" role="rowheader"><span class="name ${person.you ? "you" : ""}">${esc(person.name)}</span>${person.by_hand ? `<span class="hand">by hand</span>` : ""}</span>`;
  p.grid = `<section class="stack"><div class="section-head" style="align-items:center${desk ? ";padding-top:30px" : ""}"><span class="section-title" ${desk ? 'style="font-size:17px"' : ""}>Who runs when</span>${d.example ? "" : `<span class="view-only">${eye}View only</span>`}</div>
    <div class="crew-grid ${desk ? "desk" : ""}" role="table" aria-label="Crew calendar, view only">
      <div class="grid-row head" role="row">${desk ? "<span></span>" : `<span class="slots" aria-hidden="true"><span>AM</span><span>PM</span><span>EVE</span></span>`}
        ${d.days.map((x) => `<span class="grid-day ${x.past ? "past" : ""}" role="columnheader"><span class="d">${desk ? ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"][d.days.indexOf(x)] : x.letter}</span><span class="n ${x.today ? "today" : ""}">${x.n}</span></span>`).join("")}</div>
      ${d.people.map((person) => `<div class="grid-row" role="row">${who(person)}
        ${person.cells.map((c) => `<span class="cell ${c.past ? "past" : ""}" role="cell">${c.segs.map(seg).join("")}</span>`).join("")}</div>`).join("")}
      <div class="legend" style="padding-top:8px;border-top:1px solid var(--hairline);font-size:12px"><span><i class="lg bg-easy"></i>Easy</span><span><i class="lg bg-long"></i>Long</span>
        <span><i class="lg hard"></i>Hard, runs alone</span><span><i class="lg bg-easy match"></i>Same time</span></div></div>
    ${d.example ? "" : `<span class="meta" style="line-height:1.45;text-wrap:pretty">Runs fill in from each person's watch or plan. Yours follow your plan; <a href="#/plan">change them in Plan</a>.</span>`}</section>`;
  const inv = d.invite || {};
  const value = inv.url || inv.code || "";
  p.invite = `<div class="card pad stack" style="gap:10px"><span class="strong">Invite a friend</span>
    <span class="meta" style="font-size:13.5px;line-height:1.45">${inv.url ? "They see days and times of easy and long runs. Never pace, heart rate or routes. No watch needed."
      : "They tell their Daash the crew's code to join. They see days and times of easy and long runs, never pace, heart rate or routes."}</span>
    <div style="display:flex;gap:8px;align-items:center"><span class="copy-field">${esc(inv.shown || inv.code || "")}</span>
      <button class="pill" id="copy" data-value="${esc(value)}" style="flex-shrink:0">${inv.url ? "Copy link" : "Copy code"}</button></div></div>`;
  // The Coach pilot (Nov 29): Ask the coach about the crew's week, Open in Claude or ChatGPT under it.
  // Without the pilot there's no Ask here, as before.
  if (!d.example && coachOn(d)) {
    const ask = askLink(d);
    p.ask = `<div class="card pad stack" style="gap:10px"><span class="strong">Ask about your crew</span>
      <span class="meta" style="font-size:13.5px;line-height:1.45">Coach can say who's running when, and start, change or leave a crew for you. Nothing changes until you tap Confirm.</span>${ask.html}</div>`;
  }
  return p;
}

function crewView(d) {
  if (desktop()) {
    const p = crewParts(d, true);
    return `<div class="desk-crew"><div class="stack" style="gap:16px">${[p.head, p.hero, p.also, p.ask, p.invite].filter(Boolean).join("")}</div><div>${p.grid}</div></div>`;
  }
  const p = crewParts(d);
  return [p.head, p.hero, p.also, p.ask, p.grid, p.invite].filter(Boolean).join("");
}

// Not in a crew (Nov 13): a made-up crew's week shows what one looks like,
// marked as an example and not interactive, under who a crew is for.
function exampleCrew() {
  const monday = new Date(); monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
  const n = (i) => new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + i).getDate();
  const E = { kind: "easy" }, EM = { kind: "easy", match: true }, LM = { kind: "long", match: true }, H = { kind: "hard" }, _ = {};
  // Each person's week: seven days of [morning, afternoon, evening].
  const week = (runs) => Array.from({ length: 7 }, (x, i) => ({ segs: runs[i] || [_, _, _] }));
  return {
    example: true,
    hero: { kicker: "SAT · MORNING", colour: "long", type_label: "Long", names: "You, Priya and Tom",
      faces: [{ i: "Y", you: true }, { i: "P", c: 0 }, { i: "T", c: 1 }],
      line: "Three long runs on the same morning. Agree a start in the group chat." },
    days: [0, 1, 2, 3, 4, 5, 6].map((i) => ({ letter: "MTWTFSS"[i], n: n(i) })),
    people: [
      { name: "You", you: true, cells: week({ 1: [EM, _, _], 3: [_, _, H], 5: [LM, _, _] }) },
      { name: "Priya", c: 0, cells: week({ 1: [EM, _, _], 5: [LM, _, _] }) },
      { name: "Tom", c: 1, cells: week({ 0: [_, _, E], 3: [_, _, H], 5: [LM, _, _] }) },
      { name: "Jess", c: 2, cells: week({ 2: [_, E, _], 6: [E, _, _] }) },
    ],
  };
}

function crewEmpty(d) {
  const who = d.assistant === "ChatGPT" ? "ChatGPT" : "Claude";
  const ask = askLink(d, `Start a crew with ${who}`);
  const how = `<a href="https://daash.run/crews?utm_source=app&utm_medium=link&utm_campaign=crews" target="_blank" rel="noopener" style="font-weight:600;color:var(--ink)">How crews work</a>`;
  // The Coach pilot (Nov 29): Start a crew is Ask the coach, and so is joining with a friend's code,
  // each with Open in Claude or ChatGPT under it. Without the pilot, as before.
  const join = ask.coach && d.join?.coach?.text
    ? `<span class="meta" style="line-height:1.5">Have a code from a friend? ${how}</span>
      <span class="ask-coach">${coachButton(d.join.coach, "pill tall", "Ask the coach to join with it")}${ask.open}</span>`
    : `<span class="meta" style="line-height:1.5">Have a code from a friend? Ask ${who} to join with it. ${how}</span>`;
  const head = `<header class="stack-tight"><span class="kicker">CREW</span><h1 class="headline">Run with friends nearby</h1></header>`;
  const card = `<div class="card pad stack"><span class="strong">For friends who run near you</span>
    <span class="meta" style="line-height:1.5">A crew is a few local running friends. Daash lines up your easy and long runs by day and time of day, so you can see when you're out at the same time and run together. They see days and times only, never pace, heart rate or routes.</span>${ask.html}
    ${join}</div>`;
  const desk = desktop();
  const p = crewParts(exampleCrew(), desk);
  const label = `<div class="section-head" style="align-items:center"><span class="section-title">What a crew looks like</span><span class="view-only">Example</span></div>`;
  const example = (inner) => `<div class="stack crew-example" inert aria-label="An example crew">${inner}</div>`;
  if (desk) return `<div class="desk-crew"><div class="stack" style="gap:16px">${head}${card}</div>${example(label + p.hero + p.grid)}</div>`;
  return `${head}${card}${example(label + p.hero + p.grid)}`;
}

async function showCrew(params = new URLSearchParams()) {
  tabs("you");
  base = "crew";
  const back = `<a class="back" href="#/you">${ICON.left()}You</a>`;
  const next = params.get("week") === "next";
  return show(next ? "crew?week=next" : "crew", (d) => {
    remember(d);
    if (d.none) {
      $("screen").innerHTML = back + crewEmpty(d);
      return;
    }
    $("screen").innerHTML = back + crewView(d);
    const copy = $("copy");
    if (copy) copy.onclick = async () => {
      try { await navigator.clipboard.writeText(copy.dataset.value); toast(copy.textContent.includes("link") ? "Link copied." : "Code copied."); }
      catch { toast("Couldn't copy. Press and hold the link to copy it."); }
    };
  }, (e) => failed(e.message, () => showCrew(params)));
}

// -- You: the watch, the doors, settings and data -------------------------------

function youRow(r, d, i) {
  // Nov 13: something to do (Connect, Set one, Start one) is a neutral button, not red text.
  const todo = r.tone === "red";
  const tone = r.tone === "ok" ? "var(--easy)" : "var(--muted)";
  if (r.ask && !r.href && coachOn(d)) {
    // The Coach pilot: Ask the coach on the row, Open in Claude or ChatGPT under it.
    const ask = askLink(d);
    return `<div class="you-row ${i ? "" : "first"}" data-row="${youWord(r)}"><span class="grow"><span style="font-size:15px;font-weight:500">${esc(r.l)}</span>
      ${r.sub ? `<span class="meta" style="font-size:12.5px;line-height:1.4">${esc(r.sub)}</span>` : ""}</span>
      <span class="you-coach">${r.build ? `<a class="mini-btn you-build" href="${esc(r.build)}">Build a plan</a>` : ""}${coachButton(d.coach, "mini-btn", "Ask the coach")}${ask.open || ""}</span></div>`;
  }
  const href = r.href || r.build || (r.ask ? askLink(d).href : null);
  const inner = `<span class="grow"><span style="font-size:15px;font-weight:500">${esc(r.l)}</span>
      ${r.sub ? `<span class="meta" style="font-size:12.5px;line-height:1.4">${esc(r.sub)}</span>` : ""}</span>
    ${r.v ? (todo ? `<span class="mini-btn">${esc(r.v)}</span>` : `<span class="you-v" style="color:${tone}">${esc(r.v)}</span>`) : ""}
    ${(href || r.action) && !r.danger && r.action !== "signout" && !todo ? ICON.right(16, "var(--muted)") : ""}`;
  const cls = `you-row ${i ? "" : "first"}`, word = ` data-row="${youWord(r)}"`;
  if (href) {
    const outside = /^https?:/.test(href);
    return `<a class="${cls}"${word} href="${esc(href)}" ${outside ? 'target="_blank" rel="noopener"' : ""}>${inner}</a>`;
  }
  if (r.action) return `<button class="${cls}"${word} data-you="${esc(r.action)}">${inner}</button>`;
  return `<div class="${cls}">${inner}</div>`;
}

// Which row was tapped (Dec 23): one known word per row, never what the row says. The server has the same
// list (PWA_EVENTS in app.py) and drops anything else.
const YOU_WORDS = { times: "run_time", pair: "home_code", signout: "sign_out", delete: "delete", opens: "assistant_opens",
  feedback: "feedback", push: "notifications", headsup: "heads_up", theme: "theme" };
const YOU_GROUP_WORDS = { "Assistants": "assistants", "Goal race": "goal_race", "Crew": "crew", "Your data": "past_runs" };
function youWord(r) {
  const act = r.action || "";
  if (r.word) return r.word;
  return act.startsWith("provider-") ? "connections" : act.startsWith("kind-") ? "push_kind" : YOU_WORDS[act] || YOU_GROUP_WORDS[r.group] || "other";
}
document.addEventListener("click", (e) => {
  const row = e.target.closest && e.target.closest("#screen [data-row]");
  if (row && e.target.closest("a, button")) track("you_row_tapped", { row: row.dataset.row });
}, true);

// Daash Pro on You (Dec 31), as "Membership", since "your plan" is the training plan. On Free: what each has, and the two
// ways to pay. In the trial: the same, and when it ends. On Pro: what it costs, when it renews or ends, and Stripe's own
// page to change it. Nothing where the server has nothing of Pro to say.
const PRO_MANAGE = (p, label, light = false) => p.portal
  ? `<a class="pill ${light ? "tall light" : ""}" href="${esc(p.portal)}" target="_blank" rel="noopener" data-pro-manage>${label}</a>` : "";
// Only what Pro adds: what's the same on both is the line under it.
function proTable(p) {
  const rows = [["Coach messages", `${p.free} a day`, "30 a day"]];
  if (!["suunto", "polar"].includes(p.source)) rows.push(["Goal confidence", "Score and finish time", "In full: why, and what to change"]);
  rows.push(["Progress", "Your last 12 weeks", "Long-range trends, records, recaps and balance"]);
  return `<table class="pro-table"><thead><tr><th scope="col">What you get</th><th scope="col">Free</th><th scope="col">${proBadge()}</th></tr></thead>
    <tbody>${rows.map(([what, free, pro]) => `<tr><th scope="row">${what}</th><td>${esc(free)}</td><td>${esc(pro)}</td></tr>`).join("")}</tbody></table>
    <span class="meta">Sending workouts and changing your plan stay free.</span>`;
}
function proMembership(p) {
  if (!p) return "";
  const head = (title, sub, mark = proBadge()) => `<div class="stack-tight" style="gap:4px"><div class="pro-head"><h2 class="pro-title">${esc(title)}</h2>${mark}</div>${sub ? `<span class="meta">${esc(sub)}</span>` : ""}</div>`;
  const price = PRO_PRICES[p.plan] || "", benefits = proBenefits(p, "you");
  const body = p.status === "free" ? `${head("You're on Free", proLeftSaid(p.left, p.free), "")}${proTable(p)}${proBuy(p, "you")}`
    : p.status === "trial" ? `${head("You're trying Daash Pro", p.trial.ends ? `Everything in Pro is open until ${p.trial.ends}. Then you're on Free, and nothing is charged.` : "", proChip(p))}${proTable(p)}${proBuy(p, "you")}`
    : p.state === "cancelled" || p.state === "ended" ? `${head(p.until ? `Daash Pro until ${p.until}` : "Daash Pro, cancelled", "You won't be charged again.")}${benefits}
      ${p.state === "cancelled" && p.portal ? PRO_MANAGE(p, "Resubscribe") : '<button type="button" class="pill" data-you="pro">Resubscribe</button>'}
      ${proPrices(p) ? `<span class="meta">${proPrices(p)}.</span>` : ""}`
    : p.state === "past_due" ? `${head("You're on Daash Pro", `${price} · still active while we try again`)}
      <div class="card amber pad stack pro-failed" role="status"><span><b>We couldn't take your payment.</b> Update your card to keep Pro.</span>${PRO_MANAGE(p, "Update card", true)}</div>${benefits}`
    : `${head("You're on Daash Pro", [price, p.until && `renews ${p.until}`].filter(Boolean).join(" · "))}${benefits}
      ${PRO_MANAGE(p, "Manage subscription")}<span class="meta">Change your card or cancel.</span>`;
  return `<section class="stack-8" id="membership" data-row="pro"><span class="kicker" style="font-size:11.5px;letter-spacing:0.08em;padding-left:2px">MEMBERSHIP</span>
    <div class="card pad stack pro-card">${body}</div></section>`;
}

// You is short (Dec 23): what people open most is on it, and the longer parts are pages of their own, each with
// a way back: #/you/coach, #/you/training and #/you/settings, all drawn from the same answer.
const youPage = () => {
  const at = location.hash.match(/^#\/you\/(coach|training|settings)\b/);
  return !at || (at[1] === "coach" && !CHAT) ? "" : at[1];
};
const youBack = (title) => `<a class="back" href="#/you">${ICON.left()}You</a><header><h1 class="headline">${title}</h1></header>`;

function youParts(d) {
  const groups = d.groups.map((g) => ({ title: g.title, rows: g.rows.map((r) => ({ ...r, group: g.title })) }));
  const section = (title, rows) => rows.length ? `<section class="stack-8">${title ? `<span class="kicker" style="font-size:11.5px;letter-spacing:0.08em;padding-left:2px">${esc(title.toUpperCase())}</span>` : ""}
      <div class="card" style="overflow:hidden">${rows.join("")}</div></section>` : "";
  const drawn = (rows) => rows.map((r, i) => youRow(r, d, i));
  const rowsOf = (title) => (groups.find((g) => g.title === title) || { rows: [] }).rows;
  return { groups, section, drawn, rowsOf, group: (title) => section(title, drawn(rowsOf(title))),
    pick: (action) => rowsOf("Account").filter((r) => r.action === action) };
}

// You itself: the server's sections, in its order (app_layout.you). What is drawn here is only what the server can't: the
// membership card, the goal confidence score once it is read (its row stands in), and what this device allows.
function youSections(d) {
  const { section, drawn } = youParts(d);
  return (d.sections || []).map((s) => {
    const rows = section(s.title, drawn(s.rows));
    return s.id === "connections" ? watchCard(d) + proNotice("you") + rows
      : s.id === "pro" ? proMembership(d.pro) + proPreviewRow(d.pro)
      : s.id === "goal_confidence" ? confSlot("you", rows)
      : s.id === "notifications" ? pushRow(d)
      : rows;
  }).join("");
}

// Their last activities of every kind, from You.
function showActivities() {
  tabs("you");
  base = "you";
  return show("activities", (d) => {
    $("screen").innerHTML = `<a class="back" href="#/you">${ICON.left()}You</a><header class="stack-tight"><h1 class="headline">Your activities</h1>${credit(d)}</header>${recentView(d, "you")}`;
  }, (e) => failed(e.message, showActivities));
}

function youCoachPage() {
  return `${youBack("What the coach knows")}
    <section class="stack" id="you-knows" style="gap:14px" aria-label="What the coach knows">
      <div class="stack-8" id="you-knows-plan" data-row="coach_plan">${knowsPlanView(null)}</div><div class="stack-8" id="you-knows-told" data-row="coach_notes">${knowsView(null)}</div></section>`;
}

function youTrainingPage(d) {
  const { section, drawn, rowsOf } = youParts(d);
  // Daash only reads the zones and threshold pace, so say where they are changed (Dec 23).
  const read = rowsOf("Training").filter((r) => r.l === "Heart rate zones" || r.l === "Threshold pace");
  const from = (name) => read.some((r) => `${r.v || ""} ${r.sub || ""}`.includes(`From ${name}`));
  const where = from("Intervals.icu") ? "Intervals.icu" : from("Garmin") ? "Garmin Connect" : null;
  return `${youBack("Training settings")}${section("", drawn(rowsOf("Training")))}
    ${where ? `<span class="meta" id="you-training-where" style="font-size:12.5px;line-height:1.4;padding:0 2px">Change your zones and threshold pace in ${where}.</span>` : ""}
    ${ST ? ST.settings() : ""}`;
}

// What's set once, then the account, with Delete account on its own at the very end.
function youSettingsPage(d) {
  const { groups, section, drawn, rowsOf, group, pick } = youParts(d);
  const assistants = [...rowsOf("Assistants")];
  if (assistants.length && onComputer() && d.assistant !== "ChatGPT") {
    assistants.push({ l: "Ask Claude opens in", v: store.get(OPENS) === "web" ? "The browser" : "The Claude app", sub: "Tap to switch", action: "opens" });
  }
  const placed = ["Connections", "Goal race", "Training", "Crew", "Assistants", "Your data", "Account"];
  return [
    youBack("Settings and account"),
    section("Assistants", drawn(assistants)),
    appearanceRow(),
    group("Your data"),
    // A group this page doesn't know yet still shows.
    ...groups.filter((g) => !placed.includes(g.title)).map((g) => group(g.title)),
    // The home-screen app's own code is no use inside it.
    section("Account", drawn(rowsOf("Account").filter((r) => !["feedback", "delete"].includes(r.action) && !(r.action === "pair" && homeScreen())))),
    section("", drawn(pick("delete"))),
  ].join("");
}

function watchCard(d) {
  return `<div class="card pad stack" style="gap:12px"><div style="display:flex;align-items:center;gap:12px">
      <span class="watch-icon" style="width:40px;height:40px;color:var(--ink)">${ICON.watch(20)}</span>
      <span class="grow"><span style="font-size:16px;font-weight:600">${esc(d.watch.name)}</span>
        ${d.watch.synced ? `<span style="display:flex;align-items:center;gap:6px;font-size:13px;color:var(--easy)"><span class="dot bg-easy" style="width:8px;height:8px"></span>${esc(d.watch.synced)}</span>`
          : `<span class="meta">Sync time not available</span>`}</span>
      <button class="pill" id="refresh" data-row="refresh" style="flex-shrink:0;padding:0 14px">Refresh</button></div>
      <span class="meta" style="font-size:13.5px;line-height:1.45;padding-top:10px;border-top:1px solid var(--hairline)">${esc(d.watch.line)}</span></div>`;
}

function youView(d) {
  return `<header style="display:flex;align-items:center;gap:12px"><span class="avatar">${esc(d.initial)}</span>
      <span class="stack-tight" style="gap:2px;min-width:0"><h1 class="headline">${esc(d.name)}</h1>${d.since ? `<span class="meta">${esc(d.since)}</span>` : ""}</span></header>
    ${youSections(d)}
    <p class="small" style="text-align:center">Daash 0.1 · <a href="${esc(d.privacy)}" target="_blank" rel="noopener">Privacy</a><br>${esc(d.independent)}</p>`;
}

function sheet(html, wire) {
  const holder = $("sheet");
  holder.innerHTML = `<div class="scrim" id="scrim"><div class="sheet" role="dialog" aria-modal="true" aria-labelledby="sheet-title">${html}</div></div>`;
  const close = () => { holder.innerHTML = ""; };
  $("scrim").onclick = (e) => { if (e.target.id === "scrim") close(); };
  holder.querySelectorAll("[data-close]").forEach((b) => { b.onclick = close; });
  holder.querySelector(".scrim").onkeydown = (e) => {
    if (e.key === "Escape") return close();
    if (e.key !== "Tab") return;
    // Tab goes round the dialog, not to the page behind it.
    const items = [...holder.querySelectorAll('button:not([disabled]), a[href], input, select, textarea')].filter((x) => !x.closest("[hidden]"));
    if (!items.length) return;
    const first = items[0], last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };
  wire(holder, close);
  // The sheet's own choice of where to start (a name to type) wins over its first button.
  const first = holder.querySelector("button");
  if (first && !holder.contains(document.activeElement)) first.focus();
}

// Back Daash (Dec 7): a beer or a few pounds a month, on Stripe. Always there on You; and a card
// right after a workout reaches the watch, which the server allows only for an account a week old
// or more, and not within 30 days of the last one shown or closed (in a chat or here).
function backOptions(s) {
  return `<div class="stack-8">${s.options.map((o, i) => `<a class="pill tall ${i ? "" : "light"}" href="${esc(o.url)}" target="_blank" rel="noopener" data-back="${esc(o.type)}">${esc(o.label)}</a>`).join("")}</div>`;
}

function wireBack(root, placement) {
  root.querySelectorAll("[data-back]").forEach((a) => {
    a.addEventListener("click", () => track("support_link_clicked", { type: a.dataset.back, placement }));
  });
}

function backSheet(s) {
  track("support_prompt_shown", { placement: "you" });
  sheet(`<div class="stack-tight" style="gap:6px"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">Back Daash 🍺</span>
      <span class="meta" style="line-height:1.45">${esc(s.line)}</span></div>
    ${backOptions(s)}
    <div class="pills"><button class="pill" data-close>Close</button></div>`, (holder) => wireBack(holder, "you"));
}

async function backMoment() {
  if (!token.access || $("sheet").innerHTML || document.getElementById("back-card")) return;
  let s;
  try { s = await api("support", { method: "POST", body: JSON.stringify({ action: "claim" }) }); } catch { return; }
  if (!s || !s.show || document.getElementById("back-card")) return;
  const card = document.createElement("div");
  card.id = "back-card";
  card.className = "back-card";
  card.setAttribute("role", "region");
  card.setAttribute("aria-label", "Back Daash");
  card.innerHTML = `<div class="back-head"><span class="grow"><span class="strong">Back Daash 🍺</span>
      <span class="meta" style="font-size:13.5px;line-height:1.4">${esc(s.line)}</span></span>
      <button type="button" class="back-x" aria-label="Close" data-back-close>${ICON.close ? ICON.close(18) : "×"}</button></div>
    ${backOptions(s)}`;
  document.body.appendChild(card);
  wireBack(card, "watch_send");
  card.querySelector("[data-back-close]").onclick = () => {
    card.remove();
    api("support", { method: "POST", body: JSON.stringify({ action: "dismiss" }) }).catch(() => {});
  };
}

function timesSheet(d) {
  const chosen = new Set(d.times.chosen);
  sheet(`<div class="stack-tight"><span class="strong" id="sheet-title">Usual run time</span>
      <span class="meta">When you usually run. The crew uses it to line runs up.</span></div>
    <div class="times-grid">${d.times.options.map((o) => `<button class="pill" data-code="${o.code}" aria-pressed="${chosen.has(o.code)}">${esc(o.label)}</button>`).join("")}</div>
    <div class="pills"><button class="pill" data-close>Cancel</button><button class="pill light" id="times-save">Save</button></div>`, (holder, close) => {
    holder.querySelectorAll("[data-code]").forEach((b) => {
      b.onclick = () => { b.setAttribute("aria-pressed", String(b.getAttribute("aria-pressed") !== "true")); };
    });
    $("times-save").onclick = async () => {
      const times = [...holder.querySelectorAll('[data-code][aria-pressed="true"]')].map((b) => b.dataset.code);
      try {
        const r = await api("you/times", { method: "POST", body: JSON.stringify({ times }) });
        close(); toast(r.message); cache.drop((k) => k === "you"); route();
      } catch (e) { toast(e.message); }
    };
  });
}

// Stripe takes the payments, so deleting the account doesn't end a subscription: said before it's too late to manage it here.
const proDeleting = (p) => p && p.status === "pro" && !["cancelled", "ended"].includes(p.state)
  ? `<div class="card amber pad stack" id="delete-pro" role="status"><span><b>Cancel Daash Pro first.</b> Deleting your account doesn't stop the payments.</span>${PRO_MANAGE(p, "Manage subscription")}</div>` : "";

// Deleting the account can't be undone, so it takes typing the word, not a tap:
// the button stays off until "delete" is typed, and the server checks the word too.
function deleteSheet() {
  sheet(`<div class="stack-tight"><span class="strong" id="sheet-title">Delete your Daash account?</span>
      <span class="meta" style="line-height:1.5">This disconnects ${esc(SRC())} and deletes your stored session, what Daash keeps for you and your place in your crew. Claude and ChatGPT lose access too. Your ${esc(SRC())} account and the workouts on your ${onGarmin() ? "watch" : "device"} stay as they are. It can't be undone.</span></div>
    ${proDeleting(PRO)}<label class="field-label" for="delete-word">Type <b>delete</b> to confirm</label>
    <input id="delete-word" class="field" autocomplete="off" autocapitalize="off" spellcheck="false">
    <div class="pills"><button class="pill" data-close>Cancel</button><button class="pill red" id="delete-go" disabled>Delete account</button></div>`, (holder, close) => {
    const word = $("delete-word"), go = $("delete-go");
    const said = () => word.value.trim().toLowerCase() === "delete";
    word.oninput = () => { go.disabled = !said(); };
    holder.querySelector("[data-close]").focus();
    go.onclick = async () => {
      if (!said()) return;
      go.disabled = true;
      try {
        await api("you/delete", { method: "POST", body: JSON.stringify({ confirm: word.value.trim().toLowerCase() }) });
        close(); if (ST) ST.reset(); token.clear(); store.drop(PRO_HAD);
        signInView("Your Daash account is deleted.");
      } catch (e) { close(); toast(e.message); }
    };
  });
}

// A provider besides Garmin (Intervals.icu first), behind its flag: its state, what it's
// for, and Connect / Reconnect / Disconnect. Disconnect takes two taps: it deletes the
// stored sign-in and anything Daash kept from that provider. Connect stays off until
// the provider's adapter is in (the server says so in can_connect).
async function providerSheet(name) {
  let c;
  try { c = ((await api("providers")).providers || []).find((p) => p.name === name); }
  catch (e) { return toast(e.message); }
  if (!c) return toast("That connection isn't available.");
  const live = c.state === "live";
  sheet(`<div class="stack-tight"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">${esc(c.label)}</span>
      <span class="meta">${esc(c.via)} · ${esc(c.words)}</span></div>
    <span class="meta" style="line-height:1.5">${esc(c.explainer)}</span>
    ${c.error ? `<span class="meta" style="line-height:1.5;color:var(--red-text)">${esc(c.error)}</span>` : ""}
    ${!live && !c.can_connect ? `<span class="meta" style="line-height:1.5">Connecting ${esc(c.label)} isn't ready yet.</span>` : ""}
    <div class="pills"><button class="pill" data-close>Close</button>
      ${live ? `<button class="pill red" id="provider-off">Disconnect</button>`
        : `<button class="pill light" id="provider-on" ${c.can_connect ? "" : "disabled"}>${c.state === "reconnect" ? "Reconnect" : "Connect"}</button>`}</div>`,
  (holder, close) => {
    const on = $("provider-on");
    if (on) on.onclick = async () => {
      // OAuth: the server hands out the provider's sign-in page, and the provider sends the
      // person back to /app/connect/<name>/callback, which lands on You with a sentence.
      on.disabled = true;
      try { location.assign((await api(`providers/${encodeURIComponent(name)}/authorize`, { method: "POST", body: "{}" })).url); }
      catch (e) { close(); toast(e.message); }
    };
    const off = $("provider-off");
    if (!off) return;
    let asked = false;
    off.onclick = async () => {
      if (!asked) { asked = true; off.textContent = "Disconnect and delete"; return; }
      off.disabled = true;
      try {
        const r = await api(`providers/${encodeURIComponent(name)}/disconnect`, { method: "POST", body: "{}" });
        close(); toast(r.message); cache.drop((k) => k === "you"); showYou();
      } catch (e) { close(); toast(e.message); }
    };
  });
}

// Sign out asks first (Nov 13): one tap on a row was enough to land on the sign-in screen.
// Send feedback (Dec 5): what it's about, a few words, and whether we may write back. The server keeps it,
// emails it to support, and adds the app version and the screen from here: nothing from Garmin goes with it.
// What a thumbs-down can say was wrong (Dec 5): sent as these words, with an optional note.
const REPLY_REASONS = [["wrong", "Wrong"], ["too_generic", "Too generic"], ["too_long", "Too long"], ["didnt_answer", "Didn't answer"]];
// The box under a thumbs-down (Dec 23). It opens where the next message would, so it was used to ask Coach for a change that
// Coach never saw: it says who reads it, and what is typed can go to Coach instead. In Korean on a Korean phone.
const REASON_WORDS = {
  en: { title: "What was wrong with this reply?", chips: {}, note: "A note to Daash, not to Coach", hint: "What was wrong? (optional)",
    skip: "Skip", ask: "Ask Coach this instead", send: "Send feedback", thanks: "Thanks, that helps." },
  ko: { title: "이 답변의 어떤 점이 아쉬웠나요?", chips: { wrong: "틀렸어요", too_generic: "너무 일반적이에요", too_long: "너무 길어요", didnt_answer: "질문에 답하지 않았어요" },
    note: "코치가 아니라 Daash에 전달되는 의견이에요", hint: "무엇이 아쉬웠나요? (선택)", skip: "건너뛰기", ask: "코치에게 요청하기", send: "의견 보내기",
    thanks: "고마워요. 도움이 돼요." },
};
const reasonWords = () => REASON_WORDS[/^ko\b/i.test(navigator.language || "") ? "ko" : "en"];
const FEEDBACK_TYPES = [["app", "App"], ["coach", "Coach"], ["bug", "Bug"], ["idea", "Idea"]];
function feedbackSheet() {
  const screen = screenName();
  sheet(`<div class="stack-tight"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">Send feedback</span>
      <span class="meta" style="line-height:1.5">We read every message. It goes with the app version and the screen you're on, and nothing from ${esc(SRC())}.</span></div>
    <div class="pills" role="group" aria-label="What is it about?">${FEEDBACK_TYPES.map(([v, l]) =>
      `<button type="button" class="pill ${v === "app" ? "red" : ""}" data-fb-type="${v}" aria-pressed="${v === "app"}">${l}</button>`).join("")}</div>
    <label class="field-label" for="fb-text">What's on your mind?</label>
    <textarea id="fb-text" class="field" rows="5" maxlength="2000"></textarea>
    <label class="check" style="display:flex;gap:10px;align-items:center"><input type="checkbox" id="fb-contact"><span>OK to contact me about this</span></label>
    <div class="pills"><button type="button" class="pill" data-close>Cancel</button><button type="button" class="pill red" id="fb-send" disabled>Send</button></div>
    <span class="meta" id="fb-msg" role="status"></span>`, (holder, close) => {
    let type = "app";
    const text = $("fb-text"), send = $("fb-send");
    holder.querySelectorAll("[data-fb-type]").forEach((b) => {
      b.onclick = () => {
        type = b.dataset.fbType;
        holder.querySelectorAll("[data-fb-type]").forEach((x) => { const on = x === b; x.classList.toggle("red", on); x.setAttribute("aria-pressed", String(on)); });
      };
    });
    text.oninput = () => { send.disabled = !text.value.trim(); };
    text.focus();
    send.onclick = async () => {
      send.disabled = true; $("fb-msg").textContent = "";
      try {
        await api("feedback", { method: "POST", body: JSON.stringify({ type, text: text.value.trim(), contact_ok: $("fb-contact").checked,
          screen, app_version: (BUILD || "web").slice(0, 20) }) });
        holder.querySelector(".sheet").innerHTML = `<div class="stack-tight"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">Thank you</span>
          <span class="meta" style="line-height:1.5">We've got it, and we'll read it.</span></div><div class="pills"><button type="button" class="pill red" data-close>Close</button></div>`;
        holder.querySelectorAll("[data-close]").forEach((b) => { b.onclick = close; });
        const done = holder.querySelector("button"); if (done) done.focus();
      } catch (err) {
        if (err instanceof SignedOut) { close(); return route(); }
        send.disabled = false; $("fb-msg").textContent = err.message;
      }
    };
  });
}

// A code to type into the home-screen app (Dec 4): on an iPhone it keeps its own
// sign-in, apart from Safari's, and a link opened from a chat can't reach it.
function pairSheet() {
  sheet(`<div class="stack-tight"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">Sign in the home-screen app</span>
      <span class="meta" style="line-height:1.5">Open Daash from your home screen, tap "Have a code from your browser?" and type this. It works once, for 10 minutes.</span></div>
    <div class="card pad" style="text-align:center"><span id="pair-code" class="strong" style="font-size:30px;letter-spacing:0.12em;font-variant-numeric:tabular-nums">…</span></div>
    <div class="pills"><button type="button" class="pill tall" data-close>Done</button></div>`, (holder, close) => {
    holder.querySelector("[data-close]").focus();
    api("you/pair", { method: "POST", body: "{}" }).then((r) => { $("pair-code").textContent = r.code; },
      (e) => { close(); toast(e.message); });
  });
}
async function signOutSheet() {
  // What isn't with the account yet goes first, if it can; what's left is said.
  if (ST && ST.onlyHere()) await Promise.race([ST.syncNow(), new Promise((ok) => setTimeout(ok, 4000))]);
  const lost = ST ? ST.onlyHere() : "";
  sheet(`<div class="stack-tight"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">Sign out of the Daash app?</span>
      <span class="meta" style="line-height:1.5">Only this device signs out. Your plan, the workouts on your watch, and Daash in Claude and ChatGPT carry on as they are. You can sign back in any time.</span>
      ${lost ? `<span class="strong" id="signout-lost" style="line-height:1.45;margin-top:6px">${esc(lost)}</span>` : ""}</div>
    <div class="pills"><button type="button" class="pill tall" data-close>Stay signed in</button><button type="button" class="pill tall red" id="signout-go">Sign out</button></div>`,
  (holder, close) => {
    holder.querySelector("[data-close]").focus();
    $("signout-go").onclick = () => { close(); signOut(); };
  });
}

async function signOut() {
  leaveAccount();
  signInView("Signed out.");
}

// Everything this browser keeps of the account signed in here.
function leaveAccount() {
  const access = token.access, client = CLIENT_ID;
  if (ST) ST.reset();
  else Object.keys(localStorage).filter((k) => k.startsWith("daash.strength.")).forEach((k) => store.drop(k));
  token.clear();
  store.drop(PRO_HAD);
  store.drop(BUILD_KEY);
  if (access) {
    // Revoked as well as forgotten, so the token can't be used again from anywhere.
    fetch("/revoke", { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ token: access, client_id: client }), keepalive: true }).catch(() => {});
  }
}

// What the coach knows (Dec 5), for the Coach pilot's people: the short lines they agreed to keep,
// from the Coach or from Claude on the connector, each with Edit and Forget, and Add for one typed here
// (Dec 22). The server keeps them. The Coach sends people here by name, so its replies link to it (chatText).
// A line may say what it's about (the native app's kinds, Dec 6): shown as a small muted label.
const KNOWS_EMPTY = "Nothing yet. Add what your plan can't know, or tell the coach and it asks before saving it here. For example:";
// Tapped, each opens the sheet with its words, to change and save: nothing is kept by the tap (Dec 22).
const KNOWS_EXAMPLES = [["days", "I can't run on Fridays"], ["preferences", "I prefer to run in the mornings"], ["travel", "Away next week, treadmill only"]];
const KNOWS_MAX = 12, KNOWS_CHARS = 140; // the server's limits (coach_memory.py)
const KNOWS_HREF = "#/you/coach";
// Goal and tone are no longer offered (Dec 22): the goal is the plan's, and how the coach answers is the same for
// everyone. A line kept under one still shows it.
const KNOWS_OFFERED = ["days", "injury", "preferences", "travel", "note"];
const KNOWS_KINDS = { goal: "Goal", days: "Day limits", injury: "Injuries you mentioned", preferences: "Preferences",
  travel: "Travel", tone: "Tone", note: "Added by you" };
const KNOWS_KICKER = (id, words) => `<span class="kicker" id="${id}" style="font-size:11.5px;letter-spacing:0.08em;padding-left:2px">${words}</span>`;
// What the coach takes from the plan: read only here, changed in Plan. null while it loads.
function knowsPlanView(p) {
  const words = !p ? "Reading your plan." : p.failed ? "Couldn't read your plan just now. Open You again to retry."
    : "No plan yet. Your goal, races and running days come from it once you have one.";
  const body = p && !p.failed && p.rows.length
    ? p.rows.map((r, i) => `<div class="you-row ${i ? "" : "first"}"><span class="grow" style="font-size:15px"><span class="meta" style="display:block;font-size:12.5px">${esc(r.label)}</span>${esc(r.text)}</span></div>`).join("")
    : `<div class="you-row first"><span class="grow meta" style="font-size:14px;line-height:1.45">${words}</span></div>`;
  return `${KNOWS_KICKER("knows-plan-title", "FROM YOUR PLAN")}
    <div class="card" role="group" aria-labelledby="knows-plan-title" style="overflow:hidden">${body}
      <a class="you-row" href="#/plan"><span class="grow" style="font-size:15px;font-weight:500">${p && !p.failed && p.rows.length ? "Change it in Plan" : "Open Plan"}</span>${ICON.right(16, "var(--muted)")}</a></div>`;
}
function knowsView(lines, failed) {
  const body = lines && lines.length
    ? lines.map((l, i) => `<div class="you-row ${i ? "" : "first"}"><span class="grow" style="font-size:15px">${KNOWS_KINDS[l.kind]
        ? `<span class="meta" style="display:block;font-size:12.5px">${esc(KNOWS_KINDS[l.kind])}</span>` : ""}${esc(l.text)}
        ${l.updated_at ? `<span class="meta" style="display:block;font-size:12.5px">Saved ${esc(savedOn(l.updated_at))}${l.check ? ". Still the case?" : ""}</span>` : ""}
        ${l.check ? `<button type="button" class="mini-btn" data-keep="${esc(String(l.id))}" style="margin-top:6px;width:fit-content" aria-label="Yes, keep ${esc(l.text)}">Yes, keep it</button>` : ""}</span>
        <button type="button" class="mini-btn" data-edit="${esc(String(l.id))}" aria-label="Edit ${esc(l.text)}">Edit</button>
        <button type="button" class="mini-btn" data-forget="${esc(String(l.id))}" aria-label="Forget ${esc(l.text)}">Forget</button></div>`).join("")
    : `<div class="you-row first"><span class="grow meta" style="font-size:14px;line-height:1.45">${esc(lines ? KNOWS_EMPTY
        : failed ? "Couldn't load this just now. Open You again to retry." : "Loading what the coach knows.")}</span></div>`;
  const full = !!lines && lines.length >= KNOWS_MAX;
  const empty = !!lines && !lines.length;
  return `${KNOWS_KICKER("knows-told-title", "WHAT YOU'VE TOLD THE COACH")}
    <div class="card" role="group" aria-labelledby="knows-told-title" style="overflow:hidden">${body}</div>
    ${empty ? `<div class="knows-kinds">${KNOWS_EXAMPLES.map(([, words], i) => `<button type="button" class="pill" data-example="${i}">${esc(words)}</button>`).join("")}</div>` : ""}
    ${lines && !full ? `<button type="button" class="pill" data-knows-add style="align-self:flex-start">Add something to remember</button>` : ""}
    ${full ? `<span class="meta" style="font-size:12.5px;padding-left:2px">That's ${KNOWS_MAX} lines, the most kept. Forget one to add another.</span>` : ""}
    ${lines && lines.length ? `<span class="meta" style="font-size:12.5px;padding-left:2px">The coach reads these before every answer, ahead of Garmin's estimates.</span>` : ""}`;
}
// "8 Dec", with the year when it isn't this one.
function savedOn(seconds) {
  const d = new Date(seconds * 1000);
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", ...(d.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }) });
}
async function loadKnowsPlan() {
  const holder = document.getElementById("you-knows-plan");
  if (!holder) return;
  try { const p = await api("chat/memory/plan"); holder.innerHTML = knowsPlanView({ rows: p.rows || [], failed: !!p.failed }); }
  catch { holder.innerHTML = knowsPlanView({ rows: [], failed: true }); }
}
async function loadKnows() {
  const holder = document.getElementById("you-knows-told");
  if (!holder) return;
  loadKnowsPlan();
  const draw = (lines, failed) => {
    holder.innerHTML = knowsView(lines, failed);
    holder.querySelectorAll("[data-edit]").forEach((b) => {
      b.onclick = () => knowsSheet(lines.find((l) => String(l.id) === b.dataset.edit), draw);
    });
    const add = holder.querySelector("[data-knows-add]");
    if (add) add.onclick = () => knowsSheet(null, draw);
    holder.querySelectorAll("[data-example]").forEach((b) => {
      b.onclick = () => { const [kind, text] = KNOWS_EXAMPLES[+b.dataset.example]; knowsSheet(null, draw, { kind, text }); };
    });
    // The same words saved again: its date is today's, so it isn't asked about for another four weeks.
    holder.querySelectorAll("[data-keep]").forEach((b) => {
      b.onclick = async () => {
        b.disabled = true;
        const line = lines.find((l) => String(l.id) === b.dataset.keep);
        try { draw((await api(`chat/memory/${line.id}`, { method: "POST", body: JSON.stringify({ text: line.text }) })).lines); toast("Kept."); }
        catch (e) { b.disabled = false; toast(e.message); }
      };
    });
    holder.querySelectorAll("[data-forget]").forEach((b) => {
      b.onclick = async () => {
        b.disabled = true;
        try { draw((await api(`chat/memory/${b.dataset.forget}`, { method: "DELETE" })).lines); }
        catch (e) { b.disabled = false; toast(e.message); }
      };
    });
  };
  try { draw((await api("chat/memory")).lines); } catch { draw(null, true); }
}

// One line, typed by the runner: a new one, or the words (and what it's about) of one that's kept. Saved
// straight away, no card: it's theirs. The server's words say why one isn't kept.
function knowsSheet(line, draw, start = {}) {
  let kind = line ? (KNOWS_OFFERED.includes(line.kind) ? line.kind : null) : start.kind || "note";
  sheet(`<div class="stack-tight"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">${line ? "Edit what the coach knows" : "Add something to remember"}</span>
      <span class="meta" style="line-height:1.5">One short line. The coach reads it before every answer.</span></div>
    <div class="knows-kinds" role="group" aria-label="What is it about?">${KNOWS_OFFERED.map((v) => [v, KNOWS_KINDS[v]]).map(([v, l]) =>
      `<button type="button" class="pill ${v === kind ? "red" : ""}" data-knows-kind="${v}" aria-pressed="${v === kind}">${l}</button>`).join("")}</div>
    <label class="field-label" for="knows-text">In your words</label>
    <textarea id="knows-text" class="field knows-text" rows="3" maxlength="${KNOWS_CHARS}">${esc(line ? line.text : start.text || "")}</textarea>
    <div class="pills"><button type="button" class="pill" data-close>Cancel</button><button type="button" class="pill red" id="knows-save">Save</button></div>
    <span class="meta" id="knows-msg" role="status"></span>`, (holder, close) => {
    const text = $("knows-text"), save = $("knows-save");
    const ready = () => { save.disabled = !text.value.trim(); };
    holder.querySelectorAll("[data-knows-kind]").forEach((b) => {
      b.onclick = () => {
        kind = b.dataset.knowsKind;
        holder.querySelectorAll("[data-knows-kind]").forEach((x) => { const on = x === b; x.classList.toggle("red", on); x.setAttribute("aria-pressed", String(on)); });
      };
    });
    text.oninput = () => { ready(); $("knows-msg").textContent = ""; };
    ready();
    text.focus();
    text.setSelectionRange(text.value.length, text.value.length);
    save.onclick = async () => {
      save.disabled = true;
      try {
        const kept = await api(line ? `chat/memory/${line.id}` : "chat/memory/add",
          { method: "POST", body: JSON.stringify({ text: text.value.trim(), ...(kind ? { kind } : {}) }), read: true });
        close();
        draw(kept.lines);
        toast("Saved. The coach reads it from now on.");
      } catch (err) {
        if (err instanceof SignedOut) { close(); return route(); }
        ready();
        $("knows-msg").textContent = err.message;
      }
    };
  });
}

async function showYou() {
  tabs("you");
  base = "you";
  // Back from connecting a provider: its sentence, once.
  const asked = new URLSearchParams(location.hash.split("?")[1] || ""), said = asked.get("said");
  if (said) { history.replaceState(null, "", "#/you"); toast(said); }
  // Links from before the coach's notes had a page (Dec 22).
  if (asked.get("at") === "knows") history.replaceState(null, "", KNOWS_HREF);
  const draw = (d) => {
    const page = youPage();
    if (!page) setTimeout(confFill, 0);
    $("screen").innerHTML = page === "coach" ? youCoachPage() : page === "training" ? youTrainingPage(d) : page === "settings" ? youSettingsPage(d) : youView(d);
    if (!page) proNoticeWire();
    if (!page && d.pro && ["free", "trial"].includes(d.pro.status)) {
      proWire($("screen"));
      whenSeen(document.querySelector("#membership .pro-card"), () => {
        if (!proSeenOnYou) track("pro_paywall_viewed", { feature: "you" });
        proSeenOnYou = true;
      });
    }
    if (!page) $("refresh").onclick = () => { cache.drop((k) => k === "you"); toast(`Checked ${SRC()} again.`); showYou(); };
    $("screen").querySelectorAll("[data-you]").forEach((b) => {
      b.onclick = () => {
          if (b.dataset.you === "opens") {
            store.set(OPENS, store.get(OPENS) === "web" ? "app" : "web");
            toast(store.get(OPENS) === "web" ? "Ask Claude opens in the browser." : "Ask Claude opens the Claude app, or the browser without it.");
            return showYou();
          }
          if (b.dataset.you === "feedback") return feedbackSheet();
          if (b.dataset.you === "back") return backSheet(d.support);
          if (b.dataset.you === "pro") return proSheet(d.pro, "you");
          if (b.dataset.you.startsWith("preview-")) return proPreview(b.dataset.you.slice("preview-".length));
          if (b.dataset.you === "pair") return pairSheet();
          if (b.dataset.you === "push") {
            if (PWA && !pushIsOn()) return pushAsk("you");
            return (pushIsOn() ? turnOffPush() : turnOnPush("you")).then(() => { cache.drop((k) => k === "you"); showYou(); });
          }
          if (b.dataset.you === "headsup") return headsUpSheet(d);
          if (b.dataset.you.startsWith("kind-")) return switchKind(b.dataset.you.slice(5)).then(() => { cache.drop((k) => k === "you"); showYou(); });
          if (b.dataset.you === "theme") return themeSheet();
          if (b.dataset.you.startsWith("provider-")) return providerSheet(b.dataset.you.slice("provider-".length));
          return b.dataset.you === "times" ? timesSheet(d) : b.dataset.you === "delete" ? deleteSheet() : signOutSheet();
        };
    });
    if (page === "coach") loadKnows();
  };
  // One of You's own pages, opened from it: the answer is already here, and it isn't another view of You.
  const hit = youPage() && !calm && cache.get("you");
  if (hit) { showing += 1; return draw(hit); }
  return show("you", draw, (e) => failed(e.message, showYou));
}

async function signInPost(path, body, bearer) {
  const res = await fetch(API + "sign-in/" + path, { method: "POST",
    headers: { "Content-Type": "application/json", ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}) }, body: JSON.stringify(body) });
  const out = await res.json().catch(() => ({ error: "Daash didn't answer. Try again in a moment." }));
  if (!res.ok || out.error) {
    const err = new Error(out.error || "Something went wrong.");
    // A spent or expired link (BAR-69: a welcome email's; now a chat's and the weekly email's too) can be
    // swapped for a fresh one by email.
    err.fresh = out.fresh === true;
    err.out = out;
    throw err;
  }
  return out;
}

// -- Home screen and notifications (Nov 10) -----------------------------------
// The step 2 test: after a second day with the app, a card asks to put it on
// the home screen; opened from there, a card offers a session heads-up and a
// run's verdict once it syncs. "Not now" quiets either for two weeks.
const DAYS_SEEN = "daash.days";
const HOME_LATER = "daash.home.later";
const PUSH_LATER = "daash.push.later";
// Set once a plan, a session or a run has been seen, or a workout sent: on a first open, the install
// sheet waits for it (Dec 21).
const LOOKED = "daash.looked";
// Added to the home screen from this browser: it isn't asked again here.
const INSTALLED = "daash.installed";
// The hint that a session can be moved or made easier, until it's used or dismissed (Nov 11).
const EDIT_HINT = "daash.edit.hint";
const PUSH_ON = "daash.push.on";
const QUIET_DAYS = 14;
// How many times the app has been opened in this browser, and on which open
// the home-screen prompt was shown (Nov 15: from the second open, on that one
// open only, rather than on every visit until dismissed).
const OPEN_COUNT = "daash.open.count";
const HOME_OPEN = "daash.home.open";
const openNo = (() => {
  const n = (Number(store.get(OPEN_COUNT)) || 0) + 1;
  store.set(OPEN_COUNT, String(n));
  return n;
})();
let installEvent = null;
// Chrome on Android says it can install the app some time after the page has
// drawn: the prompt card, already showing the menu steps, swaps to the button.
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  installEvent = e;
  const card = document.getElementById("nudge");
  if (card) { card.outerHTML = nudge(); wireNudge(document); }
});

function daysSeen() {
  let days = [];
  try { days = JSON.parse(store.get(DAYS_SEEN) || "[]"); } catch { days = []; }
  const today = isoToday();
  if (!days.includes(today)) { days = [...days, today].slice(-30); store.set(DAYS_SEEN, JSON.stringify(days)); }
  return days.length;
}
const quiet = (key) => { const t = Number(store.get(key) || 0); return t && Date.now() - t < QUIET_DAYS * 86400000; };
const iphone = () => phoneKind() === "ios";
// Which phone, by its own words: iPadOS says it's a Mac, but with touch.
// Anything else (a computer, a narrow window on one) gets no home-screen prompt.
function phoneKind() {
  const ua = navigator.userAgent;
  if (/iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return "ios";
  if (/Android/.test(ua)) return "android";
  return null;
}

// How to add the app on this phone and browser (Nov 11). Apps that open links
// inside themselves (Instagram, Facebook, Google) can't add to the home screen.
function homeSteps() {
  const ua = navigator.userAgent, kind = phoneKind();
  const share = `${ICON.share()} Share`;
  if (/FBAN|FBAV|Instagram|Line\/|GSA\/|; wv\)/.test(ua)) {
    return kind === "ios" ? "Open this page in Safari first, then tap Share and <b>Add to Home Screen</b>."
      : "Open this page in Chrome first, then tap <b>⋮</b> and <b>Add to home screen</b>.";
  }
  if (kind === "ios") {
    if (/CriOS/.test(ua)) return `Tap ${share} in the address bar, then <b>Add to Home Screen</b>.`;
    if (/FxiOS|EdgiOS|OPiOS/.test(ua)) return `Open this page in Safari, tap ${share}, then <b>Add to Home Screen</b>.`;
    return `Tap ${share} at the bottom of Safari, then <b>Add to Home Screen</b>. Don't see it? Open this page in Safari first.`;
  }
  if (/SamsungBrowser/.test(ua)) return "Tap <b>☰</b> at the bottom, then <b>Add page to</b> and <b>Home screen</b>.";
  if (/Firefox/.test(ua)) return "Tap <b>⋮</b>, then <b>Install</b>.";
  return "Tap <b>⋮</b> at the top right, then <b>Add to home screen</b>.";
}
const canPush = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const pushIsOn = () => store.get(PUSH_ON) === "1" && canPush() && Notification.permission === "granted";

// Counted once a day per card, not every time Today redraws.
function shownOnce(name) {
  const key = `daash.${name}.shown`;
  if (store.get(key) === isoToday()) return;
  store.set(key, isoToday());
  track(name);
}

function nudge() {
  if (PWA) return remindRow();
  const days = daysSeen();
  // Phones only: never on a computer, however narrow its window.
  if (desktop() || !phoneKind()) return "";
  if (!homeScreen()) {
    // From the second open (Nov 15), and once: on that open's screens alone.
    // Someone who used the app on two days before this counted opens has had
    // their first already.
    if ((openNo < 2 && days < 2) || quiet(HOME_LATER) || store.get(INSTALLED)) return "";
    const at = Number(store.get(HOME_OPEN)) || 0;
    if (at && at !== openNo) return "";
    if (!at) store.set(HOME_OPEN, String(openNo));
    shownOnce("home_prompt_shown");
    const how = installEvent ? "" : `<span class="meta" style="font-size:13.5px;line-height:1.45">${homeSteps()}</span>`;
    return `<div class="card pad stack" id="nudge" style="gap:12px"><span class="stack-tight" style="gap:4px">
        <span class="strong">Put Daash on your home screen</span>
        <span class="meta" style="font-size:13.5px;line-height:1.45">Your plan in one tap. From there, Daash can tell you the evening before what's on, and how your run went once your watch syncs.</span>${how}</span>
      <div class="pills"><button class="pill" data-nudge="home-later">Not now</button>
        ${installEvent ? `<button class="pill light" data-nudge="install">Add to home screen</button>` : ""}</div></div>`;
  }
  if (!canPush() || Notification.permission === "denied" || pushIsOn() || quiet(PUSH_LATER)) return "";
  shownOnce("push_prompt_shown");
  return `<div class="card pad stack" id="nudge" style="gap:12px"><span class="stack-tight" style="gap:4px">
      <span class="strong">A heads-up before each session</span>
      <span class="meta" style="font-size:13.5px;line-height:1.45">Tomorrow's session at 8pm the evening before, and how your run went once your watch syncs. Change the time or turn them off in You.</span></span>
    <div class="pills"><button class="pill" data-nudge="push-later">Not now</button><button class="pill light" data-nudge="push">Turn on</button></div></div>`;
}

function wireNudge(root) {
  root.querySelectorAll("[data-nudge]").forEach((b) => {
    b.onclick = async () => {
      const what = b.dataset.nudge;
      if (what === "home-later" || what === "push-later") {
        store.set(what === "home-later" ? HOME_LATER : PUSH_LATER, String(Date.now()));
        track(what === "home-later" ? "home_prompt_dismissed" : "push_prompt_dismissed");
      } else if (what === "install" && installEvent) {
        track("home_prompt_tapped");
        installEvent.prompt();
        const choice = await installEvent.userChoice.catch(() => null);
        installEvent = null;
        if (choice && choice.outcome === "accepted") store.set(INSTALLED, "1");
        else store.set(HOME_LATER, String(Date.now()));
      } else if (what === "push") {
        b.disabled = true;
        await turnOnPush("today");
      }
      const card = $("nudge");
      if (card) card.outerHTML = nudge();
      wireNudge(root);
    };
  });
}

function keyBytes(key) {
  const raw = atob(key.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - key.length % 4) % 4));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

async function turnOnPush(where) {
  try {
    const answer = await Notification.requestPermission();
    if (PWA) track("push_permission_result", { result: answer, trigger: ["installed", "remind_me", "you"].includes(where) ? where : "you" });
    if (answer !== "granted") {
      track("push_denied", { where });
      if (answer === "denied") toast("Notifications are blocked for Daash. Allow them in your phone's settings.");
      else store.set(PUSH_LATER, String(Date.now()));
      return;
    }
    const reg = await navigator.serviceWorker.ready;
    const { key } = await api("push");
    const sub = (await reg.pushManager.getSubscription())
      || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) });
    let tz = null;
    try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone; } catch { tz = null; }
    const said = await api("push", { method: "POST", body: JSON.stringify({ subscription: sub.toJSON(), tz }) });
    store.set(PUSH_ON, "1");
    document.querySelector(".remind-row")?.remove();
    if (PWA) { try { pushInfo = await api("push", { ahead: true }); } catch { /* the switches show on the next open */ } }
    toast(said.message || "Notifications on. You'll hear about each session at 8pm the evening before. Change it in You.");
  } catch (e) {
    if (e instanceof SignedOut) return route();
    toast(e.message || "Notifications couldn't be turned on.");
  }
}

async function turnOffPush() {
  try {
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription();
    if (sub) {
      await api("push", { method: "POST", body: JSON.stringify({ off: true, endpoint: sub.endpoint }) });
      await sub.unsubscribe();
    }
    store.drop(PUSH_ON);
    toast("Notifications off.");
  } catch (e) {
    if (e instanceof SignedOut) return route();
    toast(e.message || "Notifications couldn't be turned off.");
  }
}

// When the heads-up about a session goes (Nov 11). The evening before is the default.
const HEADS_UP_ALL = [["evening", "Evening before", "8pm the night before"], ["6", "6am", "That morning"],
  ["7", "7am", "That morning"], ["8", "8am", "That morning"]];

// In You: the switch, on a phone that can have notifications at all, and when they go.
// Appearance (Nov 14): match the phone, or always light or dark, on this device.
const THEME = "daash-theme";
const THEMES = [["system", "Match phone", "Follows your phone's light or dark setting"], ["light", "Light", "Always light"], ["dark", "Dark", "Always dark"]];
const themeNow = () => { const t = store.get(THEME); return t === "light" || t === "dark" ? t : "system"; };

function applyTheme(choice) {
  const root = document.documentElement;
  if (choice === "light" || choice === "dark") { store.set(THEME, choice); root.dataset.theme = choice; }
  else { store.drop(THEME); delete root.dataset.theme; }
  // The bar colour above the app follows what's drawn.
  document.querySelectorAll('meta[name="theme-color"]').forEach((m) => {
    const forLight = (m.getAttribute("media") || "").includes("light");
    m.content = choice === "light" ? "#F5F4F0" : choice === "dark" ? "#161614" : forLight ? "#F5F4F0" : "#161614";
  });
}

function appearanceRow() {
  const now = THEMES.find(([code]) => code === themeNow());
  return `<section class="stack-8"><span class="kicker" style="font-size:11.5px;letter-spacing:0.08em;padding-left:2px">APPEARANCE</span>
    <div class="card" style="overflow:hidden">${youRow({ l: "Theme", v: now[1], sub: "Tap to change", action: "theme" }, {}, 0)}</div></section>`;
}

function themeSheet() {
  const chosen = themeNow();
  sheet(`<div class="stack-tight"><span class="strong" id="sheet-title">Theme</span>
      <span class="meta">For the Daash app on this device.</span></div>
    <div class="stack-8">${THEMES.map(([code, label, sub]) => `<button class="pill" data-theme-pick="${code}" aria-pressed="${code === chosen}" style="flex-direction:column;align-items:flex-start;gap:2px;height:auto;padding:10px 14px;border-radius:12px"><span>${esc(label)}</span><span style="font-size:12px;opacity:0.72">${esc(sub)}</span></button>`).join("")}</div>
    <div class="pills"><button class="pill" data-close>Done</button></div>`, (holder, close) => {
    holder.querySelector('[aria-pressed="true"]')?.focus();
    holder.querySelectorAll("[data-theme-pick]").forEach((b) => {
      b.onclick = () => { applyTheme(b.dataset.themePick); close(); showYou(); };
    });
  });
}

function pushRow(d = {}) {
  // Shown to everyone (Nov 11). iPhone only allows notifications from the
  // home-screen app, so in Safari the row says how to get there.
  const iosBrowser = phoneKind() === "ios" && !homeScreen();
  const blocked = canPush() && Notification.permission === "denied";
  const on = !iosBrowser && pushIsOn();
  const r = iosBrowser ? { l: "Notifications", v: "Home screen first",
      sub: "On iPhone they work once Daash is on your home screen: in Safari, tap Share, then Add to Home Screen." }
    : !canPush() ? { l: "Notifications", v: "Not here", sub: "This browser can't show notifications. Try Chrome, Safari or the home-screen app." }
    : blocked ? { l: "Notifications", v: "Blocked", sub: "Allow them for Daash in your browser or phone settings." }
    : { l: "Notifications", v: on ? "On" : "Off", sub: "Session heads-up and run verdicts. Tap to switch", action: "push" };
  const when = HEADS_UP_ALL.find(([code]) => code === (d.heads_up || (PWA ? "7" : "evening")));
  const time = on && !blocked && !iosBrowser ? youRow({ l: "Session heads-up", v: when[1], sub: "When you hear about a planned session", action: "headsup" }, {}, 1) : "";
  return `<section class="stack-8"><span class="kicker" style="font-size:11.5px;letter-spacing:0.08em;padding-left:2px">NOTIFICATIONS</span>
    <div class="card" style="overflow:hidden">${youRow({ ...r, tone: on ? "ok" : undefined }, {}, 0)}${time}${kindRows(on && !blocked && !iosBrowser)}</div></section>`;
}

function headsUpSheet(d) {
  const chosen = d.heads_up || (PWA ? "7" : "evening");
  const HEADS_UP = PWA ? HEADS_UP_ALL.filter(([code]) => code !== "6" || chosen === "6") : HEADS_UP_ALL;
  sheet(`<div class="stack-tight"><span class="strong" id="sheet-title">Session heads-up</span>
      <span class="meta">When you hear what's planned. Out the door early? The evening before gives you time to get kit ready.</span></div>
    <div class="times-grid">${HEADS_UP.map(([code, label, sub]) => `<button class="pill" data-when="${code}" aria-pressed="${code === chosen}" style="flex-direction:column;gap:2px;height:auto;padding:10px 12px"><span>${esc(label)}</span><span style="font-size:12px;opacity:0.72">${esc(sub)}</span></button>`).join("")}</div>
    <div class="pills"><button class="pill" data-close>Cancel</button></div>`, (holder, close) => {
    holder.querySelectorAll("[data-when]").forEach((b) => {
      b.onclick = async () => {
        try {
          const r = await api("push", { method: "POST", body: JSON.stringify({ heads_up: b.dataset.when }) });
          close(); toast(r.message); cache.drop((k) => k === "you"); showYou();
        } catch (e) { if (e instanceof SignedOut) return route(); toast(e.message); }
      };
    });
  });
}

// Opened from the home screen: on iPhone that keeps its own storage, so
// someone signed in in Safari is asked again (Nov 4: two sign-ins a minute apart).
function homeScreen() {
  return window.navigator.standalone === true
    || !!(window.matchMedia && window.matchMedia("(display-mode: standalone)").matches);
}

// -- pwa-v2 (Nov 26, PostHog flag): install at a moment that means something, ---
// notifications asked for in our own words first, three kinds switched in You.
// Never on a first open, never in the home-screen app, 14 days' quiet after Not now.
const PWA_ON = "daash.pwa";            // the flag as last heard, so a second open knows at once
const PWA_LATER = "daash.pwa.later";
const PLAN_VIEWS = "daash.plan.views";
const STANDALONE_SEEN = "daash.pwa.standalone";
const SENT_TOOLS = ["create_workout", "schedule_workout", "create_plan"];
let PWA = store.get(PWA_ON) === "1";
let pushInfo = null;
let pwaOpened = false;
// Whether the flag is known for this open yet: a first open hears it from GET push, after the first screen.
let pwaKnown = null;
const pwaHeard = new Promise((resolve) => { pwaKnown = resolve; });
// The install sheet is shown at most once an open, whichever moment comes first.
let installAsked = false;
let usefulSeen = false;
let openTool = null;
const platformNow = () => phoneKind() || "desktop";

// Where this open came from: the home-screen app, a chat answer, a notification, an email, or the web.
function openSource() {
  if (new URLSearchParams(location.search).get("source") === "pwa") return "pwa";
  const f = openedFrom || "";
  if (/^push/.test(f)) return "push";
  if (["chat", "card", "ai_mention", "chat_offer", "first_push", "reminder", "app_line"].includes(f)) return "chat";
  if (["weekly_email", "welcome_email", "fresh_email"].includes(f)) return "email";
  return homeScreen() ? "pwa" : "web";
}

// Once per open, after sign-in: app_opened for everyone; the rest only with the flag.
async function pwaOpen() {
  if (pwaOpened || !token.access) return;
  pwaOpened = true;
  const tool = location.hash.match(/[?&]tool=([a-z_]{1,32})/);
  if (tool) {
    openTool = tool[1];
    history.replaceState(null, "", location.pathname + location.search + location.hash.replace(/[?&]tool=[a-z_]+/, "").replace(/^([^?&]*)&/, "$1?"));
  }
  const source = openSource();
  track("app_opened", { source, standalone: homeScreen(), ...(openTool ? { tool: openTool } : {}),
    ...(openedAi ? { ai_client: openedAi } : {}), ...visitSaid() });
  forgetVisit();
  // Opened from the chat's answer that put a workout on the watch: the moment to say how to back Daash.
  if (openTool && SENT_TOOLS.includes(openTool)) setTimeout(backMoment, 3200);
  // Asked ahead, so the screen's own request keeps where the open came from.
  try { pushInfo = await api("push", { ahead: true }); } catch { pushInfo = null; }
  PWA = !!(pushInfo && pushInfo.pwa);
  if (PWA) store.set(PWA_ON, "1"); else store.drop(PWA_ON);
  pwaKnown();
  if (pushInfo && pushInfo.installed) {
    installAsked = true;  // they have it: nothing to ask
    if (openAppMissed || (openedFrom && source !== "push")) homeHint();
  }
  if (!PWA) return;
  document.getElementById("nudge")?.remove();
  if (source === "push") {
    const type = (openedFrom || "").replace(/^push_/, "");
    track("push_clicked", { type });
    landingNote(type);
  }
  if (homeScreen() && !store.get(STANDALONE_SEEN)) {
    store.set(STANDALONE_SEEN, "1");
    // iPhone says nothing when Daash is added: its first open from the home screen is the install.
    if (!store.get(INSTALLED)) track("pwa_installed", { platform: platformNow(), via: "first_standalone_open" });
    store.set(INSTALLED, "1");
    return setTimeout(() => pushAsk("installed"), 1200);
  }
  if (openTool && SENT_TOOLS.includes(openTool)) setTimeout(() => installMoment("watch_send"), 1500);
}

// Dec 28: a link from a chat or an email opens in the browser, even for someone who uses the
// home-screen app; on an iPhone the two share no sign-in. The server knows they have it (GET push).
// Above the screen they opened, which it never holds up, and gone for good once closed.
// Jan 1: on Android a tap can open the app itself, by way of /open-app (see open.html), from Chrome 159.
// An app that opens its links in a Chrome tab, as Claude does, can't be made to open ours instead.
const HOME_HINT = "daash.home_hint";
const OPEN_APP_LATER = "daash.open_app.later";
const OPEN_APP_FROM = 159;
// Set by /open-app, and still there only when the browser opened the app's page after all.
const openAppMissed = (() => {
  try {
    const tried = sessionStorage.getItem("daash.open_app.tried") === "1";
    sessionStorage.removeItem("daash.open_app.tried");
    return tried;
  } catch { return false; }
})();
const canOpenApp = () => !openAppMissed && phoneKind() === "android"
  && Number((navigator.userAgent.match(/Chrome\/(\d+)/) || [])[1]) >= OPEN_APP_FROM;
function homeHint() {
  const tap = canOpenApp();
  const closed = tap ? quiet(OPEN_APP_LATER) : !openAppMissed && store.get(HOME_HINT);
  if (homeScreen() || !phoneKind() || closed || document.getElementById("home-hint") || !token.access) return;
  // Android's home-screen app shares the browser's sign-in, so it needs no pairing code.
  const said = tap ? "You have the Daash app on this phone."
    : phoneKind() === "android" ? "Use Daash on your home screen? Open the Daash icon there."
    : "Use Daash on your home screen? Open the Daash icon there. If it asks you to sign in, get a pairing code here under You → Account → Home screen app.";
  // On Coach the hint takes its room from the messages: the newest stays in view.
  const near = document.body.dataset.screen === "chat" && $("chat-log") && chatNear();
  $("screen").insertAdjacentHTML("beforebegin", `<aside class="card pad home-hint" id="home-hint">
    <span class="meta">${said}</span>
    ${tap ? `<a class="pill light" id="open-app" href="/open-app">Open in app</a>` : ""}
    <button type="button" class="link-plain">${tap ? "Not now" : "Got it"}</button></aside>`);
  if (near) scrollChat(true);
  if (tap) {
    track("open_in_app_shown");
    // The screen they're on by now, not the one the link opened.
    $("open-app").onclick = (e) => { e.currentTarget.href = `/open-app${location.hash}`; track("open_in_app_tapped"); };
  } else if (openAppMissed) track("open_in_app_missed");
  document.querySelector("#home-hint button").onclick = () => {
    store.set(tap ? OPEN_APP_LATER : HOME_HINT, tap ? String(Date.now()) : "1");
    document.getElementById("home-hint").remove();
  };
}

// A meaningful moment: the plan seen a second time, a workout just sent to the watch, a session moved,
// or (opened from the website) the first plan, session or run seen.
// Dec 21: most people open the app once, so a first open may show it too, but only once something
// useful has been seen (LOOKED) or a workout sent; never on a bare first screen.
function installMoment(trigger) {
  if (!PWA || homeScreen() || store.get(INSTALLED) || quiet(PWA_LATER) || installAsked || $("sheet").innerHTML) return;
  if (openNo < 2 && !store.get(LOOKED) && !["watch_send", "edit"].includes(trigger)) return;
  const kind = phoneKind();
  if (!kind && !installEvent) return; // a computer only when Chrome offers to install
  installAsked = true;
  track("pwa_install_prompt_shown", { platform: platformNow(), trigger });
  if (kind === "ios") return iosInstallSheet();
  const steps = installEvent ? "" : `<span class="meta" style="font-size:13.5px;line-height:1.45">${homeSteps()}</span>`;
  sheet(`<div class="stack-tight" style="gap:6px"><span class="strong" id="sheet-title">Put Daash on your ${kind ? "home screen" : "computer"}</span>
      <span class="meta" style="line-height:1.45">Your plan in one tap, without opening a chat. Then Daash can tell you what's on each morning.</span>${steps}</div>
    <div class="pills"><button class="pill" data-pwa="later">Not now</button>${installEvent ? `<button class="pill light" data-pwa="install">Install</button>` : `<button class="pill light" data-pwa="ok">Got it</button>`}</div>`,
  (holder, close) => wireInstall(holder, close));
}

// iPhone has no install button for a web app: the two taps, drawn.
function iosInstallSheet(why) {
  const share = `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12"/><path d="M8 7l4-4 4 4"/><path d="M5 11v8a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-8"/></svg>`;
  const add = `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="4"/><path d="M12 8v8M8 12h8"/></svg>`;
  const safari = !/CriOS|FxiOS|EdgiOS|OPiOS|FBAN|FBAV|Instagram|GSA\//.test(navigator.userAgent);
  sheet(`<div class="stack-tight" style="gap:6px"><span class="strong" id="sheet-title">Add Daash to your home screen</span>
      <span class="meta" style="line-height:1.45">${why ? esc(why) + " " : ""}One tap to your plan, and on iPhone it's what lets Daash send you notifications.</span></div>
    ${safari ? "" : `<div class="card pad meta" style="font-size:13.5px">Open this page in Safari first: other browsers on iPhone can't add it.</div>`}
    <ol class="ios-steps">
      <li><span class="ios-ico">${share}</span><span>Tap <b>Share</b> in Safari's bar at the bottom.</span></li>
      <li><span class="ios-ico">${add}</span><span>Scroll down, tap <b>Add to Home Screen</b>, then <b>Add</b>.</span></li>
    </ol>
    <div class="ios-bar" aria-hidden="true"><span></span><span class="ios-share">${share}</span><span></span><i class="ios-arrow"></i></div>
    <div class="pills"><button class="pill" data-pwa="later">Not now</button><button class="pill light" data-pwa="ok">Got it</button></div>`,
  (holder, close) => wireInstall(holder, close));
}

function wireInstall(holder, close) {
  holder.querySelectorAll("[data-pwa]").forEach((b) => {
    b.onclick = async () => {
      const what = b.dataset.pwa;
      if (what === "later") {
        store.set(PWA_LATER, String(Date.now()));
        track("pwa_install_prompt_result", { result: "dismissed", platform: platformNow() });
      } else if (what === "ok") {
        // iPhone: whether they added it can't be seen here; its first open from the home screen says so.
        store.set(PWA_LATER, String(Date.now()));
        track("pwa_install_prompt_result", { result: "acknowledged", platform: platformNow() });
      } else if (what === "install" && installEvent) {
        installEvent.prompt();
        const choice = await installEvent.userChoice.catch(() => null);
        installEvent = null;
        const accepted = !!(choice && choice.outcome === "accepted");
        track("pwa_install_prompt_result", { result: accepted ? "accepted" : "dismissed", platform: platformNow() });
        if (accepted) { store.set(INSTALLED, "1"); track("pwa_installed", { platform: platformNow(), via: "prompt" }); }
        else store.set(PWA_LATER, String(Date.now()));
      }
      close();
    };
  });
}

// Something useful seen (a plan, a session, a run) or a workout sent. Opened from the website, the
// first such moment of the open is the one to offer the home screen: most web openers never come back.
function usefulMoment() {
  store.set(LOOKED, "1");
  if (usefulSeen) return;
  usefulSeen = true;
  if (openSource() !== "web") return;
  pwaHeard.then(() => setTimeout(() => installMoment("web_first"), 1500));
}

function planSeen() {
  const n = (Number(store.get(PLAN_VIEWS)) || 0) + 1;
  store.set(PLAN_VIEWS, String(n));
  if (n >= 2) setTimeout(() => installMoment("plan_views"), 1200);
}

// Can notifications be asked for here and now? iPhone only from the home-screen app.
const pushAskable = () => canPush() && Notification.permission !== "denied" && !pushIsOn()
  && (phoneKind() !== "ios" || homeScreen());

// Our own words first; the phone's question only after Turn on.
function pushAsk(trigger) {
  if (!PWA) return;
  if (phoneKind() === "ios" && !homeScreen()) {
    track("pwa_install_prompt_shown", { platform: "ios", trigger: "remind_me" });
    return iosInstallSheet("On iPhone, notifications come from the home-screen app.");
  }
  if (!pushAskable() || (trigger !== "remind_me" && quiet(PUSH_LATER)) || $("sheet").innerHTML) return;
  track("push_permission_prompt_shown", { trigger, platform: platformNow() });
  sheet(`<div class="stack-tight" style="gap:6px"><span class="strong" id="sheet-title">A nudge from Daash?</span>
      <span class="meta" style="line-height:1.45">One a day at most, plus how each run counted. Never between 9pm and 7am:</span></div>
    <ul class="push-list"><li><b>Today's session</b> at 7am, with its paces. It's on your watch.</li>
      <li><b>How each run counted</b> against your plan, once your watch syncs.</li>
      <li><b>Your week</b> on Sunday evening: done against planned, and next week's key session.</li></ul>
    <span class="meta" style="font-size:13px">Switch any of them off in You, or from the notification itself.</span>
    <div class="pills"><button class="pill" data-push="later">Not now</button><button class="pill light" data-push="on">Turn on</button></div>`,
  (holder, close) => {
    holder.querySelector('[data-push="later"]').onclick = () => { store.set(PUSH_LATER, String(Date.now())); close(); };
    holder.querySelector('[data-push="on"]').onclick = async () => { close(); await turnOnPush(trigger); };
  });
}

// On the screen a notification opened: a way to stop that kind, right there.
const PUSH_NAMES = { today: "today's session", plan: "plan change", weekly: "weekly summary", morning: "today's session", evening: "today's session", run: "plan change" };
function landingNote(type) {
  const kind = { morning: "today", evening: "today", run: "plan" }[type] || type;
  if (!["today", "plan", "weekly"].includes(kind)) return;
  setTimeout(() => {
    const host = $("screen");
    if (!host || host.querySelector(".push-landing")) return;
    host.insertAdjacentHTML("beforeend", `<div class="push-landing meta">From a Daash notification. <button type="button" class="link-plain" data-push-off="${kind}">Stop ${esc(PUSH_NAMES[kind])} notifications</button></div>`);
    host.querySelector("[data-push-off]").onclick = async (e) => {
      try {
        const r = await api("push", { method: "POST", body: JSON.stringify({ kind, on: false, where: "landing" }) });
        e.target.parentNode.textContent = `${r.message} Turn it back on in You.`;
      } catch (err) { toast(err.message); }
    };
  }, 900);
}

// The "Remind me" button: on Today, while notifications are off.
function remindRow() {
  if (!PWA || pushIsOn() || !canPush() || (canPush() && Notification.permission === "denied")) return "";
  return `<div class="remind-row" id="nudge"><button type="button" class="pill" data-remind>${ICON.bell ? ICON.bell(16) : ""}Remind me before each session</button></div>`;
}
document.addEventListener("click", (e) => {
  if (e.target.closest && e.target.closest("[data-remind]")) pushAsk("remind_me");
});

// In You, under pwa-v2: each kind on its own switch.
const KIND_ROWS = [["today", "Today's session", "At the time below"], ["plan", "Plan changes", "How each run counted"],
  ["weekly", "Weekly summary", "Sunday at 6pm"]];
function kindRows(on) {
  if (!PWA || !on || !pushInfo || !pushInfo.kinds) return "";
  return KIND_ROWS.map(([k, l, sub], i) => youRow({ l, v: pushInfo.kinds[k] ? "On" : "Off", sub: sub + " · tap to switch", action: `kind-${k}`, tone: pushInfo.kinds[k] ? "ok" : undefined }, {}, i + 2)).join("");
}
async function switchKind(kind) {
  try {
    const r = await api("push", { method: "POST", body: JSON.stringify({ kind, on: !(pushInfo && pushInfo.kinds && pushInfo.kinds[kind]), where: "you" }) });
    if (pushInfo) pushInfo.kinds = r.kinds;
    toast(r.message);
  } catch (e) { if (e instanceof SignedOut) return route(); toast(e.message); }
}

// Dec 7: a new visitor (from daash.run's "Open the app", or a device that has
// never signed in) sees Garmin first. A device that already has Daash keeps
// the email code first. The two functions below are the whole rule.
function cleanUtm(value) {
  const clean = String(value ?? "").trim().toLowerCase();
  return /^[a-z0-9._-]{1,40}$/.test(clean) ? clean : "";
}

// new_first: Garmin's button leads. returning_first: the email code leads.
function signInVariant(opts) {
  if (opts.utmMedium === "home_app" || (!opts.hasSession && !opts.knownEmail)) return "new_first";
  return "returning_first";
}
// SIGNIN_VARIANT_END

const GARMIN_NOTE = "Connects your Garmin account through Garmin’s own sign-in. Daash never sees your password. You can add Claude or ChatGPT later.";

// Dec 21: the watch someone said they use, so sign-in can name it. daash.run's brand pages open the
// app with ?device=coros (and so on); it's kept here and in the daash_watch cookie, which the
// Connect page reads to go straight to that watch's way in (watch_picker.shortcut). Keys as
// watch_picker.BRANDS has them.
const WATCHES = { garmin: "Garmin", coros: "COROS", wahoo: "Wahoo", polar: "Polar", suunto: "Suunto",
  amazfit: "Amazfit", huawei: "Huawei" };
const KNOWN_WATCH = "daash.device";
function knownWatch() {
  const asked = (new URLSearchParams(location.search).get("device") || "").toLowerCase();
  if (WATCHES[asked]) {
    store.set(KNOWN_WATCH, asked);
    setWatchCookie(asked, 2592000);
    return asked;
  }
  const kept = store.get(KNOWN_WATCH);
  return WATCHES[kept] ? kept : null;
}

/** The sign-in button and the line under it. Garmin leads (Dec 22, Bart: favour Garmin for now);
 * a watch named by a daash.run brand page gets its own button instead. Other watches are the
 * smaller button under it (otherWatch). */
function watchSignIn(watch) {
  if (watch && watch !== "garmin") {
    const name = WATCHES[watch];
    return { label: `Connect your ${name}`,
      note: `Takes you to the right sign-in for your ${name}. Daash never sees your password.` };
  }
  return { label: "Sign in with Garmin Connect™", note: GARMIN_NOTE };
}
const OTHER_WATCH_LABEL = "Use another device (COROS, Wahoo, Polar…)";

function setWatchCookie(value, maxAge) {
  const secure = location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `daash_watch=${value}; Path=/; Max-Age=${maxAge}; SameSite=Lax${secure}`;
}
const HAD_EMAIL = "daash.had_email";
let signInFrozen = null;
let signInNoted = false;

// This visit's website campaign (Dec 28), read once as the page opens: from the address, else from
// this tab before it went to Garmin and back. A link from a chat or an email is its own visit. The
// tokens then leave the address, so a reload or a bookmark isn't another visit from the website,
// and once app_opened has gone they're forgotten everywhere (forgetVisit).
const VISIT_KEY = "daash.utm", VISIT_MS = 6 * 3600 * 1000;
const visitUtm = readVisit();
function readVisit() {
  const params = new URLSearchParams(location.search);
  const said = { utm_source: cleanUtm(params.get("utm_source")), utm_medium: cleanUtm(params.get("utm_medium")) };
  const tagged = [...params.keys()].filter((k) => k.startsWith("utm_"));
  if (tagged.length) {
    tagged.forEach((k) => params.delete(k));
    const rest = params.toString();
    history.replaceState(null, "", location.pathname + (rest ? `?${rest}` : "") + location.hash);
  }
  try {
    if (said.utm_source || said.utm_medium) {
      sessionStorage.setItem(VISIT_KEY, JSON.stringify({ source: said.utm_source, medium: said.utm_medium, at: Date.now() }));
    } else if (/[?&](?:login=|source=)/.test(location.hash)) {
      sessionStorage.removeItem(VISIT_KEY);
    } else {
      const saved = JSON.parse(sessionStorage.getItem(VISIT_KEY) || "{}");
      if (Date.now() - (saved.at || 0) < VISIT_MS) {
        said.utm_source = cleanUtm(saved.source);
        said.utm_medium = cleanUtm(saved.medium);
      }
    }
  } catch { /* private mode: what the address said */ }
  return said;
}
// Only what it has: app_opened and app_ready read nothing but this. The sign-in calls send both keys,
// empty too, so the server leaves an earlier visit's cookies alone.
const visitSaid = () => Object.fromEntries(Object.entries(visitUtm).filter(([, v]) => v));
function forgetVisit() {
  try { sessionStorage.removeItem(VISIT_KEY); } catch { /* private mode */ }
  stampUtm("", "");
}

// The campaign for the Garmin redirect, or none: a visit without one clears an earlier visit's.
function stampUtm(source, medium) {
  const secure = location.protocol === "https:" ? "; Secure" : "";
  const write = (name, value) => { document.cookie = `${name}=${value}; Path=/; Max-Age=${value ? 21600 : 0}; SameSite=Lax${secure}`; };
  write("daash_utm_source", source);
  write("daash_utm_medium", medium);
}

function visitId() {
  const m = document.cookie.match(/(?:^|; )daash_vid=([A-Za-z0-9-]{8,64})/);
  if (m) return m[1];
  let id = store.get("daash.vid");
  if (!id || !/^[A-Za-z0-9-]{8,64}$/.test(id)) {
    id = (crypto.randomUUID && crypto.randomUUID()) || b64url(crypto.getRandomValues(new Uint8Array(16)));
    store.set("daash.vid", id);
  }
  const secure = location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `daash_vid=${id}; Path=/; Max-Age=2592000; SameSite=Lax${secure}`;
  return id;
}

function signInVisit() {
  if (signInFrozen) return signInFrozen;
  const utmSource = visitUtm.utm_source, utmMedium = visitUtm.utm_medium;
  if (utmSource || utmMedium) stampUtm(utmSource, utmMedium);
  const hasSession = !!(store.get("daash.access") || store.get("daash.refresh") || store.get("daash.had_session") || store.get("daash.initial"));
  const knownEmail = store.get(HAD_EMAIL) === "1";
  signInFrozen = { utmSource, utmMedium, variant: signInVariant({ utmMedium, hasSession, knownEmail }) };
  return signInFrozen;
}

// The sign-in page has no token yet, so this does not go through track().
// variant, the two utm tokens, and (on a click) garmin or email_code. Nothing typed.
function postSignIn(name, visit, method) {
  // Said even when empty: the server then knows there is none, and leaves old cookies alone.
  const body = { name, visitor: visitId(), variant: visit.variant, utm_source: visit.utmSource, utm_medium: visit.utmMedium };
  if (method) body.method = method;
  return fetch(API + "sign-in/event", {
    method: "POST", keepalive: true,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).catch(() => {});
}

function signInView(message, step = "start", email = "", spent = "", spentFrom = undefined) {
  signInSeen = true;
  document.getElementById("home-hint")?.remove();
  $("tabs").hidden = true;
  $("topbar").hidden = true;
  base = null;
  const head = `<div class="wordmark"><img src="/app/icons/favicon.svg" width="32" height="32" alt="">Daash</div>`;
  const note = (message ? `<div class="card pad meta" role="status">${esc(message)}</div>` : "") + (step === "start" ? proSignedOut() : "");
  const foot = `<p class="small">Daash is independent and not made or endorsed by Garmin or any other device maker.</p>`;
  // Sent here to build a plan (daash.run's "Just the app"): say that, not the chat.
  const building = location.hash.startsWith("#/build");
  if (step === "pair") {
    $("screen").innerHTML = `<div class="signin">${head}<h1 class="headline">Type the code from your browser</h1>
      <p class="why">In the browser you're signed in on, open You, then Account, then Home screen app, and tap Get a code.</p>${note}
      <form id="pair-form" class="stack"><label class="field-label" for="pair">Code</label>
        <input id="pair" class="field" autocapitalize="characters" autocomplete="off" spellcheck="false" maxlength="9" required>
        <button class="pill red tall" type="submit">Sign in</button></form>
      <div class="pills"><button class="pill" id="other">Back</button></div>${foot}</div>`;
    $("pair").focus();
    $("pair-form").onsubmit = async (e) => {
      e.preventDefault();
      e.target.querySelector("button").disabled = true;
      try {
        token.save(await signInPost("pair", { code: $("pair").value, ...visitUtm }));
        if (!/^#\/\w/.test(location.hash)) history.replaceState(null, "", "/app/#/today");
        route();
      } catch (err) { signInView(err.message, "pair"); }
    };
    $("other").onclick = () => signInView(null, "start");
    return;
  }
  if (step === "fresh") {
    // BAR-69: a welcome email's link (a chat card's from Dec 18, the weekly email's from Dec 28) that was used or has expired. One tap emails a fresh one to the
    // address the account is under; signing in another way is right there too. No dead end.
    $("screen").innerHTML = `<div class="signin">${head}<h1 class="headline">Get a fresh link</h1>${note}
      <p class="why">We'll email a new link to the address your Daash account is under. It works once, for 24 hours.</p>
      <div class="stack"><button class="pill red tall" id="fresh">Email me a fresh link</button></div>
      <div class="pills"><button class="pill" id="other">Sign in another way</button></div>${foot}</div>`;
    $("fresh").onclick = async () => {
      $("fresh").disabled = true;
      try {
        const out = await signInPost("fresh", { code: spent, source: spentFrom });
        $("screen").innerHTML = `<div class="signin">${head}<h1 class="headline">Check your email</h1>
          <div class="card pad meta" role="status">${esc(out.said)}</div>
          <div class="pills"><button class="pill" id="other">Sign in another way</button></div>${foot}</div>`;
        $("other").onclick = () => signInView(null, "start");
      } catch (err) { signInView(err.message, "start"); }
    };
    $("other").onclick = () => signInView(null, "start");
    return;
  }
  if (step === "code") {
    $("screen").innerHTML = `<div class="signin">${head}<h1 class="headline">Check your email</h1>
      <p class="why">If ${esc(email)} has a Daash account, a 6-digit code is on its way to it. It works for 10 minutes.</p>${note}
      <form id="code-form" class="stack"><label class="field-label" for="code">Code</label>
        <input id="code" class="field" inputmode="numeric" autocomplete="one-time-code" maxlength="7" required>
        <button class="pill red tall" type="submit">Sign in</button></form>
      <div class="pills"><button class="pill" id="resend">Send a new code</button><button class="pill" id="other">Use another email</button></div>${foot}</div>`;
    $("code").focus();
    $("code-form").onsubmit = async (e) => {
      e.preventDefault();
      const button = e.target.querySelector("button"); button.disabled = true;
      try {
        token.save(await signInPost("verify", { email, code: $("code").value, ...visitUtm }));
        // Back to the screen a chat's link was opening, if it was opening one.
        if (!/^#\/\w/.test(location.hash)) history.replaceState(null, "", "/app/#/today");
        route();
      } catch (err) { signInView(err.message, "code", email); }
    };
    $("resend").onclick = async () => {
      try { await signInPost("email", { email }); signInView("Sent a new code. Use the latest one.", "code", email); }
      catch (err) { signInView(err.message, "code", email); }
    };
    $("other").onclick = () => signInView(null, "start");
    return;
  }
  // #/build already leads with Garmin. Everywhere else, the visit decides.
  const visit = signInVisit();
  const garminFirst = building || visit.variant === "new_first";
  if (!signInNoted) { signInNoted = true; postSignIn("app_signin_viewed", visit); }
  const watch = knownWatch();
  const signInWords = watchSignIn(watch);
  const headLine = building
    ? `<h1 class="headline">A running plan for your watch, built in two minutes.</h1>
    <p class="why">${watch && watch !== "garmin"
      ? `Connect your ${WATCHES[watch]}, answer six questions, and Daash puts the plan on your calendar.`
      : "Sign in with Garmin Connect™, answer six questions, and Daash puts the plan on your Garmin calendar."} No chat needed.</p>`
    : `<h1 class="headline">Your plan, from Claude or ChatGPT, on your watch.</h1>
    <p class="why">See today's session, check how a run went, and move or ease a session. The changes reach your watch and the chat.</p>`;
  const garminBtn = `<button class="pill ${garminFirst ? "red " : ""}tall" id="garmin">${esc(signInWords.label)}</button>
    <p class="small">${esc(signInWords.note)}</p>
    <button class="pill" id="other-watch">${esc(watch && watch !== "garmin" ? "Use another device" : OTHER_WATCH_LABEL)}</button>`;
  const emailBlock = `<form id="email-form" class="stack"><label class="field-label" for="email">${garminFirst ? "Your email" : "Already use Daash? Your email"}</label>
      <input id="email" class="field" type="email" autocomplete="email" value="${esc(email)}" required>
      <button class="pill ${garminFirst ? "" : "red "}tall" type="submit">Email me a code</button></form>
    <p class="small">The email your Daash account is under, usually your Garmin one. Your plan, crew and settings are waiting.</p>
    ${homeScreen() ? `<button class="pill" id="have-code">Have a code from your browser?</button>` : ""}`;
  const order = garminFirst
    ? `${garminBtn}<div class="or"><span>Already use Daash?</span></div>${emailBlock}`
    : `${emailBlock}<div class="or"><span>New to Daash?</span></div>${garminBtn}`;
  $("screen").innerHTML = `<div class="signin">${head}
    ${headLine}
    ${note}${homeScreen() ? `<div class="card pad meta" style="line-height:1.5">On your home screen, Daash keeps its own sign-in, apart from your browser's. Sign in once here and it stays signed in.</div>` : ""}
    ${order}${foot}</div>`;
  $("email-form").onsubmit = async (e) => {
    e.preventDefault();
    const address = $("email").value.trim();
    // The address stays on this page. The flag only says this device has used the email code.
    store.set(HAD_EMAIL, "1");
    e.target.querySelector("button").disabled = true;
    postSignIn("app_signin_clicked", signInVisit(), "email_code");
    try { await signInPost("email", { email: address }); signInView(null, "code", address); }
    catch (err) { signInView(err.message, "start", address); }
  };
  if ($("have-code")) $("have-code").onclick = () => signInView(null, "pair");
  $("garmin").onclick = async () => {
    $("garmin").disabled = true;
    const going = signInVisit();
    stampUtm(going.utmSource, going.utmMedium);
    // Garmin chosen here: the Connect page goes straight to Garmin's sign-in, no list. Short-lived,
    // so a later sign-in from a chat still offers the list. A brand page's watch keeps its own cookie.
    if (!watch || watch === "garmin") setWatchCookie("garmin", 1800);
    try { await postSignIn("app_signin_clicked", going, "garmin"); } catch { /* the sign-in still goes */ }
    try { await signIn(); } catch (err) { signInView(err.message); }
  };
  $("other-watch").onclick = async () => {
    $("other-watch").disabled = true;
    const going = signInVisit();
    stampUtm(going.utmSource, going.utmMedium);
    // No watch remembered: "list" has the Connect page open on "Which device do you use?"
    // (watch_picker.chosen). Short-lived, so a later sign-in from a chat is Garmin first again.
    store.set(KNOWN_WATCH, "");
    setWatchCookie("list", 300);
    try { await postSignIn("app_signin_clicked", going, "other_watch"); } catch { /* the sign-in still goes */ }
    try { await signIn(); } catch (err) { signInView(err.message); }
  };
}

// Open in Daash from a chat card carries a single-use code (login=…): it
// signs the app in as the person who tapped it, with nothing to type. It also
// says where it was given (from=…), sent once with the first screen it opens.
let cameFrom = null;
// The same, kept for the whole open (app_ready says where the open came from).
let openedFrom = null;
// Which link of the weekly email opened the app (Nov 16), sent the same way.
let cameLink = null;
// Which chat app the link was given in (Dec 28), kept for the whole open.
let openedAi = null;
async function handOff() {
  // The app's own links say which tab Back returns to with from=today, plan,
  // progress, you or coach: those stay. Nov 9: stripping them too sent Back from a session
  // opened in Plan to Today. Nov 15: links from outside say where they were
  // given as source= (card, ai_mention, weekly_email); from= still works.
  const from = location.hash.match(/[?&](?:source|from)=(?!(?:today|plan|progress|you|coach|choice_today|choice_plan)(?:&|$))([a-z_]{1,24})/);
  const m = location.hash.match(/[?&]login=([\w-]+)/);
  const linked = location.hash.match(/[?&]link=([a-z_]{1,24})/);
  const ai = location.hash.match(/[?&]ai=([a-z]{1,16})(?=&|$)/);
  if (!m && !from && !linked && !ai) return null;
  if (from) cameFrom = openedFrom = from[1];
  if (linked) cameLink = linked[1];
  if (ai) openedAi = ai[1];
  const clean = location.hash.replace(/[?&]login=[\w-]+/g, "").replace(/[?&]link=[a-z_]+/g, "").replace(/[?&]ai=[a-z]+(?=&|$)/g, "")
    .replace(/[?&](?:source|from)=(?!(?:today|plan|progress|you|coach|choice_today|choice_plan)(?:&|$))[\w-]+/g, "").replace(/^([^?&]*)&/, "$1?").replace(/\?$/, "");
  // The screen the link was opening stays in the address, so signing in by
  // hand after a spent or expired link still lands on it.
  history.replaceState(null, "", `/app/${clean || "#/today"}`);
  if (!m) return null;
  const source = from ? from[1] : undefined;
  const link = linked ? linked[1] : undefined;
  const asked = { code: m[1], source, link, ai: openedAi || undefined, standalone: homeScreen() };
  if (token.access) {
    // Already signed in (Dec 28): the server says whose link it is. The same person's is left unspent
    // and this carries on; someone else's is asked about. No answer in time: carry on as they are.
    const verdict = await Promise.race([handoffHere(asked).catch(() => null), new Promise((ok) => setTimeout(() => ok(null), 4000))]);
    if (verdict && verdict.other) return verdict;
    if (token.access) return null;
  }
  try {
    token.save(await signInPost("handoff", asked));
    return null;
  } catch (err) {
    if (err.fresh) return { message: err.message, fresh: m[1], source };
    return `${err.message} Sign in once here and the app remembers you, then it opens where the link was going.`;
  }
}

// The link, asked about with this browser's own sign-in. New tokens after a switch, {other} when it's
// for another account, null when there's nothing to do. A sign-in that has lapsed is renewed once.
async function handoffHere(asked, retry = true) {
  const sent = token.access;
  try {
    const out = await signInPost("handoff", asked, sent);
    return out.access_token ? out : null;
  } catch (err) {
    const out = err.out || {};
    if (out.result === "different") return { other: true, asked, state: out.state, said: out.said, here: out.signed_in_as, there: out.link_for };
    if (out.result !== "session") throw err;
    if (retry && await refreshed(sent)) return handoffHere(asked, false);
    token.clear();  // refused for good: the link can sign this browser in
    return null;
  }
}

// A link for another account than the one signed in here: never switched without asking.
function switchView(other) {
  const live = other.state === "unused";
  signInSeen = true;  // the wait to answer isn't a slow open
  document.body.dataset.screen = "switch";
  $("tabs").hidden = true;
  $("topbar").hidden = true;
  $("panel").hidden = true;
  base = null;
  showing += 1;
  $("screen").innerHTML = `<div class="signin"><div class="wordmark"><img src="/app/icons/favicon.svg" width="32" height="32" alt="">Daash</div>
    <h1 class="headline">Switch Daash account?</h1>
    <p class="why">You're signed in as <b>${esc(other.here || "another account")}</b>. This link is for ${live && other.there && other.there !== other.here ? `<b>${esc(other.there)}</b>` : "a different Daash account"}.</p>
    <div class="card pad meta" role="status" id="switch-note"${other.said ? "" : " hidden"}>${esc(other.said ? `${other.said} We can email a new one to the address that account is under.` : "")}</div>
    <div class="stack"><button type="button" class="pill red tall" id="stay">Stay signed in</button>
      <button type="button" class="pill tall" id="switch">${live ? "Switch account" : "Email a fresh link"}</button></div></div>`;
  $("stay").onclick = () => route();
  const note = (text) => { const box = $("switch-note"); if (box) { box.textContent = text; box.hidden = false; } };
  let warned = false;
  $("switch").onclick = async () => {
    const button = $("switch");
    button.disabled = true;
    try {
      if (!live) {
        note((await signInPost("fresh", { code: other.asked.code, source: other.asked.source })).said);
        button.hidden = true;
        return;
      }
      // Strength workouts only on this phone go to the account they're from first; what can't is said.
      const wait = (p) => Promise.race([p, new Promise((ok) => setTimeout(ok, 4000))]);
      await wait(loadStrength().catch(() => {}));
      if (ST && ST.onlyHere()) await wait(ST.syncNow());
      const lost = ST ? ST.onlyHere() : "";
      if (lost && !warned) { warned = true; note(lost); button.disabled = false; return; }
      const got = await handoffHere({ ...other.asked, switch: true });
      if (!got || got.other) throw new Error("That didn't switch. Open the link again.");
      leaveAccount();
      token.save(got);
      // Opened afresh as the other person, so nothing of this account stays on the screen or in memory.
      const { source, link, ai } = other.asked;
      const says = Object.entries({ source, link, ai }).filter(([, v]) => v).map(([k, v]) => `${k}=${v}`).join("&");
      if (says) history.replaceState(null, "", location.pathname + location.search + location.hash + (location.hash.includes("?") ? "&" : "?") + says);
      if (memory.pinned) return route();  // storage refused the sign-in: a reload would lose it
      location.reload();
    } catch (err) {
      if (err.fresh) return switchView({ ...other, state: err.out.result, said: err.message });
      note(err.message);
      button.disabled = false;
    }
  };
}

// -- Get your plan (Nov 23) -------------------------------------------------------
// Nothing planned in the next two weeks: two ways to a plan, side by side, in
// an order drawn once per person on the server so neither always sits first.
// The chat way asks three things here, then opens Claude or ChatGPT with the
// answers written out; the app only builds that link, it asks no model itself.
const PLAN_OPTIONS = {
  chat: { t: "Build it with Claude or ChatGPT", d: "Best plans. Uses your Garmin history." },
  app: { t: "Quick plan in the app", d: "No AI chat needed." },
};
// The Coach pilot (Nov 29): the chat way is Coach, opened with the build question in the
// box (d.coach); the three steps to Claude or ChatGPT stay, as a link under the choices.
const PLAN_OPTIONS_COACH = {
  chat: { t: "Build it with Coach", d: "Asks about your goal, then plans from your Garmin history." },
  app: { t: "Quick plan in the app", d: "No chat needed." },
};
// Counted once per screen per open, not on every redraw.
const choiceSeen = new Set();

function getPlanView(d, screen) {
  const g = d.get_plan;
  const order = g.first === "app" ? ["app", "chat"] : ["chat", "app"];
  const shown = g.build ? order : ["chat"];
  const coach = coachOn(d);
  const opts = coach ? PLAN_OPTIONS_COACH : PLAN_OPTIONS;
  const asks = (o) => coach && o === "chat"
    ? ` data-coach="${esc(d.coach.text)}" data-where="${esc(screen)}"${d.coach.context ? ` data-coach-context="${esc(JSON.stringify(d.coach.context))}"` : ""}` : "";
  const alt = coach ? `<a class="gp-open" href="#/plan-chat?from=${esc(screen)}" data-plan-option="chat" data-position="${shown.indexOf("chat") + 1}">Or build it in ${g.assistant === "ChatGPT" ? "ChatGPT" : "Claude"}</a>` : "";
  const later = g.later ? `<a class="meta gp-later" href="#/plan?week=${esc(g.later.week)}">${CAL().replace(/^your/, "Your")} has sessions from ${esc(g.later.said)}. See them</a>` : "";
  return `<section class="stack gp" aria-labelledby="gp-title" data-first="${esc(g.first)}">
    <div class="stack-tight" style="gap:4px"><h2 class="gp-title" id="gp-title">Get your plan</h2>
      <span class="meta">Nothing's planned for the next two weeks. Pick a way to make a plan: it goes on ${CAL()} ${TO_WRIST()}.</span></div>
    <div class="gp-options">${shown.map((o, i) => `<button type="button" class="b-opt gp-opt" data-plan-option="${o}" data-position="${i + 1}"${asks(o)}>
      <span class="stack-tight" style="gap:4px;min-width:0"><span class="b-opt-t">${esc(opts[o].t)}</span><span class="b-opt-d">${esc(opts[o].d)}</span></span>
      ${ICON.right(20, "var(--ink-2)")}</button>`).join("")}</div>${alt}${later}</section>`;
}

function wireGetPlan(root, d, screen) {
  const box = root.querySelector(".gp");
  if (!box) return;
  if (!choiceSeen.has(screen)) {
    choiceSeen.add(screen);
    track("plan_choice_shown", { first: d.get_plan.first, screen });
  }
  if (d.get_plan.assistant && !store.get(PLAN_ASSISTANT)) PC.assistantDefault = d.get_plan.assistant;
  box.querySelectorAll("[data-plan-option]").forEach((b) => {
    b.onclick = () => {
      const option = b.dataset.planOption, position = Number(b.dataset.position);
      api("plan-choice", { method: "POST", body: JSON.stringify({ option, position, screen }) }).catch(() => {});
      // Build it with Coach: the Ask the coach handler (data-coach) opens Coach with the question.
      if (b.dataset.coach) return;
      location.hash = option === "app" ? `#/build?from=choice_${screen}` : `#/plan-chat?from=${screen}`;
    };
  });
}

// The three steps' answers, kept for this open so Back loses nothing.
const PLAN_ASSISTANT = "daash.plan_assistant";
const PC = { step: 1, a: { race: null, date: "", other: "", km: null, days: [], long_day: null }, filled: null, touched: {}, link: null,
  from: "today", assistantDefault: null, asked: 0 };
const PC_RACES = [["5k", "5K"], ["10k", "10K"], ["half", "Half"], ["marathon", "Marathon"], ["other", "Other race"], ["none", "No race"]];

const pcAssistant = () => store.get(PLAN_ASSISTANT) || (PC.assistantDefault === "ChatGPT" ? "chatgpt" : "claude");
const pcValid = (step) => step === 1 ? (PC.a.race === "none" || (!!PC.a.race && !!PC.a.date && (PC.a.race !== "other" || PC.a.other.trim())))
  : step === 2 ? PC.a.km !== null && PC.a.km >= 0 : PC.a.days.length > 0;

async function showPlanChat(params) {
  tabs(params.get("from") === "plan" ? "plan" : "today");
  PC.from = params.get("from") === "plan" ? "plan" : "today";
  document.body.dataset.screen = "plan-chat";
  drawPlanChat();
  if (!PC.filled) {
    try {
      PC.filled = await api("plan-choice/form");
    } catch (err) {
      if (err instanceof SignedOut) return route();
      PC.filled = {};
    }
    const f = PC.filled || {};
    // Garmin's answers fill only what hasn't been touched.
    if (f.race && !PC.touched.race) Object.assign(PC.a, { race: f.race.race, date: f.race.date, other: f.race.race === "other" ? (f.race.name || "") : "" });
    if (typeof f.km === "number" && !PC.touched.km) PC.a.km = f.km;
    if (Array.isArray(f.days) && f.days.length && !PC.touched.days) PC.a.days = [...f.days].sort();
    if (typeof f.long_day === "number" && !PC.touched.long_day && PC.a.days.includes(f.long_day)) PC.a.long_day = f.long_day;
    if (document.body.dataset.screen === "plan-chat") drawPlanChat(true);
  }
}

function drawPlanChat(quiet) {
  const a = PC.a, step = PC.step;
  const today = phoneDay();
  const body = step === 1 ? `<header class="b-head"><h1>What are you training for?</h1><span>Pick a race and its date, or none.</span></header>
      <div class="b-chips" role="radiogroup" aria-label="Race">${PC_RACES.map(([k, l]) => `<button type="button" class="b-chip ${a.race === k ? "on" : ""}" role="radio" aria-checked="${a.race === k}" data-pc-race="${k}">${l}</button>`).join("")}</div>
      ${a.race && a.race !== "none" ? `${a.race === "other" ? `<label class="stack-8"><span class="strong">Which race?</span><input class="pc-input" id="pc-other" maxlength="60" value="${esc(a.other)}" placeholder="e.g. Trail 30k"></label>` : ""}
        <label class="stack-8"><span class="strong">Race date</span><input class="pc-input" id="pc-date" type="date" min="${today}" value="${esc(a.date)}"></label>` : ""}`
    : step === 2 ? `<header class="b-head"><h1>How far do you run in a week now?</h1><span>${PC.filled && typeof PC.filled.km === "number" ? "From your Garmin: your average over the last 4 weeks. Change it if it's off." : "A usual week lately."}</span></header>
      <div class="b-stepper pc-km"><button type="button" aria-label="Less" data-pc-km="-5">−</button><span aria-live="polite"><strong>${D(a.km ?? "–")}</strong> ${U()} a week</span><button type="button" aria-label="More" data-pc-km="5">+</button></div>`
    : `<header class="b-head"><h1>When can you run?</h1><span>Tap the days you can run, then your long-run day.</span></header>
      <div class="b-chips pc-days" role="group" aria-label="Days you can run">${DOW.map((l, i) => `<button type="button" class="b-chip ${a.days.includes(i) ? "on" : ""}" aria-pressed="${a.days.includes(i)}" data-pc-day="${i}">${l}</button>`).join("")}</div>
      ${a.days.length ? `<div class="stack-8"><span class="strong">Long run on</span><div class="b-chips" role="radiogroup" aria-label="Long-run day">${a.days.map((i) => `<button type="button" class="b-chip ${a.long_day === i ? "on" : ""}" role="radio" aria-checked="${a.long_day === i}" data-pc-long="${i}">${DOW[i]}</button>`).join("")}</div></div>` : ""}
      ${pcValid(3) ? handoffBlock() : ""}`;
  const head = `<div class="b-progress"><button type="button" class="b-back" aria-label="Back" data-pc="back">${ICON.left()}</button>
      <div class="b-steps" role="progressbar" aria-valuemin="1" aria-valuemax="3" aria-valuenow="${step}" aria-label="Step ${step} of 3">${[1, 2, 3].map((k) => `<span class="${k <= step ? "on" : ""}"></span>`).join("")}</div>
      <span class="mono-label">${step} of 3</span></div>`;
  const foot = step < 3 ? `<div class="pc-foot"><button type="button" class="pill tall light" data-pc="next" ${pcValid(step) ? "" : "disabled"}>Next</button></div>` : "";
  $("screen").innerHTML = `<div class="b-wrap"><div class="b-main">${head}<div class="b-body stack">${body}</div>${foot}</div></div>`;
  if (!quiet && PC.shownStep !== step) {
    PC.shownStep = step;
    track("plan_form_step", { step, screen: PC.from, ...(step === 2 && PC.filled && typeof PC.filled.km === "number" ? { prefilled: true } : {}) });
    const h = document.querySelector(".b-head h1");
    if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
  }
  wirePlanChat();
  if (step === 3 && pcValid(3)) pcLink();
}

function handoffBlock() {
  const to = pcAssistant(), name = to === "chatgpt" ? "ChatGPT" : "Claude";
  const href = PC.link ? PC.link[to] : "";
  return `<div class="card pad stack pc-handoff"><span class="strong">Open it in</span>
    <div class="b-chips" role="radiogroup" aria-label="Assistant">${[["claude", "Claude"], ["chatgpt", "ChatGPT"]].map(([k, l]) => `<button type="button" class="b-chip ${to === k ? "on" : ""}" role="radio" aria-checked="${to === k}" data-pc-to="${k}">${l}</button>`).join("")}</div>
    <span class="meta" style="line-height:1.45">${esc(name)} opens with your answers written out. It reads your Garmin history through Daash, builds the plan and sends the first week to your watch.</span>
    <a class="pill red tall ${href ? "" : "waiting"}" id="pc-open" data-direct ${href ? `href="${esc(href)}" target="_blank" rel="noopener"` : 'aria-disabled="true"'}${to === "claude" && PC.link?.claude_app ? ` data-app="${esc(PC.link.claude_app)}"` : ""}>Open ${esc(name)}${ICON.out()}</a></div>`;
}

// The link is made as the answers change, so the tap opens it at once: a
// window opened after waiting on the network is blocked on a phone.
async function pcLink() {
  const n = ++PC.asked;
  const body = { race: PC.a.race, date: PC.a.date, other: PC.a.other, km: PC.a.km, days: PC.a.days, long_day: PC.a.long_day };
  try {
    const link = await api("plan-choice/link", { method: "POST", body: JSON.stringify(body) });
    if (n !== PC.asked) return;
    PC.link = link;
    const old = $("pc-open");
    if (old) { const box = old.closest(".pc-handoff"); box.outerHTML = handoffBlock(); wirePlanChat(); }
  } catch (err) {
    if (err instanceof SignedOut) route();
  }
}

function wirePlanChat() {
  const root = $("screen");
  const redraw = () => { PC.link = PC.link && PC.step === 3 ? PC.link : null; drawPlanChat(true); };
  root.querySelectorAll("[data-pc-race]").forEach((b) => { b.onclick = () => { PC.touched.race = true; PC.a.race = b.dataset.pcRace; drawPlanChat(true); }; });
  const date = $("pc-date");
  if (date) date.onchange = () => { PC.touched.race = true; PC.a.date = date.value; drawPlanChat(true); };
  const other = $("pc-other");
  if (other) other.oninput = () => { PC.touched.race = true; PC.a.other = other.value; const nx = root.querySelector('[data-pc="next"]'); if (nx) nx.disabled = !pcValid(1); };
  root.querySelectorAll("[data-pc-km]").forEach((b) => { b.onclick = () => { PC.touched.km = true; PC.a.km = Math.max(0, Math.min(300, stepKm(PC.a.km ?? 0, Number(b.dataset.pcKm)))); drawPlanChat(true); }; });
  root.querySelectorAll("[data-pc-day]").forEach((b) => {
    b.onclick = () => {
      PC.touched.days = true;
      const i = Number(b.dataset.pcDay);
      PC.a.days = PC.a.days.includes(i) ? PC.a.days.filter((x) => x !== i) : [...PC.a.days, i].sort();
      if (!PC.a.days.includes(PC.a.long_day)) PC.a.long_day = PC.a.days.includes(6) ? 6 : PC.a.days.at(-1) ?? null;
      redraw();
    };
  });
  root.querySelectorAll("[data-pc-long]").forEach((b) => { b.onclick = () => { PC.touched.long_day = true; PC.a.long_day = Number(b.dataset.pcLong); redraw(); }; });
  root.querySelectorAll("[data-pc-to]").forEach((b) => { b.onclick = () => { store.set(PLAN_ASSISTANT, b.dataset.pcTo); const box = b.closest(".pc-handoff"); box.outerHTML = handoffBlock(); wirePlanChat(); }; });
  const open = $("pc-open");
  if (open) open.addEventListener("click", (e) => {
    if (!open.getAttribute("href")) { e.preventDefault(); return; }
    track("plan_handoff_opened", { assistant: pcAssistant(), screen: PC.from, race: PC.a.race || undefined });
  });
  root.querySelectorAll("[data-pc]").forEach((b) => {
    b.onclick = () => {
      if (b.dataset.pc === "back") {
        if (PC.step === 1) { location.hash = PC.from === "plan" ? "#/plan" : "#/today"; return; }
        PC.step -= 1;
      } else if (pcValid(PC.step)) {
        PC.step += 1;
        if (PC.step === 3 && PC.a.long_day === null && PC.a.days.length) PC.a.long_day = PC.a.days.includes(6) ? 6 : PC.a.days.at(-1);
      }
      drawPlanChat();
      window.scrollTo(0, 0);
    };
  });
}

// -- Build a plan: six steps, a preview, then onto the watch (preview accounts) ---
// The answers live here and in this tab's storage; every plan the preview shows
// is made on the server from them, by rule, the same way each time.

const BUILD_KEY = "daash.build";
const DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const DAY_LONG = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const STEP_OF = { 1: 1, 2: 2, "2c": 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7 };
const PREV_OF = { 1: null, 2: "1", "2c": "2", 3: null, 4: "3", 5: "4", 6: "5", 7: "6", hurt: "5", error: "7" };
const LEVELS = [["new", "Under 6 months"], ["regular", "Up to 2 years"], ["exp", "2 years +"]];
const INJURIES = [["none", "None", "Running feels fine."], ["niggle", "A niggle now", "Something's a bit sore but you can run easy."],
  ["back", "Coming back from injury", "You've had time off and are running again."], ["hurts", "Something hurts now", "It hurts to run, or it gets worse as you go."]];
const GOALS = [["faster", "Get faster at a distance", "Sharper sessions aimed at one distance."],
  ["base", "Build a base", "More easy running, ready for a race plan later."], ["fit", "General fitness", "A steady mix, about the same each week."]];
const DISTS = [["5k", "5K", 5], ["10k", "10K", 10], ["half", "Half", 21.1], ["marathon", "Marathon", 42.2]];
const STYLE_OPTS = [
  { id: "steady", t: "Steady", d: "Mostly easy, with one harder day a week.", based: "BASED ON 80/20 TRAINING" },
  { id: "balanced", t: "Balanced", d: "Two harder days a week, paced from your race times.", based: "BASED ON JACK DANIELS STYLE PACES" },
  { id: "faster", t: "Faster", d: "Several controlled threshold sessions, kept in check by heart rate.", based: "BASED ON NORWEGIAN SINGLES STYLE" },
  { id: "pick", t: "Pick for me", d: "Chosen from your days, races and history.", based: "" },
];
const VERDICT = { realistic: ["var(--tint-easy)", "var(--easy)"], stretch: ["var(--tint-hard)", "var(--hard)"], ambitious: ["var(--amber-soft)", "var(--hard)"] };
const WARN = svg('<circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/>', 18, 'style="color:var(--hard);flex-shrink:0;margin-top:1px"');

const B = { inputs: null, answers: null, plan: null, sel: null, job: null, poll: null, asked: 0, from: null, did: new Set() };

// The builder's own events beyond the steps: what people did and what stopped them.
// once: counted the first time in a run through, for things tapped many times over.
function buildDid(action, props = {}, once = false) {
  if (once) { const k = `${action}|${props.reason || ""}`; if (B.did.has(k)) return; B.did.add(k); }
  track("build_action", { action, step: B.step, ...props });
}
// The goal race's distance as a word, never its name or date.
function distOf(km) { return (DISTS.find((x) => x[2] === km) || [km > 42.2 ? "ultra" : "other"])[0]; }

function day(iso) { const [y, m, d] = iso.split("-").map(Number); return new Date(y, m - 1, d); }
// The answers so far are kept on the phone, so leaving part way loses nothing: Plan offers to pick them up.
const DRAFT_DAYS = 14;
function saveAnswers() {
  store.set(BUILD_KEY, JSON.stringify({ starts: B.inputs.starts, replace: !!B.replace, answers: B.answers, step: B.step, at: Date.now() }));
}
function buildDraft() {
  try {
    const d = JSON.parse(store.get(BUILD_KEY) || "null");
    return d && d.answers && (d.answers.reached || 1) >= 2 && Date.now() - (d.at || 0) < DRAFT_DAYS * 864e5 ? d : null;
  } catch { return null; }
}
// A race outside the dates a plan can reach: before this block starts, or past Garmin's 30 weeks.
function outside(r) {
  const w = B.inputs && B.inputs.window;
  return w ? (r.date < w.from ? "before" : r.date > w.to ? "after" : null) : null;
}
function freshAnswers(i) {
  const inside = (i.races || []).filter((r) => !(i.window && (r.date < i.window.from || r.date > i.window.to)));
  return {
    avg_km: i.avg_km || 0, longest_km: i.longest_km || 0, level: i.level || "regular",
    races: (i.races || []).map((r) => ({ ...r, tier: inside.includes(r) ? r.tier : "C" })), goal_time: null, open: !inside.some((r) => r.tier === "A"),
    open_goal: "faster", open_distance: "half", days: i.days || 4, out: [], long_day: i.long_day ?? 6, start: null,
    amount: "build", injury: "none", style: i.level === "new" ? "steady" : "balanced", note: "",
  };
}
// What the server is sent: the answers alone, without the screen's own notes. With no race
// in mind every A race is raced as a B, and races the plan can't reach are left out.
// Plans are for adults: asked once on this phone, before the first plan goes on.
const ADULT_KEY = "daash.adult";
function adult() { return store.get(ADULT_KEY) === "yes"; }
document.addEventListener("change", (e) => {
  if (document.body.dataset.screen !== "build" || !e.target.matches || !e.target.matches("[data-adult]")) return;
  if (e.target.checked) store.set(ADULT_KEY, "yes"); else store.drop(ADULT_KEY);
  const send = document.querySelector('[data-b="send"]');
  if (send) send.disabled = !(B.plan?.preview && adult() && (!B.plan.elsewhere || B.existing));
});

function sendable() {
  const a = B.answers;
  const keep = ["avg_km", "longest_km", "level", "goal_time", "open_goal", "open_distance", "days", "out", "long_day", "amount", "injury", "style", "start"];
  return { ...Object.fromEntries(keep.map((k) => [k, a[k]])),
    races: a.races.filter((r) => !outside(r)).map((r) => ({ name: r.name, date: r.date, km: r.km, tier: a.open && r.tier === "A" ? "B" : r.tier })) };
}
function goalRace() { return B.answers.open ? null : [...B.answers.races].filter((r) => r.tier === "A" && !outside(r)).sort((x, y) => x.date.localeCompare(y.date)).pop() || null; }

// One B race every 3 weeks, and none in the 10 days before the A race: the others run for fun.
function settle(changed) {
  const a = B.answers;
  const goal = goalRace();
  let note = "";
  const sorted = [...a.races].sort((x, y) => x.date.localeCompare(y.date));
  let last = null;
  for (const r of sorted) {
    if (r.tier !== "B" || outside(r)) continue;
    const tooNearA = goal && r !== goal && (day(goal.date) - day(r.date)) / 864e5 <= 10 && day(r.date) <= day(goal.date);
    const tooNearB = last && (day(r.date) - day(last.date)) / 864e5 < 21;
    if (tooNearA || tooNearB) {
      const demote = tooNearB && r.id === changed ? last : r;
      demote.tier = "C"; demote.demoted = true;
      note = tooNearA ? `${demote.name} is too close to ${goal.name}, so it's now a fun run.`
        : `Racing more often than every 3 weeks leaves little room for training. ${demote.name} is now a fun run.`;
      if (demote === last) last = r;
    } else last = r;
  }
  a.note = note;
}

// Every answer is asked once and remembered, and the step after this one is asked ahead,
// so moving on draws at once instead of waiting on the server.
const ASKED = new Map();
function buildAsk(preview = false) {
  const body = JSON.stringify({ answers: sendable(), preview, replace: !!B.replace });
  let p = ASKED.get(body);
  if (!p) {
    p = api("build/plan", { method: "POST", body, read: true });
    p.catch(() => ASKED.delete(body));
    ASKED.set(body, p);
    if (ASKED.size > 40) ASKED.delete(ASKED.keys().next().value);
  }
  return p;
}
let aheadTimer;
function askAhead() {
  clearTimeout(aheadTimer);
  aheadTimer = setTimeout(() => {
    const s = B.step;
    if (s === "1" || s === "2" || s === "2c" || s === "3") buildAsk(false).catch(() => {});
    if (s === "4" || s === "5" || s === "6") buildAsk(true).catch(() => {});
  }, 250);
}

function go(step) { location.hash = `#/build${step && step !== "1" ? `/${step}` : ""}`; }

async function showBuild(step, params = new URLSearchParams()) {
  step = step || "1";
  const chosen = params.get("race");
  // A race added since Garmin was last read here: read it again.
  if (chosen && B.inputs && !(B.inputs.races || []).some((r) => r.key === chosen)) B.inputs = null;
  // From Plan's Change this plan: the new plan goes in place of the one running now.
  if (params.get("replace") === "1" && !B.replace) { B.replace = true; B.inputs = null; }
  else if (params.get("replace") === "0" && B.replace) { B.replace = false; B.inputs = null; }
  // A race from Today's card is a plan of its own, not one in place of the plan running now.
  if (chosen && B.replace) { B.replace = false; B.inputs = null; }
  const wide = desktop();
  if (wide) { $("tabs").hidden = true; topbar("plan"); } else { $("topbar").hidden = true; $("tabs").hidden = true; }
  if (step === "sending" || step === "done" || step === "error") return buildSendView(step);
  // Where it was opened from: Plan's cards, the race prompt, a draft picked up. A bare link is "direct".
  const from = params.get("from");
  let opened = !!from, resumed = false;
  if (from || !B.from) B.from = from || "direct";
  if (!B.inputs) {
    opened = true;
    loading();
    try {
      B.inputs = await api(B.replace ? "build?replace=1" : "build");
    } catch (e) {
      if (e instanceof SignedOut) return route();
      return failed(e.message, () => showBuild(step));
    }
    remember(B.inputs);
    const saved = buildDraft();
    resumed = !!(saved && saved.starts === B.inputs.starts && !!saved.replace === !!B.replace && !chosen);
    B.answers = resumed ? saved.answers : freshAnswers(B.inputs);
    B.did = new Set();
  }
  // From Coach (Dec 8): the race and day the message named. A race Garmin already has on that day (or
  // that month, at that distance) becomes the goal; a day it doesn't have is added as the goal; with only
  // a distance or a month, the races step opens Add a race with what is known, for the day to be picked.
  if (params.get("coach") === "1" && (params.get("dist") || params.get("date") || params.get("month"))) {
    coachPrefill(params);
    saveAnswers();
    history.replaceState(null, "", "#/build");
  }
  // From the card on Today: that race is the goal, and any other A becomes a B.
  if (chosen && B.answers.races.some((r) => r.key === chosen)) {
    B.answers.races.forEach((r) => { if (r.key === chosen) r.tier = "A"; else if (r.tier === "A") r.tier = "B"; });
    B.answers.open = false;
    settle(B.answers.races.find((r) => r.key === chosen).id);
    saveAnswers();
    history.replaceState(null, "", "#/build");
  }
  if (!(step in STEP_OF) && step !== "hurt") step = "1";
  B.step = step;
  if (opened) track("build_opened", { from: B.from, step, resumed: resumed ? "yes" : "no", replace: B.replace ? "yes" : "no", typed: B.inputs.none ? "yes" : "no" });
  drawBuild();
  if (["2", "3", "4", "6", "7"].includes(step)) refreshBuild();
}

async function refreshBuild() {
  const step = B.step, mine = ++B.asked;
  try {
    const d = await buildAsk(step === "7");
    if (B.step !== step || mine !== B.asked) return;
    // Each answer replaces what the last one said about the race and the goal.
    B.plan = { ...B.plan, chips: null, verdict: null, too_close: null, race_note: null, picked: null, problem: null, failure: null, start: null, replacing: null, ...d };
    // A start the plan can no longer have (the race moved, say) goes back to the soonest.
    if (d.start && B.answers.start && d.start.date !== B.answers.start) B.answers.start = null;
    if (step === "4" && d.amounts && !d.amounts.some((o) => o.id === B.answers.amount)) B.answers.amount = d.amounts.length > 1 ? "build" : "keep";
    if (step === "6" && !d.faster_ok && B.answers.style === "faster") B.answers.style = "balanced";
    if (step === "7" && d.preview) B.sel = d.preview.peak_week - 1;
    if (step === "7" && !d.preview) { B.plan.preview = null; B.plan.failure = d.problem || "This plan can't be built from these answers."; }
    drawBuild();
  } catch (e) {
    if (e instanceof SignedOut) return route();
    if (B.step === step && mine === B.asked) { B.plan = { ...B.plan, failure: e.message }; drawBuild(); }
  }
}

const radio = (on) => `role="radio" aria-checked="${on}"`;
const ring = (on, dis) => `<span class="b-ring ${on ? "on" : ""} ${dis ? "dis" : ""}"><span></span></span>`;
const seg = (items, on, act, cls = "") => `<div class="b-seg ${cls}" role="radiogroup" style="grid-template-columns:repeat(${items.length},minmax(0,1fr))">${items.map(([v, l]) =>
  `<button type="button" ${radio(String(v) === String(on))} data-b="${act}" data-v="${esc(v)}">${esc(l)}</button>`).join("")}</div>`;
const amber = (body) => `<div class="card amber b-amber">${WARN}<span>${body}</span></div>`;
const heading = (t, sub) => `<header class="b-head"><h1>${esc(t)}</h1>${sub ? `<span>${esc(sub)}</span>` : ""}</header>`;

function step1() {
  const i = B.inputs, a = B.answers;
  const max = Math.max(1, ...i.bars.map((b) => b.v));
  const rows = [
    ["Longest recent run", i.longest_on || "Last 6 weeks", `${D(a.longest_km)} ${U()}`],
    ["Recent races", i.recent ? `${i.recent.name} · ${i.recent.on}` : "None in the last 12 weeks", i.recent ? i.recent.time : "–"],
    ["How often you run", i.level === a.level ? i.level_line : { new: "Most weeks, for a few months", regular: "Most weeks, for over a year", exp: "Most weeks, for years" }[a.level], `${i.days} days`],
  ];
  // Nothing from Garmin yet (a new account, or one waiting on Garmin's first runs): the numbers are typed in.
  if (i.none) {
    const set = a.avg_km > 0;
    const typed = [["Weekly distance", "Your usual week", set ? `${D(a.avg_km)} ${U()}` : "Not set"], ["Longest recent run", "Last 6 weeks", set ? `${D(a.longest_km)} ${U()}` : "Not set"],
      ["Running regularly for", "Sets how gently it builds", set ? LEVELS.find((l) => l[0] === a.level)[1] : "Not set"]];
    return heading("Your running lately", `${SRC()} hasn't sent any running from you yet. Tell us your usual week and the plan starts from there.`)
      + `<div class="card b-list">${typed.map(([l, sub, v]) => `<button type="button" class="b-row b-rowbtn" data-b="edit"><span class="stack-tight" style="gap:2px;min-width:0"><span class="strong">${esc(l)}</span><span class="meta">${esc(sub)}</span></span><span class="b-val" style="${set ? "" : "color:var(--muted)"}">${esc(v)}</span></button>`).join("")}</div>`
      + (i.predictions ? `<div class="stack-8"><span class="strong">Garmin's race predictions</span><div class="card b-pred">${i.predictions.map((p) => `<div><span class="meta" style="font-size:12px">${esc(p.l)}</span><span>${esc(p.v)}</span></div>`).join("")}</div></div>` : "") + assistantNote();
  }
  return heading("Your running lately", `From ${SRC()}, last 4 weeks. Change anything that looks off.`)
    + (i.thin ? amber(`${SRC()} has only a few weeks of your running so far. Check these numbers before you go on.`) : "")
    + `<div class="card b-card b-tap" data-b="edit"><div class="b-split"><span class="stack-tight" style="gap:2px"><span class="meta">Weekly distance</span>
        <span class="b-big">${D(a.avg_km)} ${U()}<span class="b-unit"> a week</span></span></span><span class="mono-label" style="font-size:11.5px">LAST 4 WEEKS</span></div>
      <div class="b-weeks4">${i.bars.map((b) => `<div><span>${Math.round(D(b.v))}</span><i style="height:${Math.round(b.v / max * 56)}px"></i></div>`).join("")}</div>
      <div class="b-weeks4-l">${i.bars.map((b) => `<span>${esc(b.l)}</span>`).join("")}</div></div>
    <div class="card b-list">${rows.map(([l, sub, v], k) => k === 1
      ? `<div class="b-row"><span class="stack-tight" style="gap:2px;min-width:0"><span class="strong">${esc(l)}</span><span class="meta">${esc(sub)}</span></span><span class="b-val">${esc(v)}</span></div>`
      : `<button type="button" class="b-row b-rowbtn" data-b="edit"><span class="stack-tight" style="gap:2px;min-width:0"><span class="strong">${esc(l)}</span><span class="meta">${esc(sub)}</span></span><span class="b-val">${esc(v)}</span></button>`).join("")}</div>
    ${i.predictions ? `<div class="stack-8"><span class="strong">Garmin's race predictions</span><div class="card b-pred">${i.predictions.map((p) => `<div><span class="meta" style="font-size:12px">${esc(p.l)}</span><span>${esc(p.v)}</span></div>`).join("")}</div></div>` : ""}` + assistantNote();
}

function raceRow(r, n) {
  const d = day(r.date), out = outside(r);
  const meta = out === "before" ? "Before this block starts" : out === "after" ? (onGarmin() ? "Past Garmin's 30-week calendar" : "Past the 30 weeks a plan reaches") : r.demoted ? "Now a fun run" : r.meta;
  return `<div class="b-race ${n ? "" : "first"} ${out ? "out" : ""}"><span class="b-date"><span>${MON[d.getMonth()].toUpperCase()}</span><b>${d.getDate()}</b></span>
    <span class="stack-tight" style="gap:2px;min-width:0"><span class="b-race-name">${esc(r.name)}</span><span class="meta" style="font-size:12.5px;${r.demoted && !out ? "color:var(--hard)" : ""}">${esc(meta)}</span></span>
    ${out ? "" : `<div class="b-tiers" role="radiogroup" aria-label="Priority for ${esc(r.name)}">${["A", "B", "C"].map((t) =>
      `<button type="button" ${radio(r.tier === t && !(B.answers.open && t === "A"))} class="t-${t}" data-b="tier" data-id="${esc(r.id)}" data-v="${t}">${t}</button>`).join("")}</div>`}
    <button type="button" class="b-race-x" aria-label="Remove ${esc(r.name)}, ${d.getDate()} ${MON[d.getMonth()]}" data-b="removeRace" data-id="${esc(r.id)}">${svg('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>', 16)}</button></div>`;
}

// The same race twice: the same name on the same day, however it was typed.
const sameRace = (x, y) => x.date === y.date && x.name.trim().replace(/\s+/g, " ").toLowerCase() === y.name.trim().replace(/\s+/g, " ").toLowerCase();

// Off this plan only: a race on the calendar stays there. Kept until the races next change, to put back.
function removeRace(id) {
  const a = B.answers, r = a.races.find((x) => x.id === id);
  if (!r) return;
  const goal = goalRace() === r;
  a.removed = { race: r, races: a.races, open: a.open, goal_time: goal ? a.goal_time : null };
  if (goal) a.goal_time = null;
  // A race made a fun run for sitting too close to another is weighed again without this one.
  a.races = a.races.filter((x) => x !== r).map((x) => (x.demoted ? { ...x, tier: "B", demoted: false } : { ...x }));
  if (!a.races.some((x) => x.tier === "A")) a.open = true;
  settle(null);
}
function restoreRace() {
  const a = B.answers, was = a.removed;
  if (!was) return;
  Object.assign(a, { races: was.races, open: was.open, goal_time: a.goal_time || was.goal_time, removed: null });
  settle(null);
}

function step2() {
  const a = B.answers;
  const races = [...a.races].sort((x, y) => x.date.localeCompare(y.date));
  const as = races.filter((r) => r.tier === "A");
  const goal = goalRace();
  let warn = "";
  if (!a.open && as.length > 1) {
    const [early, late] = [as[0], as[as.length - 1]];
    const weeks = Math.round((day(late.date) - day(early.date)) / 6048e5);
    warn = `<div class="card amber b-amber-col"><span class="b-amber">${WARN}<span>Two A races ${weeks} weeks apart is too close to peak for both. Make the ${esc(early.name)} a B race: it still gets a short taper.</span></span>
      <button type="button" class="pill amber-line" data-b="fixA" data-id="${esc(early.id)}">Make the ${esc(early.name)} a B race</button></div>`;
  }
  const p = B.plan || {};
  const verdict = p.verdict && a.goal_time ? p.verdict : null;
  const chips = [...(p.chips || []), "No time"];
  const goalCard = goal ? `<div class="card b-card"><div class="b-split"><span class="strong">Goal time for ${esc(goal.name)}</span><span class="meta" style="font-size:12.5px">Optional</span></div>
      <div class="b-chips">${chips.map((c) => { const on = c === "No time" ? !a.goal_time : a.goal_time === c;
        return `<button type="button" class="b-chip ${on ? "on" : ""}" aria-pressed="${on}" data-b="goal" data-v="${esc(c)}">${esc(c)}</button>`; }).join("")}</div>
      ${verdict ? `<div class="stack-8" style="gap:6px"><span class="b-verdict" style="background:${VERDICT[verdict.kind][0]};color:${VERDICT[verdict.kind][1]}">${esc(verdict.chip)}</span><span class="b-why">${esc(verdict.why)}</span></div>` : ""}
      ${p.race_note ? amber(esc(p.race_note)) : p.too_close ? amber(`${esc(goal.name)} is too close for a plan. Run easy and enjoy it, or pick a later race.`) : ""}</div>` : "";
  return heading("Your races", races.length ? `From ${CAL()}. Mark one A: that's the goal.` : a.removed ? "No races in this plan. Add one, or pick a goal." : `Nothing on ${CAL()} in the next 6 months. Add one, or pick a goal.`)
    + `<div class="stack-8">${races.length ? `<div class="card b-list">${races.map(raceRow).join("")}</div>
      <span class="meta" style="line-height:1.45">A: the goal. B: matters, gets a short taper. C: for fun, run through it.</span>` : ""}
      ${B.inputs.window?.said ? `<span class="meta" style="line-height:1.45">${esc(B.inputs.window.said)}</span>` : ""}</div>`
    + (a.removed ? `<div class="b-removed" role="status"><span class="meta">${esc(a.removed.race.name)} is out of this plan.${a.removed.race.key ? ` It stays on ${CAL()}.` : ""}</span>
      <button type="button" class="b-link" data-b="restoreRace">Put it back</button></div>` : "")
    + warn + (a.note ? amber(esc(a.note)) : "")
    + `<button type="button" class="pill tall b-dashed" data-b="addRace">${svg('<path d="M5 12h14"/><path d="M12 5v14"/>', 16)}Add a race</button>`
    + goalCard
    + `<button type="button" class="b-link" data-b="noRace">No race in mind</button>`;
}

function step2c() {
  const a = B.answers;
  return heading("No race? Pick a goal", "The plan runs 12 weeks, then you can plan the next.")
    + `<div class="stack-8" role="radiogroup">${GOALS.map(([id, t, d]) => `<button type="button" class="b-opt" ${radio(a.open_goal === id)} data-b="openGoal" data-v="${id}">${ring(a.open_goal === id)}<span class="stack-tight" style="gap:3px;min-width:0"><span class="b-opt-t">${t}</span><span class="b-opt-d">${d}</span></span></button>`).join("")}</div>`
    + (a.open_goal === "faster" ? `<div class="stack-8"><span class="strong">Which distance</span>${seg(DISTS.map(([id, l]) => [id, l]), a.open_distance, "openDist")}</div>` : "");
}

// When the plan starts, on the days step and the preview: the soonest Monday until another is picked.
function startCard() {
  const st = B.plan && B.plan.start;
  if (!st) return "";
  return `<div class="card b-list"><button type="button" class="b-row b-rowbtn" data-b="start" aria-haspopup="dialog"><span class="stack-tight" style="gap:2px;min-width:0"><span class="strong">Starts ${esc(st.said)}</span><span class="meta">${esc(st.note)}</span></span><span class="b-val b-start-go">Change ${ICON.right(14)}</span></button></div>`;
}

function startSheet() {
  const st = B.plan && B.plan.start;
  if (!st) return;
  const goal = goalRace();
  const sub = goal ? `Plans start on a Monday. The later it starts, the shorter the build to ${goal.name}.` : "Plans start on a Monday.";
  sheet(`<span class="b-grip"></span><div class="b-split" style="align-items:center"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">When should it start?</span>
      <button type="button" class="b-close" aria-label="Close" data-close>${svg('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>')}</button></div>
    <span class="meta" style="line-height:1.45">${esc(sub)}</span>
    <div class="sheet-list stack-8 b-starts" role="radiogroup" aria-labelledby="sheet-title">${st.options.map((o, k) => { const on = o.date === st.date;
      return `<button type="button" class="b-opt" ${radio(on)} data-start="${esc(o.date)}">${ring(on)}<span class="stack-tight" style="gap:3px;min-width:0"><span class="b-opt-top"><span class="b-opt-t">${esc(o.said)}</span>${k ? "" : '<span class="b-tag">SOONEST</span>'}</span><span class="b-opt-d">${esc(o.note)}</span></span></button>`; }).join("")}</div>`, (holder, close) => {
    const list = holder.querySelector(".b-starts"), current = list.querySelector('[aria-checked="true"]');
    current.focus({ preventScroll: true });
    list.scrollTop = Math.max(0, current.offsetTop - list.offsetTop - 60);
    list.querySelectorAll("[data-start]").forEach((b) => { b.onclick = () => {
      close();
      const k = st.options.findIndex((o) => o.date === b.dataset.start);
      if (st.options[k].date === st.date) return;
      B.answers.start = k ? st.options[k].date : null;
      // The rest of the preview is for the old start until the server answers.
      B.plan = { ...B.plan, start: { ...st, ...st.options[k] }, preview: null };
      B.existing = null;  // other weeks, so what is already on them is asked again
      buildDid("start", { weeks: k });
      saveAnswers(); B.keepScroll = true; drawBuild(); refreshBuild();
    }; });
  });
}

function step3() {
  const a = B.answers, i = B.inputs;
  return heading("Which days work", i.none ? "Pick what fits your week." : "Filled in from the days you've run lately.")
    + `<div class="stack-8"><div class="b-split"><span class="strong">Days a week</span><span class="meta">${i.none ? "Three is a good start" : `You ran ${i.days} most weeks`}</span></div>${seg([[3, "3"], [4, "4"], [5, "5"], [6, "6"]], a.days, "days", "big")}</div>
    <div class="stack-8"><div class="b-split"><span class="strong">Days you can't run</span><span class="meta">Tap to mark</span></div>
      <div class="b-week">${DOW.map((l, d) => `<button type="button" class="b-day out ${a.out.includes(d) ? "on" : ""}" aria-pressed="${a.out.includes(d)}" data-b="out" data-v="${d}">${l}</button>`).join("")}</div></div>
    <div class="stack-8"><div class="b-split"><span class="strong">Long run day</span><span class="meta">${i.none ? "Most people pick a weekend day" : `Your long runs were on ${DAY_LONG[i.long_day ?? 6]}s`}</span></div>
      <div class="b-week">${DOW.map((l, d) => `<button type="button" class="b-day long ${a.long_day === d ? "on" : ""}" aria-pressed="${a.long_day === d}" ${a.out.includes(d) ? "disabled" : ""} data-b="long" data-v="${d}">${l}</button>`).join("")}</div></div>
    ${i.parkrun_day != null ? `<span class="meta" style="font-size:14px;line-height:1.5">${DAY_LONG[i.parkrun_day]} parkrun counts as one of your days. It stays easy in the weeks before a race.</span>` : ""}
    ${B.plan?.start ? `<div class="stack-8"><span class="strong">When it starts</span>${startCard()}</div>` : ""}`;
}

function amountSpark(from, to, flat, lo, hi) {
  const y = (v) => 36 - (v - lo) / Math.max(1, hi - lo) * 32;
  const pts = [...Array(8)].map((_, k) => `${k * 13},${y(flat ? from + (k % 2) : from + (to - from) * k / 7).toFixed(1)}`);
  return { pts: pts.join(" "), ey: y(flat ? from + 1 : to).toFixed(1) };
}

function step4() {
  const a = B.answers, p = B.plan || {};
  const opts = p.amounts || [];
  const lo = Math.min(a.avg_km, ...opts.map((o) => o.peak)) - 4, hi = Math.max(a.avg_km, ...opts.map((o) => o.peak));
  const hidden = a.level === "new" ? "Build more isn't offered on a first plan. It opens up once you've finished one."
    : a.injury === "niggle" || a.injury === "back" ? "Build more isn't offered while you're carrying a niggle." : "";
  return heading("How much to build", `You're running ${D(a.avg_km)} ${U()} a week. The line shows each option from now to its peak.`)
    + (opts.length ? `<div class="stack-8" role="radiogroup">${opts.map((o) => { const on = a.amount === o.id; const s = amountSpark(a.avg_km, o.peak, o.id === "keep", lo, hi);
      return `<button type="button" class="b-opt b-amount" ${radio(on)} data-b="amount" data-v="${o.id}">${ring(on)}
        <span class="stack-tight" style="gap:3px;min-width:0"><span class="b-opt-top"><span class="b-opt-t">${esc(o.t)}</span>${o.rec ? `<span class="b-tag">SUGGESTED</span>` : ""}</span><span class="b-opt-d">${esc(o.d)}</span></span>
        <svg width="92" height="40" viewBox="0 0 92 40" aria-hidden="true" style="overflow:visible"><polyline points="${s.pts}" fill="none" stroke="${on ? "var(--ink)" : "var(--muted)"}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/><circle cx="91" cy="${s.ey}" r="3" fill="${on ? "var(--ink)" : "var(--muted)"}"/></svg></button>`; }).join("")}</div>`
      : p.failure ? amber(esc(p.failure)) : `<div class="skeleton" style="min-height:220px"></div>`)
    + (hidden && opts.length ? `<span class="meta" style="font-size:14px;line-height:1.5">${hidden}</span>` : "");
}

function step5() {
  const a = B.answers;
  const back = Math.round(Math.max(6, a.avg_km) * 0.7);
  const lines = a.injury === "niggle" ? ["A gentler build: about 5% a week, not 10%.", "Easy running only for the first 3 weeks.", "Build more is off. You can change this later."]
    : a.injury === "back" ? [`Starts at ${D(back)} ${U()} a week, below your recent average.`, "Easy running only for the first 3 weeks.", "An easier week every third week."] : [];
  return heading("Anything hurting?", "The plan builds more gently if something's not right.")
    + `<div class="stack-8" role="radiogroup">${INJURIES.map(([id, t, d]) => `<button type="button" class="b-opt" ${radio(a.injury === id)} data-b="injury" data-v="${id}">${ring(a.injury === id)}<span class="stack-tight" style="gap:3px;min-width:0"><span class="b-opt-t">${t}</span><span class="b-opt-d">${d}</span></span></button>`).join("")}</div>`
    + (lines.length ? `<div class="card b-card" style="gap:8px"><span class="strong">What changes</span>${lines.map((l) => `<span class="b-change">${esc(l)}</span>`).join("")}</div>` : "");
}

function fasterNote() {
  const a = B.answers, i = B.inputs;
  if (a.days < 4) return `Needs 4 or more days a week and heart-rate data. You picked ${a.days} days.`;
  if (!i.faster_ok) return `Needs heart-rate data from ${SRC()}, which it doesn't have yet.`;
  if (a.level === "new") return "Opens up once you've finished a plan.";
  if (a.injury === "niggle" || a.injury === "back") return "Not while you're easing back.";
  return "";
}

function step6() {
  const a = B.answers, p = B.plan || {};
  const off = fasterNote() !== "" || p.faster_ok === false;
  return heading("How you like to train", "All three get you to the start line. They differ in how hard the hard days are.")
    + `<div class="stack-8" role="radiogroup">${STYLE_OPTS.map((o) => { const dis = o.id === "faster" && off; const on = a.style === o.id && !dis;
      const note = dis ? fasterNote() || "Not offered for this plan." : o.id === "pick" && on ? p.picked || "" : "";
      return `<button type="button" class="b-opt ${dis ? "dis" : ""}" ${radio(on)} ${dis ? 'aria-disabled="true"' : ""} data-b="style" data-v="${o.id}">${ring(on, dis)}
        <span class="stack-tight" style="gap:4px;min-width:0"><span class="b-opt-t">${o.t}</span><span class="b-opt-d">${o.d}</span>
        ${o.based ? `<span class="b-based">${o.based}</span>` : ""}${note ? `<span class="b-note ${dis ? "dim" : ""}">${esc(note)}</span>` : ""}</span></button>`; }).join("")}</div>`;
}

function chart(pv) {
  const weeks = pv.weeks, n = weeks.length, sel = B.sel ?? pv.peak_week - 1;
  const top = Math.max(...weeks.map((w) => w.km));
  const ymax = Math.ceil((top + 4) / 10) * 10, H = 136;
  const y = (v) => Math.round(v / ymax * H);
  const grid = [20, 40, 60].filter((g) => g < ymax);
  const cols = `repeat(${n},minmax(0,1fr))`;
  // Each month named under its first week, unless the last name is too close to fit beside it.
  let month = null, lastAt = -9;
  const months = weeks.map((w, k) => { const m = w.month; const fresh = m !== month; month = m;
    if (!fresh) return "";
    const nextAt = weeks.findIndex((x, j) => j > k && x.month !== m);
    if (k === 0 && nextAt !== -1 && nextAt < 3) return "";
    if (k - lastAt < 3) return "";
    lastAt = k; return m; });
  return `<div class="card b-chart"><div class="b-split" style="align-items:flex-end"><span class="stack-tight" style="gap:2px"><span class="meta">Weekly distance</span>
      <span class="b-big" style="font-size:22px">${D(pv.start_km)} to ${D(pv.peak_km)} ${U()}</span></span><span class="meta" style="font-size:12.5px;text-align:right">Peaks in week ${pv.peak_week}</span></div>
    <div class="b-plot"><div class="b-area">${grid.map((g) => `<span class="b-grid" style="bottom:${y(g)}px"></span>`).join("")}
        <span class="b-now" style="bottom:${y(pv.now_km)}px"></span>
        <div class="b-bars" id="b-bars" style="grid-template-columns:${cols}">${weeks.map((w, k) => `<button type="button" class="b-bar ${k === sel ? "on" : ""} ${w.race ? "race" : ""}" aria-label="Week ${w.n}, ${D(w.km)} ${U()}" aria-pressed="${k === sel}" data-b="week" data-v="${k}">
          ${w.race ? `<i class="b-dot ${w.race === "A" ? "a" : "b"}"></i>` : ""}<span style="height:${Math.max(4, y(w.km))}px"></span></button>`).join("")}</div></div>
      <div class="b-axis">${grid.map((g) => `<span style="bottom:${y(g) - 6}px">${g}</span>`).join("")}</div>
      <div class="b-months" style="grid-template-columns:${cols}">${months.map((m) => `<span>${m}</span>`).join("")}</div><span></span>
      <div class="b-phases" style="grid-template-columns:${pv.phases.map((p) => `${p.weeks}fr`).join(" ")}">${pv.phases.map((p) => `<span class="${p.weeks <= 2 ? "tight" : ""}" title="${esc(p.label)}">${esc(p.weeks < 2 ? p.label.slice(0, 2) : p.label)}</span>`).join("")}</div><span></span></div>
    <div class="legend"><span><i class="b-dash"></i>You now, ${D(pv.now_km)} ${U()}</span><span><i class="b-dot a" style="width:7px;height:7px;border-radius:999px"></i>Race week</span><span>Tap a week</span></div></div>`;
}

function weekCard(pv) {
  const weeks = pv.weeks, k = B.sel ?? pv.peak_week - 1, w = weeks[k], n = weeks.length;
  const dlt = k ? w.km - weeks[k - 1].km : w.km - pv.now_km;
  const delta = k === 0 ? (dlt === 0 ? "Same as you run now" : `${dlt > 0 ? "+" : "−"}${D(Math.abs(dlt))} ${U()} on now`)
    : dlt > 0 ? `+${D(dlt)} ${U()} on last week` : dlt < 0 ? `${w.phase === "Taper" ? "Tapering" : "Easier week"}: −${D(Math.abs(dlt))} ${U()}` : "Same as last week";
  const colour = k && dlt > 4 ? "var(--hard)" : k && dlt < 0 ? "var(--easy)" : "var(--muted)";
  const C = { race: "var(--race)", hard: "var(--hard)", long: "var(--long)", easy: "var(--easy)" };
  return `<div class="card b-wk"><div class="b-wk-nav"><button type="button" class="b-arrow" aria-label="Previous week" data-b="prev" ${k === 0 ? 'aria-disabled="true" style="opacity:.35"' : ""}>${ICON.left()}</button>
      <span class="b-wk-mid"><span class="mono-label" style="font-size:11px;letter-spacing:0.06em">WEEK ${w.n} OF ${n} · ${esc(w.phase.toUpperCase())}</span><span class="b-wk-dates">${esc(w.dates)}</span></span>
      <button type="button" class="b-arrow" aria-label="Next week" data-b="next" ${k === n - 1 ? 'aria-disabled="true" style="opacity:.35"' : ""}>${ICON.right(16)}</button></div>
    <div class="b-split"><span class="b-big" style="font-size:26px">${D(w.km)} ${U()}</span><span class="meta" style="color:${colour};text-align:right">${esc(delta)}</span></div>
    <div>${w.sessions.map((r) => `<div class="b-sess"><i style="background:${C[r.kind]}"></i><span class="stack-tight" style="gap:1px;min-width:0"><span class="b-sess-type"><span style="color:${C[r.kind]}">${esc(r.type)}</span>${r.day ? `<span class="b-sess-day">${esc(r.day)}</span>` : ""}</span><span class="b-sess-name">${esc(r.name)}</span></span><span class="b-sess-v">${D(r.km)} ${U()}</span></div>`).join("")}</div></div>`;
}

function whyList(pv) {
  return `<div class="stack-8"><span class="strong">Why it looks like this</span><div class="card b-list">${pv.whys.map((y, n) =>
    `<button type="button" class="b-whyrow ${n ? "" : "first"}" data-b="jump" data-v="${y.step}"><span class="stack-tight" style="gap:2px;min-width:0"><span class="mono-label" style="font-size:11px;letter-spacing:0.06em">${esc(y.k)}</span><span class="b-why-t">${esc(y.t)}</span></span>${ICON.right(16, "var(--muted)")}</button>`).join("")}</div></div>`
    + (pv.checks.length ? `<div class="card amber b-checks"><span class="strong">Worth a look</span>${pv.checks.map((c) => `<span class="b-check">${WARN.replace('width="18" height="18"', 'width="16" height="16"')}${esc(c)}</span>`).join("")}</div>` : "");
}

// Dec 30: what the last button does, in one line beside it: what goes on (or comes off), how long, and from when.
function sendLine() {
  const p = B.plan || {}, n = p.preview?.weeks?.length;
  if (!n) return "";
  const from = p.start ? ` from ${p.start.said}` : "", plan = `${[8, 11, 18].includes(n) ? "an" : "a"} ${n}-week plan`;
  const off = p.elsewhere && B.existing === "replace" ? ` It also takes off the ${p.elsewhere.count === 1 ? "run" : `${p.elsewhere.count} runs`} already on those days.` : "";
  return (B.replace && p.replacing ? `This replaces your upcoming plan workouts from ${p.replacing.from} with ${plan}.`
    : `This adds ${plan} to ${onGarmin() ? "your Garmin" : CAL()}${from}.`) + off;
}
// Someone whose plan comes from a chat app can stop here: Daash reads it off the calendar.
const assistantNote = () => `<span class="meta b-assist" style="line-height:1.5">Do you build your plan with an AI assistant, like Claude, ChatGPT or Gemini? You don't need to finish this setup. Daash follows the workouts it puts on ${esc(CAL())}.</span>`;

function step7() {
  const a = B.answers, p = B.plan || {}, pv = p.preview;
  if (!pv) return p.failure ? heading("Your plan", "") + amber(esc(p.failure)) : `<div class="skeleton" style="min-height:60px;max-width:70%"></div><div class="skeleton" style="min-height:260px"></div><div class="skeleton"></div>`;
  const rp = B.replace && p.replacing;
  return heading(pv.title, pv.sub) + startCard()
    + (rp ? `<span class="b-replace">Replaces the ${rp.count} sessions of your current plan from ${esc(rp.from)}. ${a.start ? "Everything before then stays." : "Weeks you've already run stay."}</span>` : "")
    + elsewhereBlock(p) + chart(pv) + weekCard(pv)
    + (desktop() ? "" : whyList(pv))
    + assistantNote()
    + `<span class="b-disclaim">General guidance for healthy adults, not medical advice. If you're unwell or pregnant, check with a doctor first.</span>`
    + `<label class="b-adult"><input type="checkbox" data-adult ${adult() ? "checked" : ""}> I'm 18 or over</label>`;
}

// Dec 21: runs from somewhere else on the plan's days (another app's plan on the calendar): take them
// off or keep both, asked before sending. Runs that only look like another plan's (Runna sends straight
// to the watch, where Daash can't see): a word to pause it there. Shown only when it looks that way.
function elsewhereBlock(p) {
  const e = p.elsewhere, o = p.other_plan, w = p.waits;
  if (e) {
    const n = e.count === 1 ? "1 of this plan's run days already has a run" : `${e.count} of this plan's run days already have a run`;
    const pick = (v, l) => `<button type="button" class="pill" data-b="existing" data-v="${v}" aria-pressed="${B.existing === v}">${l}</button>`;
    return amber(`${n} from somewhere else on ${esc(CAL())} (first ${esc(e.first)}), maybe another app's plan. Both would go to your watch.`)
      + `<div class="pills b-existing">${pick("replace", "Take those off")}${pick("keep", "Keep both")}</div>`;
  }
  if (w) {
    const n = w.count === 1 ? "a run" : `${w.count} runs`;
    return amber(`You've ${n} already on ${esc(CAL())} until ${esc(w.until)}, maybe another app's plan, so this one starts after them, on ${esc(w.starts)} and nothing doubles up. To start sooner, take them off there first.`);
  }
  if (o) {
    const said = o.app ? `like it's from your ${esc(o.app)} plan` : "like it's from another plan";
    return amber(`Your run "${esc(o.name)}" on ${esc(o.on)} looks ${said}. If you're still following it, pause it there before sending this one, or both plans will be on your watch.`);
  }
  return "";
}

function hurtView() {
  return `<div class="b-centre"><div class="stack" style="gap:10px"><h1 class="b-h1">Get it looked at first</h1>
    <span class="b-lead">A plan won't help while something hurts. See a physio or your GP, and come back when you can run easy without pain. Your answers are saved.</span></div>
    <div class="stack-8"><a class="pill tall" href="https://www.csp.org.uk/public-patient/find-physio" target="_blank" rel="noopener">Find a physio near you</a>
    <a class="pill tall light" href="#/plan">Back to Plan</a></div></div>`;
}

function summary() {
  // Every step reached so far opens from here, back and forward: their answers are already drafted.
  const a = B.answers, now = STEP_OF[B.step] || 0, reached = Math.max(now, a.reached || 1);
  const races = a.open ? `No race · ${GOALS.find((g) => g[0] === a.open_goal)[1]}`
    : a.races.filter((r) => r.tier !== "C").sort((x, y) => x.date.localeCompare(y.date)).map((r) => `${r.name} (${r.tier})`).join(" · ") + (a.goal_time ? ` · goal ${a.goal_time}` : "");
  const amount = (B.plan?.amounts || []).find((o) => o.id === a.amount);
  const rows = [["1", "Your running", `${D(a.avg_km)} ${U()} a week · longest ${D(a.longest_km)} ${U()}`], ["2", "Races", races || "None marked"],
    ["3", "Days", `${a.days} a week · long run ${DOW[a.long_day]}${B.plan?.start ? ` · starts ${B.plan.start.said}` : ""}`], ["4", "How much", amount ? amount.t : a.amount === "keep" ? `Around ${D(a.avg_km)} ${U()}` : "Build steadily"],
    ["5", "Injuries", INJURIES.find((x) => x[0] === a.injury)[1]], ["6", "Style", STYLE_OPTS.find((x) => x.id === a.style).t]];
  return `<span class="strong">Your plan so far</span><div class="card b-list">${rows.map(([s, l, v], k) => { const n = k + 1, cur = n === now, done = n <= reached && !cur;
    return `<button type="button" class="b-sum ${cur ? "cur" : ""} ${k ? "" : "first"}" data-b="${n <= reached && !cur ? "jump" : ""}" data-v="${s}" ${n > reached ? "disabled" : ""} ${cur ? 'aria-current="step"' : ""}>
      <span class="b-sum-dot ${done ? "done" : cur ? "cur" : ""}">${done ? ICON.check(10) : ""}</span><span class="stack-tight" style="gap:2px;min-width:0"><span class="b-sum-l">${esc(l)}</span><span class="meta" style="line-height:1.4">${esc(done || cur ? v : "Not yet")}</span></span></button>`; }).join("")}</div>
    ${reached >= 7 && now < 7 ? `<button type="button" class="pill tall" data-b="jump" data-v="7">Back to your plan</button>` : ""}
    <span class="meta" style="line-height:1.5">Nothing goes to your watch until the last step.</span>`;
}

function footer() {
  const a = B.answers, s = B.step;
  const light = (l, act, flex = 1) => `<button type="button" class="pill tall light" style="flex:${flex}" data-b="${act}">${esc(l)}</button>`;
  const out = (l, act, flex = 1) => `<button type="button" class="pill tall" style="flex:${flex}" data-b="${act}">${esc(l)}</button>`;
  const as = a.races.filter((r) => r.tier === "A").length;
  const blocked = !a.open && goalRace() && (B.plan?.race_note || B.plan?.too_close);
  const typing = B.inputs.none && !(a.avg_km > 0);
  const buttons = { 1: typing ? light("Set my numbers", "edit") : B.inputs.none ? out("Change them", "edit") + light("Looks right", "next1", 1.2)
    : out("That's not right", "edit") + light("Looks right", "next1", 1.2),
    2: light(as > 1 && !a.open ? "Continue anyway" : "Looks right", "next2").replace("<button", blocked ? "<button disabled" : "<button"),
    "2c": light("Continue", "next2c"), 3: light("Looks right", "next3"), 4: light("Continue", "next4"), 5: light("Continue", "next5"),
    6: light("Continue", "next6"), 7: `<button type="button" class="pill tall red" style="flex:1" data-b="send" aria-describedby="b-does" ${B.plan?.preview && adult() && (!B.plan.elsewhere || B.existing) ? "" : "disabled"}>${B.replace && B.plan?.replacing ? "Replace my plan" : onGarmin() ? "Put it on my Garmin" : "Put it on my calendar"}</button>` }[s];
  if (!buttons) return "";
  const does = s === "7" ? sendLine() : "";
  return `<div class="b-foot"><div class="b-foot-in">${does ? `<span class="b-does" id="b-does">${esc(does)}</span>` : ""}<div class="pills">${buttons}</div>${s === "7" ? `<span class="meta" style="font-size:12.5px;text-align:center">Nothing goes to your watch until you tap this.</span>` : ""}</div></div>`;
}

function drawBuild() {
  const s = B.step, n = STEP_OF[s];
  const a = B.answers;
  // Each step counted the first time it's reached, so the funnel shows where people stop.
  if ((n && n > (a.reached || 0)) || (s === "hurt" && !a.hurtSeen)) {
    if (s === "hurt") a.hurtSeen = true; else a.reached = n;
    const g = n === 7 && goalRace();
    track("build_step", { step: s, from: B.from, replace: B.replace ? "yes" : "no",
      ...(n === 7 ? { days: a.days, style: a.style, amount: a.amount, gentle: a.injury === "none" ? "no" : "yes", open: a.open ? "yes" : "no",
        races: a.races.filter((r) => !outside(r) && r.tier !== "C").length, level: a.level, typed: B.inputs.none ? "yes" : "no",
        dist: g ? distOf(g.km) : a.open ? a.open_distance || "none" : "none",
        goal: g ? (a.goal_time ? "time" : "no time") : a.open ? a.open_goal || "open" : "none",
        verdict: g && a.goal_time ? B.plan?.verdict?.kind : undefined } : {}) });
  }
  // What stopped them going on: a race too close or out of range, or a plan that couldn't be made.
  if (s === "2" && !a.open && goalRace() && (B.plan?.race_note || B.plan?.too_close)) buildDid("blocked", { reason: B.plan.race_note ? "out of range" : "too close" }, true);
  if (s === "7" && B.plan?.failure) buildDid("blocked", { reason: "no plan" }, true);
  saveAnswers();
  const body = { 1: step1, 2: step2, "2c": step2c, 3: step3, 4: step4, 5: step5, 6: step6, 7: step7, hurt: hurtView }[s]();
  const head = n ? `<div class="b-progress"><button type="button" class="b-back" aria-label="Back" data-b="back">${ICON.left()}</button>
      <div class="b-steps" role="progressbar" aria-valuemin="1" aria-valuemax="7" aria-valuenow="${n}" aria-label="Step ${n} of 7">${[1, 2, 3, 4, 5, 6, 7].map((k) => `<span class="${k <= n ? "on" : ""}"></span>`).join("")}</div>
      <span class="mono-label">${n} of 7</span></div>` : "";
  const side = desktop() && n ? `<aside class="b-side">${s === "7" && B.plan?.preview ? whyList(B.plan.preview) : s !== "7" ? summary() : ""}</aside>` : "";
  const y = window.scrollY;
  $("screen").innerHTML = `<div class="b-wrap ${side ? "with-side" : ""}"><div class="b-main">${head}<div class="b-body">${body}</div></div>${side}</div>${footer()}`;
  document.body.dataset.screen = "build";
  if (B.keepScroll) window.scrollTo(0, y);
  B.keepScroll = false;
  // A new step: its heading takes the focus, so a screen reader says where you are.
  if (B.drawn !== s) {
    B.drawn = s;
    const h = document.querySelector(".b-head h1, .b-centre h1");
    if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
  }
  wireBuild();
  askAhead();
  if (s === "2" && B.coachRace) { const pre = B.coachRace; B.coachRace = null; addRaceSheet(pre); }
}

function editSheet() {
  const a = B.answers;
  const fresh = B.inputs.none && !(a.avg_km > 0);
  const draft = fresh ? { avg_km: 20, longest_km: 8, level: a.level } : { avg_km: a.avg_km, longest_km: a.longest_km, level: a.level };
  const body = () => `<span class="b-grip"></span><div class="b-split" style="align-items:center"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">Adjust your numbers</span>
      <button type="button" class="b-close" aria-label="Close" data-close>${svg('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>')}</button></div>
    ${[["avg_km", "Weekly average", B.inputs.none ? "A usual week lately" : "Last 4 weeks"], ["longest_km", "Longest recent run", "Last 6 weeks"]].map(([k, l, sub]) => `<div class="b-split" style="align-items:center">
      <span class="stack-tight" style="gap:2px"><span class="strong">${l}</span><span class="meta">${sub}</span></span>
      <div class="b-stepper"><button type="button" aria-label="Less" data-s="${k}" data-d="-1">−</button><span aria-live="polite">${D(draft[k])} ${U()}</span><button type="button" aria-label="More" data-s="${k}" data-d="1">+</button></div></div>`).join("")}
    <div class="stack-8"><span class="strong">Running regularly for</span>${seg(LEVELS, draft.level, "level", "small")}</div>
    <span class="meta" style="line-height:1.45">${B.inputs.none ? `Only for this plan. Once ${SRC()} has your runs, the next plan starts from those.` : `Only changes this plan. ${SRC()} keeps its own numbers.`}</span>
    <button type="button" class="pill tall light" data-save>Save</button>`;
  sheet(body(), (holder, close) => {
    const dialog = holder.querySelector(".sheet");
    dialog.setAttribute("aria-label", "Adjust your numbers");
    const wire = () => {
      dialog.querySelectorAll("[data-s]").forEach((b) => { b.onclick = () => { const k = b.dataset.s;
        draft[k] = Math.max(0, Math.min(k === "avg_km" ? 250 : 60, stepKm(draft[k], Number(b.dataset.d)))); dialog.innerHTML = body(); wire(); dialog.querySelector(`[data-s="${k}"][data-d="${b.dataset.d}"]`).focus(); }; });
      dialog.querySelectorAll('[data-b="level"]').forEach((b) => { b.onclick = () => { draft.level = b.dataset.v; dialog.innerHTML = body(); wire(); }; });
      dialog.querySelector("[data-close]").onclick = close;
      dialog.querySelector("[data-save]").onclick = () => { Object.assign(a, draft); saveAnswers(); close(); buildDid("numbers", { typed: B.inputs.none ? "yes" : "no" }); drawBuild(); };
    };
    wire();
  });
}

function coachPrefill(params) {
  const a = B.answers, dist = params.get("dist"), when = params.get("date"), month = params.get("month");
  const km = dist === "ultra" ? 50 : (DISTS.find((x) => x[0] === dist) || [])[2];
  const near = (r) => !km || Math.abs(r.km - km) < 0.6 || (dist === "ultra" && r.km > 42.2);
  const hit = a.races.find((r) => !outside(r) && ((when && r.date === when) || (!when && month && r.date.startsWith(month) && km && near(r))));
  const goal = (r) => { a.races.forEach((x) => { if (x !== r && x.tier === "A") x.tier = "B"; }); r.tier = "A"; a.open = false; settle(r.id); };
  if (hit) return goal(hit);
  if (when && km) {
    const race = { id: `u${Date.now()}`, name: params.get("name") || DISTS.find((x) => x[0] === dist)?.[1] || "Race", date: when, km,
      meta: `${(DISTS.find((x) => x[0] === dist) || ["", "Ultra"])[1]} · added`, tier: "A" };
    if (!outside(race)) { a.races.push(race); return goal(race); }
  }
  // Not enough for a race of its own: the races step asks for the rest.
  B.coachRace = { name: params.get("name") || "", dist: km ? dist : null, month: when ? when.slice(0, 7) : month };
}

function addRaceSheet(pre = {}) {
  let dist = pre.dist || "10k";
  const min = B.inputs.window?.from || B.inputs.today, max = B.inputs.window?.to || "";
  const body = () => `<span class="b-grip"></span><div class="b-split" style="align-items:center"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">Add a race</span>
      <button type="button" class="b-close" aria-label="Close" data-close>${svg('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>')}</button></div>
    <label class="stack-8"><span class="field-label">Name</span><input class="field" id="race-name" maxlength="60" placeholder="Riverside 10K" value="${esc(pre.name || "")}"></label>
    <label class="stack-8"><span class="field-label">Date</span><input class="field" id="race-date" type="date" min="${min}" ${max ? `max="${max}"` : ""}>
      ${pre.month ? `<span class="meta">Pick the day in ${esc(MON[Number(pre.month.slice(5, 7)) - 1])} ${esc(pre.month.slice(0, 4))}.</span>` : ""}</label>
    <div class="stack-8"><span class="field-label">Distance</span>${seg([...DISTS.map(([id, l]) => [id, l]), ["ultra", "Ultra"]], dist, "dist", "small")}</div>
    <label class="stack-8" id="ultra-km" ${dist === "ultra" ? "" : "hidden"}><span class="field-label">How far</span>
      <span class="b-km"><input class="field" id="race-km" type="number" inputmode="numeric" min="${MILES ? 27 : 43}" max="${MILES ? 155 : 250}" step="1" value="${MILES ? 31 : 50}"><span class="meta">${U()}</span></span></label>
    <button type="button" class="pill tall light" data-save>Add it</button>`;
  sheet(body(), (holder, close) => {
    const dialog = holder.querySelector(".sheet");
    dialog.setAttribute("aria-label", "Add a race");
    dialog.querySelector(pre.name ? "#race-date" : "#race-name").focus();
    const wire = () => {
      dialog.querySelectorAll('[data-b="dist"]').forEach((b) => { b.onclick = () => { dist = b.dataset.v;
        dialog.querySelectorAll('[data-b="dist"]').forEach((x) => x.setAttribute("aria-checked", String(x.dataset.v === dist)));
        dialog.querySelector("#ultra-km").hidden = dist !== "ultra";
        if (dist === "ultra") dialog.querySelector("#race-km").focus(); }; });
      dialog.querySelector("[data-close]").onclick = close;
      dialog.querySelector("[data-save]").onclick = () => {
        const name = dialog.querySelector("#race-name").value.trim(), when = dialog.querySelector("#race-date").value;
        if (!name || !/^\d{4}-\d{2}-\d{2}$/.test(when)) { toast("Give the race a name and a date."); return; }
        if (when < min || (max && when > max)) { toast(B.inputs.window?.said || "Pick a date from this plan's start to 30 weeks ahead."); return; }
        const ultra = dist === "ultra";
        const km = ultra ? typedKm(dialog.querySelector("#race-km").value) : DISTS.find((x) => x[0] === dist)[2];
        if (ultra && !(km >= 43 && km <= 250)) { toast(MILES ? "An ultra is 27 to 155 miles." : "An ultra is 43 to 250 km."); return; }
        const a = B.answers;
        if (a.races.some((r) => sameRace(r, { name, date: when }))) { buildDid("blocked", { reason: "same race" }, true); toast(`${name} is already in your races on that day.`); return; }
        const id = `u${Date.now()}`;
        a.removed = null;
        a.races.push({ id, name, date: when, km, meta: `${ultra ? `Ultra · ${D(km)} ${U()}` : DISTS.find((x) => x[0] === dist)[1]} · added`, tier: km >= 10 ? "B" : "C" });
        if (!a.races.some((r) => r.tier === "A") && km >= 10) { a.races.find((r) => r.id === id).tier = "A"; a.open = false; }
        settle(id); saveAnswers(); close(); buildDid("add race", { dist: distOf(km) }); drawBuild(); refreshBuild();
      };
    };
    wire();
  });
}

function wireBuild() {
  const bars = $("b-bars");
  if (bars) bars.onkeydown = (e) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    const n = B.plan.preview.weeks.length, k = B.sel ?? 0;
    B.sel = e.key === "Home" ? 0 : e.key === "End" ? n - 1 : Math.max(0, Math.min(n - 1, k + (e.key === "ArrowLeft" ? -1 : 1)));
    buildDid("chart", {}, true);
    B.keepScroll = true; drawBuild(); $("b-bars").querySelectorAll("button")[B.sel].focus();
  };
}

function buildAction(act, el) {
  const a = B.answers, v = el.dataset.v;
  const redraw = (ask) => { saveAnswers(); B.keepScroll = true; drawBuild(); if (ask) refreshBuild(); };
  switch (act) {
    case "back": { buildDid("back"); const prev = PREV_OF[B.step]; if (B.step === "1") location.hash = "#/plan"; else if (B.step === "3") go(a.open ? "2c" : "2"); else go(prev); return; }
    case "edit": return editSheet();
    case "next1": return go("2");
    case "next2": if (!goalRace()) { a.open = true; saveAnswers(); return go("2c"); } a.open = false; saveAnswers(); return go("3");
    case "next2c": return go("3");
    case "next3": return go("4");
    case "next4": return go("5");
    case "next5": return go(a.injury === "hurts" ? "hurt" : "6");
    case "next6": return go("7");
    case "tier": { const r = a.races.find((x) => x.id === el.dataset.id); if (!r) return; r.tier = v; r.demoted = false; a.removed = null; if (v === "A") a.open = false; settle(r.id); return redraw(true); }
    case "fixA": { const r = a.races.find((x) => x.id === el.dataset.id); if (r) { r.tier = "B"; settle(r.id); } return redraw(true); }
    case "goal": a.goal_time = v === "No time" ? null : v; return redraw(true);
    case "noRace": a.open = true; saveAnswers(); return go("2c");
    case "addRace": return addRaceSheet();
    case "removeRace": buildDid("remove race"); removeRace(el.dataset.id); redraw(true);
      return document.querySelector('[data-b="restoreRace"]')?.focus({ preventScroll: true });
    case "restoreRace": restoreRace(); return redraw(true);
    case "openGoal": a.open_goal = v; return redraw();
    case "openDist": a.open_distance = v; return redraw();
    case "days": a.days = Number(v); if (7 - a.out.length < a.days) a.out = a.out.slice(0, 7 - a.days); return redraw();
    case "out": { const d = Number(v); if (a.out.includes(d)) a.out = a.out.filter((x) => x !== d);
      else { if (6 - a.out.length < a.days) { toast("That leaves fewer days than you want to run. Pick fewer days first."); return; }
        a.out = [...a.out, d].sort(); if (a.long_day === d) a.long_day = [6, 5, 0, 1, 2, 3, 4].find((x) => !a.out.includes(x)); }
      return redraw(); }
    case "long": a.long_day = Number(v); return redraw();
    case "amount": a.amount = v; return redraw();
    case "injury": a.injury = v; if (v !== "none" && a.amount === "more") a.amount = "build"; return redraw();
    case "style": if (el.getAttribute("aria-disabled") === "true") return; a.style = v; return redraw(v === "pick");
    case "week": buildDid("chart", {}, true); B.sel = Number(v); B.keepScroll = true; drawBuild(); $("b-bars").querySelectorAll("button")[B.sel].focus(); return;
    case "prev": case "next": { buildDid("chart", {}, true); const n = B.plan.preview.weeks.length; B.sel = Math.max(0, Math.min(n - 1, (B.sel ?? 0) + (act === "prev" ? -1 : 1)));
      B.keepScroll = true; drawBuild(); document.querySelector(`[data-b="${act}"]`).focus(); return; }
    case "jump": buildDid(el.closest(".b-whyrow") ? "why" : "jump", { to: v }); return go(v);
    case "start": return startSheet();
    case "existing": buildDid("existing", { choice: v }); B.existing = v; B.keepScroll = true; return drawBuild();
    case "send": buildDid("send", { replace: B.replace ? "yes" : "no", existing: B.plan?.elsewhere ? B.existing : undefined }); return sendPlan(false);
    case "retry": buildDid("retry", { step: "error" }); return sendPlan(true);
    case "toPreview": buildDid("back to preview", { step: "error" }); return go("7");
    case "seePlan": { const to = B.landing || "#/plan";
      buildDid("landing", { step: "done", to: to.startsWith("#/today") || to === "#/" ? "today" : to.includes("week=") ? "week" : "plan" });
      B.inputs = null; B.from = null; B.plan = null; B.job = null; B.replace = false; B.landing = null; B.clock = null; B.existing = null; location.hash = to; return; }
    default:
  }
}

document.addEventListener("click", (e) => {
  if (document.body.dataset.screen !== "build") return;
  const el = e.target.closest && e.target.closest("#screen [data-b]");
  if (el && el.dataset.b) buildAction(el.dataset.b, el);
});

async function sendPlan(retry) {
  try {
    B.job = await api("build/send", { method: "POST", body: JSON.stringify({ answers: sendable(), retry, replace: !!B.replace, from: B.from, existing: B.plan?.elsewhere ? B.existing : null }) });
    B.clock = { at: Date.now(), sent: B.job.sent || 0, moved: Date.now() };
  } catch (e) {
    if (e instanceof SignedOut) return route();
    return toast(e.message);
  }
  go("sending");
}

// How long is left, from how fast the sessions have gone on so far.
function timeLeft(j) {
  const c = B.clock || (B.clock = { at: Date.now(), sent: j.sent || 0, moved: Date.now() });
  const now = Date.now(), sent = j.sent || 0;
  if (sent > c.lastSent || c.lastSent === undefined) { c.lastSent = sent; c.moved = now; }
  if (now - c.moved > 20000) return "Taking longer than usual";
  const done = sent - c.sent;
  if (done < 3) return j.total > 60 ? "About a minute or two" : "About a minute";
  const secs = (now - c.at) / done * (j.total - sent) / 1000;
  if (secs < 10) return "Nearly there";
  if (secs < 50) return `About ${Math.ceil(secs / 10) * 10} seconds left`;
  const mins = Math.round(secs / 60);
  return mins <= 1 ? "About a minute left" : `About ${mins} minutes left`;
}

function buildSendView(step) {
  clearTimeout(B.poll);
  const j = B.job;
  if (!j) {
    // Opened fresh on this screen: what the server has of the send, if anything.
    return api("build/send").then((d) => { if (d.state === "none") location.hash = "#/plan"; else { B.job = d; buildSendView(step); } },
      (e) => (e instanceof SignedOut ? route() : failed(e.message, () => buildSendView(step))));
  }
  const pct = Math.round((j.sent || 0) / Math.max(1, j.total) * 100);
  let body, foot = "";
  if (step === "sending") {
    body = `<div class="b-centre"><div class="stack-8"><span class="kicker">Sending to ${esc(SRC())}</span><h1 class="b-h1">${onGarmin() ? "Putting it on your Garmin" : `Putting it on ${esc(CAL())}`}</h1></div>
      <div class="stack-8"><div class="b-track" role="progressbar" aria-valuemin="0" aria-valuemax="${j.total}" aria-valuenow="${j.sent || 0}"><span style="width:${pct}%"></span></div>
      <div class="b-split meta" style="font-size:14px"><span>${j.sent || 0} of ${j.total} sessions</span><span aria-live="polite">${esc(timeLeft(j))}</span></div></div>
      <span class="meta" style="font-size:14px;line-height:1.5">You can leave this screen. It carries on, and Plan shows it when it's done.</span></div>`;
    B.poll = setTimeout(async () => {
      try { B.job = await api("build/send"); } catch (e) { if (e instanceof SignedOut) return route(); }
      if (!location.hash.startsWith("#/build/sending")) return;
      if (B.job.state === "done") { cache.clear(); store.drop(BUILD_KEY); go("done"); setTimeout(backMoment, 2500); }
      else if (B.job.state === "error") go("error");
      else buildSendView("sending");
    }, 900);
  } else if (step === "done") {
    body = `<div class="b-centre"><span class="b-done">${ICON.check(26).replace('stroke-width="3.4"', 'stroke-width="3"')}</span><div class="stack-8"><h1 class="b-h1">${onGarmin() ? "On your watch at its next sync" : `On ${esc(CAL())}`}</h1>
      <span class="b-lead">${j.total} sessions over ${j.weeks} weeks. ${esc(j.first || "")}${j.replaced_later ? " Your current plan carries on until then." : j.replaced ? " This week's sessions stay as they were." : ""}</span></div></div>`;
    // The first run within the week is what Today shows next; a plan starting later opens on its first week.
    const first = j.first_date ? day(j.first_date) : null;
    const soon = first && !j.replaced && (first - day(isoToday())) / 864e5 <= 7;
    const monday = first ? new Date(first.getFullYear(), first.getMonth(), first.getDate() - ((first.getDay() + 6) % 7)) : null;
    B.landing = soon ? "#/today" : monday ? `#/plan?week=${monday.getFullYear()}-${String(monday.getMonth() + 1).padStart(2, "0")}-${String(monday.getDate()).padStart(2, "0")}` : "#/plan";
    foot = `<div class="b-foot"><div class="b-foot-in"><div class="pills"><button type="button" class="pill tall light" data-b="seePlan">${soon ? "See your first run" : "See the first week"}</button></div></div></div>`;
  } else {
    body = `<div class="b-centre"><div class="stack-8"><h1 class="b-h1">${esc(SRC())} didn't take the plan</h1><span class="b-lead">Nothing changed on ${onGarmin() ? "your watch" : esc(CAL())}, and your answers are saved.</span></div>
      <div class="card amber b-amber">${WARN}<span class="stack-tight" style="gap:4px"><span style="font-size:14.5px;line-height:1.45">${j.said === "ANOTHER PLAN IS ON THOSE WEEKS" ? "Another plan is already on those weeks, so nothing was sent. Change or remove that plan on Plan first." : j.sent ? `${esc(SRC())} was busy and turned it away after ${j.sent} of ${j.total} sessions. Trying again sends the rest.` : `${esc(SRC())} turned it away before any sessions went on. Try again in a moment.`}</span>
      <span class="mono-label" style="font-size:11.5px">${esc(j.said || `${SRC().toUpperCase()} DIDN'T ANSWER`)}</span></span></div></div>`;
    foot = `<div class="b-foot"><div class="b-foot-in"><div class="pills"><button type="button" class="pill tall" data-b="toPreview">Back to preview</button><button type="button" class="pill tall light" style="flex:1.2" data-b="retry">Try again</button></div></div></div>`;
  }
  $("screen").innerHTML = `<div class="b-wrap"><div class="b-main"><div class="b-body">${body}</div></div></div>${foot}`;
  document.body.dataset.screen = "build";
}

// -- Chat (pilot, Nov 27) ------------------------------------------------------
// A private pilot: the tab shows only when /app/api/features says chat is on for
// this person (CHAT_PILOT_USER_IDS on the server), and every chat route answers
// 404 for anyone else. The one place the app talks to a model; it goes through
// the server, which reads with the same tools Claude uses. A change the model
// proposes is a card: nothing reaches Garmin until Confirm.
const PILOT_KEY = "daash.pilot";
let CHAT = store.get(PILOT_KEY) === "1";
// The top bar's Ask the coach question, worded on the server with the others.
const TOP_COACH_KEY = "daash.coach_q";
let TOP_COACH = CHAT ? store.get(TOP_COACH_KEY) || "" : "";
let featuresAsked = false;
async function askFeatures() {
  if (featuresAsked || !token.access) return;
  featuresAsked = true;
  let f;
  try { f = await api("features", { ahead: true }); } catch (e) { featuresAsked = false; return; }
  const on = !!f.chat;
  const q = on && typeof f.coach?.text === "string" ? f.coach.text : "";
  if (on === CHAT && q === TOP_COACH) return;
  CHAT = on; TOP_COACH = q;
  if (on) store.set(PILOT_KEY, "1"); else store.drop(PILOT_KEY);
  if (q) store.set(TOP_COACH_KEY, q); else store.drop(TOP_COACH_KEY);
  const screen = document.body.dataset.screen;
  if (!on && (screen === "chat" || screen === "coach")) { location.hash = "#/today"; return; }
  // Drawn again, so its Ask buttons match (Ask the coach, or Ask Claude as before).
  if (["today", "plan", "progress", "crew", "you", "session", "run"].includes(screen)) route(true);
}

// draft: what's in the box, kept across redraws. ask: where an Ask the coach question came
// from and what it's about, sent with it; dropped once the box is emptied. focus: put the
// cursor in the box at the next draw (after Ask the coach).
const CS = { loaded: false, messages: [], starters: [], busy: false, error: null, last: null, drawn: 0,
  draft: "", ask: null, asked: false, focus: false, pro: null, allow: null, paywall: false, proWait: null };

// -- Daash Pro (Dec 21) -------------------------------------------------------------------------
// Free has 3 Coach messages a day, and Goal confidence's score and finish time; Pro has 30 a day and the rest of Goal
// confidence, for £4.99 a month or £49 a year through Stripe's Payment Links (Dec 31). The server says who has what and
// refuses on its own. Two things come from it: `allowance`, today's messages, for anyone who has fewer than everyone's
// cap or pays; and `pro`, for everyone Pro reaches. The MCP connector stays free.
// Stripe sends the browser back to /app/?pro=success#/coach; the webhook can land after that, so the pro
// object is asked for again a few times over about 20 seconds.
// Everyone Pro reaches starts with one 14-day trial (Jan 2): status "trial", with everything open, and `trial` with the
// words for its chip and its cards. Gold (--pro) is Pro's colour and nothing else's.
const PRO_PRICES = { monthly: "£4.99 a month", yearly: "£49 a year" };
const PRO_RENEWS = { monthly: "Cancel any time. Renews monthly.", yearly: "Cancel any time. Renews yearly." };
// Bart's words (Jan 2), for everyone.
const PRO_REFUND = "If Daash stops working with your watch, email support@daash.run and we'll refund the unused part of your subscription.";
const PRO_HAD = "daash.pro";   // this device's last answer was a subscriber's: for a sign-out they didn't ask for
const proHas = (p) => !!p && (p.status === "pro" || p.status === "trial");
const proBadge = () => '<span class="pro-badge" role="img" aria-label="Daash Pro">PRO</span>';
const proChip = (p) => p && p.trial && p.trial.chip ? `<span class="pro-chip">${esc(p.trial.chip)}</span>` : "";
const PRO_RECHECK_MS = [1500, 3000, 5000, 8000, 12000, 20000];
let proPay = "yearly";      // the way to pay picked, the same on every card
let proSeenOnYou = false;   // counted once each time the app is opened
if (new URLSearchParams(location.search).get("pro") === "success") {
  CS.proWait = "waiting";
  history.replaceState(null, "", location.pathname + (location.hash || "#/coach"));
}

// What can be paid, in words: a link that isn't set isn't said.
const proPrices = (p) => ["monthly", "yearly"].filter((plan) => ((p && p.links) || {})[plan]).map((plan) => PRO_PRICES[plan]).join(" or ");
// £49 a year is a little over 2 months' worth less than 12 at £4.99 (£59.88).
const proLeftSaid = (left, cap) => `${left} of ${cap} free Coach message${cap === 1 ? "" : "s"} left today`;
const proSold = () => !!CS.pro && CS.pro.status === "free";
// The line over the box: always there on Free, and on Pro only near the day's end.
function proLeftText() {
  const a = CS.allow;
  if (!a) return "";
  if (!a.free) return a.used >= a.cap - 5 && a.left > 0 ? `${a.used} of ${a.cap} messages used today` : "";
  if (!a.left) return "";
  return proLeftSaid(a.left, a.cap);
}
const proLeftHtml = () => { const t = proLeftText(); return t ? `<span>${esc(t)}</span>${proSold() ? '<a href="#/you">See Pro</a>' : ""}` : ""; };

// The pro object on the last screen that had one. gates names what is locked while they are free: confidence, coach, progress.
let PRO = null;
const PRO_SCREENS = ["today", "plan", "you", "confidence", "progress"];
function notePro(path, d) {
  if (!d || path.includes("summary") || !PRO_SCREENS.includes(path.split(/[/?]/)[0])) return;
  PRO = d.pro || null;
  if (PRO && PRO.status === "pro" && (!PRO.preview || PRO.preview === "real")) store.set(PRO_HAD, "1"); else store.drop(PRO_HAD);
}
function proLocked(gate) { return !!(PRO && (PRO.gates || []).includes(gate)); }

// What Pro opens for this account. The server leaves out of `gates` what an account's connection can't do, so nothing
// here is promised to someone who wouldn't get it; Goal confidence comes first where they were after it.
const PRO_CONFIDENCE = "why, and what to change";
function proBenefits(p, feature) {
  const coach = "Coach, up to 30 messages a day", full = `Goal confidence in full: ${PRO_CONFIDENCE}`;
  const deeper = "Progress in full: long-range trends, records, recaps and training balance";
  const goal = p.source === "suunto" || p.source === "polar" ? [] : [full];
  const said = feature === "confidence" ? [...goal, coach, deeper] : String(feature).startsWith("progress_") ? [deeper, ...goal, coach] : [coach, ...goal, deeper];
  return `<ul class="pro-benefits">${said.map((b) => `<li>${svg('<path d="M20 6 9 17l-5-5"/>', 16)}<span>${esc(b)}</span></li>`).join("")}</ul>`;
}

// The two ways to pay, annual picked to begin with, and one button for whichever it is. Only a link that is set is
// offered. How it renews goes with the plan picked; the refund line is the same for everyone.
function proBuy(p, feature) {
  const links = (p && p.links) || {}, plans = ["yearly", "monthly"].filter((plan) => links[plan]);
  if (!plans.length) return p && p.unsellable ? `<span class="meta">Tester: no checkout button, because DAASH_PRO_LINK_MONTHLY isn't set.</span>` : "";
  const on = plans.includes(proPay) ? proPay : plans[0];
  const tile = (plan, name, extra) => `<label class="pro-tile"><input type="radio" name="pro-pay-${feature}" value="${plan}" ${plan === on ? "checked" : ""}/>
      <span><b>${name}</b><span>${PRO_PRICES[plan]}</span>${extra ? `<span class="pro-save">${extra}</span>` : ""}</span></label>`;
  return `<div class="stack pro-buy" style="gap:12px">${plans.length > 1 ? `<div class="pro-tiles" role="radiogroup" aria-label="How to pay">${tile("yearly", "Annual", "2 months free")}${tile("monthly", "Monthly")}</div>` : ""}
    <a class="pill tall light" href="${esc(links[on])}" rel="noopener" data-pro-plan="${on}" data-pro-feature="${feature}" data-yearly="${esc(links.yearly || "")}" data-monthly="${esc(links.monthly || "")}">Get Daash Pro · ${PRO_PRICES[on]}</a>
    <span class="meta"><span class="pro-renews">${PRO_RENEWS[on]}</span>${p.status === "trial" ? " Your plan starts the day you pay." : ""} ${PRO_REFUND}</span></div>`;
}
document.addEventListener("change", (e) => {
  const pick = e.target.closest && e.target.closest(".pro-tile input");
  if (!pick) return;
  proPay = pick.value;
  // The attribute goes with the choice, so a redraw of the conversation finds the card as it would draw it (patchLog).
  document.querySelectorAll(".pro-tile input").forEach((i) => { i.toggleAttribute("checked", i.value === proPay); i.checked = i.value === proPay; });
  document.querySelectorAll(".pro-buy [data-pro-plan]").forEach((a) => {
    if (!a.dataset[proPay]) return;
    a.dataset.proPlan = proPay;
    a.setAttribute("href", a.dataset[proPay]);
    a.textContent = `Get Daash Pro · ${PRO_PRICES[proPay]}`;
    const renews = a.parentElement.querySelector(".pro-renews");
    if (renews) renews.textContent = PRO_RENEWS[proPay];
  });
});

// Today's teaser, under the score: small, and gone for a week on every device once closed (the server keeps when). Its
// words are about their own goal and come with the score (pro.today_line), so it is there once that is, or not at all.
function proTeaser() {
  if (!PRO || !PRO.teaser) return "";
  return `<section class="card pro-teaser" id="pro-teaser" aria-label="Daash Pro" hidden><button type="button" class="pro-teaser-go" data-teaser="open">
      <span class="pro-head"><span class="strong" data-pro-title></span>${proBadge()}</span><span class="meta" data-pro-line></span></button>
    <button type="button" class="pro-teaser-x" data-teaser="close" aria-label="Hide for a week">${svg('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>', 16)}</button></section>`;
}
function proTeaserFill(said) {
  const box = $("pro-teaser");
  if (!box || !said) return;
  box.querySelector("[data-pro-title]").textContent = said.title;
  box.querySelector("[data-pro-line]").textContent = said.line;
  box.hidden = false;
}
function wireTeaser() {
  const box = $("pro-teaser");
  if (!box) return;
  box.querySelector('[data-teaser="open"]').onclick = () => proSheet(PRO, "today");
  box.querySelector('[data-teaser="close"]').onclick = () => {
    box.remove();
    PRO = { ...PRO, teaser: false };
    const kept = cache.get("today");
    if (kept) cache.put("today", { ...kept, pro: PRO });
    api("pro/teaser", { method: "POST", body: "{}", read: true }).catch(() => {});
  };
}

// The trial's own cards, each once: it has started, it ends in 2 days, it has ended (with the prices). The words, what
// they've used, where on Today each goes (place: the first above today's session, the others under it) and when each has
// gone are the server's (pro._trial_card). Above the session, and until it's put right, for a subscriber whose watch
// connection has stopped for two days: what happened, and the way to reconnect.
const proCardSeen = new Set(), proCardClosed = new Set();
function proNotice(from) {
  const p = PRO;
  if (p && p.broken) return `<section class="card amber pad stack" id="pro-broken" role="status"><div class="stack-tight"><span class="strong">Your watch has stopped connecting</span>
      <span class="meta">New runs and workouts haven't synced for over two days. Sign in again to reconnect it. Your Daash Pro is still active.</span></div>
      <button type="button" class="pill tall light" data-pro-reconnect>Reconnect</button><span class="meta">${PRO_REFUND}</span></section>`;
  return from === "today" ? proTrialCard("above") : "";
}
const proTellCard = (card, action) => api("pro/trial", { method: "POST", body: JSON.stringify({ card, action }), read: true }).catch(() => {});
function proTrialCard(place) {
  const p = PRO, c = p && p.trial && p.trial.card;
  if (!c || c.place !== place) return "";
  // Closed here, and the server didn't hear it: tell it again rather than show it again.
  if (proCardClosed.has(c.kind)) { if (!p.preview) { proTellCard(c.kind, "closed"); return ""; } proCardClosed.delete(c.kind); }
  const has = c.has.length ? `<ul class="pro-benefits">${c.has.map((b) => `<li>${svg('<path d="M20 6 9 17l-5-5"/>', 16)}<span>${esc(b)}</span></li>`).join("")}</ul>` : "";
  return `<section class="card pad stack pro-card" id="pro-trial" data-card="${esc(c.kind)}" aria-labelledby="pro-trial-title">
      <div class="stack-tight" style="gap:6px">${proBadge()}<h2 class="pro-title" id="pro-trial-title">${esc(c.title)}</h2>${c.body ? `<span class="meta">${esc(c.body)}</span>` : ""}
      ${c.used ? `<span class="strong">${esc(c.used)}</span>` : ""}</div>
      ${c.kind === "ended" ? `${has}${proBuy(p, "today")}<button type="button" class="pill" data-pro-card-close>Stay on Free</button>`
        : `<div class="pills">${c.kind === "ending" ? '<a class="pill" href="#/you" data-pro-card-go>See Pro</a>' : c.has.length > 1 ? '<a class="pill" href="#/confidence?from=today" data-pro-card-go>See goal confidence</a>' : ""}<button type="button" class="pill light" data-pro-card-close>OK</button></div>`}</section>`;
}
function proNoticeWire() {
  const again = document.querySelector("[data-pro-reconnect]");
  if (again) again.onclick = () => { again.disabled = true; signIn().catch((err) => { again.disabled = false; toast(err.message); }); };
  const box = $("pro-trial");
  if (!box) return;
  const kind = box.dataset.card;
  const tell = (action) => proTellCard(kind, action);
  const close = () => {
    proCardClosed.add(kind);
    PRO = { ...PRO, trial: PRO.trial && PRO.trial.chip ? { ...PRO.trial, card: null } : undefined };
    const kept = cache.get("today");
    if (kept) cache.put("today", { ...kept, pro: PRO });
    tell("closed");
  };
  proWire(box);
  whenSeen(box, () => {
    if (proCardSeen.has(kind)) return;
    proCardSeen.add(kind);
    tell("seen");
    if (kind === "ended") track("pro_paywall_viewed", { feature: "today" });
  });
  box.querySelector("[data-pro-card-close]").onclick = () => { box.remove(); close(); };
  const go = box.querySelector("[data-pro-card-go]");
  if (go) go.onclick = close;
}
// Signed out without asking to be, on a device that had Pro: it is still theirs, and this is the way back to it.
function proSignedOut() {
  return store.get(PRO_HAD) ? `<div class="card amber pad stack-tight" id="pro-signed-out" role="status"><span class="strong">You've been signed out, and your Daash Pro is still active</span>
      <span class="meta">Sign in again to reconnect your watch. ${PRO_REFUND}</span></div>` : "";
}

// Testers only (the server sends `preview` to nobody else, and refuses the switch from anyone else).
const PREVIEW_STATES = { real: "My real state", free: "Free", limit: "Free, none left", thanks: "Just paid", pro: "Pro", near: "Pro, 28 used",
  cancelled: "Pro, cancelled", past_due: "Pro, payment failed",
  trial_start: "Trial, first day", trial: "Trial, 9 days left", trial_ending: "Trial, 2 days left", trial_ended: "Trial ended" };
function proPreviewRow(p) {
  if (!p || !p.preview) return "";
  return `<section class="stack-8"><span class="kicker" style="font-size:11.5px;letter-spacing:0.08em;padding-left:2px">PRO PREVIEW, TESTERS ONLY</span>
    <div class="card pad stack" style="gap:12px"><div class="chips" role="group" aria-label="See the app as">${Object.entries(PREVIEW_STATES).map(([k, l]) =>
      `<button type="button" class="pill ${p.preview === k ? "light" : ""}" aria-pressed="${p.preview === k}" data-you="preview-${k}">${l}</button>`).join("")}</div>
      <span class="meta">Then look at <a href="#/confidence?from=you">Goal confidence</a>, <a href="#/coach">Coach</a> and <a href="#/today">Today</a>. Free also brings Today's card back and starts the free messages again.</span></div></section>`;
}
async function proPreview(state) {
  try {
    PRO = (await api("pro/preview", { method: "POST", body: JSON.stringify({ state: state === "thanks" ? "pro" : state }) })).pro;
    CS.pro = PRO; CS.allow = null; CS.paywall = false; CS.loaded = false; CS.proWait = state === "thanks" ? "done" : null;
    toast(`Showing: ${PREVIEW_STATES[state]}`);
    if (state === "thanks") { location.hash = "#/coach"; return; }
  } catch (e) {
    if (e instanceof SignedOut) return route();
    toast(e.message);
  }
  route(true);
}

// The Pro card: on Coach once the day's free messages are used, and in a sheet from Today's teaser or Resubscribe.
function proCardBody(p, feature) {
  const out = feature === "coach";
  const [title, sub] = out ? ["Keep the conversation going", proUsedSaid()]
    : p.status === "pro" ? ["Daash Pro", ""] : ["Get more from Daash", p.status === "trial" ? "" : proLeftSaid(p.left, p.free)];
  return `<div class="stack-tight" style="gap:4px"><div class="pro-head"><h2 class="pro-title" id="${out ? "pro-title" : "sheet-title"}">${esc(title)}</h2>${proBadge()}</div>${sub ? `<span class="meta">${esc(sub)}</span>` : ""}</div>
    ${proBenefits(p, feature)}${proBuy(p, feature)}
    <span class="meta">${out ? PRO_STAYS : "Daash in ChatGPT and Claude stays free."}</span>`;
}
const PRO_STAYS = "Your chat stays here, and Daash in ChatGPT and Claude stays free.";
const proUsedSaid = () => {
  const when = (CS.allow && CS.allow.resets) || "tomorrow";   // the free day is London's, so elsewhere the server says when
  const n = (CS.allow && CS.allow.cap) || (CS.pro && CS.pro.free) || 3;
  return `You've used today's ${n} free Coach message${n === 1 ? "" : "s"}. ${n === 1 ? "It resets" : "They reset"} ${when}.`;
};

// None left today. Where the offer couldn't be read, when they are back.
function proCard() {
  return `<div class="card pad stack pro-card" role="region" aria-labelledby="pro-title">${proSold() ? proCardBody(CS.pro, "coach")
    : `<span class="strong" id="pro-title">${esc(proUsedSaid())}</span><span class="meta">${PRO_STAYS}</span>`}</div>`;
}

// Just paid: once, with what is now open. It goes with Back to Coach, the next message, or leaving Coach; after that
// only the badge beside the title says Pro.
function proWaitCard() {
  if (!CS.proWait) return "";
  if (CS.proWait === "done") {
    const goal = CS.pro && !["suunto", "polar"].includes(CS.pro.source);
    return `<div class="card pad stack pro-card pro-thanks" role="status"><div class="stack-tight" style="gap:6px">${proBadge()}<h2 class="pro-title">You're on Daash Pro</h2>
        <span>${goal ? "Goal confidence now shows why, and what to change, and Coach answers up to 30 messages a day." : "Coach now answers up to 30 messages a day."}</span></div>
      <div class="pills">${goal ? '<a class="pill tall" href="#/confidence?from=coach">See goal confidence</a>' : ""}<button type="button" class="pill tall light" data-act="pro-thanks">Back to Coach</button></div>
      <span class="meta">Manage or cancel any time on You.</span></div>`;
  }
  const said = CS.proWait === "waiting" ? "Thanks, setting up Pro…"
    : "Thanks. Your payment went through, and Pro can take a minute to show. Open Coach again shortly.";
  return `<div class="card pad stack-8 pro-wait" role="status"><span class="strong">${esc(said)}</span></div>`;
}

// A card further down a screen is counted when it comes into view above the tab bar, not when the screen is drawn.
function whenSeen(el, fn) {
  if (!el) return;
  if (!("IntersectionObserver" in window)) { fn(); return; }
  const io = new IntersectionObserver((seen) => { if (seen.some((s) => s.isIntersecting)) { io.disconnect(); fn(); } },
    { threshold: 0.25, rootMargin: "0px 0px -80px 0px" });
  io.observe(el);
}

function proWire(root) {
  root.querySelectorAll("[data-pro-plan]").forEach((a) => {
    if (a.proWired) return;   // the conversation keeps what didn't change (patchLog)
    a.proWired = true;
    a.addEventListener("click", () => track("paywall_cta_clicked", { plan: a.dataset.proPlan, feature: a.dataset.proFeature }));
  });
}

// They're on Pro now: the screens' last copies still have the locks on.
function proFresh() { PRO = CS.pro; cache.drop((k) => PRO_SCREENS.includes(k.split(/[/?]/)[0])); }

const proOut = () => !!(CS.allow && CS.allow.free && !CS.allow.left);
// The free messages are used: the card goes under the conversation, which stays as it was.
function coachPaywall() {
  if (!CS.paywall && proSold()) track("pro_paywall_viewed", { feature: "coach" });
  CS.paywall = true;
}

// Back from Stripe: ask again until the webhook has made them Pro, for about 20 seconds.
async function proRecheck() {
  const started = Date.now();
  for (const at of PRO_RECHECK_MS) {
    await new Promise((r) => setTimeout(r, Math.max(0, at - (Date.now() - started))));
    let d;
    try { d = await api("chat"); } catch (e) { continue; }
    if (d.pro) CS.pro = d.pro;
    CS.allow = d.allowance || null;
    if (d.pro && d.pro.status === "pro") {
      CS.proWait = "done"; CS.paywall = false; CS.error = null;
      proFresh();
      if (document.body.dataset.screen === "chat") drawChat();
      return;
    }
  }
  CS.proWait = "slow";
  drawLog();
}

function proLeftDraw() {
  const el = $("chat-left");
  if (!el) return;
  const t = proLeftHtml();
  if (el.innerHTML !== t) el.innerHTML = t;
  el.hidden = !t;
}

function proSheet(p, feature) {
  track("pro_paywall_viewed", { feature });
  sheet(`<div class="stack pro-card">${proCardBody(p, feature)}</div>
    <div class="pills"><button class="pill" data-close>Close</button></div>`, (holder) => proWire(holder));
}

async function showChat() {
  document.body.dataset.screen = "chat";
  tabs("chat");
  if (!coachOpen) { coachOpen = true; track("coach_opened", { entry: COACH_ENTRY }); COACH_ENTRY = "tab"; }
  base = "chat";
  if (!CS.loaded) loading(); else drawChat();
  if (CS.busy) return;
  try {
    const d = await api("chat");
    if (CS.busy) return;
    CS.messages = d.messages || []; CS.starters = d.starters || []; CS.intro = d.intro || null; CS.loaded = true;
    CS.pro = d.pro || null; CS.allow = d.allowance || null;
    // None left today: the card is there on opening Coach too, not only after a message is refused.
    if (proOut() && CS.proWait !== "waiting") coachPaywall(); else CS.paywall = false;
    if (document.body.dataset.screen === "chat") drawChat();
    if (CS.proWait === "waiting" && !CS.proRechecking) {
      CS.proRechecking = true;
      if (CS.pro && CS.pro.status === "pro") { CS.proWait = "done"; proFresh(); if (document.body.dataset.screen === "chat") drawChat(); }
      else proRecheck();
    }
  } catch (e) {
    if (e instanceof SignedOut) return route();
    if (!CS.loaded && document.body.dataset.screen === "chat") failed(e.message, showChat);
  }
}

// A reply's words as drawn: bold pairs as bold, a list line with a bullet, no heading marks, never a stray "**"
// (the native app does the same in features/coach/words.ts).
function chatText(t) {
  return esc(t).replace(/^[ \t]*#{1,6}[ \t]+/gm, "").replace(/^[ \t]*[-*][ \t]+/gm, "• ")
    .replace(/\*\*([^*\n]+?)\*\*/g, "<strong>$1</strong>").replace(/\*\*/g, "").split(/\n{2,}/)
    .map((p) => `<p>${p.replace(/\n/g, "<br>")}</p>`).join("");
}

// A reply's words, with the list it may point to as a link: the Coach is told its exact name (chat_pilot.PROMPT).
const replyText = (t) => chatText(t).replace(/what the coach knows/gi, (w) => `<a class="chat-link" href="${KNOWS_HREF}">${w}</a>`);

// Kept by Daash itself, nothing goes to Garmin (chat_pilot.NOTE_WRITES): Save, not Confirm.
const NOTE_TOOLS = ["update_coach_notes", "set_race_target"];

const ACTION_SAID = { pending: "Waiting for you", running: "Making the change…", done: "Done", failed: "Didn't go through",
  declined: "Cancelled", expired: "Expired, nothing changed" };

// A proposed change's days, before and after (Dec 8): what's on each day now, struck through, and what will be.
function chatDiff(diff) {
  if (!Array.isArray(diff) || !diff.length) return "";
  const said = (list) => (list && list.length ? list.join(", ") : "Rest");
  return `<div class="chat-diff stack-8">${diff.map((d) => `<div class="chat-diff-day" aria-label="${esc(`${d.label}: ${said(d.before)}, becomes ${said(d.after)}`)}">
      <span class="strong">${esc(d.label)}</span><span class="chat-diff-before">${esc(said(d.before))}</span><span aria-hidden="true">→</span>
      <span class="chat-diff-after">${esc(said(d.after))}</span></div>`).join("")}</div>`;
}

// Where Build it in Plan goes: the builder, prefilled with the race and its day when the message named them,
// and in place of the plan running now only when the runner chooses it there (replace=1 starts it next Monday).
function handoffHref(h) {
  const q = new URLSearchParams({ coach: "1", from: "coach" });
  if (h.primary && h.primary.replace) q.set("replace", "1");
  const p = h.prefill || {};
  ["dist", "date", "month", "name"].forEach((k) => { if (p[k]) q.set(k, p[k]); });
  return `#/build?${q}`;
}

// A plan Coach doesn't build: two buttons, the app's plan builder first.
function chatHandoff(m) {
  const h = m.handoff || {};
  if (!h.primary || !h.secondary) return "";
  return `<div class="chat-handoff stack-8" data-handoff="${m.id}">
    <div class="pills"><a class="pill light tall" href="${esc(handoffHref(h))}" data-handoff-target="plan_builder" data-id="${m.id}">${esc(h.primary.label)}</a>
      <a class="pill tall" href="${esc(h.secondary.url)}" target="_blank" rel="noopener" data-direct data-handoff-target="llm" data-id="${m.id}">${esc(h.secondary.label)}</a></div>
    ${h.secondary.note ? `<span class="meta">${esc(h.secondary.note)}</span>` : ""}</div>`;
}

// A quick reschedule the Coach made straight away (Dec 22, coach_direct.py): what moved, and Undo while the server offers it.
function chatMade(m) {
  const said = m.undone ? "Undone" : m.status === "running" ? (m.undoing ? "Undoing…" : ACTION_SAID.running)
    : m.partial ? "Partly done" : m.status === "done" ? "Change made" : ACTION_SAID[m.status] || m.status;
  return `<div class="card pad stack chat-action settled" data-status="${esc(m.status)}" data-made${m.partial ? " data-partial" : ""} aria-live="polite">
      <span class="kicker">${esc(said)}</span>
      <span class="chat-action-text">${esc(m.text)}</span>
      ${m.undo && m.status === "done" ? `<div class="pills"><button type="button" class="pill" data-act="undo" data-id="${m.id}">Undo</button></div>` : ""}</div>`;
}

function chatMessage(m, ask) {
  if (m.role === "user") return `<div class="msg me">${chatText(m.text)}</div>`;
  if (m.role === "handoff") return chatHandoff(m);
  if (m.role === "action" && m.direct) return chatMade(m);
  if (m.role === "action") {
    const pending = m.status === "pending";
    const note = NOTE_TOOLS.includes(m.tool);
    return `<div class="card pad stack chat-action ${pending ? "" : "settled"}" data-status="${esc(m.status)}"${m.partial ? " data-partial" : ""}>
      <span class="kicker">${pending ? "Proposed change" : esc(m.partial ? "Partly done" : ACTION_SAID[m.status] || m.status)}</span>
      <span class="chat-action-text">${esc(m.text)}</span>
      ${pending ? chatDiff(m.diff) : ""}
      ${pending ? `<div class="pills"><button type="button" class="pill" data-act="decline" data-id="${m.id}">Decline</button>
        ${m.workout ? `<button type="button" class="pill" data-act="review" data-id="${m.id}">Edit first</button>` : ""}
        <button type="button" class="pill light" data-act="confirm" data-id="${m.id}">${note ? "Save" : "Confirm"}</button></div>
        <span class="meta">${note ? "Kept by Daash. Nothing changes on Garmin." : "Nothing changes on Garmin until you confirm."}</span>` : ""}
      ${m.tool === "update_coach_notes" ? `<a class="chat-link meta" href="${KNOWS_HREF}">See what the coach knows</a>` : ""}
      ${m.status === "running" ? `<span class="meta">${esc(ACTION_SAID.running)}</span>` : ""}</div>`;
  }
  if (m.status === "streaming" && !m.text) {
    return `<div class="msg ai busy" aria-live="polite"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span><span class="meta">${esc(m.label || "Thinking")}</span></div>`;
  }
  if (m.status === "failed" && !m.text) return `<div class="msg ai"><span class="meta">No answer came back.</span></div>`;
  const rated = (v) => (m.feedback === v ? 'aria-pressed="true"' : 'aria-pressed="false"');
  // The latest reply asks in words until it is rated (Dec 22): two small icons were easy to miss. The rest keep the icons.
  const asks = ask && !m.feedback;
  const thumbs = typeof m.id === "number" && !m.local && m.status !== "streaming"
    ? `<div class="msg-tools${asks ? " asks" : ""}">${asks ? '<span class="meta">Did this help?</span>' : ""}<button type="button" class="thumb" data-fb="up" data-id="${m.id}" ${rated("up")} aria-label="Helpful">${svg('<path d="M7 10v12"/><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z"/>', 15)}${asks ? "<span>Yes</span>" : ""}</button>
       <button type="button" class="thumb" data-fb="down" data-id="${m.id}" ${rated("down")} aria-label="Not helpful">${svg('<path d="M17 14V2"/><path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z"/>', 15)}${asks ? "<span>No</span>" : ""}</button></div>` : "";
  const w = reasonWords();
  const reason = m.reasonOpen ? `<form class="reason" data-reason="${m.id}"><span class="meta" id="reason-h-${m.id}">${w.title}</span>
      <div class="pills reason-chips" role="group" aria-labelledby="reason-h-${m.id}">${REPLY_REASONS.map(([v, l]) =>
        `<button type="button" class="pill ${m.reasonCode === v ? "red" : ""}" data-reason-code="${v}" data-id="${m.id}" aria-pressed="${m.reasonCode === v}">${w.chips[v] || l}</button>`).join("")}</div>
      <label class="meta" for="reason-${m.id}">${w.note}</label>
      <textarea id="reason-${m.id}" class="field" rows="2" maxlength="1000" placeholder="${w.hint}" data-reason-text="${m.id}">${esc(m.reasonDraft || "")}</textarea>
      <div class="pills reason-acts"><button type="button" class="pill" data-reason-skip="${m.id}">${w.skip}</button><button type="button" class="pill" data-reason-ask="${m.id}">${w.ask}</button><button type="submit" class="pill red">${w.send}</button></div></form>`
    : m.reasonSent ? `<span class="meta">${w.thanks}</span>` : "";
  return `<div class="msg ai">${replyText(m.text)}${m.status === "partial" ? '<span class="meta">(cut off)</span>' : ""}${m.status === "streaming" && m.label ? `<span class="meta">${esc(m.label)}…</span>` : ""}${thumbs}${reason}</div>`;
}

// The latest reply's follow-up chips and run feel (Dec 18): only while it is the last thing the runner hasn't answered
// (cards it proposed may follow it), never while a reply is being written. The server sends them on that reply only.
function chatLatest() {
  if (CS.busy) return null;
  for (let i = CS.messages.length - 1; i >= 0; i--) {
    const m = CS.messages[i];
    if (m.role === "action" || m.role === "handoff") continue;
    if (m.role !== "assistant" || m.status !== "done") return null;
    const chips = Array.isArray(m.followups) ? m.followups.slice(0, 3) : [];
    return chips.length || m.feel_for ? { chips, feel: m.feel_for || null } : null;
  }
  return null;
}

// The reply that asks "Did this help?": the last one, once finished, until the runner writes again.
function chatAsks() {
  if (CS.busy) return null;
  for (let i = CS.messages.length - 1; i >= 0; i--) {
    const m = CS.messages[i];
    if (m.role === "user") return null;
    if (m.role === "assistant" && !m.local) return m.status === "done" ? m : null;   // a "Done" line drawn here can't be rated
  }
  return null;
}

function chatFollowups() {
  const l = chatLatest();
  if (!l) return "";
  const feel = l.feel && l.feel.activity_id ? `<div class="chat-feel">${feelHtml(l.feel.activity_id, "coach", l.feel)}</div>` : "";
  const chips = l.chips.length ? `<div class="chips chat-followups">${l.chips.map((c) =>
    `<button type="button" class="pill chip-starter" data-followup="${esc(c.kind)}" data-text="${esc(c.text)}">${esc(c.text)}</button>`).join("")}</div>` : "";
  return `<div class="chat-after stack">${feel}${chips}</div>`;
}

// The day over each day's messages (Dec 22), once the thread holds more than today: a reply from Saturday that says
// "today" read as if it were about today. Messages say when they were written in seconds (at).
const nowS = () => Math.floor(Date.now() / 1000);
function chatDays() {
  const dayOf = (m) => (m.at ? phoneDay(new Date(m.at * 1000)) : "");
  const today = phoneDay();
  const older = CS.messages.some((m) => dayOf(m) && dayOf(m) !== today);
  const asks = chatAsks();
  let last = "";
  return CS.messages.map((m) => {
    const d = dayOf(m);
    const head = older && d && d !== last ? `<div class="chat-day" role="separator">${d === today ? "Today" : esc(shShort(d))}</div>` : "";
    if (d) last = d;
    return head + chatMessage(m, m === asks);
  }).join("");
}

function chatLog() {
  const items = chatDays() + chatFollowups();
  // Nothing said yet: what the coach is for at the top (the server's words), and the suggestions down by the box.
  const chips = !CS.messages.length && (CS.starters.length || CS.intro)
    ? `<div class="chat-empty">${CS.intro ? `<div class="stack-8"><span id="chat-intro">${esc(CS.intro.text)}</span><span class="meta" id="chat-medical">${esc(CS.intro.medical)}</span></div>` : ""}
       <div class="chips">${CS.starters.map((s) => `<button type="button" class="pill chip-starter" data-starter="${esc(s)}">${esc(s)}</button>`).join("")}</div></div>` : "";
  const error = CS.paywall ? proCard() : CS.error ? `<div class="card amber pad stack-8 chat-error" role="alert"><span>${esc(CS.error.message)}</span>
    ${CS.error.retry ? '<button type="button" class="pill amber-line" data-act="retry">Try again</button>' : ""}</div>` : "";
  return chips + items + error + proWaitCard();
}

// One running conversation (Dec 26): nothing here starts another or clears it. Messages go after 90 days, or with the
// account (the privacy page).
function drawChat() {
  document.body.dataset.screen = "chat";
  const typing = document.activeElement && document.activeElement.id === "chat-input";
  $("screen").innerHTML = `<div class="chat-wrap">
    <header class="section-head" style="align-items:center;justify-content:flex-start;gap:10px"><h1 class="headline">Coach</h1>${CS.pro && CS.pro.status === "trial" ? proChip(CS.pro) : proHas(CS.pro) ? proBadge() : ""}</header>
    <div class="chat-log" id="chat-log">${chatLog()}</div>
    <form class="chat-bar" id="chat-form" autocomplete="off"><div class="chat-left meta" id="chat-left" ${proLeftText() ? "" : "hidden"}>${proLeftHtml()}</div><div class="chat-bar-in">
      <textarea id="chat-input" class="field" rows="1" maxlength="2000" placeholder="Move a session, add a one-off, or check your data" aria-label="Message to Coach"></textarea>
      <button type="submit" class="pill light" id="chat-send" ${CS.busy ? "disabled" : ""}>${CS.busy ? "…" : "Send"}</button></div></form></div>`;
  const input = $("chat-input");
  // Empty, the box is as tall as its placeholder: one row cut its second line off on narrow phones.
  const grow = () => {
    input.style.height = "auto";
    const empty = !input.value;
    if (empty) input.value = input.placeholder;
    const h = input.scrollHeight + input.offsetHeight - input.clientHeight; // plus the borders
    if (empty) input.value = "";
    input.style.height = Math.min(h, parseFloat(getComputedStyle(input).maxHeight) || 140) + "px";
  };
  input.addEventListener("input", () => {
    CS.draft = input.value;
    if (!input.value.trim()) CS.ask = null;
    const near = chatNear(); grow(); if (near) scrollChat(true);
  });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("chat-form").requestSubmit(); } });
  $("chat-form").onsubmit = (e) => {
    e.preventDefault();
    const t = input.value.trim();
    if (!t || CS.busy) return;
    // Still the question Ask the coach put there (edited or added to), or something else
    // pasted or typed over it: only the first goes as that run's or session's ask.
    const ask = CS.ask && stillAsked(t, CS.ask.text) ? CS.ask : null;
    input.value = ""; CS.draft = ""; CS.ask = null; grow();
    chatSend(t, false, ask);
  };
  $("chat-log").onclick = chatClick;
  feelWire($("chat-log"), drawLog);
  $("chat-log").oninput = chatReasonInput;
  $("chat-log").onsubmit = chatReasonSubmit;
  // What was in the box, or Ask the coach's question: there to edit, not sent.
  if (CS.draft) input.value = CS.draft;
  grow();
  if (CS.loaded && (CS.focus || typing)) {
    CS.focus = false;
    input.focus({ preventScroll: true });
    input.setSelectionRange(input.value.length, input.value.length);
  }
  scrollChat(true);
}

// Only the messages that changed are drawn again (Dec 30): the whole conversation was, at every piece of a reply, and it flickered.
function patchLog(log, html) {
  const t = document.createElement("template");
  t.innerHTML = html;
  const next = [...t.content.childNodes], old = [...log.childNodes];
  next.forEach((n, i) => { if (!old[i]) log.append(n); else if (!old[i].isEqualNode(n)) old[i].replaceWith(n); });
  old.slice(next.length).forEach((n) => n.remove());
}

let chatFrame = 0;
function drawLog() {
  if (document.body.dataset.screen !== "chat" || !$("chat-log")) return;
  cancelAnimationFrame(chatFrame);
  chatFrame = requestAnimationFrame(() => {
    const log = $("chat-log");
    if (!log) return;
    const near = chatNear();
    patchLog(log, chatLog());
    const send = $("chat-send");
    if (send) { send.disabled = CS.busy; send.textContent = CS.busy ? "…" : "Send"; }
    proLeftDraw();
    if (CS.paywall) proWire(log);
    if (near) scrollChat(CS.busy);   // at once while a reply streams: a glide restarted at every piece of it
  });
}

// On a phone the messages scroll inside their own column (Nov 28); on a desk the page scrolls.
function chatScroller() {
  const log = $("chat-log");
  return log && getComputedStyle(log).overflowY === "auto" ? log : document.scrollingElement;
}
function chatNear() {
  const s = chatScroller();
  return s.scrollHeight - s.scrollTop - s.clientHeight < 160;
}
// To the end, but never past the runner's last message: a long reply with a card under it is read from its start (Dec 30).
function chatEnd(s) {
  const mine = [...document.querySelectorAll("#chat-log > .msg.me")].pop();
  const end = s.scrollHeight - s.clientHeight;
  if (!mine || !CS.asked) return end;
  const view = s === document.scrollingElement ? 0 : s.getBoundingClientRect().top;
  return Math.max(s.scrollTop, Math.min(end, s.scrollTop + mine.getBoundingClientRect().top - view - 12));
}
function scrollChat(now) {
  if (!CS.messages.length && !CS.error && !CS.paywall && desktop()) return;   // nothing said yet: it all fits, from the title down
  const go = () => { const s = chatScroller(); s.scrollTo({ top: chatEnd(s), behavior: now ? "auto" : "smooth" }); };
  now ? go() : requestAnimationFrame(go);
}

// -- the on-screen keyboard (Nov 28) -------------------------------------------
// The visible height and its top go to --vvh / --vvt, so the chat column is exactly what
// you can see. Android shrinks the page for the keyboard (interactive-widget in index.html);
// iOS shrinks only the visual viewport and slides it, which --vvt follows. The keyboard is
// up when something you type into has focus and the visible height has dropped well below
// the tallest seen at this width; then body.kb puts the tabs aside. If you were reading the
// newest message, it stays in view as the space changes.
// The tallest height is kept per width, so turning the phone with the keyboard up compares
// against that orientation's own full height, not a height the keyboard already took from.
const KB = { tallest: new Map() };
function viewportSync() {
  const vv = window.visualViewport;
  const h = Math.round(vv ? vv.height : window.innerHeight);
  const top = Math.round(vv ? vv.offsetTop : 0);
  const el = document.activeElement;
  const typing = !!el && (el.tagName === "TEXTAREA" || el.isContentEditable
    || (el.tagName === "INPUT" && !["button", "checkbox", "radio", "range", "submit", "reset", "file", "color"].includes(el.type)));
  const width = window.innerWidth;
  // A width first seen while typing hasn't shown its full height yet: guess it from the screen.
  const other = Math.abs(screen.width - width) <= Math.abs(screen.height - width) ? screen.height : screen.width;
  const seen = KB.tallest.get(width) ?? (typing ? Math.max(h, Math.round(other || 0)) : 0);
  const tallest = Math.max(seen, typing ? 0 : h, typing ? 0 : window.innerHeight);
  KB.tallest.set(width, tallest);
  const chat = document.body.dataset.screen === "chat" && $("chat-log");
  const near = chat && chatNear();
  const root = document.documentElement.style;
  root.setProperty("--vvh", h + "px");
  root.setProperty("--vvt", top + "px");
  document.body.classList.toggle("kb", typing && tallest - h > 120);
  const input = chat && $("chat-input");
  if (input && input.value) input.dispatchEvent(new Event("input"));
  if (near) scrollChat(true);
}
function watchViewport() {
  const vv = window.visualViewport;
  const sync = () => requestAnimationFrame(viewportSync);
  vv?.addEventListener("resize", sync);
  vv?.addEventListener("scroll", sync);
  window.addEventListener("resize", sync);
  document.addEventListener("focusin", sync);
  // The keyboard goes down a moment after focus leaves; check again once it has.
  document.addEventListener("focusout", () => { sync(); setTimeout(sync, 300); });
  viewportSync();
}

function chatClick(e) {
  const link = e.target.closest("a[data-handoff-target]");
  if (link) {
    // Counted on the server (coach_handoff_clicked), then the link goes where it goes.
    api("chat/handoff", { method: "POST", body: JSON.stringify({ id: Number(link.dataset.id), target: link.dataset.handoffTarget }), read: true }).catch(() => {});
    return;
  }
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.starter) return chatSend(b.dataset.starter, true);
  // A follow-up chip (Dec 18): an ordinary message, tagged starter with its kind (the server counts the kind, never the words).
  if (b.dataset.followup) return chatSend(b.dataset.text, true, null, b.dataset.followup);
  if (b.dataset.act === "pro-thanks") { CS.proWait = null; return drawLog(); }
  if (b.dataset.act === "retry" && CS.last) return chatSend(CS.last.text, CS.last.starter, CS.last.ask, CS.last.followup);
  if (b.dataset.act === "confirm" || b.dataset.act === "decline") return chatAction(Number(b.dataset.id), b.dataset.act);
  if (b.dataset.act === "undo") return chatUndo(Number(b.dataset.id));
  if (b.dataset.act === "review") {
    // A workout the Coach proposed, opened in the builder to change before it goes (Dec 9).
    const m = CS.messages.find((x) => x.id === Number(b.dataset.id) && x.role === "action");
    if (m && m.status === "pending" && m.workout) openBuilder({ coach: m.id, workout: m.workout, date: m.date });
    return;
  }
  if (b.dataset.fb) return chatFeedback(Number(b.dataset.id), b.dataset.fb);
  if (b.dataset.reasonCode) {
    const m = CS.messages.find((x) => x.id === Number(b.dataset.id));
    if (m) { m.reasonCode = m.reasonCode === b.dataset.reasonCode ? "" : b.dataset.reasonCode; drawLog(); }
    return;
  }
  if (b.dataset.reasonAsk) {
    // Meant for Coach: the words go as a message, and not as feedback. With none yet, Coach's own box.
    const m = CS.messages.find((x) => x.id === Number(b.dataset.reasonAsk));
    if (!m) return;
    if (CS.busy) return toast("Coach is still answering. Try again in a moment.");
    const said = (m.reasonDraft || "").trim();
    m.reasonOpen = false; m.reasonDraft = ""; m.reasonCode = "";
    if (said) return chatSend(said, false);
    drawLog(); $("chat-input").focus();
    return;
  }
  if (b.dataset.reasonSkip) {
    const m = CS.messages.find((x) => x.id === Number(b.dataset.reasonSkip));
    if (m) { m.reasonOpen = false; m.reasonDraft = ""; m.reasonCode = ""; drawLog(); }
  }
}

// What was wrong with a thumbs-down reply, typed in the box under it. Kept as a draft while the log redraws.
function chatReasonInput(e) {
  const t = e.target.closest && e.target.closest("[data-reason-text]");
  if (!t) return;
  const m = CS.messages.find((x) => x.id === Number(t.dataset.reasonText));
  if (m) m.reasonDraft = t.value;
}
async function chatReasonSubmit(e) {
  const f = e.target.closest && e.target.closest("form[data-reason]");
  if (!f) return;
  e.preventDefault();
  const id = Number(f.dataset.reason);
  const m = CS.messages.find((x) => x.id === id);
  if (!m) return;
  const note = (m.reasonDraft || f.querySelector("textarea").value || "").trim();
  const code = m.reasonCode || "";
  if (!note && !code) { m.reasonOpen = false; drawLog(); return; }
  try {
    await api("chat/feedback", { method: "POST", body: JSON.stringify({ id, value: "down", ...(code ? { reason: code } : {}), ...(note ? { note } : {}) }), read: true });
    m.reasonOpen = false; m.reasonSent = true; m.reasonDraft = ""; m.reasonCode = "";
    drawLog();
  } catch (err) { if (err instanceof SignedOut) return route(); toast(err.message); }
}

async function chatPost(path, body, retry = true) {
  const sent = token.access;
  const res = await fetch(API + path, { method: "POST", body: JSON.stringify(body),
    headers: { Authorization: `Bearer ${sent}`, "Content-Type": "application/json", Accept: "text/event-stream",
      "X-Daash-Layout": desktop() ? "desktop" : "phone", ...clockHeaders() } });
  if (res.status === 401) {
    if (retry && await refreshed(sent)) return chatPost(path, body, false);
    if (!retry) noteSignedOut("refused_after_renewal");
    token.clear();
    throw new SignedOut();
  }
  return res;
}

function sseEvent(raw) {
  let event = "message"; const data = [];
  raw.split("\n").forEach((line) => {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  });
  try { return { event, data: JSON.parse(data.join("\n") || "{}") }; } catch { return { event, data: {} }; }
}

async function chatSend(text, starter, ask, followup) {
  if (CS.busy) return;
  CS.busy = true; CS.error = null; CS.paywall = false; if (CS.proWait === "done") CS.proWait = null; CS.last = { text, starter, ask, followup };
  const mine = { id: "u" + Date.now(), role: "user", text, local: true, at: nowS() };
  const live = { id: "a" + Date.now(), role: "assistant", text: "", status: "streaming", label: "Thinking", local: true, at: nowS() };
  CS.messages.push(mine, live);
  CS.asked = true;   // from here the end is read from the question (chatEnd)
  drawLog(); scrollChat();
  try {
    // From Ask the coach: where it was asked and what it's about, so the server counts it
    // (chat_message_sent, source "ask") and the Coach finds the right run or session.
    const res = await chatPost("chat/send", { text, starter: !!starter, direct: true, ...(followup ? { followup } : {}),
      ...(ask ? { source: "ask", where: ask.where, ...(ask.context ? { context: ask.context } : {}) } : {}) });
    if (!res.ok || !(res.headers.get("content-type") || "").includes("event-stream") || !res.body) {
      const b = await res.json().catch(() => ({}));
      const err = new Error(b.error || "Daash didn't answer. Try again in a moment.");
      err.code = b.code; err.allowance = b.allowance;
      throw err;
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let cut;
      while ((cut = buffer.indexOf("\n\n")) >= 0) {
        const { event, data } = sseEvent(buffer.slice(0, cut));
        buffer = buffer.slice(cut + 2);
        if (event === "start") {
          mine.id = data.user_id; live.id = data.id;
          // One of today's messages used (the server counted it as it saved it).
          if (CS.allow) CS.allow = { ...CS.allow, used: Math.min(CS.allow.cap, CS.allow.used + 1), left: Math.max(0, CS.allow.left - 1) };
        }
        else if (event === "delta") { live.text += data.text || ""; live.label = null; }
        else if (event === "tool") live.label = data.label;
        else if (event === "pending") CS.messages.push({ id: data.id, role: "action", at: nowS(), text: data.text, status: "pending", tool: data.tool, diff: data.diff, workout: data.workout, date: data.date });
        else if (event === "retired") CS.messages.forEach((m) => { if (m.role === "action" && m.id === data.id) m.status = "expired"; });
        else if (event === "made") chatMadeEvent(data);
        else if (event === "handoff") CS.messages.push({ id: data.id, role: "handoff", at: nowS(), text: "", status: "shown", handoff: data });
        else if (event === "done") {
          live.status = data.status || "done"; live.text = live.text.trim();
          live.followups = Array.isArray(data.followups) ? data.followups : [];
          live.feel_for = data.feel_for || null;
        }
        else if (event === "error") { live.status = live.text ? "partial" : "failed"; CS.error = { message: data.message, retry: data.code !== "config" }; }
        drawLog();
      }
    }
    if (live.status === "streaming") {
      live.status = live.text ? "partial" : "failed";
      CS.error = CS.error || { message: "The answer stopped early. Try again?", retry: true };
    }
    live.local = false;
    if (proOut()) coachPaywall();
  } catch (e) {
    if (e instanceof SignedOut) { CS.busy = false; return route(); }
    if (e.code === "pro_required") {
      // Daash Pro (Dec 21): not sent. The message goes back in the box, and the Pro card takes the error's place.
      CS.messages = CS.messages.filter((m) => m !== mine && m !== live);
      CS.allow = e.allowance || CS.allow;
      if (!CS.pro) { try { CS.pro = (await api("chat")).pro || null; } catch (err) { /* the card still draws, without the offer */ } }
      coachPaywall();
      if (!starter) {
        CS.draft = text;
        const input = $("chat-input");
        // Sized once the log has been drawn again, so the box grows to the whole message.
        if (input && !input.value) { input.value = text; requestAnimationFrame(() => requestAnimationFrame(() => input.dispatchEvent(new Event("input")))); }
      }
      return;
    }
    live.status = live.text ? "partial" : "failed";
    live.local = typeof live.id !== "number";
    const offline = !navigator.onLine;
    CS.error = { message: offline ? "You're offline. Try again when you're back." : e.message, retry: e.code !== "cap" && e.code !== "empty" };
  } finally {
    live.label = null;
    CS.busy = false;
    drawLog();
    // The stream went while a change was being made: the server finishes it, so ask how it ended.
    if (CS.messages.some((m) => m.direct && m.status === "running")) setTimeout(chatSettleMade, 4000);
  }
}

// The plan's screens after a change the Coach made or undid: forget what they showed, then catch up.
function planMoved() {
  epoch++; inflight.clear(); cache.clear();
  ["plan", "today"].forEach((p) => fresh(p, true).catch(() => {}));
}

// "made" comes twice: as the change starts, then as it ended (one card, by its id).
function chatMadeEvent(data) {
  const had = CS.messages.find((m) => m.id === data.id && m.role === "action");
  if (had) Object.assign(had, data);
  else CS.messages.push({ ...data, role: "action", at: nowS() });
  if (data.status === "done") planMoved();
}

async function chatSettleMade() {
  try {
    const now = (await api("chat")).messages || [];
    CS.messages.filter((m) => m.direct && m.status === "running").forEach((m) => { const s = now.find((x) => x.id === m.id); if (s) Object.assign(m, s); });
    planMoved();
    drawLog();
  } catch (e) { /* the thread says how it ended when it's next opened */ }
}

async function chatUndo(id) {
  const m = CS.messages.find((x) => x.id === id && x.role === "action");
  if (!m || !m.undo || m.status !== "done") return;
  m.status = "running"; m.undoing = true;
  drawLog();
  try {
    const r = await api("chat/action", { method: "POST", body: JSON.stringify({ id, decision: "undo" }) });
    Object.assign(m, { status: r.status, undone: !!r.undone, undo: !!r.undo, partial: !!r.partial });
    CS.messages.push({ id: "r" + id, role: "assistant", text: r.message, status: "done", local: true, at: nowS() });
    planMoved();
    toast(r.undone ? "Undone." : "Only part of that was undone. Check your plan.");
  } catch (e) {
    if (e instanceof SignedOut) return route();
    m.status = "done";
    // The server says whether it can still be tried; no answer at all leaves the button.
    if (e.body && e.body.undo === false) m.undo = false;
    if (e.body && e.body.status === "undone") { m.status = "declined"; m.undone = true; m.undo = false; }
    toast(e.message);
  } finally { m.undoing = false; }
  drawLog();
}

async function chatAction(id, decision) {
  const m = CS.messages.find((x) => x.id === id && x.role === "action");
  if (!m || m.status !== "pending") return;
  m.status = "running";
  CS.asked = false;   // how it ended is said at the end
  drawLog();
  try {
    // Confirm changes the plan, so the app forgets what it showed (a POST does that); Decline changes nothing.
    const r = await api("chat/action", { method: "POST", body: JSON.stringify({ id, decision }), read: decision === "decline" });
    m.status = r.status;
    // Several changes on one card (Dec 22): the card now says how each one ended.
    if (r.text) m.text = r.text;
    m.partial = r.partial === true;
    if (decision === "confirm") {
      CS.messages.push({ id: "r" + id, role: "assistant", text: r.message, status: "done", local: true, at: nowS() });
      // The plan view catches up now, so Today and Plan show the change when opened.
      ["plan", "today"].forEach((p) => fresh(p, true).catch(() => {}));
      // "Done" only when the change was read back and matched (chat_pilot.readback); otherwise what is known.
      toast(m.partial ? "Some of the changes were made. The card says which."
        : NOTE_TOOLS.includes(m.tool) && r.verified === "yes" ? "Saved."
        : r.verified === "yes" ? "Done. Your plan is updated."
        : r.verified === "differs" ? "It went through, but it didn't read back the same. Check your plan."
        : `Sent to ${SRC()}. Check your plan to be sure.`);
    } else toast(r.message || "Cancelled.");
  } catch (e) {
    if (e instanceof SignedOut) return route();
    const status = e.body && e.body.status;
    m.status = status || "pending";
    if (e.body && e.body.text) m.text = e.body.text;
    if (status === "failed") CS.messages.push({ id: "r" + id, role: "assistant", text: e.message, status: "done", local: true, at: nowS() });
    toast(e.message);
  }
  drawLog();
}

// -- the workout builder (Dec 9) ---------------------------------------------------------------
// One workout, step by step, sent to the watch: from Plan's New workout, or from a workout the Coach
// proposed (Edit first on its card), so it can be changed before it goes. The same send the native
// app's editor uses: POST v1/watch/ops with the workout as daash.workout.v1, which the server checks
// whole (domain/workout.py) before anything reaches Garmin. A Coach card is then settled with
// chat/action {decision: "applied"}, so the thread says it was sent and it can't be confirmed twice.
// Distances and paces are typed in the person's own unit and kept in km underneath.
const WB_TYPES = [["warmup", "Warm-up"], ["interval", "Run"], ["recovery", "Recovery"], ["rest", "Rest"], ["cooldown", "Cool-down"]];
const WB_WORK = ["warmup", "interval", "cooldown"];
let WB = null;

function wbTemplate() {
  return { schema: "daash.workout.v1", name: "Intervals", sport: "running", steps: [
    { type: "warmup", distance_meters: MILES ? 1609 : 2000, open: true },
    { type: "repeat", times: 5, steps: [{ type: "interval", distance_meters: MILES ? 805 : 1000, open: true }, { type: "recovery", duration_seconds: 90 }] },
    { type: "cooldown", distance_meters: MILES ? 1609 : 2000, open: true }] };
}

// The phone's date, n days on, as YYYY-MM-DD.
function wbDay(n) {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function wbDays(pick) {
  const out = [];
  for (let i = 0; i < 14; i++) {
    const iso = wbDay(i);
    const d = new Date(iso + "T12:00:00");
    out.push([iso, i === 0 ? "Today" : i === 1 ? "Tomorrow" : d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" })]);
  }
  // A Coach workout for a day past the fortnight keeps its day.
  if (pick && !out.some(([iso]) => iso === pick) && pick >= wbDay(0)) {
    out.push([pick, new Date(pick + "T12:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" })]);
  }
  return out;
}

const wbClock = (s) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
// "4:30", "4:30 /km" or a plain number of minutes ("5") as seconds; null when it isn't one.
function wbSeconds(text, minutes) {
  const t = String(text || "").trim().replace(/\s*\/\s*(km|mi)$/i, "");
  const m = t.match(/^(\d{1,3}):([0-5]\d)$/);
  if (m) return Number(m[1]) * 60 + Number(m[2]);
  if (minutes && /^\d+(\.\d+)?$/.test(t)) return Math.round(Number(t) * 60);
  return null;
}
function wbPaceSecs(p) { const s = wbSeconds(p); return s == null ? null : s; }
// A pace per km as typed in the person's unit, and back.
const wbPaceShown = (p) => { const s = wbPaceSecs(p); return s == null ? "" : wbClock(MILES ? Math.round(s * KM_PER_MI) : s); };
const wbPaceKept = (typed) => { const s = wbSeconds(typed); return s == null ? null : wbClock(MILES ? Math.round(s / KM_PER_MI) : s); };
const wbDistShown = (m) => String(Math.round(m / (MILES ? 1609.344 : 1000) * 100) / 100);

function wbAt(path) {
  const [i, j] = path.split(".").map(Number);
  const top = WB.workout.steps[i];
  return j === undefined ? top : top.steps[j];
}
function wbList(path) {
  const parts = path.split(".").map(Number);
  return parts.length === 1 ? WB.workout.steps : WB.workout.steps[parts[0]].steps;
}

function wbLength(st) { return st.distance_meters != null ? "dist" : st.duration_seconds != null ? "time" : st.until_lap ? "lap" : "dist"; }
function wbTarget(st) {
  if (st.open) return "open";
  if (Array.isArray(st.pace)) return "pace";
  if (Array.isArray(st.hr)) return "hr";
  if (st.hr != null || st.power != null) return "kept";
  return "none";
}
function wbKeptWords(st) {
  if (st.hr && typeof st.hr === "object" && !Array.isArray(st.hr)) return `Heart rate under ${st.hr.max}`;
  if (typeof st.hr === "string") return `Heart rate zone ${st.hr.replace(/\D/g, "")}`;
  if (Array.isArray(st.power)) return `Power ${st.power[0]}–${st.power[1]} W`;
  return "As the Coach set it";
}

function wbStepRow(st, path) {
  const len = wbLength(st), tg = wbTarget(st);
  const p = esc(path);
  const typeSel = `<select class="field wb-sel" data-wb="type" data-path="${p}" aria-label="Step">${WB_TYPES.map(([v, l]) => `<option value="${v}" ${st.type === v ? "selected" : ""}>${l}</option>`).join("")}</select>`;
  const lenSel = `<select class="field wb-sel" data-wb="len" data-path="${p}" aria-label="How long">
      <option value="dist" ${len === "dist" ? "selected" : ""}>${U()}</option><option value="time" ${len === "time" ? "selected" : ""}>min</option>
      <option value="lap" ${len === "lap" ? "selected" : ""}>Lap button</option></select>`;
  const lenIn = len === "dist" ? `<input class="field wb-in" data-wb="dist" data-path="${p}" inputmode="decimal" aria-label="Distance in ${U()}" value="${esc(st.distance_meters ? wbDistShown(st.distance_meters) : "")}">`
    : len === "time" ? `<input class="field wb-in" data-wb="time" data-path="${p}" inputmode="numeric" aria-label="Time, minutes:seconds" placeholder="5:00" value="${esc(st.duration_seconds ? wbClock(st.duration_seconds) : "")}">` : "";
  const targets = [["open", "By feel"], ["pace", "Pace"], ["hr", "Heart rate"], ...(WB_WORK.includes(st.type) ? [] : [["none", "No target"]]), ...(tg === "kept" ? [["kept", wbKeptWords(st)]] : [])];
  const tgSel = `<select class="field wb-sel" data-wb="target" data-path="${p}" aria-label="Target">${targets.map(([v, l]) => `<option value="${v}" ${tg === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  const tgIn = tg === "pace" ? `<span class="wb-pair"><input class="field wb-in" data-wb="pace0" data-path="${p}" aria-label="Fastest pace per ${U()}" placeholder="4:30" value="${esc(wbPaceShown(st.pace[0]))}">
        <span aria-hidden="true">–</span><input class="field wb-in" data-wb="pace1" data-path="${p}" aria-label="Slowest pace per ${U()}" placeholder="4:40" value="${esc(wbPaceShown(st.pace[1]))}"><span class="meta">/${U()}</span></span>`
    : tg === "hr" ? `<span class="wb-pair"><input class="field wb-in" data-wb="hr0" data-path="${p}" inputmode="numeric" aria-label="Lowest heart rate" placeholder="140" value="${esc(st.hr[0] ?? "")}">
        <span aria-hidden="true">–</span><input class="field wb-in" data-wb="hr1" data-path="${p}" inputmode="numeric" aria-label="Highest heart rate" placeholder="155" value="${esc(st.hr[1] ?? "")}"><span class="meta">bpm</span></span>` : "";
  return `<div class="wb-step" data-step="${p}">
      <div class="wb-line">${typeSel}<button type="button" class="pill icon wb-x" data-wb="remove" data-path="${p}" aria-label="Remove this step">✕</button></div>
      <div class="wb-line">${lenIn}${lenSel}</div>
      <div class="wb-line">${tgSel}${tgIn}</div>
      ${st.note ? `<span class="meta">${esc(st.note)}</span>` : ""}</div>`;
}

function wbSteps() {
  return WB.workout.steps.map((st, i) => st.type === "repeat"
    ? `<div class="wb-repeat" data-step="${i}"><div class="wb-line"><label class="strong" for="wb-times-${i}">Repeat</label>
        <input id="wb-times-${i}" class="field wb-in wb-times" data-wb="times" data-path="${i}" inputmode="numeric" value="${esc(st.times)}"><span class="meta grow">times</span>
        <button type="button" class="pill icon wb-x" data-wb="remove" data-path="${i}" aria-label="Remove this repeat">✕</button></div>
      ${st.steps.map((x, j) => wbStepRow(x, `${i}.${j}`)).join("")}
      <button type="button" class="link-plain wb-add" data-wb="add-inner" data-path="${i}">Add a step to this repeat</button></div>`
    : wbStepRow(st, String(i))).join("");
}

// What stops a send, said as the one thing to fix. The server checks again, and says it if it finds more.
function wbProblem() {
  const w = WB.workout;
  if (!String(w.name || "").trim()) return "Give the workout a name.";
  if (!w.steps.length) return "Add a step.";
  const flat = [];
  w.steps.forEach((st) => {
    if (st.type === "repeat") {
      if (!(Number.isInteger(st.times) && st.times >= 2 && st.times <= 99)) flat.push(["Repeat 2 to 99 times.", null]);
      if (!st.steps.length) flat.push(["Add a step to the repeat, or remove it.", null]);
      st.steps.forEach((x) => flat.push([null, x]));
    } else flat.push([null, st]);
  });
  for (const [said, st] of flat) {
    if (said) return said;
    const name = (WB_TYPES.find(([v]) => v === st.type) || [, "step"])[1].toLowerCase();
    if (!(st.distance_meters > 0 || st.duration_seconds > 0 || st.until_lap)) return `Set how long the ${name} is.`;
    const tg = wbTarget(st);
    if (WB_WORK.includes(st.type) && tg === "none") return `Choose a target for the ${name}, or By feel.`;
    if (tg === "pace" && (wbPaceSecs(st.pace[0]) == null || wbPaceSecs(st.pace[1]) == null)) return `Set both paces for the ${name}, as 4:30.`;
    if (tg === "hr" && !(st.hr[0] > 60 && st.hr[1] <= 230 && st.hr[0] <= st.hr[1])) return `Set the ${name}'s heart rate between 61 and 230.`;
  }
  return null;
}

function wbView() {
  const days = wbDays(WB.date);
  return `<div class="wb-head"><span class="strong" id="sheet-title" style="font-size:18px;font-weight:700">${WB.coach ? "Edit the Coach's workout" : "New workout"}</span>
      <button type="button" class="pill" data-close>Cancel</button></div>
    <div class="wb-body stack">
      <label class="field-label" for="wb-name">Name</label>
      <input id="wb-name" class="field" maxlength="80" autocomplete="off" value="${esc(WB.workout.name || "")}">
      <label class="field-label" for="wb-date">Day</label>
      <select id="wb-date" class="field">${days.map(([iso, l]) => `<option value="${iso}" ${iso === WB.date ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>
      <span class="field-label">Steps</span>
      <div class="wb-steps stack-8" id="wb-steps">${wbSteps()}</div>
      <div class="pills"><button type="button" class="pill" data-wb="add-step">Add a step</button><button type="button" class="pill" data-wb="add-repeat">Add a repeat</button></div>
    </div>
    <span class="meta wb-problem" id="wb-problem" role="status" aria-live="polite">${esc(WB.problem || "")}</span>
    <button type="button" class="pill red tall" id="wb-send" ${WB.sending ? "disabled" : ""}>${WB.sending ? "Sending…" : "Send to watch"}</button>
    <span class="meta">${onGarmin() ? "It goes to your Garmin calendar now, and to the watch at its next sync." : `It goes on ${CAL()} now, ${TO_WRIST()}.`}</span>`;
}

function wbRedraw() {
  const box = $("wb-steps");
  if (!box) return;
  box.innerHTML = wbSteps();
}

function wbEdited() { WB.dirty = true; WB.problem = null; const pr = $("wb-problem"); if (pr) pr.textContent = ""; }

// A select changed or a step was added or removed: the model moves, and the steps are drawn again.
function wbChoose(el) {
  const kind = el.dataset.wb, path = el.dataset.path;
  if (kind === "add-step") { WB.workout.steps.push({ type: "interval", distance_meters: MILES ? 1609 : 1000, open: true }); }
  else if (kind === "add-repeat") {
    WB.workout.steps.push({ type: "repeat", times: 4, steps: [{ type: "interval", distance_meters: MILES ? 402 : 400, open: true }, { type: "recovery", duration_seconds: 60 }] });
  } else if (kind === "add-inner") wbAt(path).steps.push({ type: "recovery", duration_seconds: 60 });
  else if (kind === "remove") { const list = wbList(path); list.splice(Number(path.split(".").pop()), 1); }
  else {
    const st = wbAt(path);
    if (kind === "type") {
      st.type = el.value;
      if (WB_WORK.includes(st.type) && wbTarget(st) === "none") st.open = true;
      if (st.type === "rest" || st.type === "recovery") { delete st.open; }
    } else if (kind === "len") {
      delete st.distance_meters; delete st.duration_seconds; delete st.until_lap;
      if (el.value === "dist") st.distance_meters = MILES ? 1609 : 1000;
      else if (el.value === "time") st.duration_seconds = 300;
      else st.until_lap = true;
    } else if (kind === "target") {
      if (el.value === "kept") return;
      delete st.open; delete st.pace; delete st.hr; delete st.power;
      if (el.value === "open") st.open = true;
      else if (el.value === "pace") st.pace = ["", ""];
      else if (el.value === "hr") st.hr = [null, null];
    } else return;
  }
  wbEdited();
  wbRedraw();
  const again = path && document.querySelector(`#wb-steps [data-wb="${kind}"][data-path="${path}"]`);
  if (again) again.focus();
}

// A box typed in: the model takes it, nothing is drawn again, so the cursor stays where it is.
function wbType(el) {
  const kind = el.dataset.wb, st = wbAt(el.dataset.path);
  const v = el.value.trim();
  if (kind === "times") { st.times = /^\d+$/.test(v) ? Number(v) : NaN; }
  else if (kind === "dist") { const n = Number(v.replace(",", ".")); st.distance_meters = v && n > 0 ? Math.round(n * (MILES ? 1609.344 : 1000)) : 0; }
  else if (kind === "time") { st.duration_seconds = wbSeconds(v, true) || 0; }
  else if (kind === "pace0" || kind === "pace1") { st.pace[kind === "pace0" ? 0 : 1] = wbPaceKept(v) || ""; }
  else if (kind === "hr0" || kind === "hr1") { st.hr[kind === "hr0" ? 0 : 1] = /^\d+$/.test(v) ? Number(v) : null; }
  wbEdited();
}

// The workout as sent: daash.workout.v1, the fields the editor holds and nothing half-typed.
function wbClean() {
  const w = WB.workout;
  const step = (st) => {
    const out = { type: st.type };
    if (st.distance_meters > 0) out.distance_meters = st.distance_meters;
    else if (st.duration_seconds > 0) out.duration_seconds = st.duration_seconds;
    else if (st.until_lap) out.until_lap = true;
    if (st.open) out.open = true;
    else if (Array.isArray(st.pace)) out.pace = [st.pace[0], st.pace[1]];
    else if (st.hr != null) out.hr = st.hr;
    else if (st.power != null) out.power = st.power;
    if (st.note) out.note = st.note;
    return out;
  };
  return { schema: "daash.workout.v1", name: String(w.name || "").trim().slice(0, 80), sport: "running",
    ...(w.description ? { description: w.description } : {}),
    steps: w.steps.map((st) => (st.type === "repeat" ? { type: "repeat", times: st.times, steps: st.steps.map(step) } : step(st))) };
}

function wbSay(problem) {
  WB.problem = problem;
  const pr = $("wb-problem");
  if (pr) pr.textContent = problem || "";
}

async function wbSend(close) {
  if (WB.sending) return;
  const problem = wbProblem();
  if (problem) return wbSay(problem);
  // One id a send: kept for a try again of the same workout after Garmin didn't answer (the server
  // writes nothing twice for it), a new one once anything was changed or the server said no.
  if (!WB.opId || WB.dirty) WB.opId = `web-build:${WB.sid}:${WB.date}@${Date.now().toString(36)}:0`;
  WB.dirty = false;
  WB.sending = true;
  const btn = $("wb-send");
  if (btn) { btn.disabled = true; btn.textContent = "Sending…"; }
  const done = () => { WB.sending = false; if (btn) { btn.disabled = false; btn.textContent = "Send to watch"; } };
  let answer;
  try {
    answer = await api("v1/watch/ops", { method: "POST", body: JSON.stringify({ id: WB.opId, kind: "add", session_id: WB.sid, date: WB.date, workout: wbClean() }) });
  } catch (e) {
    if (e instanceof SignedOut) return route();
    done();
    // Garmin didn't answer (watch_failed): the same id is tried again. Anything else was a no.
    if (!(e.body && e.body.watch_failed)) WB.opId = null;
    return wbSay(e.message);
  }
  done();
  if (answer.refused) { WB.opId = null; return wbSay(answer.refused); }
  const coach = WB.coach, name = wbClean().name;
  track("workout_built", { source: coach ? "coach" : "plan", edited: !!WB.touched });
  WB = null;
  close();
  usefulMoment();
  toast(onGarmin() ? `${name} is on your Garmin calendar. The watch gets it at its next sync.` : `${name} is on ${CAL()}, ${TO_WRIST()}.`);
  if (coach) {
    const m = CS.messages.find((x) => x.id === coach && x.role === "action");
    if (m) { m.status = "done"; drawLog(); }
    try {
      const r = await api("chat/action", { method: "POST", body: JSON.stringify({ id: coach, decision: "applied" }) });
      if (r.message) CS.messages.push({ id: "r" + coach, role: "assistant", text: r.message, status: "done", local: true, at: nowS() });
      drawLog();
    } catch (e) { /* an older server: the workout is on Garmin all the same */ }
  }
  ["plan", "today"].forEach((p) => fresh(p, true).catch(() => {}));
  if (document.body.dataset.screen === "plan") route(true);
}

// Open the builder: a new workout from Plan, or the Coach's proposed one (its card's id, workout and day).
function openBuilder(from = {}) {
  const given = from.workout && Array.isArray(from.workout.steps) ? JSON.parse(JSON.stringify(from.workout)) : null;
  const today = wbDay(0);
  WB = { workout: given || wbTemplate(), date: from.date && from.date >= today ? from.date : given ? today : wbDay(1),
    coach: from.coach || null, sid: `web-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`,
    opId: null, dirty: false, sending: false, problem: null, touched: false };
  if (!Array.isArray(WB.workout.steps)) WB.workout.steps = [];
  sheet(wbView(), (holder, close) => {
    holder.querySelector(".sheet").classList.add("wb");
    const name = $("wb-name");
    name.oninput = () => { WB.workout.name = name.value; WB.touched = true; wbEdited(); };
    $("wb-date").onchange = (e) => { WB.date = e.target.value; WB.dirty = true; };
    holder.addEventListener("change", (e) => {
      const el = e.target.closest("select[data-wb]");
      if (el) { WB.touched = true; wbChoose(el); }
    });
    holder.addEventListener("input", (e) => {
      const el = e.target.closest("input[data-wb]");
      if (el) { WB.touched = true; wbType(el); }
    });
    holder.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-wb]");
      if (b) { WB.touched = true; wbChoose(b); }
    });
    $("wb-send").onclick = () => wbSend(close);
  });
}

document.addEventListener("click", (e) => {
  const b = e.target.closest && e.target.closest("[data-new-workout]");
  if (!b) return;
  e.preventDefault();
  if (ST) ST.newWorkout(() => openBuilder({}));
  else openBuilder({});
});

async function chatFeedback(id, value) {
  const m = CS.messages.find((x) => x.id === id && x.role === "assistant");
  if (!m) return;
  const before = m.feedback;
  m.feedback = value;
  drawLog();
  try {
    await api("chat/feedback", { method: "POST", body: JSON.stringify({ id, value }), read: true });
    // A thumbs-down asks, once and lightly, what was wrong; a thumbs-up closes the box.
    m.reasonOpen = value === "down" && before !== "down"; m.reasonSent = false;
    if (m.reasonOpen) { m.reasonDraft = ""; m.reasonCode = ""; }
    drawLog();
  } catch (e) { if (e instanceof SignedOut) return route(); m.feedback = before; drawLog(); toast(e.message); }
}

// -- routing ------------------------------------------------------------------

async function route(stay) {
  if (reloadIfOutdated()) return;
  calm = stay === true;
  $("sheet").innerHTML = "";
  $("screen").classList.remove("stale");
  // A link from scripts/app_dev.py carries a local token, so the demo opens signed in.
  const dev = location.hash.match(/dev-token=([\w-]+)/);
  if (dev) {
    token.save({ access_token: dev[1] });
    history.replaceState(null, "", "/app/#/today");
  }
  const handed = await handOff();
  if (handed && handed.other) return switchView(handed);
  if (handed && handed.fresh) return signInView(handed.message, "fresh", "", handed.fresh, handed.source);
  if (handed) return signInView(handed);
  if (!token.access) { if (ST) ST.signedOut(); return signInView(); }
  pwaOpen();
  askFeatures();
  loadStrength().catch(() => {});
  const [path, query] = (location.hash.replace(/^#\/?/, "") || "today").split("?");
  const params = new URLSearchParams(query || "");
  const [screen, arg] = path.split("/");
  const wide = desktop();
  document.body.classList.toggle("desk", wide);
  document.body.dataset.screen = screen || "today";
  const panelled = wide && (screen === "session" || screen === "run");
  // The screen being left stops drawing (Jan 1): Coach never said it had taken over, so Progress's answer, arriving
  // after the tap, was drawn on Coach. Not for a desktop panel, which opens beside a screen that stays.
  if (!panelled) showing += 1;
  if (!panelled) { $("panel").hidden = true; $("panel").innerHTML = ""; if (!calm) window.scrollTo(0, 0); }
  if (screen === "strength") {
    if (!stRoute) {
      showing += 1;
      loading();
      try { await loadStrength(); } catch { return failed("Couldn't open strength workouts. Check your connection.", () => location.reload()); }
      if (whereNow()[0] !== "strength") return;
    }
    return stRoute(screen, whereNow()[1], params);
  }
  if (stRoute) stRoute(screen, [], params);
  if (screen === "session" && /^\d{4}-\d{2}-\d{2}$/.test(arg || "")) return wide ? showPanel("session", arg, params) : showSession(arg, params);
  if (screen === "run" && /^\d+$/.test(arg || "")) return wide ? showPanel("run", arg, params) : showRun(arg, params);
  if (screen === "plan") return showPlan(arg === "block" ? "block" : "week", params);
  if (screen === "confidence") return showConfidence(params);
  if (screen === "progress") return showProgress(params);
  if (screen === "crew") return showCrew(params);
  if (screen === "you") return arg === "runs" ? showActivities() : showYou();
  // #/coach is the same screen, by its name in the pilot.
  if (screen === "chat" || screen === "coach") {
    if (CHAT) return showChat();
    // Not on for this person: Today, with nothing left in the address to say Chat exists.
    history.replaceState(null, "", "/app/#/today");
    document.body.dataset.screen = "today";
    return showToday();
  }
  if (screen === "build") return showBuild(arg, params);
  if (screen === "plan-chat") return showPlanChat(params);
  return showToday();
}

// Back from the background (a home-screen app left open overnight, a tab
// switched back to): the screen catches up on its own, without the skeleton,
// once it has been away a minute or the day has turned (Nov 13).
const RESUME_AFTER_MS = 60 * 1000;
let awayAt = 0, awayDay = "";
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { awayAt = Date.now(); awayDay = serverDay(); return; }
  if (reloadIfOutdated()) return;
  if (!awayAt || !token.access) return;
  const long = Date.now() - awayAt >= RESUME_AFTER_MS || serverDay() !== awayDay;
  awayAt = 0;
  const screen = document.body.dataset.screen;
  if (!long || dragging || document.querySelector("dialog[open]") || $("sheet").innerHTML) return;
  if (["today", "plan", "progress", "crew", "you"].includes(screen)) { giveUpWaiting(); route(true); }
});

// -- pull to refresh (Nov 13) -----------------------------------------------
// At the top of a screen, pulling down drags the page with some resistance and
// draws a ring that fills as it goes; past the line it gives a tick (where the
// phone can), and letting go spins the ring while Garmin's latest comes in,
// then shows a check and springs back. The browser's own pull (Chrome's reload)
// is held off by overscroll-behavior in the CSS.
const PULL_AT = 72, PULL_MAX = 128, PULL_LEAST_MS = 450, PULL_DONE_MS = 260;
function pullToRefresh() {
  const ring = document.createElement("div");
  ring.id = "ptr";
  ring.setAttribute("aria-hidden", "true");
  ring.innerHTML = `<svg class="ptr-ring" viewBox="0 0 32 32" width="26" height="26"><circle class="track" cx="16" cy="16" r="11"/><circle class="arc" cx="16" cy="16" r="11" pathLength="100"/></svg><span class="tick-done">${ICON.check(16)}</span>`;
  document.body.appendChild(ring);
  const live = document.createElement("p");
  live.className = "sr-only"; live.setAttribute("role", "status");
  document.body.appendChild(live);
  const arc = ring.querySelector(".arc");
  let y0 = null, x0 = 0, dy = 0, busy = false, armed = false, t0 = 0, onRow = false;
  // Rubber band: the further it goes, the harder it pulls back.
  const band = (d) => PULL_MAX * (1 - Math.exp(-d / (PULL_MAX * 1.6)));
  const spring = "cubic-bezier(.2, .9, .25, 1.12)";
  const place = (d, animate) => {
    const screen = $("screen");
    const t = animate ? `transform .5s ${spring}` : "none";
    screen.style.transition = t;
    screen.style.transform = d ? `translate3d(0, ${d}px, 0)` : "";
    const p = Math.min(1, d / PULL_AT);
    ring.style.transition = animate ? `transform .5s ${spring}, opacity .3s ease` : "none";
    ring.style.opacity = d ? String(Math.min(1, p * 1.5)) : "0";
    ring.style.transform = `translate3d(-50%, ${Math.round(d * 0.62) - 44}px, 0) scale(${(0.7 + 0.3 * p).toFixed(3)})`;
    if (!busy) { arc.style.strokeDasharray = `${(p * 86).toFixed(1)} 100`; ring.querySelector(".ptr-ring").style.transform = `rotate(${Math.round(p * 220)}deg)`; }
  };
  const blocked = () => busy || !token.access || desktop() || dragging || document.querySelector("dialog[open]") ||
    $("sheet").innerHTML || ["build", "chat"].includes(document.body.dataset.screen) || window.scrollY > 0;
  addEventListener("touchstart", (e) => {
    if (e.touches.length !== 1 || blocked()) { y0 = null; return; }
    y0 = e.touches[0].clientY; x0 = e.touches[0].clientX; dy = 0; armed = false;
    t0 = Date.now(); onRow = !!(e.target.closest && e.target.closest("[data-movable]"));
  }, { passive: true });
  addEventListener("touchmove", (e) => {
    if (y0 === null) return;
    const down = e.touches[0].clientY - y0, across = Math.abs(e.touches[0].clientX - x0);
    // Scrolling up, sideways, or a row held long enough to lift (holdToMove): not a pull.
    const held = dy === 0 && onRow && Date.now() - t0 >= HOLD_MS - 60;
    if ((dy === 0 && (down <= 0 || across > down)) || held || dragging || window.scrollY > 0) {
      if (dy) place(0, true);
      y0 = null; return;
    }
    e.preventDefault();
    dy = band(down);
    place(dy, false);
    if (!armed && dy >= PULL_AT) { armed = true; ring.classList.add("armed"); navigator.vibrate?.(8); }
    else if (armed && dy < PULL_AT) { armed = false; ring.classList.remove("armed"); }
  }, { passive: false });
  const release = async () => {
    if (y0 === null) return;
    y0 = null;
    if (dy < PULL_AT) { place(0, true); return; }
    busy = true;
    ring.classList.add("spin");
    place(PULL_AT * 0.78, true);
    live.textContent = "Refreshing";
    const began = Date.now();
    pullFresh = document.body.dataset.screen || "today";
    giveUpWaiting();
    try { await route(true); } catch { /* the screen says what went wrong */ } finally { pullFresh = null; }
    await new Promise((ok) => setTimeout(ok, Math.max(0, PULL_LEAST_MS - (Date.now() - began))));
    ring.classList.add("done");
    live.textContent = "Up to date";
    await new Promise((ok) => setTimeout(ok, PULL_DONE_MS));
    place(0, true);
    setTimeout(() => { ring.classList.remove("spin", "done", "armed"); busy = false; }, 500);
  };
  addEventListener("touchend", release);
  addEventListener("touchcancel", release);
}

async function start() {
  let message = null;
  if (location.pathname.startsWith("/app/callback")) message = await finishSignIn();
  window.addEventListener("hashchange", route);
  if (message) signInView(message); else route();
  watchViewport();
  pullToRefresh();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/app/sw.js", { scope: "/app/" }).catch(() => {});
}

start();
