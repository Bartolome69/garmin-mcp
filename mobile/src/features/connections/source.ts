import { Platform } from 'react-native';

import { getJson, postJson } from '../../api/client';
import { sampleData } from '../../data/sample';
import { localToday } from '../../data/today';
import { rebase } from '../sample/rebase';
import { sampleYou } from '../sample/you';
import FIXTURE from './connections.fixture.json';
import type { ConnectionsVM } from './model';

/**
 * Connections from the server: GET /app/api/v1/connections returns
 * garmin_mcp/domain/connections.py view(...); POST /app/api/v1/connections/priority
 * {order} and /app/api/v1/connections/keep-apart {pairs} store the runner's changes.
 * With sample data the sample runner's connections, connections.fixture.json written by
 * scripts/domain_fixtures.py from that engine, moved into the device's own week; with a token
 * a failure is the screen's error, never the sample.
 */
const RAW = FIXTURE as unknown as { _anchor: string; cases: Record<'ios' | 'android', ConnectionsVM> };

export function fixtureConnections(os: string = Platform.OS, today = localToday()): ConnectionsVM {
  return sampleYou(rebase(os === 'ios' ? RAW.cases.ios : RAW.cases.android, RAW._anchor, today), today);
}

export async function fetchConnections(): Promise<ConnectionsVM> {
  return sampleData() ? fixtureConnections() : getJson<ConnectionsVM>('/app/api/v1/connections');
}

/** Best effort: the device keeps the change either way, and sends it again next time. Nothing is sent for sample data. */
export async function sendChanges(change: { priority?: string[]; keptApart?: [string, string][] }): Promise<boolean> {
  if (sampleData()) return true;
  try {
    if (change.priority) await postJson('/app/api/v1/connections/priority', { order: change.priority });
    if (change.keptApart) await postJson('/app/api/v1/connections/keep-apart', { pairs: change.keptApart });
    return true;
  } catch {
    return false;
  }
}
