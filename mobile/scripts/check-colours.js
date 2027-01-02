#!/usr/bin/env node
// Token lint (design brief): the theme (src/theme/) is the only source of colour, size and look. Outside it:
//   - no colour literal: no hex, rgb()/hsl() with numbers, named colour used as a value, or platform colour API;
//   - no gradient and no shadow or elevation;
//   - no type size but 12, 15, 20 and 28 (the shared image too: since 3 Dec it uses the four sizes, 84/60/45/36 px);
//   - red (colors.danger, dangerFill, onDanger) only for destructive actions: named in ui/Button (its danger kind)
//     and on the lines of the destructive labels listed below (Remove this plan since the remove-plan endpoint);
//     The one red that is not an action is the theme's raceSegment (a race's own segment in a workout bar and its step's
//     mark, the owner's call on 4 Dec 2026): named in the theme, drawn as a bar or mark, never as words. The other is
//     todayMark (the Plan week's today outline, date and TODAY, as on the PWA: the owner's call on 10 Dec 2026), named
//     in the theme and used by that name only.
//   - the accent (colors.accent, onAccent) only for primary actions (ui/Button), the "now" dot and the "this week so
//     far" bar of a chart, the week strip's today underline and the pull-to-refresh spinner: the files listed in ACCENT_ALLOWED;
//   - a primary action is kind="primary" (the accent), and kind="danger" only for the destructive labels.
// app.json may only use the tokens' colours (its splash and icon backgrounds).
//
//   node scripts/check-colours.js        exit 1 and list each line that breaks a rule

const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const SRC = path.join(ROOT, 'src');
const THEME = path.join(SRC, 'theme') + path.sep;
const TESTING = path.join(SRC, 'testing') + path.sep;
const NAMED = ['white', 'black', 'red', 'green', 'blue', 'gray', 'grey', 'orange', 'yellow', 'purple', 'pink',
  'brown', 'cyan', 'magenta', 'silver', 'gold', 'navy', 'teal', 'maroon', 'lime', 'olive', 'aqua', 'fuchsia'];

const inTheme = (file) => file.startsWith(THEME);
const under = (file, allowed) => allowed.some((a) => file === a || file.startsWith(a));

