#!/usr/bin/env node
// The layout acceptance checks in one command (milestones 3 and 4, re-run every
// milestone): exports the web build with sample data (the persona, Coach on), then
// runs layout-check.js (Today above the fold at 390x844) and plan-check.js (the week's
// seven rows, no FAB, Week / Block, a 10-rep session fits without scrolling)
// and text-check.js (no Coach chip and nothing in the workout editor is cut off at 360 or 390 pt, milestone 14)
// and today-check.js (Today's share icon, week strip and "This week" at 360 and 390 pt, 100% and 200% text: 44 pt targets, nothing cut)
// and tabbar-check.js (the five tabs, their order, selection and colours at 360 and 390 pt)
// and components-check.js (the shared components' catalogue at 360 and 390 pt, 100% and 200% text: nothing cut or sideways, 44 pt controls)
// and block-check.js (the Week header at 360 and 390 pt for a 12-, 20-, 25- and 26-week plan, a Saturday race, a Garmin plan with no phase, and a far week in each state;
// Block's race day as entered in London and Auckland)
// and block-chart-check.js (Plan · Block, N06: the weekly km chart, phases, panel and stats at 360 and 390 pt, 100% and 200% text)
// and run-check.js (Run detail N03 and Session detail N04), progress-check.js (Progress N07), coach-check.js (Coach N08)
// and you-check.js (You N09), each at 360 and 390 pt, 100% and 200% text: nothing cut or sideways, 44 pt targets, one primary at most.
// Needs Playwright's Chromium: `npx playwright install chromium` once (CI does it).
//
//   npm run layout [-- screenshots-dir]
//   npm run layout:block [-- screenshots-dir]     only block-check.js

const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const args = process.argv.slice(2);
const onlyAt = args.indexOf('--only');
const only = onlyAt >= 0 ? args.splice(onlyAt, 2)[1] : null;
const shots = args[0];
const out = fs.mkdtempSync(path.join(os.tmpdir(), 'daash-web-'));
const run = (cmd, args, env = {}) => execFileSync(cmd, args, { stdio: 'inherit', cwd: path.join(__dirname, '..'), env: { ...process.env, ...env } });

let failed = false;
try {
  run('npx', ['expo', 'export', '--platform', 'web', '--output-dir', out], { EXPO_PUBLIC_DAASH_FIXTURE: '1', CI: '1' });
  for (const check of ['layout-check.js', 'plan-check.js', 'text-check.js', 'block-check.js', 'block-chart-check.js', 'today-check.js', 'tabbar-check.js',
    'components-check.js', 'run-check.js', 'progress-check.js', 'coach-check.js', 'you-check.js'].filter((c) => !only || c === only)) {
    console.log(`\n${check}`);
    try { run('node', [path.join(__dirname, check), out, ...(shots ? [shots] : [])]); } catch { failed = true; }
  }
} finally {
  fs.rmSync(out, { recursive: true, force: true });
}
process.exit(failed ? 1 : 0);
