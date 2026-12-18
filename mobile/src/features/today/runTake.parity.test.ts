// The coach's take (Dec 18) in the native app and the PWA are the same words for the same run: this file holds the
// native app's take for every run-detail fixture, and tests/app_run_take_test.js holds the PWA's (garmin_mcp/app/app.js
// runTake) to the same file. After a deliberate change: WRITE_TAKES=1 npx jest src/features/today/runTake.parity.
import { describe, expect, it } from '@jest/globals';
import fs from 'fs';
import path from 'path';

import DETAILS from '../run/runDetail.fixture.json';
import type { RunDetail } from '../run/model';
import { afterText } from './coachNote';

const FILE = path.join(__dirname, 'runTake.expected.json');
const RUNS = (DETAILS as unknown as { cases: Record<string, RunDetail> }).cases;

describe('the coach’s take, shared with the PWA', () => {
  it('is the same for every run-detail fixture as the shared file says', () => {
    const takes = Object.fromEntries(Object.entries(RUNS).map(([name, d]) => [name, afterText(d)]));
    if (process.env.WRITE_TAKES) fs.writeFileSync(FILE, `${JSON.stringify(takes, null, 2)}\n`);
    expect(takes).toEqual(JSON.parse(fs.readFileSync(FILE, 'utf8')));
  });
});
