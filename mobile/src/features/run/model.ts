// Run Detail's data: a recorded run as the server's one run analysis works it out
// (garmin_mcp/run_detail.py, the same object the web app draws), asked for with
// GET /app/api/v1/runs/{id}?detail=1. Every sentence and number in it comes from there, the
// verdict, the rep insights and the comparison included, so it is the same with the Coach on
// or off and the app never works one out: it lays them out. A key the server leaves out is
// absent (never zero), and a section whose key is absent is not drawn.
import type { SessionType } from '../today/model';

export type Stat = { v: string; l: string; plan?: string };

/** One line of "Planned and run": a step as planned and as run, in the order it was run. */
export type Row = {
  label: string;                      // "Rep 2", "Recovery", "Extra lap"
  kind: string;                       // warmup | interval | cooldown | strides | recovery | extra
  rep?: number;
  note?: string;
  amount?: string;                    // the plan's amount alone: "1 km", "90 s"
  duration?: string;                  // "3:52"
  target?: string;                    // "3:45–3:55" or "120–145 bpm"
  pace?: string;
  hr?: number;
  /** Recoveries and laps the plan never asked for: drawn small. */
  compact?: true;
  /** Off its target: drawn in amber, with miss_text beside it. Never red. */
  soft?: true;
  /** Recorded on its own (a cool-down saved as another run): the run this row opens. */
  activity_id?: string;
  miss?: 'slow' | 'quick' | 'high';
  miss_text?: string;                 // "3 s/km slower than range"
  colour?: RunColour;
};

export type RunColour = 'easy' | 'long' | 'hard' | 'race';

/** One bar of the "Planned and run" chart, with where to draw it (fractions the server worked out). */
export type Part = {
  k: 'work' | 'rec' | 'easy' | 'stride' | 'km';
  s: number;
  p: number;
  hr?: number;
  label: string | null;
  on: boolean | null;                 // inside its target; null where there was none
  w: number;                          // share of the session's time, 0..1
  y: number;                          // where the bar's top edge sits, 0..1 down from the top
  pace?: string;
  hr_text?: string;
  /** A ride's lap: its watts. */
  v?: string;
  /** A km chart's own (fractions, 0..1 up from the floor): the bar's height, its heart-rate point's. */
  h?: number;
  hy?: number;
  /** A stride on a km chart: the bar it fell in, and how far along it. */
  bar?: number;
  frac?: number;
};

export type Band = { kind: 'pace' | 'hr'; lo: number; hi: number; text: string; top?: number; bottom?: number; ylo?: number; yhi?: number };

export type Chart = {
  /** time and laps are a ride's own (RideCards.tsx). */
  mode: 'steps' | 'km' | 'time' | 'laps';
  parts?: Part[];
  band?: Band;
  caption?: string;
  floor?: number;
  /** A km chart: the run's whole distance, how many bars the plan covered (only when the run went past it), and its strides ("6 × strides"). */
  total_km?: number;
  plan_ends?: number;
  strides?: string;
  /** What a ride's bars are, in place of pace: "Speed". */
  bar_label?: string;
  /** A ride over time: its power and heart rate at equal steps, each 0..1 up from the floor, null where nothing was recorded. */
  power?: (number | null)[];
  hr?: (number | null)[];
  hr_peak?: { i: number; h: number; label: string };
  grid?: { h: number; label: string }[];
  ticks?: { x: number; label: string }[];
  end?: string;
  /** What a screen reader hears of a ride's chart. */
  words?: string;
};

export type RepInsight = { kind: 'opening' | 'fade' | 'drift' | 'evenness'; head: string; text: string; tone: 'note' | 'good'; value: number };

export type Compare = {
  text: string;                       // "3:50 at 160 bpm vs 3:52 at 166 on 25 Nov: quicker for a lower heart rate"
  day: string;
  day_text: string;
  name: string;
  /** Said when the earlier session was built differently ("Threshold 3 × 3 km had longer reps, so the two are not like for like."). */
  note?: string;
  /** What the comparison is between: the reps of each session, or the whole run. */
  basis?: string;
  /** The two sides as the server measured them (rep pace "3:50", rep heart rate). */
  this?: CompareSide;
  before?: CompareSide;
  /** Seconds per km, this run less the earlier one (negative: quicker). */
  pace_delta_s?: number;
  /** bpm, this run less the earlier one (negative: lower). */
  hr_delta?: number;
};

export type CompareSide = { pace?: string; hr?: number; km?: number; reps?: number };

