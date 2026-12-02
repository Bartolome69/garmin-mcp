// The screen-reader model's own checks (src/testing/a11y.ts), on small trees: what the
// matrix, smoke and focus tests would miss if these went quiet.
import { describe, expect, it } from '@jest/globals';
import { render } from '@testing-library/react-native';
import { Pressable, Switch, Text, View } from 'react-native';

import { ThemeProvider } from '../theme/ThemeProvider';
import { MIN_TOUCH } from '../ui/Button';
import { SwitchRow } from '../ui/List';
import { colors } from '../theme/tokens';
import { Button } from '../ui/Button';
import { a11yElements, accentButtons, brandFills, redMarks, sharedNames, smallTargets, unnamed } from './a11y';

const tree = async (ui: React.ReactElement) => (await render(<ThemeProvider initial="dark">{ui}</ThemeProvider>)).toJSON();

describe('red is for destructive actions only; the accent is every primary action', () => {
  const c = colors.dark;
  it('a danger button is one brand fill and no red mark; accent, tonal and secondary are none', async () => {
    const t = await tree(<View><Button label="Clear memory" kind="danger" /><Button label="Make it easier" kind="tonal" /><Button label="Other options" /></View>);
    expect(brandFills(t, 'dark')).toBe(1);
    expect(accentButtons(t, 'dark')).toBe(0);
    expect(redMarks(t, 'dark')).toEqual([]);
  });

  it('an accent button is one accent fill, no brand fill and no red mark, in both themes', async () => {
    const t = await tree(<View><Button label="Send to watch" kind="accent" /><Button label="Make it easier" kind="tonal" /></View>);
    expect(accentButtons(t, 'dark')).toBe(1);
    expect(brandFills(t, 'dark')).toBe(0);
    expect(redMarks(t, 'dark')).toEqual([]);
    expect(redMarks(t, 'light')).toEqual([]);
  });

  it('red words, a red icon tint, a red spinner and a red ring round words are all found', async () => {
    const t = await tree(<View>
      <Text testID="words" style={{ color: c.brandText }}>Clear memory</Text>
      <View testID="ring" style={{ borderWidth: 1.5, borderColor: c.brandText }}><Text>27</Text></View>
      <View testID="ring-brand" style={{ borderWidth: 1, borderColor: c.brand }}><Text>26</Text></View>
      <View testID="tinted" {...{ tintColor: c.brandText }} />
      <View testID="spinner" {...{ color: c.brand }} />
    </View>);
    expect(redMarks(t, 'dark')).toEqual(['red words: words', 'red outline: ring', 'red outline: ring-brand', 'red icon: tinted', 'red mark: spinner']);
    // The light theme's reds are other values: nothing here is red there.
    expect(redMarks(t, 'light')).toEqual([]);
  });

  it('a race session’s type colour (the same red as brand-text) is not taken for one: a bar, a square, an edge', async () => {
    const t = await tree(<View>
      <View testID="bar" style={{ width: 4, height: 16, backgroundColor: c.race }} />
      <View testID="planned" style={{ width: 24, height: 24, borderWidth: 2, borderColor: c.race }} />
      <View testID="edge" style={{ borderLeftWidth: 3, borderLeftColor: c.race }}><Text>Race day</Text></View>
    </View>);
    expect(redMarks(t, 'dark')).toEqual([]);
  });
});

describe('touch targets and names', () => {
  it('a role-less icon Pressable with no label is a small, unnamed control', async () => {
    const t = await tree(<View><Pressable testID="icon" onPress={() => {}} style={{ width: 20, height: 20 }} /></View>);
    expect(smallTargets(t)).toEqual(['icon: 20 × 20']);
    expect(unnamed(a11yElements(t))).toEqual(['group icon']);
  });

  it('width counts where it is set: a 10 × 44 button is too narrow', async () => {
    const t = await tree(<Pressable testID="thin" accessibilityRole="button" accessibilityLabel="Thin" onPress={() => {}} style={{ width: 10, height: MIN_TOUCH }} />);
    expect(smallTargets(t)).toEqual([`thin: 10 × ${MIN_TOUCH}`]);
  });

  it('a bare native switch is checked (31 pt tall); a switch row is the target instead', async () => {
    const bare = await tree(<Switch testID="bare" value={false} onValueChange={() => {}} />);
    expect(smallTargets(bare)).toEqual(['bare: 51 × 31']);
    const row = await tree(<SwitchRow testID="s" title="Session heads-up" value onChange={() => {}} />);
    expect(smallTargets(row)).toEqual([]);
    expect(a11yElements(row)).toEqual([{ role: 'switch', label: 'Session heads-up', value: 'on', id: 's-row' }]);
  });

  it('two controls with one name are flagged, bar the names shared on purpose', async () => {
    const t = await tree(<View>
      {['Send', 'Send', 'Edit', 'Edit'].map((l, i) => <Pressable key={i} accessibilityRole="button" accessibilityLabel={l} onPress={() => {}} style={{ minHeight: MIN_TOUCH }}><Text>{l}</Text></Pressable>)}
    </View>);
    expect(sharedNames(a11yElements(t))).toEqual(['Send']);
  });
});
