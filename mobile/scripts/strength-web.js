// The strength logger's rules, for the web app: garmin_mcp/app/strength-core.js, made from the same files this app runs
// (src/features/strength/*.ts and the few date helpers they use), so a set is ticked, carried, saved and synced alike in
// both. The web app has no build step, so the result is committed; CI runs this with --check, which fails when it is behind.
//
//   node scripts/strength-web.js           write it
//   node scripts/strength-web.js --check   fail when it isn't what these files make
const { bundle } = require('./web-bundle');

bundle({
  script: 'strength-web.js', out: 'strength-core.js', what: 'strength',
  entries: ['domain/format', ...['weight', 'model', 'staples', 'catalogue', 'planned', 'history', 'logged', 'sync', 'entry', 'words', 'watch']
    .map((n) => `features/strength/${n}`)],
});
