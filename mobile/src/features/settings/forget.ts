// Taking the runner off this phone (Sign out, and the debug menu's "Reset to new user"):
// the root providers outlive the tabs, so what they hold in memory goes first: the watch
// queue (and any send under way, so nothing is written back), Plus and the flags. Then the
// token and everything the phone keeps for the runner (api/session.ts). The device's own
// settings stay. Nothing is written to the watch or the account.
import { useCallback } from 'react';

import { signOut } from '../../api/session';
import { useDb } from '../../db/DbContext';
import { useFlags } from '../../flags/FlagsProvider';
import { useEntitlement } from '../plus/EntitlementsProvider';
import { clearSamplePlan } from '../sample/plan';
import { useWatch } from '../watch/WatchProvider';

export function useForgetRunner(): () => Promise<void> {
  const db = useDb();
  const watch = useWatch();
  const entitlements = useEntitlement();
  const flags = useFlags();
  return useCallback(async () => {
    watch.reset();
    entitlements.reset();
    flags.reset();
    clearSamplePlan();         // the sample goes back to its own plan
    await signOut(db).catch(() => {});
  }, [db, watch, entitlements, flags]);
}
