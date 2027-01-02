// Progress in the web app: how training is going, over weeks. Every number, headline and chart scale is worked out by the
// native app's own model, in progress-core.js, which is made from its files (mobile/scripts/progress-web.js), so both apps
// say the same; this file only draws them, in the same order as mobile/src/features/progress/ProgressView.tsx.
//
// app.js loads both the first time Progress is opened and calls start() with what it shares. Goal confidence is its own
// answer (the confidence screen's), read beside this one.

let C, H;
let esc;
/** What the runner has opened here, kept across redraws and forgotten when they leave: see open(). */
let at = null;

export function start(core, helpers) {
  C = core; H = helpers; esc = H.esc;
  document.addEventListener("click", clicked);
  let was = window.innerWidth;
  window.addEventListener("resize", () => { if (window.innerWidth !== was) { was = window.innerWidth; fit(); } });
}

/** Whether a visit has begun: the first one can be drawn by a redraw, when what Coach offers arrives while this file loads. */
export const opened = () => at !== null;

/** A visit to the screen: nothing open, or (#/progress?open=easy|quality|long) every section open on that Fitness tab. */
export function open(tab) {
  const known = ["easy", "quality", "long"].includes(tab) ? tab : null;
  at = { tab: known, kind: null, more: new Set(known ? ["volume", "fitness"] : []), week: null, long: null, rep: null, plan: null, load: null, easy: null, tiles: {}, records: false, recap: false,
    trend: "km", range: null, bar: null, steady: null, est: null, recaps: false };
}

/** A sentence the model wrote in km, in the runner's own unit. */
const t = (text) => esc(C.unitText(String(text ?? "")));
const units = () => C.setUnits(H.miles() ? "mi" : "km");

/** The screen's model from the server's answer; an answer short of a part is read as one without it. */
export function model(d) {
  units();
  return C.buildProgress({ plan: d.plan || null, runs: Array.isArray(d.runs) ? d.runs : [], missing: Array.isArray(d.missing) ? d.missing : [], today: d.today || H.today(), deeper: d.deeper });
}
export const askAgainIn = (plan, asked) => C.askAgainIn(plan, asked);
export const seen = (vm, also) => C.sectionsSeen(vm, also);

// -- the screen ---------------------------------------------------------------------------------------------------------

/** goal: { answer, settled } from the confidence endpoint. strength: its card, or "". ask: the Coach's button for a question, or null. */
export function view(d, vm, { goal, strength, ask, source }) {
  const top = [
    vm.problem ? `<div class="card pad" id="pg-problem" role="status"><span class="meta pg-body">${esc(vm.problem)}</span></div>` : "",
    vm.empty && !strength ? `<div class="card pad" id="pg-empty"><span class="meta pg-body">${esc(C.EMPTY_WORDS)}</span></div>` : "",
    goal.answer ? confidence(goal.answer) : goal.settled ? garminEstimate(vm) : `<div class="skeleton pg-wait" aria-hidden="true"></div>`,
    vm.plan ? planStrip(vm.plan) : "",
    vm.tiles.length ? `<section class="pg-tiles" aria-label="The last weeks in numbers">${vm.tiles.map(tile).join("")}</section>` : "",
    vm.recap ? recap(vm.recap) : "",
    vm.week ? week(vm.week) : "",
    vm.volume ? volume(vm.volume, ask) : "",
  ];
  const rest = [
    vm.fitness ? fitness(vm.fitness, vm.first) : "",
    vm.coming.length ? coming(vm.coming) : "",
    strength,
    vm.load ? load(vm.load) : "",
    vm.records.length ? records(vm.records) : "",
  ];
  const head = `<header class="stack-tight">${vm.label ? `<span class="kicker">${esc(vm.label)}</span>` : ""}<h1 class="headline">Progress</h1>
    <span class="credit">${esc(source)}</span>${vm.sync ? `<span class="meta">${esc(vm.sync)}</span>` : ""}</header>`;
  // Two columns on a computer, when there is something for the second.
  const added = vm.deeper ? deeper(vm.deeper) : "";
  if (H.desktop() && rest.some(Boolean)) return `${head}<div class="desk-plan"><div class="stack pg-col">${top.join("")}</div><div class="stack pg-col">${rest.join("")}</div></div>${added}`;
  return head + top.join("") + rest.join("") + added;
}

const kicker = (text) => `<h2 class="kicker pg-kicker">${esc(text)}</h2>`;
/** The longer words under a card, behind one button. */
const more = (key, label, html) => `<div class="pg-more"><button type="button" class="pg-toggle" data-pg="more" data-key="${key}" aria-expanded="${at.more.has(key)}">${esc(label)}<span class="pg-turn" aria-hidden="true">${H.ICON.down()}</span></button>
    ${at.more.has(key) ? `<div class="stack-8 pg-detail" id="pg-more-${key}">${html}</div>` : ""}</div>`;
const mark = `<span class="pg-bang" aria-hidden="true">!</span>`;
const key = (items) => `<div class="legend" aria-hidden="true">${items.map(([shape, word]) => `<span><i class="pg-k ${shape}"></i>${t(word)}</span>`).join("")}</div>`;

/** The summary, opening the full screen. An answer without a version is the old one (confidence_switch.py), with its own words. */
function confidence(a) {
  const e = a.estimate, goal = a.goal && a.goal.said;
  const cell = (label, value) => `<div class="stack-tight"><span class="meta">${label}</span><span class="confv1-est">${esc(value)}</span></div>`;
  const inside = a.version
    ? `<span class="conf-score"><span class="conf-band ${esc(a.band || "")}">${esc(a.band_said || a.headline || "")}</span>${a.score_said ? `<span class="meta">Readiness <span class="conf-n">${esc(a.score_said)}</span> of 100</span>` : ""}</span>
      ${e || goal ? `<div class="pg-figs two">${e ? cell("Estimate now", e.said) : ""}${goal ? cell("Your goal", goal) : ""}</div>` : ""}
      ${a.gap ? `<span class="pg-body">${esc(a.gap.line)}</span>` : ""}`
    : `${a.state === "ok" && a.score_said ? `<span class="confv1-score"><span class="confv1-n">${esc(a.score_said)}<span class="conf-of"> of 100</span></span><span class="confv1-band ${esc(a.band || "")}">${esc(a.band_said || "")}</span></span>`
      : a.band_said || a.headline ? `<span class="confv1-band">${esc(a.band_said || a.headline)}</span>` : ""}
      ${e && e.said ? `<span class="pg-body">Daash estimate ${esc(e.said)}${e.range_said ? ` (${esc(e.range_said)})` : ""}</span>` : ""}
      ${a.honest ? `<span class="meta">${esc(a.honest)}</span>` : ""}`;
  const race = a.race ? [a.race.name, a.race.distance, !a.version && a.race.target ? `Target ${a.race.target}` : null].filter(Boolean).join(" · ") : "";
  return `<a class="card pad stack pg-goal" id="pg-goal" href="#/confidence?from=progress">
    <span class="section-head"><span class="pro-head"><span class="kicker">Goal confidence</span>${a.locked ? "" : H.proMark()}</span>${H.ICON.right(16, "var(--muted)")}</span>
    ${race ? `<span class="meta">${esc(race)}</span>` : ""}${inside}
    ${a.locked ? `${a.teaser && a.teaser.gap_line ? `<span class="pg-body">${esc(a.teaser.gap_line)}</span>` : ""}<span class="pro-head" id="pg-locked"><span class="meta">${esc((a.teaser && a.teaser.hook) || "Pro shows why, and what to change.")}</span>${H.proBadge()}</span>` : ""}</a>`;
}

