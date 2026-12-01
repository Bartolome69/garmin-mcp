// Every test starts on a phone at 100% text: 390 × 844 pt, as the boards are drawn.
// (React Native's Jest preset reports a 750 × 1334 window at 200% text.) The snapshot
// matrix and the large-layout tests set other sizes with setWindow (testing/screens.tsx).
// Calendar dates are read without time zones (domain/format.ts), so they read the same in any zone. A few clock times (the
// widgets' "Updated 07:02", the queue's) are drawn in the process's own zone, which Jest fixes when it starts: setting
// process.env.TZ here moves nothing. CI runs in UTC; `TZ=Europe/London npx jest <file>` tries another, and
// `npm run test:tz` runs the race-date tests in four zones (scripts/tz-check.js).
import { jest } from '@jest/globals';
import { Dimensions } from 'react-native';

import { setTodayForTests } from '../data/today';
import { PINNED_TODAY } from './sample';

const window = { width: 390, height: 844, scale: 3, fontScale: 1 };
Dimensions.set({ window, screen: window });

// The device's day, the same in every test (the sample is dated from it; see testing/sample.ts).
setTodayForTests(PINNED_TODAY);

// The two native modules the share sheet loads (features/share/native.ts). Tests use the fake
// ShareIO; the one that checks the device implementation reads what these were asked.
jest.mock('react-native-view-shot', () => ({ captureRef: jest.fn(async () => 'file:///tmp/session.png') }));
jest.mock('expo-sharing', () => ({ isAvailableAsync: jest.fn(async () => true), shareAsync: jest.fn(async () => undefined) }));