const RULES = [
  { name: 'hex colour', re: /#[0-9a-fA-F]{3,8}\b/ },
  { name: 'rgb/hsl colour', re: /\b(rgba?|hsla?)\(\s*[\d.]/ },
  { name: 'named colour', re: new RegExp(`['"\`](${NAMED.join('|')})['"\`]`, 'i') },
  { name: 'platform colour API', re: /\b(PlatformColor|DynamicColorIOS)\s*\(/ },
  { name: 'gradient (the design has none)', re: /linear-gradient|radial-gradient|LinearGradient|RadialGradient|expo-linear-gradient/i },
  { name: 'shadow or elevation (the design has none)', re: /\b(shadow(Color|Offset|Opacity|Radius)|boxShadow|textShadow(Color|Offset|Radius)?|elevation)\s*[:=]/ },
  { name: 'a type size outside 28 / 20 / 15 / 12', re: /\bfontSize\s*[:=]\s*\{?\s*(?!(?:12|15|20|28)\b)[\d.]+/ },
];

// Red is for destructive actions only. The red tokens may be named in the button (its danger kind) and the theme, and
// elsewhere only on a line that says one of the destructive labels.
const DANGER_LABELS = ['Remove from watch', 'Clear memory', 'Remove this plan', 'Remove plan'];
// The strip behind a set swiped away in a workout is a delete too.
const RED_ALLOWED = [path.join(SRC, 'ui', 'Button.tsx'), path.join(SRC, 'features', 'strength', 'SwipeToDelete.tsx'), THEME, TESTING];
const RED_RULES = [
  { name: `a red token outside ui/Button and the destructive labels (${DANGER_LABELS.join(', ')})`, re: /\bcolors\.(danger|dangerFill|onDanger)\b|tone=\{?['"`](danger|dangerFill|onDanger)['"`]|['"`](danger|dangerFill|onDanger)['"`]\s*[:,)\]}]/ },
];

// The accent is every primary action (Button kind="primary": a call site never names the token), the "now" dot and the
// "this week so far" bar of a chart, the week strip's underline under today's date, and the pull-to-refresh spinner (22 Dec 2026).
// The shared chart primitives (src/ui/chart/) draw the now dot and the "this week so far" bar for every chart.
const ACCENT_ALLOWED = [
  path.join(SRC, 'ui', 'Button.tsx'), path.join(SRC, 'ui', 'chart') + path.sep, path.join(SRC, 'ui', 'usePullRefresh.ts'),
  path.join(SRC, 'features', 'today', 'WeekStrip.tsx'),
  path.join(SRC, 'features', 'plan', 'PlanTimeline.tsx'), path.join(SRC, 'features', 'plan', 'WeeklyKmChart.tsx'),
  path.join(SRC, 'features', 'progress', 'VolumeChart.tsx'), path.join(SRC, 'features', 'progress', 'GoalBar.tsx'),
  path.join(SRC, 'features', 'progress', 'LoadChart.tsx'),
  THEME, TESTING,
];
const ACCENT_RULES = [
  { name: 'the accent outside the primary button and the chart/strip files that may use it (ACCENT_ALLOWED)', re: /\bonAccent\b|\bcolors\.accent\b|\btone=\{?['"`](accent|onAccent)['"`]/ },
];

const KIND_RULES = [
  { name: 'kind="accent" no longer exists (a primary action is kind="primary")', re: /kind=\{?['"`]accent['"`]|kind\s*[:=]\s*[^'"`\n]*['"`]accent['"`]/ },
  { name: 'kind="tonal" no longer exists (use secondary)', re: /kind=\{?['"`]tonal['"`]|kind\s*[:=]\s*[^'"`\n]*['"`]tonal['"`]/ },
];

/** Code without comments, keeping line numbers, so "#22" in a comment isn't a colour. */
function stripComments(text) {
  return text
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/(^|[^:'"`])\/\/.*$/gm, (m, lead) => lead + ' '.repeat(m.length - lead.length));
}

function scanLines(text, file, rules, skip = () => false) {
  const found = [];
  stripComments(text).split('\n').forEach((line, i) => {
    for (const rule of rules) {
      const m = rule.re.exec(line);
      if (m && !skip(line, rule)) found.push({ file, line: i + 1, rule: rule.name, match: m[0] });
    }
  });
  return found;
}

function scanText(text, file) {
  return scanLines(text, file, RULES);
}

function scanRed(text, file) {
  if (under(file, RED_ALLOWED)) return [];
  return scanLines(text, file, RED_RULES, (line) => DANGER_LABELS.some((l) => line.includes(l)));
}

// Today's red on the Plan week (todayMark, the owner's call on 10 Dec 2026): named in the theme, the week's row and tests only.
const TODAY_ALLOWED = [path.join(SRC, 'features', 'plan', 'DayRow.tsx'), THEME, TESTING];
const TODAY_RULES = [{ name: "todayMark outside the Plan week's row (features/plan/DayRow.tsx)", re: /\btodayMark\b/ }];

function scanToday(text, file) {
  if (under(file, TODAY_ALLOWED) || /\.test\.[jt]sx?$/.test(file)) return [];
  return scanLines(text, file, TODAY_RULES);
}

// Pro's colour is Pro's alone: its parts are drawn in features/pro, and every screen uses those.
const PRO_ALLOWED = [path.join(SRC, 'features', 'pro') + path.sep, THEME, TESTING];
const PRO_RULES = [{ name: 'the Pro colour outside features/pro', re: /\bcolors\.pro\b|\btone=\{?['"`]pro['"`]/ }];

function scanPro(text, file) {
  if (under(file, PRO_ALLOWED)) return [];
  return scanLines(text, file, PRO_RULES);
}

function scanAccent(text, file) {
  if (under(file, ACCENT_ALLOWED)) return [];
  return scanLines(text, file, ACCENT_RULES);
}

// The web's stand-in for the system alert draws the destructive button of whatever it is asked (a confirm's "Remove plan"):
// its label is the spec's, so the line can't name it.
const DANGER_FILES = [path.join(SRC, 'ui', 'Button.tsx'), path.join(SRC, 'ui', 'ConfirmDialog.tsx')];

function scanButtons(text, file) {
  if (DANGER_FILES.includes(file)) return [];
  const found = scanLines(text, file, KIND_RULES);
  stripComments(text).split('\n').forEach((line, i) => {
    // Any 'danger' literal on a kind expression, literal or conditional (kind={x ? 'danger' : 'secondary'}).
    const d = /kind\s*[:=]\s*[^'"`\n]*['"`]danger['"`]/.exec(line);
    if (d && !DANGER_LABELS.some((l) => line.includes(l))) found.push({ file, line: i + 1, rule: `kind="danger" (the red fill) only for ${DANGER_LABELS.join(', ')}`, match: d[0] });
  });
  return found.sort((a, b) => a.line - b.line);
}

function walk(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) return e.name === 'node_modules' || e.name === '__snapshots__' ? [] : walk(p);
    return /\.(tsx?|jsx?|mjs|cjs|json)$/.test(e.name) ? [p] : [];
  });
}

/** The values app.json may use: the tokens' colours (src/theme/widget-colors.json equals calm.ts, checked by check-tokens.js). */
function approvedValues() {
  const t = JSON.parse(fs.readFileSync(path.join(SRC, 'theme', 'widget-colors.json'), 'utf8'));
  return new Set([...Object.values(t.colors), ...Object.values(t.sessionType)].map((v) => String(v).toUpperCase()));
}

function checkAppJson() {
  const allowed = approvedValues();
  const text = fs.readFileSync(path.join(ROOT, 'app.json'), 'utf8');
  return [...text.matchAll(/#[0-9a-fA-F]{3,8}\b/g)]
    .filter((m) => !allowed.has(m[0].toUpperCase()))
    .map((m) => ({ file: path.join(ROOT, 'app.json'), line: text.slice(0, m.index).split('\n').length,
      rule: 'colour not in the tokens', match: m[0] }));
}

function check() {
  // App code only: tests may hold literal colours to compare against, and the theme is where they live.
  const files = walk(SRC).filter((f) => !inTheme(f) && !/\.test\.[jt]sx?$/.test(f));
  const code = files.filter((f) => /\.(tsx?|jsx?|mjs|cjs)$/.test(f));
  return [...files.flatMap((f) => scanText(fs.readFileSync(f, 'utf8'), f)), ...code.flatMap((f) => scanRed(fs.readFileSync(f, 'utf8'), f)),
    ...code.flatMap((f) => scanAccent(fs.readFileSync(f, 'utf8'), f)), ...code.flatMap((f) => scanButtons(fs.readFileSync(f, 'utf8'), f)),
    ...code.flatMap((f) => scanToday(fs.readFileSync(f, 'utf8'), f)), ...code.flatMap((f) => scanPro(fs.readFileSync(f, 'utf8'), f)), ...checkAppJson()];
}

module.exports = { check, scanText, scanRed, scanAccent, scanButtons, scanToday, scanPro, SRC, DANGER_LABELS, ACCENT_ALLOWED };

if (require.main === module) {
  const problems = check();
  for (const p of problems) console.error(`${path.relative(ROOT, p.file)}:${p.line}  ${p.rule}: ${p.match}`);
  if (problems.length) {
    console.error(`\n${problems.length} problem(s): a literal, gradient, shadow or off-scale size outside src/theme/, or red/accent outside where they are allowed.`);
    process.exit(1);
  }
  console.log('check-colours: no literals, gradients, shadows or off-scale sizes outside the theme; red only for destructive actions; the accent only for primary actions and the chart/strip marks');
}
