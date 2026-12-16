// The shared components of the calm design (ui/): what each draws (tokens only), what a screen reader finds
// (names, roles, states), and that every control is at least MIN_TOUCH. The catalogue screen draws all of them
// together for the snapshot matrix (src/__matrix__/components.*.txt) and the layout check.
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';
import { StyleSheet, View } from 'react-native';
import { processColor } from 'react-native';

import { colors, layout, raceSegment, sessionType } from '../theme/calm';
import { derived as makeDerived } from '../theme/derived';
import { ThemeProvider } from '../theme/ThemeProvider';
import { a11yElements, accentButtons, redMarks, smallTargets, unnamed, sharedNames } from '../testing/a11y';
import { CatalogueView } from '../features/catalogue/CatalogueView';
import { catalogueToday, catalogueVolume, catalogueWeek, volumeSpoken } from '../features/catalogue/sample';

// A Wednesday: the catalogue's week is Monday 18 to Sunday 24 January 2027.
const T = '2027-01-20';
const CATALOGUE_TODAY = catalogueToday(T);
const VOLUME = catalogueVolume(T);
import { markerOf, nextDay, WeekDays } from '../features/today/WeekStrip';
import { AccordionRow } from './AccordionRow';
import { MIN_TOUCH } from './Button';
import { Card } from './Card';
import { AxisText, Bar, ChartFrame, chartTop, Dot, gridSteps, Gridlines } from './chart';
import { IconButton, SMALL_ICON_BUTTON } from './IconButton';
import { SectionLabel } from './SectionLabel';
import { Segmented, SEGMENT_TARGET } from './Segmented';
import { TypeTag } from './session/TypeTag';
import { TYPE_TOKEN, TYPE_WORDS } from './session/types';
import { barShares, structureSegments, WorkoutBar } from './session/WorkoutBar';
import { Mark, Status } from './Status';
import { Text } from './Text';
import { TextLink } from './TextLink';

const derived = makeDerived();
const flat = (el: { props: Record<string, any> }) => (StyleSheet.flatten(el.props.style) ?? {}) as Record<string, any>;
const draw = (el: React.ReactNode) => render(<ThemeProvider>{el}</ThemeProvider>);
type Node = { type: string; props: Record<string, any>; children?: (Node | string)[] | null };
const nodes = (n: unknown): Node[] => {
  if (!n || typeof n !== 'object') return [];
  if (Array.isArray(n)) return n.flatMap(nodes);
  const x = n as Node;
  return [x, ...(x.children ?? []).flatMap(nodes)];
};

describe('Card', () => {
  it('plain: surface, a 1 px line border, radius 12, padding 14, 12 inside, no shadow', async () => {
    await draw(<Card testID="c"><Text>Words</Text></Card>);
    const s = flat(screen.getByTestId('c'));
    expect(s).toMatchObject({ backgroundColor: colors.surface, borderRadius: 12, padding: 14, gap: 12, borderWidth: 1, borderColor: colors.line });
    expect(s.shadowOpacity).toBeUndefined();
    expect(s.elevation).toBeUndefined();
  });

  it('row: the whole card is one button with its name, at least 44 tall, with a chevron, and opens on a press', async () => {
    const onPress = jest.fn();
    const { toJSON } = await draw(<Card variant="row" testID="r" label="Done today. Opens the run" onPress={onPress}><Text>Done today</Text></Card>);
    const row = screen.getByTestId('r');
    expect(row.props.accessibilityRole).toBe('button');
    expect(row.props.accessibilityLabel).toBe('Done today. Opens the run');
    expect(flat(row)).toMatchObject({ backgroundColor: colors.surface, borderRadius: 12, minHeight: MIN_TOUCH, flexDirection: 'row' });
    expect(smallTargets(toJSON())).toEqual([]);
    await fireEvent.press(row);
    expect(onPress).toHaveBeenCalledTimes(1);
  });

  it('collapsible: the label row is the toggle, says expanded, and shows the detail only while open', async () => {
    const onToggle = jest.fn();
    const { toJSON } = await draw(
      <Card variant="collapsible" testID="k" label="Weekly volume" onToggle={onToggle} detail={<Text>The detail</Text>}>
        <Text>Headline</Text>
      </Card>,
    );
    const toggle = screen.getByTestId('k-toggle');
    expect(toggle.props.accessibilityRole).toBe('button');
    expect(toggle.props.accessibilityLabel).toBe('Weekly volume');
    expect(toggle.props.accessibilityState).toEqual({ expanded: false });
    expect(screen.getByText('Headline')).toBeTruthy();
    expect(screen.queryByText('The detail')).toBeNull();
    expect(smallTargets(toJSON())).toEqual([]);
    await fireEvent.press(toggle);
    expect(onToggle).toHaveBeenCalledWith(true);
    expect(screen.getByTestId('k-toggle').props.accessibilityState).toEqual({ expanded: true });
    expect(screen.getByText('The detail')).toBeTruthy();
  });

  it('collapsible, controlled: follows expanded and only asks to change it', async () => {
    const onToggle = jest.fn();
    await draw(<Card variant="collapsible" testID="k" label="Fitness" expanded onToggle={onToggle} detail={<Text>More</Text>} />);
    await fireEvent.press(screen.getByTestId('k-toggle'));
    expect(onToggle).toHaveBeenCalledWith(false);
    expect(screen.getByText('More')).toBeTruthy();
  });
});

