// The day the tests run on, and the sample runner's ids on it. The sample is dated from the
// device's own day (features/sample/), so every test starts on this one: a Friday in week 7 of
// the sample plan (Build), with today's intervals still to run, this week's Tuesday to
// Thursday runs done, and the race a Sunday in April. Test-only.
import { addDays } from '../domain/format';

export const PINNED_TODAY = '2027-01-22';

/** The sample's session ids on the pinned day: `<date>-<type>`, the run's own id for a day that was run. */
export const SAMPLE_IDS = {
  /** Today's session: Intervals 5 × 1 km. */
  today: `${PINNED_TODAY}-intervals`,
  /** A planned tempo run two weeks on, not on the watch yet (the sample puts this week's and next week's there): it has Send to watch. */
  nextTempo: `${addDays(PINNED_TODAY, 11)}-tempo`,
  /** This week's recorded runs: Tuesday's easy run with strides, Wednesday's 6 × 800 m, Thursday's run club. */
  runTue: `${addDays(PINNED_TODAY, -3)}-easy`,
  runWed: `${addDays(PINNED_TODAY, -2)}-intervals`,
  runThu: `${addDays(PINNED_TODAY, -1)}-easy`,
};