/** Garmin's own prediction, only when goal confidence has no answer. */
function garminEstimate(vm) {
  const g = vm.estimate;
  if (!g || g.kind !== "garmin") return "";
  return `<section class="card pad stack" id="pg-garmin">${kicker(vm.raceLabel)}${g.distance ? `<span class="meta">${esc(g.distance)}</span>` : ""}
    <div class="pg-figs two"><div><span class="confv1-est">${esc(g.value)}</span><span class="meta">Garmin’s estimate</span></div>
      ${g.target ? `<div><span class="confv1-est">${esc(g.target)}</span><span class="meta">Your target</span></div>` : ""}</div>
    ${g.note ? `<span class="meta">${esc(g.note.charAt(0).toUpperCase() + g.note.slice(1))}</span>` : ""}</section>`;
}

function planStrip(p) {
  const on = (p.bars || []).find((b) => b.start === at.plan), link = p.bars && C.planLink(p, at.plan);
  return `<section class="card pad stack" id="pg-plan">${kicker("Your plan")}
    <div class="stack-tight"><span class="strong">${esc(p.title)}</span>${p.next ? `<span class="meta">${esc(p.next)}</span>` : ""}</div>
    ${p.bars ? readout("plan", on && C.planWeekText(on), "a bar to see that week") : ""}${chart("plan", p.spoken)}
    ${link ? `<a class="link-plain pg-week" id="pg-plan-open" href="#/plan?week=${esc(link.start)}">${esc(link.label)} ${H.ICON.right(14)}</a>` : ""}</section>`;
}

function tile(x) {
  // A tile with a bar a week: a tapped one turns the figure and the line under it into that week's, so nothing moves.
  const bars = x.viz && x.viz.kind === "bars" ? x.viz.bars : null, on = bars && bars.find((b) => b.start === at.tiles[x.key]);
  const f = on ? on.week : C.tileFigures(x), sub = on ? on.week.sub : x.sub, unit = [f.of, f.unit].filter(Boolean).join(" ");
  // A tile about one run (Longest run) is a link to that run's page, which goes back to Progress. Only a Garmin
  // activity id opens there (the sample's made-up runs don't).
  const link = x.runId && /^\d+$/.test(x.runId);
  const tag = link ? `a href="#/run/${encodeURIComponent(x.runId)}?from=progress"` : "div";
  return `<${tag} class="card pg-tile${link ? " pg-tile-link" : ""}" id="pg-tile-${esc(x.key)}"><span class="sr-only">${t(x.spoken)}${x.diff ? `. ${esc(C.diffWords(x.diff, H.miles()))}` : ""}${link ? ". Opens the run" : ""}</span>
    <div aria-hidden="true"><span class="pg-tile-head"><span class="meta">${esc(x.label)}</span>${link ? H.ICON.right(16, "var(--muted)") : ""}</span>
    <span class="pg-value ${(on ? on.is === "over" : x.tone === "warn") ? "warn" : ""}">${esc(f.value)}${unit ? ` <small>${esc(unit)}</small>` : ""}</span>
    ${bars ? roomFor([x.sub, ...bars.map((b) => b.week.sub)], sub) : sub ? `<span class="meta">${t(sub)}</span>` : ""}
    ${x.diff ? `<span class="meta">${esc(C.diffWords(x.diff, H.miles()))}</span>` : ""}
    ${bars ? tileBars(x.key, bars, on) : x.viz ? picture(x.viz) : ""}
    ${x.note ? `<span class="pg-note ${esc(x.note.tone)}">${t(x.note.text)}</span>` : ""}</div></${link ? "a" : "div"}>`;
}

/** One of several lines, in the room the tallest of them needs: swapping them never moves what is under it. */
const roomFor = (lines, now) => `<span class="pg-room">${[...new Set(lines.filter(Boolean))].map((l) => `<span class="meta${l === now ? "" : " off"}">${t(l)}</span>`).join("")}</span>`;

const tileHint = (on) => { const all = H.desktop() ? C.TILE_HINT.all.replace("Tap", "Click") : C.TILE_HINT.all; return roomFor([all, C.TILE_HINT.one], on ? C.TILE_HINT.one : all); };

/** A tile's bar a week, each in a column tall enough to tap. */
const tileBars = (name, bars, on) => `<span class="pg-bars">${bars.map((b) => `<span data-pg="tile" data-key="${esc(name)}" data-week="${esc(b.start)}"><i class="${esc(b.is)}${on && on !== b ? " dim" : ""}" style="height:${Math.max(3, Math.round(b.h * 30))}px"></i></span>`).join("")}</span>${tileHint(on)}`;