describe('SectionLabel', () => {
  it('is the caps label (12, uppercase, tracked, muted) and a header; something may sit at its right', async () => {
    await draw(<SectionLabel testID="l" right={<TextLink label="See all 3" size={12} onPress={jest.fn()} />}>Records</SectionLabel>);
    const l = screen.getByTestId('l');
    expect(l.props.accessibilityRole).toBe('header');
    expect(flat(l)).toMatchObject({ fontSize: 12, textTransform: 'uppercase', letterSpacing: 0.72, color: colors.muted, fontFamily: 'GeistMono-Regular' });
    expect(screen.getByLabelText('See all 3')).toBeTruthy();
  });
});

describe('Status and Mark', () => {
  it.each([
    ['good', 'On target', undefined],
    ['good', 'Done', 'check'],
    ['warn', 'Slightly off', 'up'],
    ['warn', 'Quicker', 'down'],
    ['warn', 'Heart rate high', 'bang'],
  ] as const)('%s "%s" is a mark or dot plus its word in the status colour, never colour alone', async (tone, word, mark) => {
    await draw(<Status tone={tone} word={word} mark={mark} testID="s" />);
    const s = screen.getByTestId('s');
    expect(s.props.accessible).toBe(true);
    expect(s.props.accessibilityLabel).toBe(word);
    expect(flat(within(s).getByText(word))).toMatchObject({ color: colors[tone], fontFamily: 'Geist-SemiBold', fontSize: 12 });
    if (!mark) expect(flat(screen.getByTestId('s-dot'))).toMatchObject({ width: 8, height: 8, backgroundColor: colors[tone] });
  });

  it('a mark standing alone has a name; beside its word it is hidden', async () => {
    await draw(<View><Mark mark="up" tone="warn" label="slower than target" testID="m1" /><Mark mark="check" tone="good" testID="m2" /></View>);
    expect(screen.getByTestId('m1').props).toMatchObject({ accessible: true, accessibilityLabel: 'slower than target' });
    expect(flat(screen.getByTestId('m1'))).toMatchObject({ width: 16, height: 16, borderRadius: 8, backgroundColor: colors.warn });
    expect(screen.getByTestId('m2', { includeHiddenElements: true }).props.accessible).toBe(false);
  });
});

describe('TypeTag', () => {
  it.each(Object.keys(TYPE_WORDS) as (keyof typeof TYPE_WORDS)[])('%s: its word in its own colour, 15 semibold', async (type) => {
    await draw(<TypeTag type={type} />);
    const tag = screen.getByTestId(`type-${type}`);
    expect(tag.props.accessibilityLabel).toBe(TYPE_WORDS[type]);
    expect(flat(within(tag).getByText(TYPE_WORDS[type]))).toMatchObject({ fontSize: 15, fontFamily: 'Geist-SemiBold' });
  });

  it('uses the owner\'s session colours: Quality covers tempo and intervals; Race is white with a 16 pt flag', async () => {
    expect(TYPE_TOKEN.tempo).toBe('quality');
    expect(TYPE_TOKEN.intervals).toBe('quality');
    await draw(<View><TypeTag type="race" /><TypeTag type="tempo" label="Threshold" /><TypeTag type="long" size={12} /></View>);
    expect(flat(within(screen.getByTestId('type-race')).getByText('Race')).color).toBe(sessionType.race);
    // The flag at 16 pt in the race colour: the SF Symbol's size and tint on iOS, the Material glyph's size and colour on Android.
    const flag = nodes(screen.getByTestId('type-race')).filter((n) => (n.props?.tintColor === sessionType.race && n.props.size === 16)
      || (n.type === 'Text' && flat(n).color === sessionType.race && flat(n).fontSize === 16));
    expect(flag).toHaveLength(1);
    expect(flat(within(screen.getByTestId('type-tempo')).getByText('Threshold')).color).toBe(sessionType.quality);
    expect(flat(within(screen.getByTestId('type-long')).getByText('Long run'))).toMatchObject({ color: sessionType.long, fontSize: 12 });
    // No other tag carries a flag.
    expect(nodes(screen.getByTestId('type-tempo')).some((n) => n.props?.tintColor || flat(n).fontSize === 16)).toBe(false);
  });
});

