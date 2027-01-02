// Daash Pro in the app: what each state shows, each trial card once, Goal confidence on Free from the teaser alone, and
// nowhere a price or a way to buy. The words are the server's (garmin_mcp/pro.py; tests/pro_trial_test.py checks them).
import { describe, expect, it, jest } from '@jest/globals';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { StyleSheet } from 'react-native';

import { colors } from '../../theme/calm';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { FailureBanner } from '../../ui/StateViews';
import { ConfidenceCard } from '../progress/ConfidenceCard';
import { ConfidenceSummary, ConfidenceView } from '../progress/ConfidenceView';
import { sampleConfidence, type ConfidenceAnswer } from '../progress/confidence';
import { Membership } from './Membership';
import { lockedSample, parsePro, samplePro, type Pro } from './pro';
import { BrokenConnection, ProTeaser, REFUND_LINE, TrialCardOnToday } from './ProNotice';
import { ProMark } from './ProParts';
import { ProProvider, usePro } from './ProProvider';

const sample = (state: string) => samplePro('web', `?pro=${state}`);
const draw = (ui: ReactNode, pro: Pro | null = null, more: object = {}) =>
  render(<ThemeProvider><ProProvider initial={pro} {...more}>{ui}</ProProvider></ThemeProvider>);
const words = () => JSON.stringify(screen.toJSON() ?? '');
const WAIT = 'Your trend appears after 3 weeks of running.';
const SELLS = /£|\$\d|stripe|upgrade|\bbuy\b|subscribe\b|a month|a year|daash\.run\/(app|pro)/i;
const STATES = ['free', 'started', 'trial', 'ending', 'ended', 'pro', 'broken'];

describe('the answer', () => {
  it('reads a state, and nothing for no Pro, an older server or a state it does not know', () => {
    expect(parsePro({ pro: sample('trial') })).toMatchObject({ status: 'trial', trial: { days_left: 9, chip: 'Pro trial · 9 days left', card: null } });
    for (const raw of [null, {}, { pro: null }, { pro: { status: 'gold' } }, 'no']) expect(parsePro(raw)).toBeNull();
    expect(parsePro({ pro: { status: 'trial', trial: { days_left: 3, card: { kind: 'sale', title: 'Hello' } } } })?.trial?.card).toBeNull();
  });
  it('a phone never shows the harness states', () => {
    expect(samplePro('ios', '?pro=free')).toBeNull();
    expect(samplePro('android', '?pro=free')).toBeNull();
  });
});

describe('every state', () => {
  it.each(STATES)('%s: no price and no way to buy, on You, Today, Coach or Goal confidence', async (state) => {
    const pro = sample(state)!;
    const answer = pro.status === 'free' ? lockedSample(sampleConfidence()) : sampleConfidence();
    await draw(<><ProMark pro={pro} /><Membership pro={pro} /><TrialCardOnToday place="above" visible onConfidence={() => {}} /><TrialCardOnToday place="below" visible onPro={() => {}} /><ProTeaser onPro={() => {}} /><ConfidenceCard answer={answer} onOpen={() => {}} /><BrokenConnection /><ConfidenceSummary answer={answer} onOpen={() => {}} /><ConfidenceView answer={answer} /></>, pro);
    expect(words()).not.toMatch(SELLS);
    expect(words()).not.toMatch(/undefined|NaN/);
  });
  it('nothing of Pro when the server says nothing', async () => {
    await draw(<><ProMark pro={null} /><Membership pro={null} /><TrialCardOnToday place="above" visible /><TrialCardOnToday place="below" visible /><ProTeaser onPro={() => {}} /><ConfidenceCard answer={sampleConfidence()} onOpen={() => {}} /><BrokenConnection /><ConfidenceView answer={sampleConfidence()} /></>);
    expect(words()).not.toMatch(/\bPro\b/);
  });
});