/** A tile's small picture: decoration, its words say what it shows. */
function picture(v) {
  if (v.kind === "split") return `<span class="pg-split"><i class="bg-easy" style="flex:${v.easy}"></i><i class="bg-rec" style="flex:${v.mid}"></i><i class="bg-hard" style="flex:${v.hard}"></i></span>`;
  if (v.kind === "goal") return `<span class="pg-reach"><i style="width:${Math.round(v.done * 100)}%"></i></span>`;
  const w = 140, h = 28, lo = Math.min(...v.points), span = Math.max(...v.points) - lo || 1;
  const pts = v.points.map((p, i) => [2 + (i * (w - 4)) / Math.max(1, v.points.length - 1), h - 3 - ((p - lo) / span) * (h - 6)]);
  const [x, y] = pts[pts.length - 1], tone = v.tone === "good" ? "var(--easy)" : v.tone === "warn" ? "var(--hard)" : "var(--muted)";
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><polyline points="${pts.map((p) => p.map((n) => n.toFixed(1)).join(",")).join(" ")}" fill="none" stroke="${tone}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/><circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3" fill="${tone}"/></svg>`;
}

const recap = (r) => `<section class="pg-recap" id="pg-recap"><button type="button" class="pg-toggle" data-pg="recap" aria-expanded="${at.recap}">Month recap · ${esc(r.month)}<span class="pg-turn" aria-hidden="true">${H.ICON.down()}</span></button>
    ${at.recap ? `<p class="pg-body" id="pg-recap-text">${t(r.text)}</p>` : ""}</section>`;

/** The line above a chart that can be tapped: what was picked, or how to pick. Its room is kept whether or not it is
 * filled, two lines where the words can run to two, so the bars under it never move; the words sit next to the chart. */
const readout = (name, picked, hint, short) => `<div class="pg-read${short ? " short" : ""}" aria-hidden="true"><span class="${picked ? "pg-body" : "meta"}" id="pg-${name}-read">${picked ? esc(picked) : `${H.desktop() ? "Click" : "Tap"} ${hint}`}</span></div>`;

/** This week against last week: three figures, each over last week's. */
const week = (w) => `<section class="card pad stack" id="pg-week" style="gap:12px">${kicker(C.WEEK_TITLE)}<span class="sr-only">${t(w.spoken)}</span>
    <div class="pg-figs" aria-hidden="true">${w.rows.map((r) => `<div><span class="meta">${esc(r.label)}</span><span class="st-fig">${t(r.value)}</span><span class="meta">${t(r.last)}</span></div>`).join("")}</div></section>`;

// -- what Daash Pro adds ------------------------------------------------------------------------------------------------
// Free's answer holds each section's title and one line, so a locked row has nothing behind it to show.

function deeper(d) {
  const hint = d.hint ? `<p class="meta pg-hint" id="pg-hint">${esc(d.hint.text.replace(/ Import older runs with a Garmin CSV\.$/, ""))}${d.hint.href && /^https?:/.test(d.hint.href) ? ` <a href="${esc(d.hint.href)}" target="_blank" rel="noopener">Import older runs with a Garmin CSV</a>` : ""}</p>` : "";
  if (d.locked) {
    const rows = d.sections.map((s) => `<li><button type="button" data-pg="locked" data-key="${esc(s.key)}" data-deeper="${esc(s.key)}" data-lock><span class="pro-lock">${H.lock()}</span>
        <span class="grow"><span class="strong">${esc(s.title)}</span><span class="meta">${t(s.headline)}</span></span>${H.proBadge()}</button></li>`).join("");
    return `<div class="stack pg-deeper">${rows ? `<ul class="card pg-locked" id="pg-locked-sections">${rows}</ul>` : ""}
      ${d.card ? `<section class="card pad stack pro-card" id="pg-pro" aria-labelledby="pg-pro-title"><div class="stack-tight" style="gap:6px">${H.proBadge()}<h2 class="pro-title" id="pg-pro-title">${esc(d.card.title)}</h2><span class="meta">${esc(d.card.text)}</span></div>${H.proBuy()}</section>` : ""}${hint}</div>`;
  }
  const cards = d.sections.map((s) => [s, `<section class="card pad stack pg-card" id="pg-pro-${esc(s.key)}" data-deeper="${esc(s.key)}"><div class="pro-head">${kicker(s.title)}${H.proBadge()}</div>${OPEN[s.key](s)}</section>`]);
  const col = (n) => cards.filter((_, i) => i % 2 === n).map(([, html]) => html).join("");
  const body = H.desktop() && cards.length > 1 ? `<div class="desk-plan"><div class="stack pg-col">${col(0)}</div><div class="stack pg-col">${col(1)}</div></div>` : cards.map(([, html]) => html).join("");
  return `<div class="stack pg-deeper">${body}${hint}</div>`;
}
const section = (vm, name) => vm.deeper.sections.find((s) => s.key === name);
const chips = (label, name, all, on) => `<div class="pg-chips" role="group" aria-label="${label}">${all.map((x) => `<button type="button" class="pg-chip ${x.key === on ? "on" : ""}" aria-pressed="${x.key === on}" data-pg="${name}" data-key="${x.key}">${x.label}</button>`).join("")}</div>`;
const trendOf = (s) => { const range = C.rangeOf(s.weeks, at.range); return { range, bars: C.trendBars(s.weeks, range, at.trend, H.today()) }; };

const OPEN = {
  trends(s) {
    const { range, bars } = trendOf(s), ranges = C.trendRanges(s.weeks), on = bars.find((b) => b.start === at.bar), note = C.trendNote(bars, at.trend);
    const points = s.pace ? C.paceInRange(s.pace, range, H.today()) : [], month = points.find((p) => p.date === at.steady);
    return `${ranges.length > 1 ? `<div class="segmented pg-seg" role="group" aria-label="Range" style="grid-template-columns:repeat(${ranges.length},1fr)">${ranges.map((r) => `<button type="button" class="${r.key === range ? "on" : ""}" aria-pressed="${r.key === range}" data-pg="range" data-key="${r.key}">${r.label}</button>`).join("")}</div>` : ""}
      ${chips("What to show", "trend", C.TRENDS, at.trend)}
      <span class="pg-say">${t(C.trendHeadline(bars, at.trend))}</span>${readout("trend", on && C.unitText(C.trendBarText(on, at.trend)), "a bar to see it")}${chart("trend", C.trendSpoken(bars, at.trend))}
      ${note ? `<span class="meta">${esc(note)}</span>` : ""}
      ${s.pace ? `<div class="stack pg-sub" id="pg-steady"><span class="strong">${C.STEADY_TITLE}</span>${s.pace.line ? `<span class="pg-body">${t(s.pace.line)}</span>` : ""}
        ${readout("steady", month && C.unitText(C.steadyPointText(month)), "the line to see that month", true)}${chart("steady", C.steadySpoken(points, s.pace.line))}<span class="meta">${esc(C.steadyNote(s.pace))}</span></div>` : ""}`;
  },
  estimate(s) {
    if (s.wait) return `<span class="pg-body">${esc(s.wait)}</span><span class="pg-dots"><span class="pg-dots" aria-hidden="true">${Array.from({ length: s.need }, (_, n) => `<i class="${n < s.have ? "on" : ""}"></i>`).join("")}</span><span class="meta">${s.have} of ${s.need} weeks</span></span>`;
    const on = s.points.find((p) => p.week === at.est);
    return `<span class="pg-say">${esc(s.line)}</span>${readout("est", on && C.estimatePointText(on), "the line to see that week", true)}${chart("estimate", C.estimateSpoken(s))}
      ${key([["dot", "Estimated finish"], ...(s.goal ? [["goal", `Goal ${s.goal.said}`]] : [])])}`;
  },
  records: (s) => `<div>${s.rows.map((r) => {
    const open = r.runId && /^\d+$/.test(r.runId), tag = open ? `a href="#/run/${encodeURIComponent(r.runId)}?from=progress"` : "div";
    return `<${tag} class="pg-record pg-best" data-best="${esc(r.key)}"><span class="grow"><span class="strong">${esc(r.label)}${r.isNew ? ` <span class="pg-new">New</span>` : ""}</span><span class="meta">${esc(C.bestWhen(r))}</span></span><span class="strong">${esc(r.value)}</span>${open ? H.ICON.right(16, "var(--muted)") : ""}</${open ? "a" : "div"}>`;
  }).join("")}</div><span class="meta">${esc(C.bestSince(s))}</span>`,
  recaps(s) {
    const shown = at.recaps ? s.months : s.months.slice(0, C.RECAPS_SHOWN);
    return `<div>${shown.map((m) => `<div class="pg-record pg-month"><span class="strong">${esc(m.title)}</span>
        <span class="pg-figs" aria-hidden="true">${C.recapFigures(m).map((f) => `<span><span class="meta">${f.label}</span><span class="strong">${t(f.value)}</span></span>`).join("")}</span><span class="pg-body">${t(m.text)}</span></div>`).join("")}</div>
      ${s.months.length > C.RECAPS_SHOWN ? `<button type="button" class="pg-toggle" data-pg="recaps" aria-expanded="${at.recaps}">${at.recaps ? "Show fewer" : `See all ${s.months.length} months`}</button>` : ""}`;
  },
  balance(s) {
    const bar = (title, x, line, cls = "") => `<div class="stack-tight pg-share ${cls}"><span class="strong">${esc(title)}</span><span class="pg-split" aria-hidden="true">${C.SHARES.map((k) => `<i class="pg-${k.key}" style="flex:${x[k.key]}"></i>`).join("")}</span><span class="meta">${esc(C.sharesWords(x))}</span>${line ? `<span class="pg-body">${esc(line)}</span>` : ""}</div>`;
    return `${s.spans.map((x) => bar(C.spanTitle(x), x, x.line)).join("")}${bar(C.targetTitle(s), s.target, "", "target")}
      ${key([["easy", "Easy"], ["long", "Long"], ["quality", "Quality"]])}<span class="meta">${esc(C.BALANCE_NOTE)}</span>`;
  },
};

// -- weekly volume ------------------------------------------------------------------------------------------------------

function volume(v, ask) {
  const stats = C.volumeStats(v), band = C.volumeKey(v), hits = v.hits && C.hitWords(v.hits);
  const picked = v.weeks.find((w) => w.start === at.week);
  const asked = v.line && v.line.warn && ask ? ask("This week's plan is a big step up on what I ran lately. Should I trim it?") : "";
  return `<section class="card pad stack pg-card" id="pg-volume">${kicker("Weekly volume")}
    ${stats.length ? `<div class="pg-figs"><span class="sr-only">${t(v.headline)}</span>${stats.map((s) => `<div aria-hidden="true"><span class="meta">${esc(s.label)}</span><span class="st-fig ${s.warn ? "warn" : ""}">${t(s.value)}</span><span class="meta">${t(s.sub)}</span></div>`).join("")}</div>`
      : `<span class="pg-say">${t(v.headline)}</span>`}
    ${readout("volume", picked && C.volumeWeekText(picked), "a bar to see that week")}
    ${chart("volume", C.volumeSpoken(v))}
    ${band ? key([["base", band]]) : ""}
    ${v.line ? `<div class="pg-line" id="pg-volume-line">${v.line.warn ? mark : ""}<span class="grow"><span class="pg-body">${t(v.line.text)}</span>${asked}</span></div>` : ""}
    ${v.warning ? `<div class="pg-line" id="pg-warning">${mark}<span class="grow pg-body">${t(v.warning)}</span></div>` : ""}
    ${hits ? `<div class="pg-hits"><span class="sr-only">${esc(hits.spoken)}</span><span class="meta" aria-hidden="true">Plan reached</span><span class="pg-dots" aria-hidden="true">${v.hits.marks.map((ok) => `<i class="${ok ? "on" : ""}"></i>`).join("")}<span class="pg-body">${esc(hits.text)}</span></span></div>` : ""}
    ${more("volume", "What this shows", `<span class="meta">${t(C.volumeNote(v))}</span>`)}</section>`;
}

// -- fitness ------------------------------------------------------------------------------------------------------------

/** The Fitness tab on screen, and the reps on it. */
function chosen(f) {
  const tabs = C.fitnessTabs(f), tab = tabs.includes(at.tab) ? at.tab : tabs[0];
  const kinds = f.quality ? f.quality.kinds : [];
  return { tabs, tab, kinds, kind: kinds.find((k) => k.key === at.kind) || kinds[0] };
}

function fitness(f, first) {
  const { tabs, tab, kinds, kind } = chosen(f);
  const words = Object.fromEntries(C.FITNESS_TABS.map((x) => [x.key, x.label]));
  const nav = tabs.length > 1 ? `<div class="segmented pg-seg" role="group" aria-label="Fitness" style="grid-template-columns:repeat(${tabs.length},1fr)">${tabs.map((k) => `<button type="button" class="${k === tab ? "on" : ""}" aria-pressed="${k === tab}" data-pg="tab" data-key="${k}">${esc(words[k])}</button>`).join("")}</div>` : "";
  let body = "", detail = "";
  if (tab === "easy") {
    const share = f.easy.easyShare, week = f.easy.points.find((p) => p.date === at.easy);
    body = `<span class="pg-say">${t(C.easyHeadline(f.easy, first))}</span>${readout("easy", week && C.easyPointText(week), "the line to see that week", true)}${chart("easy", C.easySpoken(f.easy))}
      ${share != null ? `<span class="pg-line pg-body"><span class="${share >= C.EASY_SHARE_TARGET ? "pg-tick" : "pg-bang"}" aria-hidden="true">${share >= C.EASY_SHARE_TARGET ? H.ICON.check(10) : "!"}</span><span>Easy days actually easy: ${Math.round(share)}% this week</span></span>${chart("share", C.easyShareSpoken(share))}` : ""}`;
  } else if (tab === "quality") {
    body = `<span class="pg-say">${t(C.qualityHeadline(kind))}</span>
      ${kinds.length > 1 ? `<div class="pg-chips" role="group" aria-label="Kind of reps">${kinds.map((k) => `<button type="button" class="pg-chip ${k === kind ? "on" : ""}" aria-pressed="${k === kind}" data-pg="kind" data-key="${esc(k.key)}">${esc(k.label)}</button>`).join("")}</div>` : ""}
      ${readout("quality", kind.points[at.rep] && C.repPointText(kind.points[at.rep]), "a dot to see that session", true)}
      ${chart("quality", C.qualitySpoken(kind))}${key([["dot", "Rep pace"], ["ring", "Rep heart rate"]])}`;
    detail = `<span class="meta">${esc(C.QUALITY_NOTE)}</span>`;
  } else {
    const l = f.long, rows = l.drift || [], drift = C.driftLine(rows), week = l.weeks.find((w) => C.longKey(w) === at.long);
    body = `<span class="pg-say">${t(C.longHeadline(l))}</span>${readout("long", week && C.longWeekText(l, week), "a bar to see that week")}${chart("long", C.longSpoken(l))}
      ${drift ? `<span class="pg-body" id="pg-drift">${esc(drift)}</span>` : ""}
      ${key([["done", "Longest run"], ...(l.weeks.some((w) => w.plannedKm != null) ? [["plan", "Planned"]] : []), ...(l.weeks.some((w) => (C.longBar(w) || {}).race) ? [["race", "Race"]] : []), ...(l.peak ? [["band", `Peak ${C.peakKmWords(l.peak)}`]] : [])])}`;
    if (rows.length) detail = `${rows.map((r) => `<span class="pg-row"><span class="meta">${esc(C.shortDate(r.date))}</span><span class="grow">${t(`${r.km} km`)}</span><span class="strong">${r.bpm >= 0 ? "+" : "−"}${Math.abs(r.bpm)} bpm</span></span>`).join("")}<span class="meta">${esc(C.DRIFT_NOTE)}</span>`;
  }
  return `<section class="card pad stack pg-card" id="pg-fitness">${kicker("Fitness")}${nav}${body}${detail ? more("fitness", tab === "long" ? "Heart rate drift, run by run" : "What this shows", detail) : ""}</section>`;
}

// -- still to come: what there isn't enough for yet ---------------------------------------------------------------------

function coming(rows) {
  return `<section class="card pad stack pg-card" id="pg-coming"><div class="stack-tight">${kicker(C.COMING_TITLE)}<span class="meta">${esc(C.COMING_NOTE)}</span></div>
    <div>${rows.map((c) => `<div class="pg-record pg-soon" data-coming="${esc(c.key)}"><span class="strong">${esc(c.title)}</span><span class="meta">${t(c.text)}</span>
      ${c.dots ? `<span class="pg-dots"><span aria-hidden="true">${Array.from({ length: c.dots.need }, (_, n) => `<i class="${n < c.dots.have ? "on" : ""}"></i>`).join("")}</span><span class="meta">${esc(c.dots.words)}</span></span>` : ""}</div>`).join("")}</div></section>`;
}

// -- training load and records ------------------------------------------------------------------------------------------

function load(l) {
  const on = l.weeks.find((w) => w.starts === at.load);
  const has = (state) => l.weeks.some((w) => w.state === state && w.load > 0);
  return `<section class="card pad stack pg-card" id="pg-load">${kicker("Training load")}<span class="pg-body">${esc(l.headline)}</span>
    ${readout("load", on && C.loadWeekText(on), "a bar to see that week")}${chart("load", l.spoken)}${key([["done", "Run"], ...(has("current") ? [["now", "This week"]] : []), ...(has("planned") ? [["plan", "Planned"]] : []), ["band", "Band"]])}
    <span class="meta">${esc(C.LOAD_NOTE)}</span></section>`;
}

const SHOWN = 3;
function records(rows) {
  const extra = rows.length > SHOWN;
  return `<section class="card pad stack" id="pg-records"><div class="section-head">${kicker(C.RECORDS_TITLE)}${extra ? `<button type="button" class="pg-toggle small" data-pg="records" aria-expanded="${at.records}">${at.records ? "Show fewer" : `See all ${rows.length}`}</button>` : ""}</div>
    <div>${(at.records ? rows : rows.slice(0, SHOWN)).map((r) => `<div class="pg-record"><span class="grow"><span class="strong">${esc(r.title)}</span><span class="meta">${esc(C.recordWhen(r))}</span></span><span class="strong">${t(r.value)}</span></div>`).join("")}</div></section>`;
}

// -- charts -------------------------------------------------------------------------------------------------------------
// Drawn at the width they have, so their words stay one size. Each is one image, named by a sentence with its numbers.

const chart = (name, spoken) => `<div class="pg-chart" data-chart="${name}" role="img" aria-label="${t(spoken)}"></div>`;
let now = null;     // the model last put on screen, for a change of width

/** After view() is on the page: its charts. */
export function draw(vm) { now = vm; fit(); }
function fit() {
  if (!now) return;
  units();
  document.querySelectorAll("#screen .pg-chart").forEach((el) => {
    const w = Math.floor(el.clientWidth);
    if (w > 0) el.innerHTML = CHARTS[el.dataset.chart](w, now);
  });
}

const n1 = (n) => Math.round(n * 10) / 10;
const frame = (w, h, body) => `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true">${body}</svg>`;
const text = (x, y, words, anchor = "middle", cls = "") => `<text x="${n1(x)}" y="${n1(y)}" text-anchor="${anchor}" class="${cls}">${esc(words)}</text>`;
const rect = (x, y, w, h, cls, r = 2) => `<rect x="${n1(x)}" y="${n1(y)}" width="${n1(Math.max(0, w))}" height="${n1(Math.max(0, h))}" rx="${r}" class="${cls}"/>`;
const rule = (y, x0, x1) => `<line x1="${n1(x0)}" x2="${n1(x1)}" y1="${n1(y)}" y2="${n1(y)}" class="pg-rule"/>`;
const dot = (x, y, cls, r = 4) => `<circle cx="${n1(x)}" cy="${n1(y)}" r="${r}" class="${cls}"/>`;
const pace = (s) => C.mmss(C.paceSeconds(s));
/** An outlined bar, its line inside its own width. */
const hollow = (x, y, w, h, cls = "pg-plan") => rect(x + 0.75, y + 0.75, w - 1.5, h - 1.5, cls);

/** A line with a dot at every point: along and down are 0 to 1, the quicker at the top. goal: a dashed line across. */
function line(w, along, down, axis, on, ends, goal = null) {
  const h = 132, left = 40, x = (i) => left + along[i] * (w - left - 8), y = (n) => 14 + n * 84, last = down.length - 1;
  return frame(w, h, (on >= 0 ? rect(x(on) - 8, 6, 16, 100, "pg-band", 0) : "") + axis.map((words, i) => rule(y(i), left, w) + text(0, y(i) + 4, words, "start")).join("")
    + (goal !== null ? `<line x1="${left}" x2="${w}" y1="${n1(y(goal))}" y2="${n1(y(goal))}" class="pg-target"/>` : "")
    + `<polyline points="${down.map((n, i) => `${n1(x(i))},${n1(y(n))}`).join(" ")}" class="pg-path"/>` + down.map((n, i) => dot(x(i), y(n), i === last ? "pg-now" : "pg-done", i === last || i === on ? 5 : 3)).join("")
    + text(left, h - 4, ends[0], "start") + text(w, h - 4, ends[1], "end"));
}

const CHARTS = {
  trend(w, vm) {
    const s = section(vm, "trends"), { bars } = trendOf(s), per = at.trend === "load" ? 1 : C.perUnit(), max = Math.max(...bars.map((b) => b.value), 1) / per, top = C.chartTop(max);
    const h = 170, base = h - 22, lane = 18, left = 30, yu = (n) => base - (n / top) * (base - lane), slot = (w - left) / bars.length, bar = Math.max(1.5, Math.min(22, slot * 0.7)), cx = (i) => left + i * slot + slot / 2;
    const any = bars.some((b) => b.start === at.bar), last = bars.length - 1;
    let out = C.gridSteps(max).map((g) => rule(yu(g), left, w) + text(0, yu(g) + 4, String(g), "start")).join("");
    out += bars.map((b, i) => {
      const on = b.start === at.bar, y = yu(b.value / per);
      return `<g ${any && !on ? 'opacity="0.35"' : ""}>${b.value > 0 ? rect(cx(i) - bar / 2, y, bar, base - y, b.current ? "pg-now" : "pg-done", Math.min(2, bar / 2)) : ""}${on ? text(Math.max(left + 12, Math.min(cx(i), w - 16)), y - 5, at.trend === "load" ? String(Math.round(b.value)) : C.km1(C.distance(b.value)), "middle", "pg-picked") : ""}</g>`;
    }).join("");
    return frame(w, h, out + C.trendTicks(bars).map((i) => text(i === 0 ? left : i === last ? w : cx(i), h - 4, C.monthLabel(bars[i].start), i === 0 ? "start" : i === last ? "end" : "middle")).join(""));
  },
  steady(w, vm) {
    const s = section(vm, "trends"), points = C.paceInRange(s.pace, trendOf(s).range, H.today()), paces = points.map((p) => p.paceSeconds), [lo, hi] = C.paceGrid(paces), along = C.alongDates(points);
    return line(w, along, paces.map((p) => (p - lo) / (hi - lo)), [pace(lo), pace(hi)], points.findIndex((p) => p.date === at.steady), [C.monthLabel(points[0].date), C.monthLabel(points[points.length - 1].date)]);
  },
  estimate(w, vm) {
    const s = section(vm, "estimate"), goal = s.goal && s.goal.seconds, [lo, hi] = C.estimateGrid(s.points, goal), last = s.points.length - 1;
    return line(w, C.alongWeeks(s.points), s.points.map((p) => (p.seconds - lo) / (hi - lo)), [C.estimateAxis(lo), C.estimateAxis(hi)], s.points.findIndex((p) => p.week === at.est),
      [C.shortDate(s.points[0].week), C.shortDate(s.points[last].week)], goal ? (goal - lo) / (hi - lo) : null);
  },
  plan(w, { plan: p }) {
    // The planned km, a bar a week over its own week of the strip. The biggest week says its km until one is tapped.
    const slot = w / p.weeks, h = 22, foot = 92, lane = 32, top = p.bars ? foot + 10 : 10;
    let out = "";
    if (p.bars) {
      const max = Math.max(...p.bars.map((b) => b.km || 0)), bar = Math.max(3, Math.min(22, slot * 0.6)), any = p.bars.some((b) => b.start === at.plan), biggest = p.bars.find((b) => b.km === max);
      out = text(0, 10, C.planAxis(), "start") + p.bars.map((b, i) => {
        const on = b.start === at.plan, x = i * slot + slot / 2, tall = b.km ? (b.km / max) * (foot - lane) : 0;
        return `<g ${any && !on ? 'opacity="0.35"' : ""}>${on ? rect(i * slot, lane - 16, slot, foot - lane + 16, "pg-band", 0) : ""}${b.km ? hollow(x - bar / 2, foot - tall, bar, tall) : ""}${b.km && (any ? on : b === biggest) ? text(Math.max(12, Math.min(x, w - 12)), foot - tall - 5, C.km1(C.distance(b.km)), "middle", on ? "pg-picked" : "") : ""}</g>`;
      }).join("");
    }
    const segments = p.segments.map((s) => {
      const x = (s.from - 1) * slot, sw = (s.to - s.from + 1) * slot, label = C.stripLabel(s.label, sw);
      return rect(x, top, sw - 1, h, s.index % 2 ? "pg-band" : "pg-line-fill", 0) + (label ? text(x + (sw - 1) / 2, top + 15, label, "middle", "pg-on") : "");
    }).join("");
    return frame(w, top + h, out + segments + (p.current > 0 ? rect(Math.max(0, Math.min(w - 2, (p.current - 0.5) * slot - 1)), top - 8, 2, 12, "pg-done", 0) : ""));
  },
  volume(w, { volume: v }) {
    const H0 = 170, lane = 24, shade = 6, base = H0 - 22, left = 26, per = C.perUnit();
    const max = Math.max(...v.weeks.map((x) => (x.current ? Math.max(x.done, x.planned || 0) : x.done)), v.build || 0, 1) / per, top = C.chartTop(max);
    const yu = (n) => base - (n / top) * (base - lane - 4), y = (km) => yu(km / per);
    const slot = (w - left) / v.weeks.length, bar = Math.min(26, slot * 0.68), cx = (i) => left + i * slot + slot / 2, last = v.weeks.length - 1;
    const steps = C.gridSteps(max);
    let out = steps.map((g) => rule(yu(g), left, w) + text(0, yu(g) + 4, String(g), "start")).join("");
    if (v.base && v.build) out += `<rect x="${left}" y="${n1(y(v.build))}" width="${n1(w - left)}" height="${n1(y(v.base.km) - y(v.build))}" class="pg-base"/><line x1="${left}" x2="${w}" y1="${n1(y(v.base.km))}" y2="${n1(y(v.base.km))}" class="pg-base-line"/>`;
    const any = v.weeks.some((x) => x.start === at.week);
    out += v.weeks.map((x, i) => {
      const on = x.start === at.week, bx = cx(i) - bar / 2;
      const big = v.thisWeek && v.thisWeek.tone === "big";
      const drawn = x.current && x.planned != null
        ? hollow(bx, y(x.planned), bar, base - y(x.planned), `pg-dash ${big ? "warn" : ""}`) + text(cx(i), y(x.planned) - 6, C.km1(C.distance(x.planned)), "middle", big ? "warn" : "")
        : x.done > 0 ? rect(bx, y(x.done), bar, base - y(x.done), x.current ? "pg-now" : "pg-done") : "";
      // The picked week's km run, on top of its bar (this week's planned bar keeps its planned km), inside the chart's edge.
      const km = on && !(x.current && x.planned != null) ? text(Math.min(cx(i), w - 14), y(x.done) - 6, C.km1(C.distance(x.done)), "middle", "pg-picked") : "";
      return `<g ${any && !on ? 'opacity="0.35"' : ""}>${on ? rect(left + i * slot + 1, shade, slot - 2, base - shade, "pg-band", 0) : ""}${drawn}${km}</g>`;
    }).join("");
    const ends = v.weeks[last].current;
    out += C.volumeTicks(v.weeks).filter((i) => !(ends && i !== last && last - i < 4))
      .map((i) => text(i === last && i > 0 ? w : i === 0 ? left : cx(i), H0 - 4, i === last && ends ? "This week" : C.weekStartLabel(v.weeks[i].start), i === last && i > 0 ? "end" : i === 0 ? "start" : "middle")).join("");
    return frame(w, H0, out);
  },
  easy(w, { fitness: f }) {
    const e = f.easy, paces = e.points.map((p) => p.paceSeconds), [lo, hi] = C.paceGrid(paces), along = C.alongDates(e.points);
    const h = 116, x = (i) => 40 + along[i] * (w - 48), y = (s) => 14 + ((s - lo) / (hi - lo)) * 64, last = paces.length - 1, on = e.points.findIndex((p) => p.date === at.easy);
    return frame(w, h, (on >= 0 ? rect(x(on) - 8, 6, 16, 80, "pg-band", 0) : "") + [lo, hi].map((s) => rule(y(s), 40, w) + text(0, y(s) + 4, pace(s), "start")).join("")
      + `<polyline points="${paces.map((p, i) => `${n1(x(i))},${n1(y(p))}`).join(" ")}" class="pg-path"/>${dot(x(last), y(paces[last]), "pg-now", 5)}${on >= 0 && on !== last ? dot(x(on), y(paces[on]), "pg-done", 5) : ""}`
      + text(40, h - 4, C.shortDate(e.points[0].date), "start") + text(w, h - 4, C.lastWeekLabel(e.points[last].date, H.today()), "end"));
  },
  share(w, { fitness: f }) {
    const n = Math.max(0, Math.min(100, f.easy.easyShare || 0)), x = (C.EASY_SHARE_TARGET / 100) * w;
    return frame(w, 44, rect(0, 24, w, 10, "pg-line-fill", 5) + rect(0, 24, (n / 100) * w, 10, "pg-done", 5)
      + `<line x1="${n1(x)}" x2="${n1(x)}" y1="18" y2="40" class="pg-target"/>` + text(x, 12, `${C.EASY_SHARE_TARGET}% target`));
  },
  quality(w, { fitness: f }) {
    const { kind } = chosen(f), paces = kind.points.map((p) => p.paceSeconds), hrs = kind.points.map((p) => p.hr), along = C.alongDates(kind.points);
    const [plo, phi] = C.paceGrid(paces), [hlo, hhi] = C.hrGrid(hrs), h = 172, on = kind.points[at.rep] ? at.rep : null;
    const x = (i) => 48 + along[i] * (w - 56), py = (s) => 24 + ((s - plo) / (phi - plo)) * 36, hy = (b) => 98 + ((hhi - b) / (hhi - hlo)) * 36;
    const dim = (i, drawn) => (on !== null && on !== i ? `<g opacity="0.35">${drawn}</g>` : drawn);
    return frame(w, h, (on !== null ? rect(x(on) - 8, 18, 16, 122, "pg-band pg-picked-dot", 0) : "")
      + text(40, 10, `Rep pace ${C.paceUnit()}`, "start") + [plo, phi].map((s) => rule(py(s), 40, w) + text(0, py(s) + 4, pace(s), "start")).join("") + paces.map((p, i) => dim(i, dot(x(i), py(p), "pg-done"))).join("")
      + text(40, 84, "Rep heart rate, bpm", "start") + [hhi, hlo].map((b) => rule(hy(b), 40, w) + text(0, hy(b) + 4, String(b), "start")).join("") + hrs.map((b, i) => dim(i, dot(x(i), hy(b), "pg-ring", 3.5))).join("")
      + text(48, h - 4, C.shortDate(kind.points[0].date), "start") + text(w, h - 4, C.shortDate(kind.points[kind.points.length - 1].date), "end"));
  },
  long(w, { fitness: f }) {
    const l = f.long, per = C.perUnit(), max = Math.max(...l.weeks.map((x) => (C.longBar(x) || { km: 0 }).km), l.peak ? l.peak.high : 0, 1) / per, top = C.chartTop(max);
    // The axis's name on top, then room for the picked bar's km; under the bars the weeks, then what they are.
    const h = 176, base = h - 38, lane = 34, left = 24, yu = (n) => base - (n / top) * (base - lane), y = (km) => yu(km / per), axes = C.longAxes(l);
    const slot = (w - left) / l.weeks.length, bar = Math.max(3, Math.min(18, slot * 0.6)), cx = (n) => left + (n - 1) * slot + slot / 2;
    const any = l.weeks.some((x) => C.longKey(x) === at.long);
    let out = text(0, 10, axes.y, "start");
    if (l.peak) out += rect(cx(l.peak.from) - slot / 2, y(l.peak.high), (l.peak.to - l.peak.from + 1) * slot, Math.max(3, y(l.peak.low) - y(l.peak.high)), "pg-band", 0);
    out += C.gridSteps(max).map((g) => rule(yu(g), left, w) + text(0, yu(g) + 4, String(g), "start")).join("");
    out += l.weeks.map((x) => {
      const b = C.longBar(x), on = C.longKey(x) === at.long;
      const drawn = !b ? "" : b.run ? rect(cx(x.n) - bar / 2, y(b.km), bar, base - y(b.km), b.race ? "pg-now" : "pg-done")
        : hollow(cx(x.n) - bar / 2, y(b.km), bar, base - y(b.km), b.race ? "pg-plan race" : "pg-plan");
      return `<g ${any && !on ? 'opacity="0.35"' : ""}>${on ? rect(cx(x.n) - slot / 2, lane - 18, slot, base - lane + 18, "pg-band", 0) : ""}${drawn}${on && b ? text(Math.min(cx(x.n), w - 14), y(b.km) - 5, C.km1(C.distance(b.km)), "middle", "pg-picked") : ""}</g>`;
    }).join("");
    out += C.longTicks(l).map((k) => (l.byDate && k.n === 1 ? text(left, base + 16, k.label, "start") : l.byDate && k.n === l.weeks.length ? text(w, base + 16, k.label, "end") : text(Math.min(cx(k.n), w - 8), base + 16, k.label))).join("");
    return frame(w, h, out + text(left + (w - left) / 2, h - 4, axes.x));
  },
  load(w, { load: l }) {
    const h = 158, base = h - 22, left = 30, any = l.weeks.some((x) => x.starts === at.load), max = Math.max(...l.weeks.map((x) => Math.max(x.load, x.high || 0)), 1), top = C.chartTop(max), last = l.weeks.length - 1;
    const y = (n) => base - (n / top) * (base - 20), slot = (w - left) / l.weeks.length, bar = Math.min(22, slot * 0.6), cx = (i) => left + i * slot + slot / 2;
    let out = C.gridSteps(max).map((g) => rule(y(g), left, w) + text(0, y(g) + 4, String(g), "start")).join("");
    out += l.weeks.map((x, i) => `<g ${any && x.starts !== at.load ? 'opacity="0.35"' : ""}>` + (x.low != null && x.high != null ? rect(cx(i) - slot * 0.45, y(x.high), slot * 0.9, Math.max(1, y(x.low) - y(x.high)), "pg-band", 0) : "")
      + (x.load > 0 ? (x.state === "planned" ? hollow(cx(i) - bar / 2, y(x.load), bar, base - y(x.load)) : rect(cx(i) - bar / 2, y(x.load), bar, base - y(x.load), x.state === "current" ? "pg-now" : "pg-done")) : "")
      + (x.starts === at.load ? text(Math.min(cx(i), w - 12), y(Math.max(x.load, x.high || 0)) - 5, String(Math.round(x.load)), "middle", "pg-picked") : "") + "</g>").join("");
    out += [...new Set([0, Math.floor(last / 2), last])].map((i) => text(i === last && i > 0 ? w : i === 0 ? left : cx(i), h - 4, C.weekStartLabel(l.weeks[i].starts), i === last && i > 0 ? "end" : i === 0 ? "start" : "middle")).join("");
    return frame(w, h, out);
  },
};

// -- taps ---------------------------------------------------------------------------------------------------------------

function clicked(e) {
  const el = e.target.closest && e.target.closest("#screen [data-pg]");
  if (el) {
    const { pg, key: k } = el.dataset;
    if (pg === "tab") { at.tab = k; H.track("progress_seen", { action: "fitness_tab", tab: k }); }
    else if (pg === "locked") return H.proOpen(k);
    else if (pg === "trend") { at.trend = k; at.bar = null; }
    else if (pg === "range") { if (k !== at.range) H.track("progress_range_changed", { range: k }); at.range = k; at.bar = at.steady = null; }
    else if (pg === "kind") { at.kind = k; at.rep = null; }
    else if (pg === "tile") at.tiles[k] = at.tiles[k] === el.dataset.week ? null : el.dataset.week;
    else if (pg === "more") { if (at.more.has(k)) at.more.delete(k); else at.more.add(k); }
    else at[pg] = !at[pg];
    return redraw(`[data-pg="${pg}"]${k ? `[data-key="${CSS.escape(k)}"]` : ""}`);
  }
  // A chart that can be tapped: anywhere in a week's column, or nearest a session, so a thin bar or a dot is easy to hit.
  const on = e.target.closest && e.target.closest("#screen .pg-chart[data-chart]");
  const pick = on && now && PICK[on.dataset.chart];
  if (!pick) return undefined;
  const [what, value] = pick(e.clientX - on.getBoundingClientRect().left, Math.floor(on.clientWidth), now) || [];
  if (what === undefined) return undefined;
  at[what] = at[what] === value ? null : value;
  return redraw();
}
/** What a tap at x picks on a chart w wide: what it is kept as, and its value. Nothing outside the bars. */
const column = (x, w, left, weeks) => weeks[Math.floor((x - left) / ((w - left) / weeks.length))];
const PICK = {
  trend(x, w, vm) { const k = column(x, w, 30, trendOf(section(vm, "trends")).bars); return k && ["bar", k.start]; },
  steady(x, w, vm) { const s = section(vm, "trends"), points = C.paceInRange(s.pace, trendOf(s).range, H.today()); return ["steady", points[C.nearestPoint(C.alongDates(points), (x - 40) / (w - 48))].date]; },
  estimate(x, w, vm) { const { points } = section(vm, "estimate"); return ["est", points[C.nearestPoint(C.alongWeeks(points), (x - 40) / (w - 48))].week]; },
  plan(x, w, { plan: p }) { const k = p.bars && column(x, w, 0, p.bars); return k && ["plan", k.start]; },
  load(x, w, { load: l }) { const k = column(x, w, 30, l.weeks); return k && ["load", k.starts]; },
  easy(x, w, { fitness: f }) { const { points } = f.easy; return ["easy", points[C.nearestPoint(C.alongDates(points), (x - 40) / (w - 48))].date]; },
  volume(x, w, { volume: v }) { const k = column(x, w, 26, v.weeks); return k && ["week", k.start]; },
  long(x, w, { fitness: f }) { const k = column(x, w, 24, f.long.weeks); return k && ["long", C.longKey(k)]; },
  quality(x, w, { fitness: f }) { return ["rep", C.nearestPoint(C.alongDates(chosen(f).kind.points), (x - 48) / (w - 56))]; },
};
/** Drawn again from the same answer, with the keyboard still on the button that was pressed. */
function redraw(focus) {
  H.repaint();
  const el = focus && document.querySelector(`#screen ${focus}`);
  if (el) el.focus({ preventScroll: true });
}
