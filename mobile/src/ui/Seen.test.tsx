// What counts as seen: half of it inside the window, once for each time the screen is in front.
import { describe, expect, it, jest } from '@jest/globals';
import { act, render } from '@testing-library/react-native';
import { Text } from 'react-native';

import { Moved, Seen } from './Seen';

const at = { y: 0, h: 100 };
type Measure = (x: number, y: number, w: number, h: number) => void;

describe('Seen', () => {
  it('waits until it is in view, and counts once a visit', async () => {
    const onSeen = jest.fn(), moved = new Set<() => void>();
    const ui = (live: boolean) => <Moved.Provider value={moved}><Seen live={live} onSeen={onSeen} measure={(tell: Measure) => tell(0, at.y, 300, at.h)}><Text>row</Text></Seen></Moved.Provider>;
    at.y = 5000;
    const { rerender } = await render(ui(true));
    expect(onSeen).not.toHaveBeenCalled();
    at.y = 200;
    await act(async () => { moved.forEach((look) => look()); moved.forEach((look) => look()); });
    expect(onSeen).toHaveBeenCalledTimes(1);
    await rerender(ui(false));
    await act(async () => { moved.forEach((look) => look()); });
    expect(onSeen).toHaveBeenCalledTimes(1);
    await rerender(ui(true));
    expect(onSeen).toHaveBeenCalledTimes(2);
  });
});
