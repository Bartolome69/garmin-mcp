#!/usr/bin/env node
// Token lint (build prompt, sections 2 and 13): no colour literal anywhere in app
// code outside the generated tokens. Any hex, rgb()/hsl() with numbers, a named
// colour used as a value, or a platform colour API fails. app.json may only use
// approved token values (its splash and icon backgrounds).
//
//
// Red: red is for destructive actions only (the accent is every primary action). So the red
// tokens (brand, brandText) may be named only where a button is drawn: ui/Button (its danger
// kind) and ui/Fab. Everything else uses a neutral, warning or session-type token. The race
// session type has the same red; it is reached only through TYPE_TOKEN (ui/session/types),
// never named as a colour.
//
//   node scripts/check-colours.js        exit 1 and list each line that breaks the rule

const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const SRC = path.join(ROOT, 'src');
const GENERATED = new Set([path.join(SRC, 'theme', 'tokens.ts'), path.join(SRC, 'theme', 'design-tokens.json')]);
const NAMED = ['white', 'black', 'red', 'green', 'blue', 'gray', 'grey', 'orange', 'yellow', 'purple', 'pink',
  'brown', 'cyan', 'magenta', 'silver', 'gold', 'navy', 'teal', 'maroon', 'lime', 'olive', 'aqua', 'fuchsia'];

