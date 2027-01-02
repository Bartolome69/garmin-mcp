const path = require('path');

const { check, scanText, scanRed, scanAccent, scanButtons, scanToday, scanPro, SRC } = require('./check-colours');

const at = (...p) => path.join(SRC, ...p);

describe('token lint', () => {
  it('finds no colour literal, gradient, shadow or off-scale size in the app', () => {
    expect(check()).toEqual([]);
  });

  // Red is for destructive actions only: the red tokens are named in ui/Button (its danger kind) and on the lines of the destructive labels.
  it('catches a red token named outside the button, but not in it, in comments, or on a destructive label', () => {
    const text = [
      '<Text tone="danger">Delete</Text>',
      'const ring = { borderColor: colors.dangerFill };',
      "const tone = failed ? 'danger' : 'muted';",
      '<Text tone="danger">Clear memory</Text>',
      "// colors.danger was the brand red before the restyle",
      "const sessionRace = sessionType.race; const danger = false;",
    ].join('\n');
    expect(scanRed(text, at('features', 'x.tsx')).map((f) => [f.line, f.match])).toEqual([
      [1, 'tone="danger"'], [2, 'colors.dangerFill'], [3, "'danger' :"],
    ]);
    for (const allowed of [['ui', 'Button.tsx'], ['theme', 'calm.ts'], ['testing', 'a11y.ts']]) {
      expect(scanRed(text, at(...allowed))).toEqual([]);
    }
  });

  it("keeps today's red (todayMark) to the Plan week's row", () => {
    const text = 'const ring = { borderColor: todayMark };';
    expect(scanToday(text, at('features', 'today', 'WeekStrip.tsx')).map((f) => [f.line, f.match])).toEqual([[1, 'todayMark']]);
    for (const allowed of [['features', 'plan', 'DayRow.tsx'], ['theme', 'calm.ts'], ['testing', 'a11y.ts']]) {
      expect(scanToday(text, at(...allowed))).toEqual([]);
    }
  });

  it('catches the accent named outside the button, the strip and the chart files, but not a button kind or a comment', () => {
    const text = [
      '<Text tone="onAccent">New workout</Text>',
      'const fill = { backgroundColor: colors.accent };',
      '<Button kind="primary" label="New workout" />',
      "// colors.accent is the chart's now dot",
    ].join('\n');
    expect(scanAccent(text, at('features', 'x.tsx')).map((f) => [f.line, f.match])).toEqual([[1, 'tone="onAccent"'], [2, 'colors.accent']]);
    for (const allowed of [['ui', 'Button.tsx'], ['features', 'today', 'WeekStrip.tsx'], ['features', 'plan', 'WeeklyKmChart.tsx'],
      ['features', 'progress', 'VolumeChart.tsx'], ['ui', 'chart', 'index.tsx'], ['theme', 'calm.ts'], ['testing', 'a11y.ts']]) {
      expect(scanAccent(text, at(...allowed))).toEqual([]);
    }
  });

  it('catches the retired accent and tonal kinds and a danger button that is not a destructive confirm', () => {
    const text = [
      '<Button label="Continue" kind="accent" onPress={go} />',
      "<Button label=\"Go\" kind={x ? 'tonal' : 'secondary'} />",
      '<Button label="Clear memory" kind="danger" onPress={clear} />',
      '<Button label="Remove from watch" kind="danger" />',
      '<Button label="Save and send" kind="danger" />',
      '<Button label="Save and send" kind="primary" />',
      '// kind="accent" was the old name',
      "<Button label=\"Bad C\" kind={x ? 'danger' : 'secondary'} />",
      "<Button label=\"Remove from watch\" kind={gone ? 'danger' : 'secondary'} />",
    ].join('\n');
    expect(scanButtons(text, at('features', 'x.tsx')).map((f) => [f.line, f.match])).toEqual([
      [1, 'kind="accent"'], [2, "kind={x ? 'tonal'"], [5, 'kind="danger"'], [8, "kind={x ? 'danger'"],
    ]);
  });

  it('catches hex, rgb, named and platform colours, but not comments', () => {
    const found = scanText([
      "const a = { color: '#fff' };",
      'const b = `rgba(0, 0, 0, 0.5)`;',
      "const c = { backgroundColor: 'white' };",
      "const d = PlatformColor('label');",
      '// PR #22 and #fff in a comment are fine',
      'const e = `rgba(${r}, ${g}, ${b}, 1)`; // built from a token',
    ].join('\n'), 'x.ts');
    expect(found.map((f) => [f.line, f.rule])).toEqual([
      [1, 'hex colour'], [2, 'rgb/hsl colour'], [3, 'named colour'], [4, 'platform colour API'],
    ]);
  });

  it('catches a gradient, a shadow and an elevation', () => {
    const found = scanText([
      "import { LinearGradient } from 'expo-linear-gradient';",
      "const a = { shadowColor: colors.text, shadowOpacity: 0.2 };",
      'const b = { elevation: 6 };',
      "const c = { boxShadow: '0 1px 2px rgba(0,0,0,.2)' };",
      '// elevation: 6 in a comment is fine',
      "const d = { elevationGain: 3, Elevation: 'x' };",
    ].join('\n'), 'x.ts');
    expect(found.map((f) => [f.line, f.rule]).filter(([, r]) => /gradient|shadow/.test(r))).toEqual([
      [1, 'gradient (the design has none)'], [2, 'shadow or elevation (the design has none)'], [3, 'shadow or elevation (the design has none)'],
      [4, 'shadow or elevation (the design has none)'],
    ]);
  });

  it('allows only the four type sizes, the share image included (no exception since 3 Dec)', () => {
    const text = ['const a = { fontSize: 15 };', 'const b = { fontSize: 17 };', '<SvgText fontSize={12} />', '<SvgText fontSize={10.5} />', 'const c = { fontSize: 28 };', 'const d = { fontSize: px(30) };'].join('\n');
    expect(scanText(text, 'x.tsx').map((f) => [f.line, f.match])).toEqual([[2, 'fontSize: 17'], [4, 'fontSize={10.5']]);
    expect(scanText(text, at('features', 'share', 'ShareCard.tsx')).map((f) => [f.line, f.match])).toEqual([[2, 'fontSize: 17'], [4, 'fontSize={10.5']]);
  });

  it('keeps the Pro colour to Pro’s own parts', () => {
    const text = ['const a = { color: colors.pro };', '<Text tone="pro">Pro</Text>', 'const b = colors.good; // colors.pro'].join('\n');
    expect(scanPro(text, at('features', 'coach', 'CoachView.tsx')).map((f) => f.line)).toEqual([1, 2]);
    expect(scanPro(text, at('features', 'pro', 'ProParts.tsx'))).toEqual([]);
  });
});
