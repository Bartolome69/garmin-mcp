// Taking the runner off this phone (Sign out, and the debug menu's "Reset to new user"):
// the root providers outlive the tabs, so what they hold in memory goes first: the watch
// queue (and any send under way, so nothing is written back) and the flags. Then the
// token and everything the phone keeps for the runner (api/session.ts). The device's own
// settings stay. Nothing is written to the watch or the account.
import { useCallback } from 'react';

import { signOut } from '../../api/session';
import { useDb } from '../../db/DbContext';
import { useFlags } from '../../flags/FlagsProvider';
import { useProState } from '../pro/ProProvider';
import { clearSamplePlan } from '../sample/plan';
import { useStrength } from '../strength/StrengthProvider';
import { useWatch } from '../watch/WatchProvider';

export function useForgetRunner(): () => Promise<void> {
  const db = useDb();
  const watch = useWatch();
  const flags = useFlags();
  const { reset: resetPro } = useProState();
  const strength = useStrength();
  return useCallback(async () => {
    watch.reset();
    flags.reset();
    resetPro();
    await strength.reset();    // what was being written is written before the rows go
    clearSamplePlan();         // the sample goes back to its own plan
    await signOut(db).catch(() => {});
  }, [db, watch, flags, strength, resetPro]);
}