describe('WorkoutBar', () => {
  it('shares by distance, neighbours of one colour merged, nothing with no distance', () => {
    expect(barShares([{ type: 'easy', km: 2 }, { type: 'recovery', km: 1 }, { type: 'tempo', km: 3 }, { type: 'easy', km: 0 }, { type: 'easy', km: 2 }]))
      .toEqual([{ type: 'easy', share: 3 / 8 }, { type: 'tempo', share: 3 / 8 }, { type: 'easy', share: 2 / 8 }]);
    expect(barShares([])).toEqual([]);
    expect(structureSegments([{ part: 'wu', weight: 2 }, { part: 'work', weight: 4 }, { part: 'rec', weight: 1 }, { part: 'cd', weight: 2 }], 'intervals'))
      .toEqual([{ type: 'easy', km: 2 }, { type: 'intervals', km: 4 }, { type: 'easy', km: 1, rec: true }, { type: 'easy', km: 2 }]);
  });

  it('an effort profile: segments in the type colours, 3 apart, bottom-aligned, as tall as their effort; one image with its label, a caption under it', async () => {
    await draw(<WorkoutBar segments={[{ type: 'easy', km: 2 }, { type: 'race', km: 10 }, { type: 'easy', km: 1 }]} caption="13 km" label="Warm-up 2 km, race 10 km, cool-down 1 km" />);
    const bar = screen.getByTestId('workout-bar');
    expect(bar.props).toMatchObject({ accessible: true, accessibilityRole: 'image', accessibilityLabel: 'Warm-up 2 km, race 10 km, cool-down 1 km' });
    const segs = [0, 1, 2].map((i) => flat(screen.getByTestId(`workout-bar-${i}`)));
    // A race's own segment is red (theme raceSegment, the owner's call on 4 Dec 2026); warm-up and cool-down stay easy.
    expect(segs.map((s) => s.backgroundColor)).toEqual([sessionType.easy, raceSegment, sessionType.easy]);
    expect(segs.map((s) => s.flexGrow)).toEqual([2 / 13, 10 / 13, 1 / 13]);
    expect(segs.every((s) => s.borderRadius === 2)).toBe(true);
    // 12 pt bar: easy half height, a race 0.9.
    expect(segs.map((s) => s.height)).toEqual([6, 11, 6]);
    expect(screen.getByText('13 km')).toBeTruthy();
  });

  it('draws nothing when no segment has a distance', async () => {
    const { toJSON } = await draw(<WorkoutBar segments={[{ type: 'easy', km: 0 }]} label="Nothing" />);
    expect(toJSON()).toBeNull();
  });
});

