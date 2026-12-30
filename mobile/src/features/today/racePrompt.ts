// A race new on the runner's calendar that no plan covers (the web app's Today card): GET and POST
// /app/api/race-prompt. The server picks the race and writes the words. Sample data has none.
import { getJson, postJson } from '../../api/client';
import { sampleData } from '../../data/sample';

export type RacePrompt = {
  key: string; case?: string; name: string; when: string; title: string; sub: string;
  facts: { v: string; l: string }[]; cta: string; row_sub: string;
  /** card: the whole offer. row: one line, after "Not now". */
  mode: 'card' | 'row';
};
export type RaceAction = 'cta' | 'snooze' | 'not_goal';

export type RaceSource = { read: () => Promise<RacePrompt | null>; act: (r: RacePrompt, action: RaceAction) => Promise<string | null> };

const PATH = '/app/api/race-prompt';

/** Swapped by tests. */
export const raceSource: { current: RaceSource } = { current: {
  read: async () => {
    if (sampleData()) return null;
    const r = await getJson<Partial<RacePrompt>>(PATH);
    return r.key ? r as RacePrompt : null;
  },
  act: async (r, action) => (await postJson<{ message?: string }>(PATH, { key: r.key, action, case: r.case })).message ?? null,
} };
