import { afterEach, describe, expect, it } from '@jest/globals';

import { watchWords } from '../ui/session/WatchStatus';
import { statusWords } from './plan/DayRow';
import { noteSource, onGarmin, onWhat, resetSource } from './source';

describe('where sessions live (Dec 19)', () => {
  afterEach(() => resetSource());

  it('a Garmin account reads as before', () => {
    noteSource({});
    expect(onGarmin()).toBe(true);
    expect(watchWords('on_watch', '07:10')).toBe('On your watch · 07:10');
    expect(watchWords('changed_pending_sync', null)).toBe('Changed · arrives at next sync');
  });

  it('an Intervals.icu account names its Intervals.icu calendar, never the watch', () => {
    noteSource({ sourceName: 'Intervals.icu' });
    expect(onWhat()).toBe('your Intervals.icu calendar');
    expect(watchWords('on_watch', null)).toBe('On your Intervals.icu calendar');
    expect(watchWords('changed_pending_sync', null)).toBe('Changed on your Intervals.icu calendar');
    expect(watchWords('not_sent', null)).toBe('Not on your Intervals.icu calendar');
    const s = { done: false, watch: { state: 'on_watch', at: null } } as unknown as Parameters<typeof statusWords>[0];
    expect(statusWords(s)).toBe('On your Intervals.icu calendar');
  });
});