export type EasyTrend = { head: string; text: string; direction: 'better' | 'worse' | 'level' | 'mixed'; tone: string };

/** A km split; rest is the recovery jogs as one row ("6:00 for 0.8 km"), strides the strides as one, partial the last part-km. */
export type Split = { km: string; time: string; pace: string; hr?: number; rest?: true; partial?: true; strides?: true };

/** Time in zones on an indoor ride, up to the highest one reached; w is the bar's length, 0..1. */
export type Zones = {
  title: string;
  rows: { zone: number; name?: string; range?: string; time: string; percent: string; w: number }[];
  note?: string;
};

export type Effect = {
  head: string; sub: string; next?: { date: string; name: string; when: string };
  /** A run under 85% of its session: "8 of 12 km", and what was on target ("Heart rate on target") when the steps asked for one kind of thing. */
  short?: { text: string; on?: string };
};

export type Alignment = { status: 'matched' | 'loose' | 'none'; extra_laps: number; joined: number; note?: string };

export type Completion = { status: 'partial'; reps_done: number; reps_planned: number; not_run: string[] };

/** A race, by the server (garmin_mcp/race_result.py): present only for a run that was one. Every word and number is its. */
export type RaceGoal = {
  goal_time: string;                  // "1:25"
  actual_time: string;                // "1:21:33"
  time_delta: string;                 // "3:27 under goal"
  goal_pace: string;                  // "3:59 /km"
  actual_pace: string;
  pace_delta: string;                 // "10 s/km quicker"
  beat: boolean;
};

/** One km (or mile) against the goal pace: delta_s is negative when ahead of it. */
export type RaceRow = { label: string; target: string; pace: string; delta_s: number; delta: string; ahead: boolean | null; hr?: number };

export type RaceResult = {
  /** The one celebratory line, which also stands in as the run's `verdict`. */
  headline: string;
  /** Which true facts it rests on, by name: beat_goal, pb, negative_split, even_pacing, strong_finish, finish. */
  facts: string[];
  name: string | null;
  has_goal: boolean;
  beat_goal: boolean;
  finish: string;
  avg_pace: string;
  /** Only with a goal (the race's target in the plan): goal against actual, and each km against the goal pace. */
  goal?: RaceGoal;
  rows?: RaceRow[];
  rows_label?: string;                // "Goal pace"
  rows_unit?: string;                 // "km" or "mi"
  story?: { text: string; kind: 'negative' | 'even' | 'slight_fade' | 'fade'; first_half: string; second_half: string; delta_s: number };
  recovery: { head: string; text: string };
  ask: { label: string };
};

export type RunDetail = {
  activity_id: number;
  date?: string;
  name: string;
  planned_line?: string;
  /** A session saved as several runs: how it was counted, and the other runs, each with its own screen. */
  outing?: { text: string; runs: { activity_id: string; text: string }[] };
  /** The server's word for the session: threshold, sub, intervals, long, easy, race, ... */
  type: string;
  type_label: string;                 // "Quality"
  colour: RunColour;
  when?: string;                      // "Tue 1 Dec · 07:10"
  view?: 'steps' | 'easy' | 'plain';
  has_hr?: boolean;
  unit?: string;                      // "km" or "mi": what the distances here are in (the server converts a run for a Garmin on miles)
  pace_unit?: string;                 // "/km"
  verdict: string;
  stats: Stat[];
  chart?: Chart;
  planned_and_run?: Row[];
  insights?: RepInsight[];
  compare?: Compare;
  easy_trend?: EasyTrend;
  easy_check?: { head: string; sub: string };
  splits?: Split[];
  /** A ride (asked for with &ride=1): its chart's own title, its zones, and its table's title and columns. */
  ride?: boolean;
  chart_title?: string;
  zones?: Zones;
  splits_title?: string;
  split_cols?: string[];
  km?: number;                        // the total, in the person's unit
  alignment?: Alignment;
  completion?: Completion;
  partial_of?: { date: string; name: string; planned_km: number; ran_km: number };
  effect?: Effect;
  /** A race: the headline (also `verdict`), goal against actual, how it unfolded, recovery. Absent for any other run. */
  race?: RaceResult;
  share_url?: string;
  share_text?: string;
  credit?: string;                    // "Garmin Forerunner 265"
  /** Only with the Coach on: the coach's take on the run (garmin_mcp/run_take.py), when there is something to say. */
  take?: string;
  /** Only with the server's Coach on: the question the run's Ask the coach starts. */
  coach?: { text: string; context: { activity_id: number; date?: string } };
};