const RULES = [
  { name: 'hex colour', re: /#[0-9a-fA-F]{3,8}\b/ },
  { name: 'rgb/hsl colour', re: /\b(rgba?|hsla?)\(\s*[\d.]/ },
  { name: 'named colour', re: new RegExp(`['"\`](${NAMED.join('|')})['"\`]`, 'i') },
  { name: 'platform colour API', re: /\b(PlatformColor|DynamicColorIOS)\s*\(/ },
];

// Where the red tokens may be named: the two button components (the danger fill lives in ui/Button), the tokens
// themselves, and the test helpers that look for red.
const RED_ALLOWED = [path.join(SRC, 'ui', 'Button.tsx'), path.join(SRC, 'ui', 'Fab.tsx'), path.join(SRC, 'theme') + path.sep, path.join(SRC, 'testing') + path.sep];
const RED_RULES = [
  { name: 'red token outside the buttons (ui/Button danger kind, ui/Fab)', re: /\bbrandText\b|\bcolors\.brand\b|['"`]brand['"`]/ },
  { name: 'the race colour named directly (use TYPE_TOKEN)', re: /\bcolors\.race(Tint)?\b|tone=\{?['"`]race(Tint)?['"`]/ },
];

// The accent (the design reference's orange) is the same kind of rule: it is every primary action
// (Button kind="accent": a call site never names the token) and the current value in a chart (the Block
// timeline's current week), nothing else, so its tokens may be named only in ui/Button, ui/Fab and
// features/plan/PlanTimeline. A call site says kind="accent" or kind="danger"; the old kind="primary" no longer exists.
const ACCENT_ALLOWED = [path.join(SRC, 'ui', 'Button.tsx'), path.join(SRC, 'ui', 'Fab.tsx'), path.join(SRC, 'features', 'plan', 'PlanTimeline.tsx'),
  path.join(SRC, 'theme') + path.sep, path.join(SRC, 'testing') + path.sep];
const ACCENT_RULES = [
  { name: 'accent token outside the primary button and the chart\'s current value (ui/Button, ui/Fab, plan/PlanTimeline)', re: /\bonAccent\b|\bcolors\.accent\b|\btone=\{?['"`](accent|onAccent)['"`]/ },
];

function scanAccent(text, file) {
  if (ACCENT_ALLOWED.some((a) => file === a || file.startsWith(a))) return [];
  const found = [];
  stripComments(text).split('\n').forEach((line, i) => {
    for (const rule of ACCENT_RULES) {
      const m = rule.re.exec(line);
      if (m) found.push({ file, line: i + 1, rule: rule.name, match: m[0] });
    }
  });
  return found;
}

// Button kinds: a primary action is kind="accent"; kind="danger" (the red fill) is for the destructive confirms only, listed
// here by label. The old kind="primary" (the red pill) no longer exists.
const DANGER_LABELS = ['Remove from watch', 'Clear memory', 'Clear conversation'];
const KIND_RULES = [
  { name: 'kind="primary" no longer exists (a primary action is kind="accent")', re: /kind=\{?['"`]primary['"`]|kind\s*[:=]\s*[^'"`\n]*['"`]primary['"`]/ },
];

function scanButtons(text, file) {
  if (file === path.join(SRC, 'ui', 'Button.tsx')) return [];
  const found = [];
  stripComments(text).split('\n').forEach((line, i) => {
    for (const rule of KIND_RULES) {
      const m = rule.re.exec(line);
      if (m) found.push({ file, line: i + 1, rule: rule.name, match: m[0] });
    }
    // Any 'danger' literal on a kind expression, literal or conditional (kind={x ? 'danger' : 'secondary'}).
    const d = /kind\s*[:=]\s*[^'"`\n]*['"`]danger['"`]/.exec(line);
    if (d && !DANGER_LABELS.some((l) => line.includes(l))) found.push({ file, line: i + 1, rule: `kind="danger" (the red fill) only for ${DANGER_LABELS.join(', ')}`, match: d[0] });
  });
  return found;
}

function scanRed(text, file) {
  if (RED_ALLOWED.some((a) => file === a || file.startsWith(a))) return [];
  const found = [];
  stripComments(text).split('\n').forEach((line, i) => {
    for (const rule of RED_RULES) {
      const m = rule.re.exec(line);
      if (m) found.push({ file, line: i + 1, rule: rule.name, match: m[0] });
    }
  });
  return found;
}

/** Code without comments, keeping line numbers, so "#22" in a comment isn't a colour. */
function stripComments(text) {
  return text
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/(^|[^:'"`])\/\/.*$/gm, (m, lead) => lead + ' '.repeat(m.length - lead.length));
}

function scanText(text, file) {
  const found = [];
  stripComments(text).split('\n').forEach((line, i) => {
    for (const rule of RULES) {
      const m = rule.re.exec(line);
      if (m) found.push({ file, line: i + 1, rule: rule.name, match: m[0] });
    }
  });
  return found;
}

function walk(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) return e.name === 'node_modules' || e.name === '__snapshots__' ? [] : walk(p);
    return /\.(tsx?|jsx?|mjs|cjs|json)$/.test(e.name) ? [p] : [];
  });
}

function approvedValues() {
  const t = JSON.parse(fs.readFileSync(path.join(SRC, 'theme', 'design-tokens.json'), 'utf8'));
  return new Set(Object.values(t.colors).flatMap((m) => Object.values(m)).map((v) => String(v).toUpperCase()));
}

function checkAppJson() {
  const allowed = approvedValues();
  const text = fs.readFileSync(path.join(ROOT, 'app.json'), 'utf8');
  return [...text.matchAll(/#[0-9a-fA-F]{3,8}\b/g)]
    .filter((m) => !allowed.has(m[0].toUpperCase()))
    .map((m) => ({ file: path.join(ROOT, 'app.json'), line: text.slice(0, m.index).split('\n').length,
      rule: 'colour not in the approved tokens', match: m[0] }));
}

function check() {
  // App code only: tests may hold literal colours to compare against.
  const files = walk(SRC).filter((f) => !GENERATED.has(f) && !/\.test\.[jt]sx?$/.test(f));
  const code = files.filter((f) => /\.(tsx?|jsx?|mjs|cjs)$/.test(f));
  return [...files.flatMap((f) => scanText(fs.readFileSync(f, 'utf8'), f)), ...code.flatMap((f) => scanRed(fs.readFileSync(f, 'utf8'), f)),
    ...code.flatMap((f) => scanAccent(fs.readFileSync(f, 'utf8'), f)), ...code.flatMap((f) => scanButtons(fs.readFileSync(f, 'utf8'), f)), ...checkAppJson()];
}

module.exports = { check, scanText, scanRed, scanAccent, scanButtons, SRC };

if (require.main === module) {
  const problems = check();
  for (const p of problems) console.error(`${path.relative(ROOT, p.file)}:${p.line}  ${p.rule}: ${p.match}`);
  if (problems.length) {
    console.error(`\n${problems.length} colour problem(s): a literal outside src/theme/tokens.ts (use a token), or red outside a destructive button.`);
    process.exit(1);
  }
  console.log('check-colours: no colour literals outside the tokens, red only in destructive buttons, and the accent only in the buttons and the chart');
}