describe('Week strip', () => {
  const week = catalogueWeek(T);

  it('is dated from the day it is given: Monday to Sunday of that week, Wednesday as today', () => {
    expect(week.map((d) => d.date)).toEqual(['2027-01-18', '2027-01-19', '2027-01-20', '2027-01-21', '2027-01-22', '2027-01-23', '2027-01-24']);
    expect(catalogueWeek('2027-01-24').map((d) => d.date)).toEqual(week.map((d) => d.date));
    expect(CATALOGUE_TODAY).toBe('2027-01-20');
    expect(week.filter((d) => d.today).map((d) => d.date)).toEqual(['2027-01-20']);
  });

  it('knows the next session: the first planned day from today on', () => {
    expect(nextDay(week, CATALOGUE_TODAY)).toBe('2027-01-21');
    expect(week.map((d) => markerOf(d, nextDay(week, CATALOGUE_TODAY)))).toEqual(['rest', 'done', 'done', 'next', 'planned', 'planned', 'planned']);
    expect(nextDay(week, '2027-01-25')).toBeNull();
  });

  it('done is a 22 pt disc in the type colour, next a 2 pt text ring, planned a 12 pt dot, rest a muted dash; the word under each in the type colour', async () => {
    await draw(<WeekDays days={week} today={CATALOGUE_TODAY} onRun={jest.fn()} onPlanned={jest.fn()} />);
    const tue = within(screen.getByTestId('day-2027-01-19'));
    const disc = flat(tue.getByTestId('marker-done').children[0] as any);
    expect(disc).toMatchObject({ width: 22, height: 22, borderRadius: 11, backgroundColor: sessionType.quality });
    expect(flat(tue.getByText('Qual.'))).toMatchObject({ color: sessionType.quality, fontFamily: 'Geist-SemiBold' });
    const ring = within(screen.getByTestId('day-2027-01-21')).getByTestId('marker-next').children[0] as any;
    expect(flat(ring)).toMatchObject({ borderWidth: 2, borderColor: colors.text });
    const dot = within(screen.getByTestId('day-2027-01-23')).getByTestId('marker-planned').children[0] as any;
    expect(flat(dot)).toMatchObject({ width: 12, height: 12, backgroundColor: sessionType.race });
    const dash = within(screen.getByTestId('day-2027-01-18')).getByTestId('marker-rest').children[0] as any;
    expect(flat(dash)).toMatchObject({ width: 14, height: 3, backgroundColor: colors.muted });
  });

  it("today's date is in red-text, never a fill or an underline; it is said as today", async () => {
    await draw(<WeekDays days={week} today={CATALOGUE_TODAY} />);
    const day = within(screen.getByTestId('day-2027-01-20'));
    const u = flat(day.getByTestId('today-date'));
    expect(u.borderBottomWidth).toBeUndefined();
    expect(u.backgroundColor).toBeUndefined();
    expect(flat(day.getByText('20')).color).toBe(colors.redText);
    expect(screen.getByTestId('day-2027-01-20').props.accessibilityLabel).toMatch(/, today$/);
  });

  it('done opens the run, planned opens the session, rest does nothing; every day is a 44 pt target', async () => {
    const onRun = jest.fn(), onPlanned = jest.fn();
    const { toJSON } = await draw(<WeekDays days={week} today={CATALOGUE_TODAY} onRun={onRun} onPlanned={onPlanned} />);
    await fireEvent.press(screen.getByTestId('day-2027-01-19'));
    expect(onRun).toHaveBeenCalledWith('catalogue-run-tue');
    await fireEvent.press(screen.getByTestId('day-2027-01-23'));
    expect(onPlanned).toHaveBeenCalledWith('2027-01-23');
    expect(screen.getByTestId('day-2027-01-18').props.accessibilityRole).toBe('summary');
    expect(screen.getByTestId('day-2027-01-18').props.onPress).toBeUndefined();
    expect(smallTargets(toJSON())).toEqual([]);
    expect(screen.getByTestId('day-2027-01-19').props.accessibilityLabel).toBe('Tuesday 19 January, Intervals, done');
  });
});

describe('Buttons', () => {
  it('text link: 15 semibold words and a muted chevron, a 44 pt button with its name', async () => {
    const onPress = jest.fn();
    const { toJSON } = await draw(<TextLink label="See next week" onPress={onPress} />);
    const link = screen.getByTestId('link-See next week');
    expect(link.props).toMatchObject({ accessibilityRole: 'button', accessibilityLabel: 'See next week' });
    expect(flat(within(link).getByText('See next week'))).toMatchObject({ fontSize: 15, fontFamily: 'Geist-SemiBold', color: colors.text });
    expect(smallTargets(toJSON())).toEqual([]);
    await fireEvent.press(link);
    expect(onPress).toHaveBeenCalled();
  });

  it('round icon button: 44 circle with a 1 px line border, named, disabled at an end', async () => {
    const { toJSON } = await draw(<View><IconButton variant="round" icon="chevronLeft" label="Previous week" onPress={jest.fn()} testID="p" disabled /><IconButton variant="round" icon="chevronRight" label="Next week" onPress={jest.fn()} testID="n" /></View>);
    const n = flat(screen.getByTestId('n'));
    expect(n).toMatchObject({ width: MIN_TOUCH, height: MIN_TOUCH, borderRadius: MIN_TOUCH / 2, borderWidth: 1, borderColor: colors.button });
    expect(screen.getByTestId('p').props.accessibilityState).toEqual({ disabled: true });
    expect(smallTargets(toJSON())).toEqual([]);
    expect(unnamed(a11yElements(toJSON()))).toEqual([]);
  });

  it('small icon button (share): drawn 36, a MIN_TOUCH target through its hit slop, named', async () => {
    const { toJSON } = await draw(<IconButton variant="small" icon="share" label="Share this run" onPress={jest.fn()} testID="s" />);
    const s = screen.getByTestId('s');
    expect(flat(s)).toMatchObject({ width: SMALL_ICON_BUTTON, height: SMALL_ICON_BUTTON });
    expect(SMALL_ICON_BUTTON + 2 * (s.props.hitSlop as number)).toBe(MIN_TOUCH);
    expect(s.props.accessibilityLabel).toBe('Share this run');
    expect(smallTargets(toJSON())).toEqual([]);
    expect(redMarks(toJSON())).toEqual([]);
  });
});