/**
 * What GET /app/api/v1/runs/{id}?detail=1 sends: the run's analysis in `detail`. A server that
 * doesn't know ?detail=1 yet answers with the older shape (a title, when, type and totals and no
 * `detail`), which the screen says plainly rather than drawing numbers it doesn't have.
 */
export type RunResponse = {
  id: string;
  detail?: RunDetail;
  title?: string;
  when?: string;
  typeLabel?: string;
  type?: SessionType;
  totalKm?: number;
  duration?: string;
};

/** Numbers a runner reads on a run, for the Coach on/off parity check: everything but the Coach's own key. */
export function numbersOf(res: RunResponse): unknown[] {
  const { detail, ...rest } = res;
  if (!detail) return [rest];
  const { coach: _coach, take: _take, ...numbers } = detail;
  return [rest, numbers];
}

/** The app's session type for the server's word, for the chip and the colours. */
export function chipType(detail: Pick<RunDetail, 'type' | 'colour'>): SessionType {
  switch (detail.type) {
    case 'intervals': return 'intervals';
    case 'threshold': case 'sub': return 'tempo';
    case 'long': return 'long';
    case 'race': return 'race';
    case 'easy': case 'recovery': return 'easy';
  }
  return detail.colour === 'hard' ? 'tempo' : detail.colour === 'long' ? 'long' : detail.colour === 'race' ? 'race' : detail.colour === 'easy' ? 'easy' : 'other';
}

/**
 * The question the Run detail "Ask the coach" button starts: the server's, when its Coach wrote one for the
 * run, else the same question in the app's words from the run's own day and name, so the way in is
 * there for everyone with the Coach on (a server that keeps the run's question for some people).
 */
export function runQuestion(d: Pick<RunDetail, 'coach' | 'when' | 'name' | 'race' | 'ride'>): string {
  if (d.coach?.text) return d.coach.text;
  if (d.race) return `How did my ${d.race.name ?? 'race'} go? What should I take from it, and how should I recover?`;
  const day = (d.when ?? '').split(' · ')[0];
  if (d.ride) return day ? `How did my ride on ${day} (${d.name}) go?` : `How did my ride (${d.name}) go?`;
  return day ? `How did my run on ${day} (${d.name}) go against the plan?` : `How did my run (${d.name}) go against the plan?`;
}

/** Seconds as "m:ss" (a target band's edges: 225 is "3:45"). */
export function paceOf(seconds: number): string {
  const s = Math.round(seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

export type RunStatus = { tone: 'good' | 'warn'; word: string };

/**
 * The status line over the verdict, read from the step table the server sent (nothing of the app's
 * own): a rep off its target makes it "Slightly off", every rep run inside its target "On target".
 * Nothing for a run with no planned reps, and nothing for a session that stopped short with every
 * rep run in target (its verdict says what was done; "On target" would read as the whole session).
 */
export function runStatus(d: Pick<RunDetail, 'planned_and_run' | 'completion' | 'view'>): RunStatus | null {
  const steps = (d.planned_and_run ?? []).filter((r) => !r.compact && r.target);
  const run = steps.filter((r) => r.pace);
  if (!run.length || d.view === 'plain') return null;
  if (run.some((r) => r.soft)) return { tone: 'warn', word: 'Slightly off' };
  if (d.completion?.status === 'partial' || run.length < steps.length) return null;
  return { tone: 'good', word: 'On target' };
}

/**
 * "What it shows" as one sentence, worked from the server's two differences: "5 s/km quicker than
 * on 10 Nov, at 3 bpm lower heart rate." Only when both came and the server added no caveat (a note
 * that the two sessions are not like for like); otherwise null, and the server's own line is drawn.
 */
export function compareSentence(c: Compare): string | null {
  if (c.note || typeof c.pace_delta_s !== 'number' || typeof c.hr_delta !== 'number'
    || !Number.isFinite(c.pace_delta_s) || !Number.isFinite(c.hr_delta)) return null;
  const p = Math.round(c.pace_delta_s), h = Math.round(c.hr_delta);
  const pace = p === 0 ? `The same pace as on ${c.day_text}` : `${Math.abs(p)} s/km ${p < 0 ? 'quicker' : 'slower'} than on ${c.day_text}`;
  const hr = h === 0 ? 'at the same heart rate' : `at ${Math.abs(h)} bpm ${h < 0 ? 'lower' : 'higher'} heart rate`;
  return `${pace}, ${hr}.`;
}
