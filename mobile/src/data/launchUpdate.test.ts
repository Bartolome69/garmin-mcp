// The launch applies a waiting app update under the splash (data/launchUpdate.ts).
import { describe, expect, it, jest } from '@jest/globals';

import { applyLaunchUpdate } from './launchUpdate';

function updates(over: Partial<{ isEnabled: boolean; isAvailable: boolean; isNew: boolean; fail: boolean }> = {}) {
  const o = { isEnabled: true, isAvailable: true, isNew: true, fail: false, ...over };
  const reloadAsync = jest.fn(async () => {});
  const fetchUpdateAsync = jest.fn(async () => ({ isNew: o.isNew }));
  const checkForUpdateAsync = jest.fn(async () => { if (o.fail) throw new Error('offline'); return { isAvailable: o.isAvailable }; });
  return { module: { isEnabled: o.isEnabled, checkForUpdateAsync, fetchUpdateAsync, reloadAsync }, reloadAsync, fetchUpdateAsync, checkForUpdateAsync };
}

describe('applyLaunchUpdate', () => {
  it('fetches a waiting update and restarts into it', async () => {
    const u = updates();
    await applyLaunchUpdate(() => u.module);
    expect(u.fetchUpdateAsync).toHaveBeenCalledTimes(1);
    expect(u.reloadAsync).toHaveBeenCalledTimes(1);
  });
  it('does nothing when the app is current', async () => {
    const u = updates({ isAvailable: false });
    await applyLaunchUpdate(() => u.module);
    expect(u.fetchUpdateAsync).not.toHaveBeenCalled();
    expect(u.reloadAsync).not.toHaveBeenCalled();
  });
  it('does not restart for an update that is not new', async () => {
    const u = updates({ isNew: false });
    await applyLaunchUpdate(() => u.module);
    expect(u.reloadAsync).not.toHaveBeenCalled();
  });
  it('does nothing where updates are off (Expo Go, development builds)', async () => {
    const u = updates({ isEnabled: false });
    await applyLaunchUpdate(() => u.module);
    expect(u.checkForUpdateAsync).not.toHaveBeenCalled();
  });
  it('lets the app start when the check fails, or the module is missing', async () => {
    await expect(applyLaunchUpdate(() => updates({ fail: true }).module)).resolves.toBeUndefined();
    await expect(applyLaunchUpdate(() => { throw new Error('no module'); })).resolves.toBeUndefined();
  });
});
