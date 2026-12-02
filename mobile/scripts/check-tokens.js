#!/usr/bin/env node
// `npm run tokens:check`. The native theme is hand-written (src/theme/calm.ts, dark only) and is the only
// source of the app's colours. Native widget code cannot import TypeScript, so src/theme/widget-colors.json holds
// the same values; this asserts the two stay equal and that calm.ts has exactly the expected names.
// It also asserts the app never imports the PWA-generated theme/tokens.ts (scripts/build_tokens.py still writes
// that file and its design-tokens.json from app.css; they are PWA leftovers the app does not use).
//
//   node scripts/check-tokens.js      exit 1 and say what differs
//
// The PWA's own tokens (garmin_mcp/app/app.css, scripts/build_tokens.py, tests/tokens_test.py) are separate and untouched.

const fs = require('fs');
const path = require('path');

const SRC = path.resolve(__dirname, '..', 'src');
const THEME = path.join(SRC, 'theme');
const walk = (dir) => fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory()
  ? (e.name === '__snapshots__' || e.name === '__matrix__' ? [] : walk(path.join(dir, e.name)))
  : /\.tsx?$/.test(e.name) ? [path.join(dir, e.name)] : []));

const EXPECTED = {
  colors: ['bg', 'surface', 'line', 'text', 'text2', 'muted', 'accent', 'onAccent', 'good', 'warn', 'danger', 'dangerFill', 'onDanger'],
  sessionType: ['easy', 'quality', 'race', 'long', 'strength'],
};

/** The hex entries of `export const <name> = { key: '#RRGGBB', ... }` in calm.ts, in order. */
function readGroup(source, name) {
  const m = new RegExp(`export const ${name} = \\{([\\s\\S]*?)\\} as const;`).exec(source);
  if (!m) return null;
  const out = {};
  for (const e of m[1].matchAll(/^\s*(\w+):\s*'(#[0-9A-Fa-f]{6})'/gm)) out[e[1]] = e[2].toUpperCase();
  return out;
}

function check() {
  const problems = [];
  const source = fs.readFileSync(path.join(THEME, 'calm.ts'), 'utf8');
  const widgets = JSON.parse(fs.readFileSync(path.join(THEME, 'widget-colors.json'), 'utf8'));
  for (const [group, names] of Object.entries(EXPECTED)) {
    const ts = readGroup(source, group);
    if (!ts) { problems.push(`calm.ts has no \`${group}\` group`); continue; }
    if (JSON.stringify(Object.keys(ts)) !== JSON.stringify(names)) {
      problems.push(`calm.ts ${group} is [${Object.keys(ts)}], expected [${names}]`);
    }
    const w = widgets[group] || {};
    if (JSON.stringify(Object.keys(w)) !== JSON.stringify(names)) {
      problems.push(`widget-colors.json ${group} is [${Object.keys(w)}], expected [${names}]`);
    }
    for (const name of names) {
      const a = ts[name];
      const b = w[name] && String(w[name]).toUpperCase();
      if (a !== b) problems.push(`${group}.${name}: calm.ts has ${a}, widget-colors.json has ${b}`);
    }
  }
  for (const gone of ['light', 'hairline', 'brandText', 'sunken']) {
    if (new RegExp(`\\b${gone}\\b`).test(source.replace(/\/\/.*$/gm, ''))) problems.push(`calm.ts still names \`${gone}\` (dark only, no old names)`);
  }
  // The PWA-generated theme/tokens.ts (light and dark, old names) is not the app's theme: only theme/ itself may name it.
  for (const f of walk(SRC)) {
    if (f.startsWith(THEME + path.sep)) continue;
    if (/from\s+['"][^'"]*\/theme\/tokens['"]|design-tokens/.test(fs.readFileSync(f, 'utf8'))) {
      problems.push(`${path.relative(SRC, f)} imports the PWA-generated theme/tokens.ts (use theme/calm.ts)`);
    }
  }
  return problems;
}

module.exports = { check, readGroup, EXPECTED };

if (require.main === module) {
  const problems = check();
  for (const p of problems) console.error(`check-tokens: ${p}`);
  if (problems.length) process.exit(1);
  console.log('check-tokens: calm.ts is dark only with the expected names, and widget-colors.json equals it');
}