describe('You', () => {
  it('Free: the two rows Pro adds, and what stays free', async () => {
    await draw(<Membership pro={sample('free')} />);
    expect(screen.getByText('You’re on Free')).toBeTruthy();
    expect(screen.getByLabelText('Coach messages. Free: 3 a day. Pro: 30 a day')).toBeTruthy();
    expect(screen.getByLabelText(/^Goal confidence\. Free: Score and finish time/)).toBeTruthy();
    expect(screen.getByText('Sending workouts and changing your plan stay free.')).toBeTruthy();
    expect(words()).not.toMatch(/Workouts to your watch|Changing your plan"/);
  });
  it('a watch that sends too little for Goal confidence is not told it is in Pro', async () => {
    await draw(<Membership pro={{ ...sample('free')!, source: 'polar' }} />);
    expect(words()).not.toMatch(/Goal confidence/);
  });
  it('the trial: its chip and the day it ends', async () => {
    await draw(<Membership pro={sample('trial')} />);
    expect(screen.getByText('Pro trial · 9 days left')).toBeTruthy();
    expect(words()).toMatch(/until 31 January/);
  });
  it('Pro: the badge and the renewal day, a cancelled one its last day', async () => {
    const { unmount } = await draw(<Membership pro={sample('pro')} />);
    expect(screen.getByTestId('pro-badge')).toBeTruthy();
    expect(screen.getByText('Renews 22 January 2028')).toBeTruthy();
    await unmount();
    await draw(<Membership pro={{ ...sample('pro')!, state: 'cancelled' }} />);
    expect(screen.getByText('Daash Pro until 22 January 2028')).toBeTruthy();
  });
});

describe('the trial cards', () => {
  it.each(['started', 'ending', 'ended'] as const)('%s: seen once, and gone for good when closed', async (kind) => {
    const tell = jest.fn<(k: string, a: string) => Promise<unknown>>().mockResolvedValue({});
    const raw = { pro: sample(kind) };
    const place = kind === 'started' ? 'above' : 'below', close = kind === 'ended' ? 'Stay on Free' : 'OK';
    const { rerender } = await draw(<TrialCardOnToday place={place} visible={false} />, sample(kind), { tell });
    expect(tell).not.toHaveBeenCalled();
    const ui = (fetcher?: () => Promise<unknown>) => <ThemeProvider><ProProvider tell={tell} fetcher={fetcher}><TrialCardOnToday place={place} visible /><TrialCardOnToday place={place === 'above' ? 'below' : 'above'} visible /></ProProvider></ThemeProvider>;
    await rerender(ui());
    expect(tell.mock.calls).toEqual([[kind, 'seen']]);
    await fireEvent.press(screen.getByText(close));
    expect(screen.queryByTestId('pro-trial')).toBeNull();
    expect(tell.mock.calls).toEqual([[kind, 'seen'], [kind, 'closed']]);
    // The server's next answer may have been written before it heard: the card stays closed.
    await rerender(ui(async () => raw));
    await act(async () => {});
    expect(screen.queryByTestId('pro-trial')).toBeNull();
    // And the server is told again, in case the first word was lost.
    expect(tell.mock.calls.slice(2)).toEqual([[kind, 'closed']]);
  });
  it('says what they used, in the server’s words', async () => {
    await draw(<TrialCardOnToday place="below" visible />, sample('ending'));
    expect(screen.getByText('So far you\'ve asked Coach 14 times and checked goal confidence 5 times.')).toBeTruthy();
  });
});

describe('the watch that stopped connecting', () => {
  it('says so to a subscriber, with the way back and the refund line', async () => {
    await draw(<BrokenConnection />, sample('broken'));
    expect(screen.getByText('Reconnect')).toBeTruthy();
    expect(screen.getByText(REFUND_LINE)).toBeTruthy();
    expect(REFUND_LINE).toBe("If Daash stops working with your watch, email support@daash.run and we'll refund the unused part of your subscription.");
  });
  it('signed out with Pro: it is still theirs', async () => {
    const { unmount } = await draw(<FailureBanner failure="signedOut" />, sample('pro'));
    expect(words()).toMatch(/Your Daash Pro is still active/);
    await unmount();
    await draw(<FailureBanner failure="signedOut" />, sample('free'));
    expect(words()).not.toMatch(/\bPro\b/);
  });
});

describe('Goal confidence', () => {
  const order = () => [...words().matchAll(/"testID":"(confidence-[a-z]+|pro-badge)"/g)].map((m) => m[1]);
  it('Free: the gap and the first change whole, the rest as headings, Pro under them and the question last', async () => {
    const full = sampleConfidence();
    const feel = { question: 'Does this estimate feel right?', options: [{ key: 'yes', label: 'Yes' }], said: null, why: null, why_label: 'Why', why_max: 100, note: 'Only Daash reads it.' };
    await draw(<ConfidenceView answer={{ ...lockedSample(full), feel }} onFeel={async () => feel} />, sample('free'));
    expect(screen.getByTestId('confidence-gap')).toHaveTextContent("You're 1 min off 3:15.");
    expect(screen.getByTestId('confidence-first')).toHaveTextContent(new RegExp('Take the long run to 28 km'));
    const seen = order();
    for (const [a, b] of [['confidence-result', 'confidence-first'], ['confidence-first', 'confidence-locked'], ['confidence-locked', 'confidence-pro'], ['confidence-pro', 'confidence-feel']]) {
      expect(seen.indexOf(a)).toBeLessThan(seen.indexOf(b));
      expect(seen).toContain(a);
    }
    for (const a of full.actions!.slice(1)) expect(words()).not.toContain(a.text);
    for (const f of full.factors) expect(words()).not.toContain(f.line);
  });
  it('no goal, no gap and no history: a useful line and the hook, and no empty card', async () => {
    const bare = { ...lockedSample(sampleConfidence()), gap: null, teaser: { gap_line: null, first_title: 'What would help most', first: null, hook: 'See what would make your next race faster.', locked: [{ key: 'pace', title: 'Race pace', hook: 'What your recent runs say about your race pace.' }] } } as ConfidenceAnswer;
    await draw(<ConfidenceView answer={bare} />, sample('free'));
    expect(screen.getByText('See what would make your next race faster.')).toBeTruthy();
    expect(screen.queryByTestId('confidence-first')).toBeNull();
    expect(screen.queryByTestId('confidence-gap')).toBeNull();
  });
  it('Pro and the trial: the badge, and the trend right under the score', async () => {
    for (const state of ['pro', 'trial']) {
      const { unmount } = await draw(<ConfidenceView answer={sampleConfidence()} />, sample(state));
      const seen = order();
      expect(seen.indexOf('pro-badge')).toBeLessThan(seen.indexOf('confidence-result'));
      expect(seen.indexOf('confidence-trend')).toBeLessThan(seen.indexOf('confidence-next'));
      await unmount();
    }
  });
  it('before there are three weeks: when the trend will be there, for Pro alone', async () => {
    const young = { ...sampleConfidence(), trend: null, trend_wait: WAIT };
    const { unmount } = await draw(<ConfidenceView answer={young} />, sample('pro'));
    expect(screen.getByText(WAIT)).toBeTruthy();
    await unmount();
    await draw(<ConfidenceView answer={young} />);
    expect(screen.queryByTestId('confidence-trend')).toBeNull();
  });
});

describe('what shows Pro is on', () => {
  const edge = (id: string) => StyleSheet.flatten(screen.getByTestId(id).props.style);
  it.each(['trial', 'pro'])('%s: the score cards have the badge and the gold top, and what Pro added says so', async (state) => {
    await draw(<><ConfidenceCard answer={sampleConfidence()} onOpen={() => {}} /><ConfidenceSummary answer={sampleConfidence()} onOpen={() => {}} /></>, sample(state));
    for (const id of ['confidence-card', 'goal-confidence']) expect(edge(id)).toMatchObject({ borderTopColor: colors.pro, borderTopWidth: 2 });
    expect(screen.getAllByTestId('pro-badge')).toHaveLength(2);
    await draw(<ConfidenceView answer={sampleConfidence()} />, sample(state));
    expect(screen.getAllByTestId('pro-label')).toHaveLength(4);
  });
  it('Free, and anyone Pro does not reach: the same cards, plain', async () => {
    for (const pro of [sample('free'), null]) {
      const { unmount } = await draw(<><ConfidenceCard answer={sampleConfidence()} onOpen={() => {}} /><ConfidenceSummary answer={{ ...sampleConfidence(), locked: !!pro }} onOpen={() => {}} /><ConfidenceView answer={pro ? lockedSample(sampleConfidence()) : sampleConfidence()} /></>, pro);
      for (const id of ['confidence-card', 'goal-confidence']) expect(edge(id).borderTopWidth ?? 1).toBe(1);
      expect(screen.queryByTestId('pro-label')).toBeNull();
      await unmount();
    }
  });
  it('a status is never the Pro colour', () => {
    for (const c of [colors.statusOnTrack, colors.statusBuilding, colors.statusBehind, colors.warn]) expect(c).not.toBe(colors.pro);
  });
  it('too little running: one way to add past runs, in the trend’s own card', async () => {
    await draw(<ConfidenceView answer={{ ...sampleConfidence(), trend: null, trend_wait: WAIT, import_history: 'https://daash.run/x' }} />, sample('pro'));
    expect(screen.getAllByText('Add past runs')).toHaveLength(1);
    expect(screen.queryByTestId('confidence-history')).toBeNull();
  });
});

describe('Today’s small card on Free', () => {
  it('goes at once when closed, and the server is told', async () => {
    const tellTeaser = jest.fn<() => Promise<unknown>>().mockResolvedValue({});
    const onPro = jest.fn();
    await draw(<ProTeaser onPro={onPro} />, sample('free'), { tellTeaser });
    await fireEvent.press(screen.getByText('Goal confidence in full, and more Coach messages'));
    expect(onPro).toHaveBeenCalled();
    await fireEvent.press(screen.getByTestId('pro-teaser-close'));
    expect(screen.queryByTestId('pro-teaser')).toBeNull();
    expect(tellTeaser).toHaveBeenCalledTimes(1);
  });
});

describe('the provider', () => {
  it('a kept answer never shows a trial card: only the server knows if it was closed since', async () => {
    let answer: (v: unknown) => void = () => {};
    const store = { load: async () => ({ pro: sample('ending') }), save: async () => {} };
    await draw(<TrialCardOnToday place="below" visible />, null, { store, fetcher: () => new Promise((ok) => { answer = ok; }) });
    await act(async () => {});
    expect(screen.queryByTestId('pro-trial')).toBeNull();
    await act(async () => { answer({ pro: sample('ending') }); });
    expect(screen.getByTestId('pro-trial')).toBeTruthy();
  });
  const Shown = () => <ProMark pro={usePro()} />;
  it('opens on the last answer, then the server’s; a failed ask keeps it', async () => {
    const save = jest.fn<(raw: unknown) => Promise<void>>().mockResolvedValue();
    const { unmount } = await draw(<Shown />, null, { store: { load: async () => ({ pro: sample('trial') }), save }, fetcher: async () => ({ pro: sample('pro') }) });
    await waitFor(() => expect(screen.getByTestId('pro-badge')).toBeTruthy());
    expect(save).toHaveBeenCalledTimes(1);
    await unmount();
    await draw(<Shown />, null, { store: { load: async () => ({ pro: sample('trial') }), save }, fetcher: async () => null });
    await waitFor(() => expect(screen.getByTestId('pro-chip')).toBeTruthy());
  });
});