describe('Segmented', () => {
  const OPTIONS = [{ key: 'week', label: 'Week' }, { key: 'block', label: 'Block' }] as const;

  it('a tablist of tabs, the selected one filled in the text colour with its word in bg, the others muted', async () => {
    await draw(<Segmented testID="seg" options={OPTIONS} value="week" onChange={jest.fn()} />);
    expect(screen.getByTestId('seg').props.accessibilityRole).toBe('tablist');
    expect(flat(screen.getByTestId('seg'))).toMatchObject({ backgroundColor: colors.sunken, borderRadius: layout.pillRadius, padding: 4 });
    const on = screen.getByRole('tab', { selected: true });
    expect(on).toBe(screen.getByTestId('segment-week'));
    expect(flat(on).backgroundColor).toBe(colors.text);
    expect(flat(within(on).getByText('Week')).color).toBe(colors.bg);
    expect(flat(within(screen.getByTestId('segment-block')).getByText('Block')).color).toBe(colors.muted);
  });

  it('inside a card the track is sunken too; a press on another segment changes it, the selected one does nothing', async () => {
    const onChange = jest.fn();
    await draw(<Segmented testID="seg" tone="bg" options={OPTIONS} value="week" onChange={onChange} />);
    expect(flat(screen.getByTestId('seg')).backgroundColor).toBe(colors.sunken);
    await fireEvent.press(screen.getByTestId('segment-week'));
    expect(onChange).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByTestId('segment-block'));
    expect(onChange).toHaveBeenCalledWith('block');
  });

  it('every segment is a target of at least MIN_TOUCH (40 drawn, the track padding as hit slop)', async () => {
    const { toJSON } = await draw(<Segmented options={OPTIONS} value="week" onChange={jest.fn()} />);
    expect(SEGMENT_TARGET).toBeGreaterThanOrEqual(MIN_TOUCH);
    expect(smallTargets(toJSON())).toEqual([]);
  });
});

describe('AccordionRow', () => {
  it('a full-width button with label, value and chevron that says expanded, and shows its children only open', async () => {
    const onToggle = jest.fn();
    const { rerender, toJSON } = await draw(<AccordionRow testID="a" label="Splits · 9.4 km" value="Show 10 rows" expanded={false} onToggle={onToggle}><Text>Rows</Text></AccordionRow>);
    const t = screen.getByTestId('a-toggle');
    expect(t.props).toMatchObject({ accessibilityRole: 'button', accessibilityLabel: 'Splits · 9.4 km, Show 10 rows', accessibilityState: { expanded: false } });
    expect(screen.queryByText('Rows')).toBeNull();
    expect(smallTargets(toJSON())).toEqual([]);
    await fireEvent.press(t);
    expect(onToggle).toHaveBeenCalled();
    await rerender(<ThemeProvider><AccordionRow testID="a" label="Splits · 9.4 km" value="Show 10 rows" expanded onToggle={onToggle}><Text>Rows</Text></AccordionRow></ThemeProvider>);
    expect(screen.getByTestId('a-toggle').props.accessibilityState).toEqual({ expanded: true });
    expect(screen.getByText('Rows')).toBeTruthy();
  });
});

