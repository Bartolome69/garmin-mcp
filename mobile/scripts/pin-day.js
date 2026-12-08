// The device's day for the browser checks. The sample is dated from the device's own clock
// (features/sample/), so a check that measures Today or Plan has to say which day it is on:
// unpinned it would measure whichever day it runs, and on some days the sample is not mid-plan
// (before week 1 Today has no session card; see layout-check.js).
//
// Fri 22 Jan 2027: week 7 of the sample plan (Build), intervals still to run, this week's
// Tuesday to Thursday runs done, London a Sunday in April.
const MID_PLAN = '2027-01-22';
// Mon 30 Nov 2026: the plan starts the Monday after (7 Dec), so Today says when and offers this week.
const PLAN_STARTS_LATER = '2026-11-30';

/**
 * Pin the page's date to 10:00 on `iso` (UTC). Only the date is fixed: timers and animation frames keep running
 * (clock.install would fake them too, and the app, which waits on timers, never finishes drawing). Call before the first goto.
 */
async function pinDay(page, iso = MID_PLAN) {
  await page.clock.setFixedTime(new Date(`${iso}T10:00:00Z`));
}

module.exports = { MID_PLAN, PLAN_STARTS_LATER, pinDay };
