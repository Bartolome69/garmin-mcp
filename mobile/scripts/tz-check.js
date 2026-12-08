#!/usr/bin/env node
// A race's date is the day on the calendar, whatever zone the phone is in. Jest cannot change the
// zone inside a process (the zone is fixed when the process starts), so this runs the one file that
// asserts it, src/domain/dates.tz.test.ts, four times, once in each zone: UTC, Europe/London
// (a Sunday in British Summer Time and in Greenwich Mean Time), America/Los_Angeles (behind UTC)
// and Pacific/Auckland (ahead of it). DAASH_TZ_EXPECT tells the file which zone to prove it is in.
//
//   npm run test:tz

const { spawnSync } = require('child_process');
const path = require('path');

const ZONES = ['UTC', 'Europe/London', 'America/Los_Angeles', 'Pacific/Auckland'];
const root = path.resolve(__dirname, '..');
let failed = false;
for (const zone of ZONES) {
  console.log(`\n== TZ=${zone}`);
  const run = spawnSync('npx', ['jest', 'src/domain/dates.tz.test.ts', '--selectProjects', 'ios', '--ci'], {
    cwd: root, stdio: 'inherit', env: { ...process.env, TZ: zone, DAASH_TZ_EXPECT: zone },
  });
  if (run.status !== 0) failed = true;
}
console.log(failed ? '\ntz-check: failed' : `\ntz-check: the race date reads the same in ${ZONES.join(', ')}`);
process.exit(failed ? 1 : 0);