describe('Chart primitives', () => {
  it('ChartFrame is one image named by its numbers; it refuses a chart without them', async () => {
    const label = volumeSpoken(VOLUME);
    expect(label).toBe('Weekly km, 6 weeks: 14 Dec 34 of 36 km, 21 Dec 41 of 40 km, 28 Dec 27 of 30 km, 4 Jan 45 of 44 km, 11 Jan 46 of 48 km; this week 23 so far of 52 km planned.');
    expect(VOLUME.map((w) => w.label)).toEqual(['14 Dec', '21 Dec', '28 Dec', '4 Jan', '11 Jan', '18 Jan']);
    const { toJSON } = await draw(<ChartFrame testID="f" label={label} height={100}>{(w) => <Gridlines ys={[10, 50]} x1={w} />}</ChartFrame>);
    expect(screen.getByTestId('f').props).toMatchObject({ accessible: true, accessibilityRole: 'image', accessibilityLabel: label });
    expect(a11yElements(toJSON())).toEqual([{ role: 'image', label, id: 'f' }]);
    const spy = jest.spyOn(console, 'error').mockImplementation(() => {});
    await expect(draw(<ChartFrame label=" " height={100}>{() => null}</ChartFrame>)).rejects.toThrow(/label/);
    spy.mockRestore();
  });

  it('gridlines in line, axis text 12 muted, data in text, the now dot and the so-far bar in red-text, planned as a muted outline', async () => {
    const { toJSON } = await draw(
      <ChartFrame label="A chart" height={100} width={200}>
        {() => (<>
          <Gridlines ys={[20]} x1={200} />
          <AxisText x={0} y={10}>30</AxisText>
          <Bar kind="done" x={0} y={10} width={10} height={50} />
          <Bar kind="planned" x={20} y={10} width={10} height={50} />
          <Bar kind="now" x={40} y={10} width={10} height={50} />
          <Bar kind="band" x={60} y={0} width={10} height={100} />
          <Dot kind="now" x={50} y={10} />
          <Dot kind="hollow" x={60} y={10} />
        </>)}
      </ChartFrame>,
    );
    const all = nodes(toJSON());
    const pay = (v: any) => v?.payload ?? v;
    const rects = all.filter((n) => n.type === 'RNSVGRect').map((n) => n.props);
    // done, planned, now, band
    expect(rects.map((r) => pay(r.fill))).toEqual([processColor(colors.text), null, processColor(colors.redText), processColor(derived.band)]);
    expect(pay(rects[1].stroke)).toBe(processColor(colors.muted));
    expect(rects[1].strokeWidth).toBe(1.5);
    const line = all.find((n) => n.type === 'RNSVGLine')!.props;
    expect(pay(line.stroke)).toBe(processColor(colors.line));
    const circles = all.filter((n) => n.type === 'RNSVGCircle').map((n) => n.props);
    expect(pay(circles[0].fill)).toBe(processColor(colors.redText));
    expect(pay(circles[1].stroke)).toBe(processColor(colors.text));
    const axis = all.find((n) => n.type === 'RNSVGText')!.props;
    expect(pay(axis.fill)).toBe(processColor(colors.muted));
    expect(axis.font ?? axis).toMatchObject({ fontSize: 12 });
  });

  it('gridSteps: two or three round lines under the maximum', () => {
    expect(gridSteps(95)).toEqual([30, 60, 90]);
    expect(gridSteps(52)).toEqual([20, 40]);
    expect(gridSteps(0)).toEqual([]);
    expect(chartTop(52)).toBeCloseTo(56.16);
    expect(chartTop(40)).toBeCloseTo(43.2);
    expect(chartTop(0)).toBe(1);
  });
});

describe('the catalogue', () => {
  it('draws every component with one primary, no red, every control named and at least MIN_TOUCH, no two controls sharing a name', async () => {
    const press = jest.fn();
    const { toJSON } = await draw(<CatalogueView actions={{ press }} />);
    const tree = toJSON();
    expect(accentButtons(tree, 'dark')).toBe(1);
    expect(redMarks(tree)).toEqual([]);
    expect(smallTargets(tree)).toEqual([]);
    const els = a11yElements(tree);
    expect(unnamed(els)).toEqual([]);
    expect(sharedNames(els)).toEqual([]);
    for (const id of ['catalogue-plain', 'catalogue-row', 'catalogue-collapsible', 'catalogue-chart', 'catalogue-week', 'catalogue-segmented', 'catalogue-segmented-card', 'acc-splits', 'acc-phase', 'bar-quality', 'type-race']) {
      expect(screen.getByTestId(id)).toBeTruthy();
    }
    await fireEvent.press(screen.getByTestId('catalogue-row'));
    expect(press).toHaveBeenCalledWith('row card');
  });
});
