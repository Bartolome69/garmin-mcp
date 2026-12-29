// A chart's scale, on its own so the web app's charts are ruled the same way (scripts/progress-web.js). No React here.
/** Nice gridline values for a maximum: steps of 10, 20, 30 or 50 so there are two or three lines (30 / 60 / 90 km). */
export function gridSteps(max: number): number[] {
  if (!(max > 0)) return [];
  const step = gridStep(max);
  const out: number[] = [];
  for (let v = step; v <= max + 1e-9; v += step) out.push(v);
  return out;
}

const gridStep = (max: number) => [5, 10, 20, 30, 50, 100].find((s) => max / s <= 3.2) ?? Math.ceil(max / 3 / 100) * 100;

/** The value a chart's top edge stands for: the maximum, with a little room above (never below the highest gridline). */
export function chartTop(max: number): number {
  if (!(max > 0)) return 1;
  return Math.max(max * 1.08, gridSteps(max).slice(-1)[0] ?? 0);
}
