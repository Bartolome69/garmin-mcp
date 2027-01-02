// Progress's calculations, for the web app: garmin_mcp/app/progress-core.js, made from the same files this app runs, so the
// tiles, the weekly volume, the headlines and the chart scales are the same numbers and words in both. The web app has no
// build step, so the result is committed; CI runs this with --check, which fails when it is behind.
//
//   node scripts/progress-web.js           write it
//   node scripts/progress-web.js --check   fail when it isn't what these files make
const { bundle } = require('./web-bundle');

bundle({
  script: 'progress-web.js', out: 'progress-core.js', what: 'Progress',
  entries: ['domain/format', 'domain/units', 'ui/chart/scale', 'features/plan/blockModel', ...['volume', 'tiles', 'deeper', 'model'].map((n) => `features/progress/${n}`)],
});
