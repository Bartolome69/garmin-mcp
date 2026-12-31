// Which Coach the app talks to. With a token on the phone: the server's (api.ts), and a
// failure is the Coach's own error state, never the stand-in's reply. With sample data showing
// (data/sample.ts: Expo Go with nobody signed in, the sample build, a development build): only
// the persona's stand-in (fake.ts), so the Coach never answers from an account the screens
// aren't showing, and the server never answers for the sample.
import { createContext } from 'react';

import { serverCoachApi, type CoachApi } from './api';
import { devThread, FakeCoach, sampleKnown } from './fake';
import { fullKnown, simulatedAllowance, simulatedCoachEmpty, simulatedMemoryFull } from './simMemory';
import { sampleData } from '../../data/sample';

/** Tests hand the provider their own Coach here. */
export const CoachApiContext = createContext<CoachApi | null>(null);

let shared: CoachApi | null = null;
let sample: CoachApi | null = null;

export function defaultCoachApi(): CoachApi {
  if (sampleData()) return (sample ??= new FakeCoach({ messages: simulatedCoachEmpty(true) ? [] : devThread(Date.now()), followups: true, allowance: simulatedAllowance(true), known: simulatedMemoryFull(true) ? fullKnown() : sampleKnown() }));
  return (shared ??= serverCoachApi());
}

/** Signing in or out: the next Coach starts from nothing (the stand-in's conversation is not the runner's). */
export function resetCoachApi(): void {
  shared = null;
  sample = null;
}
