// Made by mobile/scripts/strength-web.js from the native app's own files: change those and run it again.
const made = {};
function use(name) { if (!made[name]) { made[name] = {}; FILES[name](made[name]); } return made[name]; }

const FILES = {
// -- mobile/src/data/today.ts
"data/today"(exports) {
exports.setTodayForTests = setTodayForTests;
exports.localToday = localToday;
exports.localZone = localZone;
exports.mondayOf = mondayOf;
exports.daysBetween = daysBetween;
// The device's own date. Every date the app works out for itself (sample data, a race's
// countdown, "Your plan starts Mon 7 Dec", the goal step's "after today") starts from here,
// never from a date written into the code. A date is a date: YYYY-MM-DD in the phone's own
// time zone, read without time-zone arithmetic.
const format_1 = use("domain/format");
const pad = (n) => String(n).padStart(2, '0');
let forTests = null;
/** Tests only: move the clock to this day (YYYY-MM-DD); null goes back to the phone's. */
function setTodayForTests(iso) { forTests = iso; }
/** Today on this phone, as YYYY-MM-DD in its own time zone. A moment given is read in that zone too. */
function localToday(now) {
    if (!now && forTests)
        return forTests;
    const d = now ?? new Date();
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
/** This phone's IANA time zone ("Asia/Seoul"), or '' where the device won't say. Sent beside the date, so the server can work out the runner's day if the date is missing. */
function localZone() {
    try {
        return Intl.DateTimeFormat().resolvedOptions().timeZone || '';
    }
    catch {
        return '';
    }
}
/** The Monday of the week a day is in (weeks start on Monday). */
function mondayOf(iso) {
    return (0, format_1.addDays)(iso, -(0, format_1.weekday)(iso));
}
/** Whole days from one date to another (negative when `to` is earlier). */
function daysBetween(from, to) {
    const ms = (s) => { const [y, m, d] = s.split('-').map(Number); return Date.UTC(y, m - 1, d); };
    return Math.round((ms(to) - ms(from)) / 86400000);
}
},

// -- mobile/src/domain/format.ts
"domain/format"(exports) {
// Small formatters shared by the on-device engines, matching garmin_mcp/domain/model.py.
exports.DAYS = exports.roundHalfUp = void 0;
exports.mmss = mmss;
exports.parseDate = parseDate;
exports.shortDate = shortDate;
exports.weekday = weekday;
exports.addDays = addDays;
exports.finishTime = finishTime;
exports.longDate = longDate;
exports.dayDate = dayDate;
/** Rounds .5 up, like Python's round_half_up on the server, so both agree to the second. */
const roundHalfUp = (x) => Math.floor(x + 0.5);
exports.roundHalfUp = roundHalfUp;
function mmss(seconds) {
    const total = (0, exports.roundHalfUp)(seconds);
    const pad = (n) => String(n).padStart(2, '0');
    if (total >= 3600)
        return `${Math.floor(total / 3600)}:${pad(Math.floor((total % 3600) / 60))}:${pad(total % 60)}`;
    return `${Math.floor(total / 60)}:${pad(total % 60)}`;
}
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
exports.DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
/** A calendar date as YYYY-MM-DD, read without time zones: a date is a date. */
function parseDate(iso) {
    const [y, m, d] = iso.split('-').map(Number);
    return { y, m, d };
}
function shortDate(iso) {
    const { m, d } = parseDate(iso);
    return `${d} ${MONTHS[m - 1]}`;
}
/** Monday = 0 … Sunday = 6, as Python's date.weekday(). */
function weekday(iso) {
    const { y, m, d } = parseDate(iso);
    return (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7;
}
function addDays(iso, n) {
    const { y, m, d } = parseDate(iso);
    return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}
/**
 * A finish time as runners say it, the one way every screen writes a predicted or target
 * time: hours and minutes from an hour up ("3:20", "1:52"), minutes and seconds below
 * ("24:38"). Whole seconds first (half up), then the seconds of an hour-plus time are
 * dropped, never rounded up: 3:20:59 is "3:20". The twin of model.finish_time, held to
 * garmin_mcp/domain/fixtures/times.json.
 */
function finishTime(seconds) {
    const total = (0, exports.roundHalfUp)(seconds);
    const pad = (n) => String(n).padStart(2, '0');
    if (total >= 3600)
        return `${Math.floor(total / 3600)}:${pad(Math.floor((total % 3600) / 60))}`;
    return `${Math.floor(total / 60)}:${pad(total % 60)}`;
}
const DAYS_LONG = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const MONTHS_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
/** "Tuesday 1 December": the day said in full (weekday, day, month), for a screen reader. */
function longDate(iso) {
    const { m, d } = parseDate(iso);
    return `${DAYS_LONG[weekday(iso)]} ${d} ${MONTHS_LONG[m - 1]}`;
}
/** "Sun 25 Apr": a day with its own weekday, printed from the date and nothing else. */
function dayDate(iso) {
    return `${exports.DAYS[weekday(iso)]} ${shortDate(iso)}`;
}
},

// -- mobile/src/features/strength/catalogue.ts
"features/strength/catalogue"(exports) {
exports.plannedListed = exports.CATALOGUE_SHOWN = exports.catalogueSize = void 0;
exports.searchCatalogue = searchCatalogue;
exports.isAmong = isAmong;
exports.onlyBody = onlyBody;
// The search beyond the staples: Garmin's exercise list (catalogueNames.ts), read into exercises the first time it is
// searched. It is in the app, so it works in a gym with no signal.
const catalogueNames_1 = use("features/strength/catalogueNames");
const model_1 = use("features/strength/model");
const staples_1 = use("features/strength/staples");
const HOLD = /\b(planks?|holds?|stretch|pose|L sit|wall squat|static|isometric)\b/i;
/** A plank that moves is counted in reps. */
const MOVES = /\b(taps?|jacks?|rows?|press|push-ups?|raises?|reach|twists?|crunch|climbers?|kicks?|lifts?|pikes?|rotations?|roll|lunge|jumps?|tucks?|touch|drag|walk|crawl|knees?|dips?|curls?|squeeze|hop|swing|extension|slides?|thrusts?|to)\b/i;
let all = null;
function listed() {
    if (all)
        return all;
    // By name whatever its ending: Garmin has both "Squat" and "Squats" with a band.
    const same = (m) => `${(0, staples_1.foldName)(m.name)}|${m.equipment ?? ''}`;
    const seen = new Set(staples_1.STAPLES.map(same));
    // "Back squats" is the staple "Back squat", said again.
    const staples = new Set(staples_1.STAPLES.map((s) => (0, staples_1.foldName)(s.name)));
    all = [];
    for (const [group, body, weight] of catalogueNames_1.CATALOGUE_NAMES) {
        for (const [names, bare] of [[body, true], [weight, false]])
            for (const name of names.split('|')) {
                if (!name || staples.has((0, staples_1.foldName)(name)))
                    continue;
                const timed = HOLD.test(name) && !MOVES.test(name.replace(HOLD, ''));
                const read = (0, staples_1.movementFor)(name, { timed }), m = { ...read, group };
                if (!read.equipment && bare) {
                    m.equipment = 'bodyweight';
                    m.load = 'body';
                }
                if (!bare && read.equipment === 'bodyweight') {
                    m.equipment = null;
                    m.load = 'weight';
                }
                const key = same(m);
                if (seen.has(key))
                    continue;
                seen.add(key);
                all.push({ m, have: (0, staples_1.foldName)([m.name, m.equipment, group].filter(Boolean).join(' ')).split(' '), said: (0, staples_1.foldName)(m.name) });
            }
    }
    return all;
}
const catalogueSize = () => listed().length;
exports.catalogueSize = catalogueSize;
/** What the search shows at once; a longer answer says how many there are. */
exports.CATALOGUE_SHOWN = 30;
/** The exercises for some typed words, those that begin with them first, then the shorter names. */
function searchCatalogue(query, without = new Set()) {
    const words = (0, staples_1.queryWords)(query);
    if (!words.length)
        return { found: [], total: 0 };
    const start = words.join(' ');
    const rank = (x) => (x.said.startsWith(start) ? 0 : words.every((w) => x.said.split(' ').some((h) => h.startsWith(w))) ? 1 : 2);
    const hits = listed().filter((x) => (0, staples_1.matchesWords)(words, x.have) && !without.has((0, model_1.movementKey)(x.m)))
        .map((x) => ({ x, r: rank(x) })).sort((a, b) => a.r - b.r || a.x.said.split(' ').length - b.x.said.split(' ').length || a.x.said.localeCompare(b.x.said));
    return { found: hits.slice(0, exports.CATALOGUE_SHOWN).map((h) => h.x.m), total: hits.length };
}
/** Whether what was typed is one of these already, so it isn't offered as the runner's own too: by name, where it names no equipment. */
function isAmong(typed, list) {
    const own = (0, staples_1.movementFor)(typed), name = (0, staples_1.foldName)(own.name), any = !(0, staples_1.saysEquipment)(typed);
    return list.some((m) => (0, staples_1.foldName)(m.name) === name && (any || m.equipment === own.equipment));
}
const plain = (name) => name.toLowerCase().replace(/-/g, ' ').trim();
/** Whether Garmin has an exercise of this name with the body alone and no weighted one: a pull up, not a squat. */
function onlyBody(name) {
    const said = (0, staples_1.foldName)(name), named = listed().filter((x) => x.said === said && x.m.equipment !== 'band');
    return named.some((x) => plain(x.m.name) === plain(name)) && named.every((x) => x.m.load === 'body');
}
const plannedListed = (m) => {
    const { group: _group, ...rest } = m;
    return { ...rest, sets: 3, amount: m.measure === 'time' ? 30 : 10, kg: null, rest: null, note: null };
};
exports.plannedListed = plannedListed;
},

// -- mobile/src/features/strength/catalogueNames.ts
"features/strength/catalogueNames"(exports) {
exports.CATALOGUE_NAMES = void 0;
// Made by scripts/strength_catalogue.py from the exercise list garminconnect ships (MIT). Don't edit it here.
/** Muscle group or kind, the names done with the body alone, the names done with a weight. */
exports.CATALOGUE_NAMES = [
    ['Legs',
        'Back squats|Balancing squat|Bench squat with rotational chop|Box step squat|Curtsy lunge|Elevated single-leg squat|Figure four squats|Lunge|Lunge matrix|Partial single-leg squat|Pistol squat|Plié slides|Plié squat|Prisoner squat|Reverse lunge with reach back|Reverse lunge with twist and overhead reach|Reverse sliding box lunge|Reverse sliding lunge|Runner\'s lunge to balance|Shifting side lunge|Side and crossover lunge|Side lunge|Side lunge and press|Side lunge jump off|Side lunge sweep|Side lunge to crossover tap|Side-to-Side lunge chops|Siff jump lunge|Single-leg bench get-up|Single-leg bench squat|Single-leg squat on Swiss ball|Sliding lateral lunge|Squat|Staggered squat|Step-up|Sumo squat slide-in|Sumo squat to stand|Sumo squat with rotation|Uneven squat|Walking lunge',
        'Air squat|Alternating barbell forward lunge|Alternating box dumbbell step-ups|Alternating dumbbell lunge|Alternating dumbbell lunge with reach|American swing|Back squat with body bar|Back-foot elevated dumbbell split squat|Barbell Bulgarian split squat|Barbell Siff squat|Barbell back squat|Barbell box lunge|Barbell box squat|Barbell crossover lunge|Barbell front split squat|Barbell front squat|Barbell hack squat|Barbell hang squat snatch|Barbell lateral step-up|Barbell lunge|Barbell quarter squat|Barbell reverse lunge|Barbell side lunge|Barbell split squat|Barbell squat snatch|Barbell squat with heels raised|Barbell step-over|Barbell step-up|Body-weight wall squat|Braced squat|Core control rear lunge|Crossed-arm barbell front squat|Crossover dumbbell step-up|Diagonal lunge|Drop lunge|Dumbbell Bulgarian split squat|Dumbbell box lunge|Dumbbell crossover lunge|Dumbbell diagonal lunge|Dumbbell front squat|Dumbbell lunge|Dumbbell lunge and rotation|Dumbbell overhead Bulgarian split squat|Dumbbell overhead squat single-arm|Dumbbell overhead walking lunge|Dumbbell reverse lunge|Dumbbell reverse lunge to high knee and press|Dumbbell side lunge|Dumbbell split squat|Dumbbell squat|Dumbbell squat clean|Dumbbell squat snatch|Dumbbell step-over|Dumbbell step-up|Dumbbell thrusters|Elevated front-foot barbell split squat|Elevated front-foot dumbbell split squat|Goblet squat|Gunslinger lunge|Kettlebell squat|Kettlebell swing overhead|Kettlebell swing with flip to squat|Lateral dumbbell step-up|Lawnmower lunge|Leg press|Low lunge with isometric adduction|Low side-to-side lunge|Lunge with arm reach|Lunge with diagonal reach|Lunge with side bend|Medicine ball squat|Offset dumbbell lunge|Offset dumbbell reverse lunge|One-legged squat|Overhead Bulgarian split squat|Overhead barbell squat|Overhead dumbbell lunge|Overhead dumbbell reverse lunge|Overhead dumbbell split squat|Overhead dumbbell squat|Overhead lunge|Overhead lunge with rotation|Overhead squat|Reverse barbell box lunge|Reverse box lunge|Reverse dumbbell box lunge|Reverse dumbbell crossover lunge|Reverse dumbbell diagonal lunge|Scissor power switch|Single-arm reverse lunge and press|Squat and side kick|Squat jumps in n\' out|Squats with band|Suitcase squats|Sumo squat|Sumo squat to high pull|Swiss ball body-weight wall squat|Thrusters|Waist-slimming squat|Walking barbell lunge|Walking dumbbell lunge|Wall ball|Wall ball squat and press|Weighted Swiss ball wall squat|Weighted wall squat|Wide-grip overhead barbell split squat|Wide-stance barbell squat|Wide-stance goblet squat|Zercher squat'],
    ['Lower leg',
        '3-way calf raise|3-way single-leg calf raise|3-way weighted calf raise|3-way weighted single-leg calf raise|Calf raise|Donkey calf raise|Seated calf raise|Seated dumbbell toe raise|Single-leg bent-knee calf raise|Single-leg decline push-up|Single-leg donkey calf raise|Single-leg hip raise with knee hold|Single-leg standing calf raise|Single-leg standing dumbbell calf raise|Standing barbell calf raise|Standing calf raise|Standing dumbbell calf raise',
        ''],
    ['Back of legs',
        '',
        'Band good morning|Bar good morning|Barbell deadlift|Barbell straight-leg deadlift|Deadlift|Dumbbell deadlift|Dumbbell single-leg deadlift to row|Dumbbell straight-leg deadlift|Good morning|Hip swing|Kettlebell deadlift|Kettlebell floor to shelf|Kettlebell sumo deadlift|Leg curl|One-arm one-leg deadlift|One-arm swing|Rack pull|Romanian deadlift|Rotational dumbbell straight-leg deadlift|Seated barbell good morning|Single-arm deadlift|Single-arm dumbbell swing|Single-arm kettlebell swing|Single-leg RDL circuit|Single-leg Romanian deadlift circuit|Single-leg Romanian deadlift with dumbbell|Single-leg barbell deadlift|Single-leg barbell good morning|Single-leg barbell straight-leg deadlift|Single-leg deadlift with barbell|Single-leg sliding leg curl|Sliding leg curl|Split barbell good morning|Split-stance extension|Staggered-stance good morning|Step-out swing|Straight-leg deadlift|Sumo deadlift|Sumo deadlift high pull|Swiss ball hip raise and leg curl|Trap-bar deadlift|Wide-grip barbell deadlift|Zercher good morning'],
    ['Hips',
        'Band side-lying leg raise|Barbell hip thrust on floor|Barbell hip thrust with bench|Bent-knee Swiss ball reverse hip raise|Bridge with leg extension|Clam bridge|Dead bug|External hip raise|Fire hydrant kicks|Front kick tabletop|Hip circles|Hip extension and cross|Hip raise|Hip raise with feet on Swiss ball|Hip raise with head on Bosu® balance trainer|Hip raise with head on Swiss ball|Hip raise with knee squeeze|Hip stability|Incline rear-leg extension|Inner-thigh lift|Kettlebell swing|Lateral walks with band at ankles|Lying abduction stretch|Marching hip raise|Marching hip raise with feet on a Swiss ball|Pretzel side kick|Prone hip internal rotation|Quadruped|Quadruped hip extension|Quadruped with leg lift|Reverse hip raise|Side-lying leg raise|Single-leg Swiss ball hip raise and leg curl|Single-leg hip raise|Single-leg hip raise with foot on Bosu® balance trainer|Single-leg hip raise with foot on bench|Single-leg hip raise with foot on foam roller|Single-leg hip raise with head on Bosu® balance trainer|Sliding hip adduction|Standing adduction|Standing cable hip abduction|Standing hip abduction|Standing rear-leg raise|Supine hip internal rotation',
        'Single-leg hip raise with foot on medicine ball'],
    ['Jumps',
        'Alternating jump lunge|Barbell jump squat|Body-weight jump squat|Box jump|Box jump overs|Box jump overs over the box|Cross knee strike|Depth jump|Dumbbell jump squat|Dumbbell split jump|Front knee strike|High box jump|Isometric-explosive body-weight jump squat|Jump squat|Lateral leap and hop|Lateral plyo squats|Lateral slide|Side-to-Side shuffle jump|Squat jump onto box|Squat jumps in and out|Star jump squats|Weighted isometric-explosive jump squat',
        'Medicine ball overhead throws|Medicine ball side throw|Medicine ball slam|Side-to-Side medicine ball throws'],
    ['Core',
        '45-degree plank|90-degree static hold|Abs jabs|Alternating sit-up|Alternating slide-out|Barbell roll-out|Bear crawl|Bent-knee V-up|Bicycle crunch|Butterfly sit-up|Cable core press|Cable crunch|Cable pull-through|Cable rotational lift|Cable side bend|Cable woodchop|Chop|Circular arm crunch|Crescent circle|Cross chop to knee|Cross punch roll-up|Cross-body mountain climber|Crossed-arms crunch|Crossed-arms sit-up|Crossed-leg reverse crunch|Crunch|Crunch chop|Cycling Russian twist|Double crunch|Dumbbell chop|Elbow plank pike jacks|Elbow-to-Knee crunch|Elevated-feet Russian twist|Elevated-feet plank|Elevator abs|Extended plank|Flutter kicks|Foam roller reverse crunch on bench|Foam roller reverse crunch with dumbbell|Frog press|Full plank passé twist|GHD back extensions|GHD sit-ups|Get-up sit-up|Half-Turkish get-up|Half-kneeling rotation|Half-kneeling rotational chop|Half-kneeling rotational reverse chop|Half-kneeling stability chop|Half-kneeling stability reverse chop|Hanging L sit|Hanging knee raise|Hanging knee raise oblique crunch|Hanging leg raise|Hanging single-leg raise|Hip crossover|Hollow rock|Hovering sit-up|Inching elbow plank|Inchworm|Inchworm to side plank|Incline reverse crunch|Kettlebell leg raises|Kettlebell sit-up|Kettlebell windmill|Kneeling ab wheel|Kneeling cable crunch|Kneeling cross crunch|Kneeling oblique cable crunch|Kneeling plank|Kneeling rotational chop|Kneeling rotational reverse chop|Kneeling side plank with leg lift|Kneeling stability chop|Kneeling woodchopper|Knees-to-Elbow|L sit|Lateral roll|Lateral step-over|Leg climb crunch|Leg extensions|Leg levers|Leg lowering drill|Leg raise|Lying reverse plank|Lying straight-leg raise|McGill curl-up|Modified Pilates roll-up with ball|Modified front lever|Modified mountain climber and extension|Modified sit-up|Mountain climber|Mountain climber on sliding discs|Mountain climber with feet on Bosu® balance trainer|Mountain climber with hands on Swiss ball|Mountain climber with hands on bench|Negative sit-up|One-arm full sit-up|Open knee tucks|Overhead walk|Pilates crunch|Pilates roll-up with ball|Plank|Plank jacks with feet on sliding discs|Plank knee twist|Plank pike jumps|Plank pikes|Plank to stand-up|Plank with arm raise|Plank with feet on Swiss ball|Plank with knee-to-elbow|Plank with leg lift|Plank with oblique crunch|Plyometric side plank|Power squat chops|Quadruped leg raise|Raised-legs crunch|Reclining circle|Reverse crunch|Reverse crunch on a bench|Reverse curl and lift|Reverse curl-up|Reverse leg raise|Reverse leg raise on Swiss ball|Ring L sit|Ring plank sprawls|Rolling side plank|Rotational lift|Russian twist|Russian twist on Swiss ball|Seated alternating reverse crunch|Seated leg U|Side abs leg lift|Side bend|Side kick plank|Side plank|Side plank and row|Side plank lift|Side plank to plank with reach under|Side plank with elbow on Bosu® balance trainer|Side plank with feet on bench|Side plank with knee circle|Side plank with knee tuck|Side plank with leg lift|Side plank with reach under|Side-to-Side crunch and weave|Single-leg Swiss ball jackknife|Single-leg elevated-feet plank|Single-leg flex and extend|Single-leg lowering drill|Single-leg reverse crunch|Single-leg side plank|Sit-up|Sit-up Turkish get-up|Skater crunch cross|Spiderman plank|Standing cable crunch|Standing rotational chop|Standing side crunch|Standing split rotational chop|Standing split rotational reverse chop|Standing stability reverse chop|Step climb|Straight-arm plank|Straight-arm plank with shoulder touch|Straight-leg crunch with ball|Swiss ball Russian twist|Swiss ball crunch|Swiss ball jackknife|Swiss ball pike|Swiss ball plank|Swiss ball plank leg lift|Swiss ball plank leg lift and hold|Swiss ball plank with feet on bench|Swiss ball prone jackknife|Swiss ball reverse crunch|Swiss ball roll-out|Swiss ball side crunch|Swiss ball side plank|T-Stabilization|TRX suspended jackknife|The teaser|The teaser, weighted|Thoracic crunches on foam roller|Three-part roll-down|Three-way plank|Toes to bar|Toes to elbows|Towel plank and knee-in|Triangle hip press|Triceps crunch|Turkish get-up|Turkish get-up to side plank|Two-Point plank|U-Boat|V-up|Wide-stance plank with diagonal arm lift|Wide-stance plank with diagonal leg lift|Wide-stance plank with leg lift|Wide-stance plank with opposite arm and leg lift|Windmill switches|X abs',
        'Alternating plate reach|Body bar oblique twist|Foam roller reverse crunch with medicine ball|Medicine ball V-up|Medicine ball alternating V-up|Medicine ball leg drops|Medicine ball mountain climber|Medicine ball sit-up|Medicine ball wood chops'],
    ['Back',
        'Back extension with opposite arm and leg reach|Band-assisted chin-up|Band-assisted pull-up|Banded pull-ups (progression)|Base rotations|Bent-knee reverse hyperextension|Burpee pull-up|Chin-up|Close-grip chin-up|Crossover chin-up|Hanging hurdle|Hollow, hold, and roll|Hyperextension|Jumping pull-ups|Kicks|Kipping pull-up|Knee raises|Kneeling Superman|L pull-up|Mixed-grip chin-up|Mixed-grip pull-up|Neutral-grip chin-up|Neutral-grip pull-up|One-arm one-leg row|One-arm row with band|Plank knee tucks|Pull-up|Side step|Single-leg back extension|Spine extension|Standing cable pull-over|Static back extension|Superman from floor|Superman on Swiss ball|Suspended chin-up|Swiss ball back extension|Swiss ball hyperextension|Swiss ball opposite arm and leg lift|Towel pull-up|Wide-grip pull-up',
        '30-degree lat pull-down|Alternating dumbbell row|Banded face pulls|Barbell jump shrug|Barbell row|Barbell shrug|Barbell straight-leg deadlift to row|Barbell upright row|Behind-the-Back Smith machine shrug|Behind-the-Back shrug|Bent-over row with barbell|Bent-over row with dumbbell|Cable row standing|Chest supported dumbbell row|Close-grip lat pull-down|Decline ring row|Dumbbell jump shrug|Dumbbell row|Dumbbell shrug|Dumbbell upright row|EZ-Bar pull-over|Elevated ring row|Elevated-feet inverted row|Face pull|Face pull with external rotation|Incline dumbbell shrug|Inverted row|Inverted row with feet on Swiss ball|Kettlebell row|Kneeling lat pull-down|Kneeling underhand-grip lat pull-down|Lat pull-down|Lat pull-down with row|Medicine ball deadlift-to-reach|Modified inverted row|Neutral-grip alternating dumbbell row|One-arm bent-over row|One-legged dumbbell row|Overhead barbell shrug|Overhead dumbbell shrug|Overhead lunge with medicine ball|Renegade row|Reverse-grip barbell row|Reverse-grip pull-down|Ring row|Rope-handle cable row|Row|Rowing machine|Scaption and shrug|Scapular retraction|Seated cable row|Seated dumbbell row|Seated underhand-grip cable row|Serratus chair shrug|Serratus shrug|Shrug|Single-arm cable row|Single-arm cable row and rotation|Single-arm inverted row|Single-arm neutral-grip dumbbell row|Single-arm neutral-grip dumbbell row and rotation|Straight-arm pull-down|Suspended inverted row|Swiss ball EZ-Bar pull-over|T-Bar row|TRX inverted row|Towel-grip inverted row|Underhand-grip cable row|Upright row|V-grip cable row|Wide-grip barbell shrug|Wide-grip jump shrug|Wide-grip lat pull-down|Wide-grip seated cable row'],
    ['Chest',
        'Alternating staggered push-up|Biceps push-up|Chest press with band|Clapping push-up|Close-hands push-up|Decline push-up|Diamond push-up|Dynamic push-up|Explosive crossover push-up|Explosive push-up|Feet-elevated side-to-side push-up|Hand release push-up|Handstand push-up|Hindu push-up|Incline push-up|Isometric-explosive push-up|Judo push-up|Kipping handstand push-up|Kipping parallette handstand push-up|Kneeling push-up|One-arm push-up|Parallette handstand push-up|Pike push-up|Push-up|Push-up and row|Push-up on Bosu® balance trainer|Push-up plus|Push-up with feet on Swiss ball|Ring handstand push-up|Ring push-up|Shoulder push-up|Shoulder tapping push-up|Spiderman push-up|Stacked-feet push-up|Staggered-hands push-up|Suspended push-up|Swiss ball push-up|Swiss ball push-up plus|T push-up|Triple-stop push-up|Wide-grip push-up|Wide-hands push-up',
        'Alternating dumbbell chest press|Alternating dumbbell chest press on Swiss ball|Alternating-hands medicine ball push-up|Barbell bench press|Barbell board bench press|Barbell floor press|Bench press|Cable crossover|Close-grip barbell bench press|Close-grip medicine ball push-up|Decline dumbbell bench press|Decline dumbbell fly|Dumbbell bench press|Dumbbell floor press|Dumbbell fly|Fly|Incline Smith machine bench press|Incline barbell bench press|Incline dumbbell bench press|Incline dumbbell fly|Incline reverse fly|Isometric barbell bench press|Kettlebell chest press|Kettlebell fly|Kneeling rear fly|Medicine ball chest pass|Medicine ball push-up|Neutral-grip dumbbell bench press|Neutral-grip dumbbell incline bench press|One-arm floor press|Partial lockout|Push-up with one hand on medicine ball|Reverse-grip barbell bench press|Reverse-grip incline bench press|Single-arm cable chest press|Single-arm dumbbell bench press|Single-arm medicine ball push-up|Single-arm standing cable reverse fly|Smith machine bench press|Swiss ball dumbbell chest press|Swiss ball dumbbell fly|Triple-stop barbell bench press|Wide-grip barbell bench press'],
    ['Shoulders',
        '90-degree cable external rotation|Band external rotation|Band internal rotation|Bent-arm lateral raise and external rotation|Cable external rotation|Cable internal rotation|Dumbbell face pull with external rotation|Floor I raise|Floor T raise|Floor Y raise|Incline I raise|Incline L raise|Incline T raise|Incline W raise|Incline Y raise|Lying external rotation|Lying internal rotation|Seated dumbbell external rotation|Seated dumbbell internal rotation|Shoulder stability|Standing L raise|Swiss ball I raise|Swiss ball T raise|Swiss ball W raise|Swiss ball Y raise',
        '45-degree cable external rotation|Alternating dumbbell shoulder press|Alternating lateral raise with static hold|Arnold press|Bar muscle-up|Barbell front squat to push press|Barbell overhead press|Barbell push press|Barbell shoulder press|Bent-over lateral raise|Cable diagonal raise|Cable front raise|Calorie row|Combo shoulder raise|Dead-curl press|Dumbbell V raise|Dumbbell alternating shoulder press and twist|Dumbbell diagonal raise|Dumbbell front raise|Dumbbell hammer curl to lunge to press|Dumbbell lateral raise|Dumbbell push press|Dumbbell shoulder press|Floor inverted shoulder press|Front raise|Inverted shoulder press|Kipping ring dip|Lateral raise|Leaning dumbbell lateral raise|Lying dumbbell raise|Military press|Muscle-up (progression)|One-arm cable lateral raise|One-arm push press|Overhand-grip rear lateral raise|Overhead dumbbell press|Plate raises|Ring dip|Ring muscle-up|Rope climb|Scaption|Seated barbell shoulder press|Seated dumbbell shoulder press|Seated lateral raise|Seated rear lateral raise|Shoulder press|Side-lying lateral raise|Single-arm dumbbell shoulder press|Single-arm step-up and press|Smith machine overhead press|Split-stance hammer curl to press|Standing lift|Strict press|Suspended row|Swiss ball dumbbell shoulder press|Underhand-grip rear lateral raise|Wall slide|Wall walk|Weight-plate front raise'],
    ['Arms',
        'Bench dip|Incline dip|Single-leg bench dip and kick|Single-leg dip|Suspended dip|Tabletop dip',
        'Alternating dumbbell biceps curl|Alternating dumbbell biceps curl on Swiss ball|Alternating dumbbell lying triceps extension|Alternating incline dumbbell biceps curl|Barbell biceps curl|Barbell reverse wrist curl|Barbell wrist curl|Behind-the-Back barbell reverse wrist curl|Behind-the-Back one-arm cable curl|Body-weight dip|Cable biceps curl|Cable hammer curl|Cable lying triceps extension|Cable overhead triceps extension|Cable tricep kick-back|Cheating barbell biceps curl|Close-grip EZ-Bar biceps curl|Cross-body dumbbell hammer curl|Curl|Dead-hang biceps curl|Decline hammer curl|Dumbbell biceps curl|Dumbbell biceps curl with static hold|Dumbbell hammer curl|Dumbbell kick-back|Dumbbell lying triceps extension|Dumbbell reverse wrist curl|Dumbbell wrist curl|EZ-Bar overhead triceps extension|EZ-Bar preacher curl|Forward bend biceps curl|Hammer curl to press|Incline EZ-Bar lying triceps extension|Incline dumbbell biceps curl|Incline offset thumb dumbbell curl|Kettlebell biceps curl|Lying EZ-Bar triceps extension|Lying concentration cable curl|Lying dumbbell pull-over to extension|Lying triceps extension to close-grip bench press|One-arm concentration curl|One-arm preacher curl|Overhead dumbbell triceps extension|Plate pinch curl|Preacher curl with cable|Reclining triceps press|Reverse EZ-Bar curl|Reverse-grip barbell biceps curl|Reverse-grip press-down|Reverse-grip triceps press-down|Reverse-grip wrist curl|Rope press-down|Seated EZ-Bar overhead triceps extension|Seated alternating dumbbell biceps curl|Seated barbell overhead triceps extension|Seated dumbbell biceps curl|Seated dumbbell overhead triceps extension|Seated reverse dumbbell curl|Seated single-arm overhead dumbbell extension|Single-arm dumbbell overhead triceps extension|Single-dumbbell seated overhead triceps extension|Split-stance offset pinky dumbbell curl|Standing EZ-Bar biceps curl|Standing Zottman biceps curl|Standing alternating dumbbell curls|Standing dumbbell biceps curl|Static curl|Static lying triceps extension|Swiss ball EZ-Bar lying triceps extension|Swiss ball EZ-Bar overhead triceps extension|Swiss ball EZ-Bar preacher curl|Swiss ball dumbbell lying triceps extension|Swiss ball dumbbell overhead triceps extension|Triceps extension|Triceps extension on floor|Triceps press|Triceps press-down|Twisting standing dumbbell biceps curl|Weighted dip|Wide-grip EZ-Bar biceps curl'],
    ['Whole body',
        'Barbell burpee|Battle rope|Battle rope alternating figure eight|Battle rope alternating jump wave|Battle rope alternating kneeling to standing wave|Battle rope alternating lunge wave|Battle rope alternating squat wave|Battle rope alternating wave|Battle rope alternating wave with lateral shuffle|Battle rope clap wave|Battle rope double arm side-to-side snake|Battle rope double-arm figure eight|Battle rope double-arm side wave|Battle rope double-arm slam|Battle rope double-arm wave|Battle rope grappler toss|Battle rope hip toss|Battle rope in and out wave|Battle rope inside circle|Battle rope jumping jacks|Battle rope outside circle|Battle rope rainbow|Battle rope side plank wave|Battle rope sidewinder|Battle rope sitting Russian twist|Battle rope snake wave|Battle rope split jack|Battle rope stage coach|Battle rope ultimate warrior|Battle rope upper cuts|Bob and weave circle|Burpee|Burpee box jump|Burpee box jump over|Burpee box jump step-up over|Cardio core crawl|Double under|High pull burpee|Jump rope|Jump rope crossover|Jump rope jog|Jumping jacks|Lateral barbell burpee|Man makers|One-arm burpee|Ski moguls|Split jacks|Squat jacks|Squat thrusts (up-downs)|Squat, plank, push-up|Standing T-rotation balance|Total body burpee over bar|Triple under',
        'Bar holds|Barbell clean|Barbell hang power clean|Barbell hang power snatch|Barbell hang pull|Barbell hang squat clean|Barbell high pull|Barbell power clean|Barbell power snatch|Barbell snatch|Barbell split jerk|Barbell squat clean|Clean and jerk|Clean and press|Dumbbell clean|Dumbbell hang pull|Dumbbell hang snatch|Dumbbell power clean and jerk|Dumbbell power clean and push press|Dumbbell power clean and strict press|Dumbbell snatch|Dumbbell waiter carry|Farmer\'s carry|Farmer\'s carry on toes|Farmer\'s carry walk lunge|Farmer\'s walk|Farmer\'s walk on toes|Hex dumbbell hold|Medicine ball clean|Olympic lift|One-hand dumbbell split snatch|Overhead carry|Push jerk|Sandbag|Sandbag Russian twist|Sandbag Zercher squat|Sandbag around the world|Sandbag back squat|Sandbag bear crawl pull-through|Sandbag bear hug squat|Sandbag clean|Sandbag clean and press|Sandbag curl|Sandbag front carry|Sandbag front squat|Sandbag lunge|Sandbag overhead press|Sandbag plank pull-through|Sandbag rotational lunge|Sandbag row|Sandbag shouldering|Sandbag shoveling|Sandbag side lunge|Sandbag sprint|Single-arm dumbbell snatch|Single-arm hang snatch|Single-arm kettlebell snatch|Sled|Sled backward drag|Sled chest press|Sled forward drag|Sled low push|Sled push|Sled row|Sledge hammer|Sledge hammer lateral swing|Sledge hammer slam|Snatch|Split jerk|Squat clean and jerk|Tire|Tire flip'],
    ['Bands',
        '',
        'Banded ab twist|Banded back extension|Banded bicycle crunch|Banded calf raises|Banded clam shells|Banded curl|Banded deadbug|Banded deadlift|Banded donkey kick|Banded exercises|Banded external rotation|Banded external rotation at 90-degree abduction|Banded fire hydrant|Banded fly|Banded front raise|Banded glute bridge|Banded hamstring curls|Banded high plank leg lifts|Banded hip extension|Banded internal rotation|Banded jumping jack|Banded kneeling crunch|Banded lateral band walks|Banded lateral raise|Banded latpull|Banded leg abduction|Banded leg adduction|Banded leg extension|Banded lunge|Banded plank|Banded pull apart|Banded push-ups|Banded reverse crunch|Banded row|Banded shoulder abduction|Banded shoulder extension|Banded shoulder external rotation|Banded shoulder flexion to 90-degrees|Banded side plank leg lifts|Banded squat|Banded squat to press|Banded tricep extension|Banded tricep kick-back|Banded upright row|Banded wall crawl with external rotation'],
    ['Suspension',
        'Suspension Y fly|Suspension chest fly|Suspension chest press|Suspension crunch|Suspension curl|Suspension dip|Suspension face pull|Suspension glute bridge|Suspension hamstring curl|Suspension hip drop|Suspension knee drive jump|Suspension knee-to-chest|Suspension lat pull-over|Suspension lunge|Suspension mountain climber|Suspension pendulum|Suspension pike|Suspension plank|Suspension power pull|Suspension pull-up|Suspension push-up|Suspension reverse mountain climber|Suspension reverse plank|Suspension roll-out|Suspension row|Suspension side lunge|Suspension side plank|Suspension single-leg deadlift|Suspension single-leg squat|Suspension sit-up|Suspension squat|Suspension squat jump|Suspension tricep press',
        ''],
    ['Warm-up and stretches',
        '90/90 stretch|Abs stretch|Ankle circles|Ankle dorsiflexion with band|Ankle internal rotation|Arm circles|Bent-over reach to sky|Biceps stretch|Butterfly stretch|Calf stretch|Cat camel|Cat cow stretch|Child\'s pose stretch|Cobra stretch|Elbow-to-Foot lunge|Forearm stretch|Forward and backward leg swings|Forward glutes stretch|Front split stretch|Glutes stretch|Groiners|Hamstring stretch|Hip flexor and quad stretch|Inverted hamstring stretch|Lat stretch|Lateral duck under|Levator scapulae stretch|Lunge with spinal twist stretch|Lunging hip flexor stretch|Lying IT band stretch|Lying knee-to-chest stretch|Lying piriformis stretch|Lying spinal twist stretch|Neck rotations|Neck stretch|Neck tilts|Obliques stretch|Opposite arm and leg balance|Over-under shoulder stretch|Pectoral stretch|Pigeon pose stretch|Piriformis stretch|Quad stretch|Quadruped rocking|Reach, roll, and lift|Scorpion stretch|Shoulder circles|Shoulder stretch|Side lunge stretch|Side split stretch|Side stretch|Side-to-Side leg swings|Sleeper stretch|Slide out|Standing IT band stretch|Standing hamstring stretch|Straddle stretch|Stretch lying abduction|Swiss ball hip crossover|Swiss ball reach, roll, and lift|Swiss ball windshield wipers|Thoracic rotation|Triceps stretch|Walking high kicks|Walking high knees|Walking knee hugs|Walking leg cradles|Walkout|Walkout from push-up position|Wall chest and shoulder stretch',
        ''],
];
},

// -- mobile/src/features/strength/entry.ts
"features/strength/entry"(exports) {
exports.entrySuffix = exports.entryStep = exports.pressKey = exports.digitsToSeconds = exports.TIME_STEP = void 0;
exports.typeKey = typeKey;
exports.entryText = entryText;
exports.entryChange = entryChange;
exports.nudgeEntry = nudgeEntry;
exports.readTime = readTime;
exports.readNumber = readNumber;
// Typing a set's numbers, the same in both apps: the keypad's keys, the steps up and down, and what is kept of them. Also
// the plain boxes of a saved workout being corrected.
const format_1 = use("domain/format");
const weight_1 = use("features/strength/weight");
const MAX = { weight: 999.5, reps: 999, time: 5999 };
exports.TIME_STEP = 5;
/** Typed digits as seconds, the way a kitchen timer reads them: 45 is 0:45, 130 is 1:30. */
const digitsToSeconds = (d) => { const n = Number(d || 0); return Math.floor(n / 100) * 60 + (n % 100); };
exports.digitsToSeconds = digitsToSeconds;
/** One key's effect on what is typed. Digits, one point (a weight's), at most two places after it. */
function typeKey(text, key, weight) {
    if (key === 'back')
        return text.slice(0, -1);
    if (key === '.')
        return !weight || text.includes('.') ? text : `${text || '0'}.`;
    const next = text === '0' ? key : text + key;
    const [whole, part] = next.split('.');
    return whole.length > (weight ? 3 : 4) || (part?.length ?? 0) > 2 ? text : next;
}
const timed = (x) => x.field === 'amount' && x.e.measure === 'time';
/** The number the keypad shows; '' for a weight not given yet. */
function entryText({ s, field, unit, typed, ...x }) {
    const time = timed({ s, field, unit, typed, ...x });
    if (typed != null)
        return time ? (0, format_1.mmss)((0, exports.digitsToSeconds)(typed)) : typed;
    if (field === 'weight')
        return s.kg == null ? '' : (0, weight_1.weightText)(s.kg, unit);
    return time ? (0, format_1.mmss)(s.amount) : String(s.amount);
}
/** What is typed after one more key. */
const pressKey = (x, key) => typeKey(x.typed ?? (key === 'back' ? (timed(x) ? '' : entryText(x)) : ''), key, x.field === 'weight');
exports.pressKey = pressKey;
/** What was typed, as a change to the set; null when nothing was, or nothing that counts. */
function entryChange(x) {
    const { typed, unit } = x;
    if (typed == null)
        return null;
    if (x.field === 'weight')
        return { kg: typed === '' || typed === '.' ? null : (0, weight_1.toKg)(Math.min(MAX.weight, Number(typed)), unit) };
    const n = timed(x) ? Math.min(MAX.time, (0, exports.digitsToSeconds)(typed)) : Math.min(MAX.reps, Number(typed || 0));
    // Nothing typed, or none: a set of no reps isn't one, so the number stays.
    return n > 0 ? { amount: n } : null;
}
/** What − and + add: the runner's step for a weight, 5 s for a hold, one rep. */
const entryStep = (x, weightStep) => (x.field === 'weight' ? weightStep : timed(x) ? exports.TIME_STEP : 1);
exports.entryStep = entryStep;
function nudgeEntry(x, by) {
    const { typed, s, unit } = x, weight = x.field === 'weight', time = timed(x);
    const value = typed != null ? (time ? (0, exports.digitsToSeconds)(typed) : Number(typed || 0)) : weight ? (s.kg == null ? 0 : (0, weight_1.fromKg)(s.kg, unit)) : s.amount;
    const next = Math.max(weight ? 0 : 1, Math.round((value + by) * 100) / 100);
    return weight ? { kg: (0, weight_1.toKg)(Math.min(MAX.weight, next), unit) } : { amount: Math.min(time ? MAX.time : MAX.reps, next) };
}
/** After the number: "kg each", "reps each side"; nothing after a time. */
const entrySuffix = (x) => (x.field === 'weight' ? `${x.unit}${x.e.load === 'each' ? ' each' : ''}`
    : timed(x) ? '' : `reps${x.e.perSide ? ' each side' : ''}`);
exports.entrySuffix = entrySuffix;
/** "0:45", "45" or "1:30" as seconds; null for anything else. */
function readTime(t) {
    const m = /^(?:(\d{1,3}):)?(\d{1,4})$/.exec(t.trim());
    if (!m || (m[1] != null && Number(m[2]) > 59))
        return null;
    const n = Number(m[1] ?? 0) * 60 + Number(m[2]);
    return n > 0 ? n : null;
}
/** "22,5" and "22.5" alike; null when blank or not a number. */
function readNumber(t) {
    const n = Number(t.trim().replace(',', '.'));
    return t.trim() && Number.isFinite(n) && n >= 0 && n < 1000 ? n : null;
}
},

// -- mobile/src/features/strength/history.ts
"features/strength/history"(exports) {
exports.topSet = exports.lastOf = void 0;
exports.sessionsOf = sessionsOf;
exports.historyOf = historyOf;
exports.exercisesDone = exercisesDone;
exports.bestLine = bestLine;
exports.lastLine = lastLine;
exports.strengthCard = strengthCard;
// Looking back over saved workouts: an exercise's best set and heaviest set by session, the exercises done, and Progress's
// Strength card. Saved workouts come newest first and hold only ticked sets.
const format_1 = use("domain/format");
const today_1 = use("data/today");
const model_1 = use("features/strength/model");
const weight_1 = use("features/strength/weight");
/** Every saved session of an exercise, newest first. */
function sessionsOf(saved, key) {
    return saved.flatMap((workout) => workout.exercises.filter((e) => (0, model_1.movementKey)(e) === key).map((exercise) => ({ workout, exercise })));
}
const lastOf = (saved, m) => sessionsOf(saved, (0, model_1.movementKey)(m))[0]?.exercise ?? null;
exports.lastOf = lastOf;
/** Heavier wins, then more reps (or a longer hold). Of two the same, the first given stays. */
const better = (a, b) => ((a.kg ?? 0) !== (b.kg ?? 0) ? (a.kg ?? 0) > (b.kg ?? 0) : a.amount > b.amount);
const topSet = (sets) => sets.reduce((best, s) => (!best || better(s, best) ? s : best), null);
exports.topSet = topSet;
function historyOf(saved, key) {
    const sessions = sessionsOf(saved, key);
    if (!sessions.length)
        return null;
    const movement = sessions[0].exercise;
    let best = null;
    for (const { workout, exercise } of sessions) {
        const set = (0, exports.topSet)(exercise.sets);
        if (set && (!best || better(set, best.set)))
            best = { set, date: workout.date };
    }
    const weighted = sessions.some((s) => s.exercise.sets.some((x) => x.kg != null));
    const points = [...sessions].reverse().flatMap(({ workout, exercise }) => {
        const set = (0, exports.topSet)(exercise.sets);
        const value = set ? (weighted ? set.kg : set.amount) : null;
        return value == null ? [] : [{ date: workout.date, value }];
    });
    return best ? { movement, best, points, counts: weighted ? 'weight' : movement.measure, sessions } : null;
}
/** The exercises done, the one done last first. */
function exercisesDone(saved) {
    const seen = new Map();
    for (const workout of saved)
        for (const exercise of workout.exercises) {
            const key = (0, model_1.movementKey)(exercise);
            if (!seen.has(key))
                seen.set(key, { key, movement: exercise, last: { workout, exercise } });
        }
    return [...seen.values()];
}
/** "Best 22.5 kg × 10 · 28 Dec", "Longest 0:50 · 14 Dec". */
function bestLine(h, unit) {
    return `${h.counts === 'time' ? 'Longest' : 'Best'} ${(0, model_1.setText)(h.movement, h.best.set, unit)} · ${(0, format_1.shortDate)(h.best.date)}`;
}
/** "Last: 3 × 12 each side · 21 Dec". */
function lastLine(s) {
    const top = (0, exports.topSet)(s.exercise.sets);
    return `Last: ${(0, model_1.schemeText)(s.exercise, s.exercise.sets.length, top?.amount ?? 0)} · ${(0, format_1.shortDate)(s.workout.date)}`;
}
/**
 * Progress's card: the last four weeks (this one and the three before it). Planned sessions are counted only where the
 * plan on this phone holds the whole of those weeks; otherwise the headline says how many workouts there were.
 */
function strengthCard(saved, plan, today, unit) {
    if (!saved.length)
        return null;
    const monday = (0, today_1.mondayOf)(today), from = (0, format_1.addDays)(monday, -21);
    const lately = saved.filter((w) => w.date >= from && w.date <= today);
    const planned = (start, end) => (plan?.weeks ?? []).flatMap((w) => w.days).flatMap((d) => d.sessions)
        .filter((s) => s.type === 'strength' && s.date >= start && s.date <= end);
    const isDone = (s) => s.done || saved.some((w) => w.sessionId === s.id);
    const held = [0, 7, 14, 21].every((n) => plan?.weeks.some((w) => w.start === (0, format_1.addDays)(from, n) && w.days.length));
    // Today's counts once it is done: until then it is still to come, not missed.
    const due = held ? planned(from, today).filter((s) => s.date < today || isDone(s)) : [];
    const count = due.length ? `${due.filter(isDone).length} of ${due.length} planned strength sessions done.`
        : `${lately.length} strength ${lately.length === 1 ? 'workout' : 'workouts'} in 4 weeks.`;
    const thisWeek = planned(monday, (0, format_1.addDays)(monday, 6));
    const loose = lately.filter((w) => w.date >= monday).length;
    const risen = biggestRise(lately, unit);
    return {
        headline: [count, risen ? `${risen.name} is up ${risen.by}.` : null].filter(Boolean).join(' '),
        week: thisWeek.length ? `${thisWeek.filter(isDone).length} of ${thisWeek.length}` : String(loose),
        avgMinutes: lately.length ? Math.round(lately.reduce((n, w) => n + (0, model_1.minutesOf)(w), 0) / lately.length) : 0,
        sets: lately.reduce((n, w) => n + (0, model_1.doneCount)(w), 0),
        recent: saved.slice(0, 3),
    };
}
/** The exercise whose heaviest set rose most between its first and last session of these workouts. */
function biggestRise(workouts, unit) {
    let top = null;
    for (const { key, movement } of exercisesDone(workouts)) {
        const h = historyOf(workouts, key);
        if (!h || h.counts !== 'weight' || h.points.length < 2)
            continue;
        const first = h.points[0].value, last = h.points[h.points.length - 1].value, kg = last - first;
        if (kg <= 0 || (top && kg <= top.kg))
            continue;
        // Worked out in the unit read, so the figures on the chart give the same difference.
        top = { name: movement.name, kg, by: `${Math.round(((0, weight_1.fromKg)(last, unit) - (0, weight_1.fromKg)(first, unit)) * 100) / 100} ${unit}${movement.load === 'each' ? ' each' : ''}` };
    }
    return top;
}
},

// -- mobile/src/features/strength/logged.ts
"features/strength/logged"(exports) {
exports.loggedLine = void 0;
exports.loggedFor = loggedFor;
exports.withLogged = withLogged;
const model_1 = use("features/strength/model");
/**
 * The saved workout for a planned session: the one started from it, or, when Garmin gave the session a new id since (a
 * move does), one of the same name on its day.
 */
function loggedFor(s, saved) {
    if (s.type !== 'strength')
        return null;
    return saved.find((w) => w.sessionId === s.id) ?? saved.find((w) => w.sessionId != null && w.date === s.date && w.title === s.title) ?? null;
}
/** "36 min · 14 sets": the row's line, after Done. */
const loggedLine = (w) => `${(0, model_1.minutesOf)(w)} min · ${(0, model_1.setsWords)((0, model_1.doneCount)(w))}`;
exports.loggedLine = loggedLine;
function withLogged(vm, saved) {
    if (!saved.some((w) => w.sessionId))
        return vm;
    let changed = false;
    const weeks = vm.weeks.map((week) => ({ ...week, days: week.days.map((d) => ({ ...d, sessions: d.sessions.map((s) => {
                const w = loggedFor(s, saved);
                if (!w)
                    return s;
                changed = true;
                return { ...s, done: true, loggedId: w.id, loggedLine: (0, exports.loggedLine)(w), outcome: null };
            }) })) }));
    return changed ? { ...vm, weeks } : vm;
}
},

// -- mobile/src/features/strength/model.ts
"features/strength/model"(exports) {
exports.FEEL_WORDS = exports.exercisesWords = exports.setsWords = exports.savedLine = exports.minutesOf = exports.restWords = exports.amountText = exports.endRest = exports.rename = exports.setNote = exports.setExerciseRest = exports.moveExercise = exports.addExercise = exports.pause = exports.run = exports.restLeft = exports.restFor = exports.doneCount = exports.allSets = exports.isDone = exports.movementKey = exports.newId = exports.AWAY_PAUSE_MS = exports.NEW_TITLE = exports.REST_STEP = exports.DEFAULT_REST = void 0;
exports.elapsed = elapsed;
exports.supersetOf = supersetOf;
exports.inGroups = inGroups;
exports.supersetWords = supersetWords;
exports.currentSet = currentSet;
exports.tickSet = tickSet;
exports.untickSet = untickSet;
exports.editSet = editSet;
exports.addSet = addSet;
exports.removeSet = removeSet;
exports.exerciseFrom = exerciseFrom;
exports.removeExercise = removeExercise;
exports.swapExercise = swapExercise;
exports.placeExercise = placeExercise;
exports.dropIndex = dropIndex;
exports.setEquipment = setEquipment;
exports.nudgeRest = nudgeRest;
exports.startWorkout = startWorkout;
exports.repeatOf = repeatOf;
exports.finish = finish;
exports.openSetWords = openSetWords;
exports.loadText = loadText;
exports.schemeText = schemeText;
exports.planScheme = planScheme;
exports.previousText = previousText;
exports.setText = setText;
exports.doneLines = doneLines;
exports.columnHeads = columnHeads;
exports.metaParts = metaParts;
// A strength workout as the phone keeps it: a workout holds exercises, an exercise holds sets. Everything here is pure
// (a workout in, a workout out), so the screens, the store and the tests share one set of rules:
//   - a set's numbers are filled in before it is done (last time's, else the plan's) and ticking logs them as shown;
//   - ticking starts the exercise's rest; unticking the set that started it stops it;
//   - times are moments, not counters: the clock and the rest are worked out from when they started or end, so both
//     are right after the app was in the background or killed.
const format_1 = use("domain/format");
const weight_1 = use("features/strength/weight");
exports.DEFAULT_REST = 90;
exports.REST_STEP = 15;
exports.NEW_TITLE = 'Strength workout';
/** Left for longer than this, the clock stops at the moment it was left: a workout forgotten overnight isn't nine hours long. */
exports.AWAY_PAUSE_MS = 30 * 60 * 1000;
let count = 0;
/** An id no other set, exercise or workout on this phone has. */
const newId = (prefix) => `${prefix}${Date.now().toString(36)}${(count += 1).toString(36)}${Math.random().toString(36).slice(2, 6)}`;
exports.newId = newId;
/** The same movement across workouts: its name and equipment, whatever their case. */
const movementKey = (m) => `${m.name.trim().toLowerCase()}|${(m.equipment ?? '').trim().toLowerCase()}`;
exports.movementKey = movementKey;
// -- reading a workout ----------------------------------------------------------------------------------------------
const isDone = (s) => s.doneAt != null;
exports.isDone = isDone;
const allSets = (w) => w.exercises.flatMap((e) => e.sets);
exports.allSets = allSets;
const doneCount = (w) => (0, exports.allSets)(w).filter(exports.isDone).length;
exports.doneCount = doneCount;
/** Seconds on the clock at `now`. */
function elapsed(w, now) {
    return Math.max(0, Math.floor(w.clock + (w.runningSince == null ? 0 : (now - w.runningSince) / 1000)));
}
const restFor = (w, e) => e.rest ?? w.defaultRest;
exports.restFor = restFor;
/** Whole seconds of rest left (0 once it is over); null with no rest. */
const restLeft = (w, now) => (w.rest ? Math.max(0, Math.ceil((w.rest.endsAt - now) / 1000)) : null);
exports.restLeft = restLeft;
/** The exercises done in turn with the one at `i`, itself included, in order; only itself when it is on its own. */
function supersetOf(list, i) {
    const id = list[i]?.superset;
    if (!id)
        return list.slice(i, i + 1);
    let from = i, to = i + 1;
    while (from > 0 && list[from - 1].superset === id)
        from -= 1;
    while (to < list.length && list[to].superset === id)
        to += 1;
    return list.slice(from, to);
}
/** A list as its exercises on their own and its supersets, in order. */
function inGroups(list) {
    const out = [];
    for (let i = 0; i < list.length; i += out[out.length - 1].length)
        out.push(supersetOf(list, i));
    return out;
}
/** "Superset with Pull up": the line on an exercise's card; null when it is on its own. */
function supersetWords(w, e) {
    const others = supersetOf(w.exercises, w.exercises.indexOf(e)).filter((x) => x !== e);
    return others.length ? `Superset with ${others.map((x) => x.name).join(', ')}` : null;
}
/**
 * The set to do next: after the one ticked last, the next open one in the same exercise, else the first open one in the
 * workout. So a runner who does exercise 3 first is pointed at its next set and not back at exercise 1. That goes for a
 * superset too: the runner takes its exercises in turn themselves, and the list doesn't move under them.
 */
function currentSet(w) {
    let last = null, at = -1;
    for (const e of w.exercises)
        for (const s of e.sets)
            if (s.doneAt != null && s.doneAt > at) {
                at = s.doneAt;
                last = e;
            }
    for (const e of last ? [last, ...w.exercises] : w.exercises) {
        const index = e.sets.findIndex((s) => !(0, exports.isDone)(s));
        if (index >= 0)
            return { exercise: e, set: e.sets[index], index };
    }
    return null;
}
// -- changing one ---------------------------------------------------------------------------------------------------
const onExercise = (w, id, f) => ({ ...w, exercises: w.exercises.map((e) => (e.id === id ? f(e) : e)) });
/** Any change to the workout starts a paused clock again: they are back at it. */
const run = (w, now) => (w.runningSince == null && w.endedAt == null && !w.past ? { ...w, runningSince: now } : w);
exports.run = run;
/** Stops the clock at `at`, keeping what is on it. */
const pause = (w, at) => (w.runningSince == null ? w : { ...w, clock: elapsed(w, Math.max(at, w.runningSince)), runningSince: null, rest: null });
exports.pause = pause;
function tickSet(w, exerciseId, setId, now) {
    const e = w.exercises.find((x) => x.id === exerciseId);
    const s = e?.sets.find((x) => x.id === setId);
    if (!e || !s || (0, exports.isDone)(s))
        return w;
    const next = onExercise((0, exports.run)(w, now), exerciseId, (x) => ({ ...x, sets: x.sets.map((y) => (y.id === setId ? { ...y, doneAt: now } : y)) }));
    // Nothing left to rest for after the last set.
    const total = (0, exports.restFor)(w, e);
    return { ...next, rest: !w.past && currentSet(next) && total > 0 ? { endsAt: now + total * 1000, total, exerciseId, setId } : null };
}
function untickSet(w, exerciseId, setId) {
    const next = onExercise(w, exerciseId, (e) => ({ ...e, sets: e.sets.map((s) => (s.id === setId ? { ...s, doneAt: null } : s)) }));
    return w.rest?.setId === setId ? { ...next, rest: null } : next;
}
/**
 * A set's weight or count, typed. A new weight carries to the open sets after it that had the same one (or none): three
 * sets at a new weight are typed once. Reps are the set's own.
 */
function editSet(w, exerciseId, setId, change) {
    return onExercise(w, exerciseId, (e) => {
        const at = e.sets.findIndex((s) => s.id === setId);
        if (at < 0)
            return e;
        const was = e.sets[at].kg;
        return { ...e, sets: e.sets.map((s, i) => {
                if (i === at)
                    return { ...s, ...change };
                if (i > at && change.kg !== undefined && !(0, exports.isDone)(s) && (s.kg === was || s.kg == null))
                    return { ...s, kg: change.kg };
                return s;
            }) };
    });
}
/** One more set, the same as the last. */
function addSet(w, exerciseId) {
    return onExercise(w, exerciseId, (e) => {
        const last = e.sets[e.sets.length - 1];
        return { ...e, sets: [...e.sets, { id: (0, exports.newId)('s'), kg: last?.kg ?? null, amount: last?.amount ?? (e.measure === 'time' ? 30 : 10), doneAt: null }] };
    });
}
/** Takes a set out; an exercise's only set stays (Remove exercise takes the lot). */
function removeSet(w, exerciseId, setId) {
    const next = onExercise(w, exerciseId, (e) => (e.sets.length > 1 ? { ...e, sets: e.sets.filter((s) => s.id !== setId) } : e));
    return w.rest?.setId === setId ? { ...next, rest: null } : next;
}
function exerciseFrom(p, last, added = false) {
    const { sets, amount, amounts, kg, rest, note, ...movement } = p;
    const past = last?.sets ?? [];
    return {
        ...movement, id: (0, exports.newId)('e'), rest, note, ...(added ? { added } : null),
        // Last time's numbers, set for set; a set it didn't have takes its last one. The plan's own count of sets stands.
        sets: Array.from({ length: sets }, (_, i) => {
            const s = past[Math.min(i, past.length - 1)];
            return { id: (0, exports.newId)('s'), kg: movement.load === 'body' ? null : s?.kg ?? kg, amount: s && last.measure === p.measure ? s.amount : amounts?.[i] ?? amount, doneAt: null };
        }),
    };
}
const addExercise = (w, e) => ({ ...w, exercises: [...w.exercises, e] });
exports.addExercise = addExercise;
function removeExercise(w, id) {
    return { ...w, exercises: w.exercises.filter((e) => e.id !== id), rest: w.rest?.exerciseId === id ? null : w.rest };
}
/** Another exercise in its place. Sets already ticked were done with the old one, so it stays with those and the new one follows it. */
function swapExercise(w, id, to) {
    return { ...w, exercises: w.exercises.flatMap((e) => {
            if (e.id !== id)
                return [e];
            const done = e.sets.filter(exports.isDone), now = e.superset ? { ...to, superset: e.superset } : to;
            return done.length ? [{ ...e, sets: done }, now] : [now];
        }), rest: w.rest?.exerciseId === id ? null : w.rest };
}
/** Puts an exercise at a place in the list, the others closing up behind it. */
function placeExercise(w, id, to) {
    const from = w.exercises.findIndex((e) => e.id === id);
    if (from < 0 || to < 0 || to >= w.exercises.length || to === from)
        return w;
    const exercises = w.exercises.filter((e) => e.id !== id);
    exercises.splice(to, 0, w.exercises[from]);
    return { ...w, exercises };
}
/** One place up (-1) or down (+1): the same move without dragging. */
const moveExercise = (w, id, by) => placeExercise(w, id, w.exercises.findIndex((e) => e.id === id) + by);
exports.moveExercise = moveExercise;
/** Where a row dragged `dy` from place `from` would land: it takes a neighbour's place once it is half over it. */
function dropIndex(heights, from, dy) {
    let to = from, left = Math.abs(dy);
    const step = dy < 0 ? -1 : 1;
    while (heights[to + step] !== undefined && left > heights[to + step] / 2) {
        to += step;
        left -= heights[to];
    }
    return to;
}
/**
 * What an exercise is done with, changed: a calf raise with dumbbells instead of the body alone. Open sets take the last
 * weights lifted that way (`last`), or wait for one. Ticked sets change with it, except that a weight already lifted is
 * never thrown away: going to bodyweight, those sets stay as they were, as an exercise of their own above it.
 */
function setEquipment(w, id, kit, last) {
    const e = w.exercises.find((x) => x.id === id);
    if (!e || (e.equipment === kit.equipment && e.load === kit.load))
        return w;
    const { equipment, load } = kit;
    if (load === 'body' && e.sets.some((s) => (0, exports.isDone)(s) && s.kg != null)) {
        const open = e.sets.filter((s) => !(0, exports.isDone)(s));
        return open.length ? swapExercise(w, id, { ...e, id: (0, exports.newId)('e'), equipment, load, sets: open.map((s) => ({ ...s, kg: null })) }) : w;
    }
    return onExercise(w, id, (x) => ({ ...x, equipment, load, sets: x.sets.map((s, i) => ({ ...s, kg: load === 'body' ? null : (0, exports.isDone)(s) ? s.kg
                : last?.sets[Math.min(i, last.sets.length - 1)]?.kg ?? s.kg })) }));
}
const setExerciseRest = (w, id, rest) => onExercise(w, id, (e) => ({ ...e, rest }));
exports.setExerciseRest = setExerciseRest;
const setNote = (w, id, note) => onExercise(w, id, (e) => ({ ...e, note: note.trim() || null }));
exports.setNote = setNote;
const rename = (w, title) => (title.trim() ? { ...w, title: title.trim() } : w);
exports.rename = rename;
/** 15 s more or less. Taking it to nothing ends the rest there. */
function nudgeRest(w, by, now) {
    if (!w.rest)
        return w;
    const endsAt = Math.max(now, w.rest.endsAt + by * 1000);
    return { ...w, rest: { ...w.rest, endsAt, total: Math.max(w.rest.total + by, Math.ceil((endsAt - now) / 1000), 1) } };
}
const endRest = (w) => (w.rest ? { ...w, rest: null } : w);
exports.endRest = endRest;
// -- starting and finishing -----------------------------------------------------------------------------------------
function startWorkout(p, opts) {
    return {
        id: (0, exports.newId)('w'), title: p.title, date: opts.date, startedAt: opts.now, endedAt: null, clock: 0, runningSince: opts.now,
        sessionId: p.sessionId, defaultRest: opts.defaultRest, rest: null, feel: null,
        exercises: p.exercises.map((e) => exerciseFrom(e, opts.last?.(e) ?? null)),
    };
}
/** A saved workout as one to do again: its exercises, as many sets as were done. */
function repeatOf(w) {
    return { title: w.title, sessionId: null, exercises: w.exercises.map((e) => {
            const { id: _id, sets, added: _added, ...rest } = e;
            return { ...rest, sets: sets.length, amount: sets[0]?.amount ?? 10, kg: sets[0]?.kg ?? null };
        }) };
}
/** Finished: only what was ticked is kept. */
function finish(w, now, feel) {
    const { past, ...kept } = w;
    return { ...kept, clock: elapsed(w, now), runningSince: null, endedAt: past ? w.startedAt + w.clock * 1000 : now, rest: null, feel,
        exercises: w.exercises.map((e) => ({ ...e, sets: e.sets.filter(exports.isDone) })).filter((e) => e.sets.length) };
}
/** "Plank set 3 and 3 sets of single-leg glute bridge": the open sets, in the finish question's words. */
function openSetWords(w) {
    const parts = [];
    let n = 0;
    for (const e of w.exercises) {
        const open = e.sets.map((s, i) => ((0, exports.isDone)(s) ? null : i + 1)).filter((i) => i != null);
        n += open.length;
        if (open.length === 1)
            parts.push(`${e.name} set ${open[0]}`);
        else if (open.length)
            parts.push(`${open.length} sets of ${e.name.charAt(0).toLowerCase()}${e.name.slice(1)}`);
    }
    if (parts.length > 3)
        return { count: n, words: `They’re in ${parts.length} exercises` };
    const words = parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0] ?? '';
    return { count: n, words: words.charAt(0).toUpperCase() + words.slice(1) };
}
// -- words ----------------------------------------------------------------------------------------------------------
/** "10", "0:45": a set's count as a column shows it. */
const amountText = (m, amount) => (m.measure === 'time' ? (0, format_1.mmss)(amount) : String(amount));
exports.amountText = amountText;
/** "45 s", "1:30": a hold in a line of words. */
const holdWords = (s) => (s < 60 ? `${s} s` : (0, format_1.mmss)(s));
/** "20 kg", "2 × 16 kg", or null for bodyweight and a weight not known. */
function loadText(m, kg, unit) {
    if (kg == null || m.load === 'body')
        return null;
    return `${m.load === 'each' ? '2 × ' : ''}${(0, weight_1.weightText)(kg, unit)} ${unit}`;
}
/** "3 × 10", "3 × 8 each side", "3 × 45 s"; `short` drops "side". */
function schemeText(m, sets, amount, short = false) {
    return `${sets} × ${m.measure === 'time' ? holdWords(amount) : amount}${m.perSide ? (short ? ' each' : ' each side') : ''}`;
}
/** The same for a planned exercise: "3 × 6–10" where its sets differ. */
function planScheme(e, short = false) {
    const words = schemeText(e, e.sets, e.amount, short);
    if (!e.amounts)
        return words;
    const low = Math.min(...e.amounts), high = Math.max(...e.amounts);
    return words.replace(`× ${e.measure === 'time' ? holdWords(e.amount) : e.amount}`, `× ${e.measure === 'time' ? `${holdWords(low)}–${holdWords(high)}` : `${low}–${high}`}`);
}
/** A set as the Previous column has it: "20 × 10", "12", "0:45". */
function previousText(m, s, unit) {
    if (!s)
        return '—';
    const n = (0, exports.amountText)(m, s.amount);
    return m.load === 'body' || s.kg == null ? n : `${(0, weight_1.weightText)(s.kg, unit)} × ${n}`;
}
/** A logged set in full: "22.5 kg × 10", "2 × 10 kg × 8 each side", "15", "0:45". */
function setText(m, s, unit) {
    const load = loadText(m, s.kg, unit);
    return `${load ? `${load} × ` : ''}${(0, exports.amountText)(m, s.amount)}${m.perSide ? ' each side' : ''}`;
}
/**
 * What was done of an exercise, in as few lines as say it: "3 × 8 each side · 2 × 12 kg" when every set was the same,
 * else a line a set ("20 kg × 10", "6 reps").
 */
function doneLines(e, unit) {
    const [first, ...rest] = e.sets;
    if (first && rest.every((s) => s.kg === first.kg && s.amount === first.amount))
        return [[schemeText(e, e.sets.length, first.amount), loadText(e, first.kg, unit)].filter(Boolean).join(' · ')];
    return e.sets.map((s) => (loadText(e, s.kg, unit) || e.measure === 'time' ? setText(e, s, unit) : `${s.amount} reps${e.perSide ? ' each side' : ''}`));
}
/** The columns over a set's weight and count. */
function columnHeads(m, unit) {
    return {
        weight: m.load === 'body' ? '' : m.load === 'each' ? `${unit.toUpperCase()} each` : unit.toUpperCase(),
        amount: m.measure === 'time' ? (m.perSide ? 'Time/side' : 'Time') : m.perSide ? 'Reps/side' : 'Reps',
    };
}
/** The line under an exercise's name: "3 × 10 · 20 kg", "Rest 90 s", "2 of 3 done". */
function metaParts(w, e, unit) {
    const first = e.sets.find((s) => !(0, exports.isDone)(s)) ?? e.sets[0];
    const load = first ? loadText(e, first.kg, unit) : null;
    return [
        [first ? schemeText(e, e.sets.length, first.amount) : null, load].filter(Boolean).join(' · '),
        `Rest ${(0, exports.restWords)((0, exports.restFor)(w, e))}`,
        `${e.sets.filter(exports.isDone).length} of ${e.sets.length} done`,
    ];
}
/** "90 s", "2 min", "Off". */
const restWords = (s) => (s <= 0 ? 'Off' : s > 90 && s % 60 === 0 ? `${s / 60} min` : `${s} s`);
exports.restWords = restWords;
const minutesOf = (w) => Math.max(1, Math.round(w.clock / 60));
exports.minutesOf = minutesOf;
/** "Mon 21 Dec · 34 min · 15 sets". */
const savedLine = (w) => `${(0, format_1.dayDate)(w.date)} · ${(0, exports.minutesOf)(w)} min · ${(0, exports.setsWords)((0, exports.doneCount)(w))}`;
exports.savedLine = savedLine;
const setsWords = (n) => `${n} ${n === 1 ? 'set' : 'sets'}`;
exports.setsWords = setsWords;
const exercisesWords = (n) => `${n} ${n === 1 ? 'exercise' : 'exercises'}`;
exports.exercisesWords = exercisesWords;
exports.FEEL_WORDS = { easy: 'Easy', right: 'About right', hard: 'Hard' };
},

// -- mobile/src/features/strength/planned.ts
"features/strength/planned"(exports) {
exports.readAmount = readAmount;
exports.exercisesOf = exercisesOf;
exports.plannedFrom = plannedFrom;
exports.aboutMinutes = aboutMinutes;
const catalogue_1 = use("features/strength/catalogue");
const model_1 = use("features/strength/model");
const staples_1 = use("features/strength/staples");
/** "10 reps", "45 s", "1:30", "2 min" as a count; null for a step with neither (until lap). */
function readAmount(text) {
    let m = /^(\d+)\s*reps?\b/i.exec(text);
    if (m)
        return { timed: false, amount: Number(m[1]) };
    m = /^(\d+)\s*s\b/i.exec(text);
    if (m)
        return { timed: true, amount: Number(m[1]) };
    m = /^(\d+):(\d{2})$/.exec(text.trim());
    if (m)
        return { timed: true, amount: Number(m[1]) * 60 + Number(m[2]) };
    m = /^(\d+)\s*min\b/i.exec(text);
    return m ? { timed: true, amount: Number(m[1]) * 60 } : null;
}
/** Where the plan doesn't say what an exercise is done with, it is done the way it was last time: a choice made once stays. */
function asLastTime(m, saved) {
    const name = (0, staples_1.foldName)(m.name);
    const last = saved.flatMap((w) => w.exercises).find((e) => (0, staples_1.foldName)(e.name) === name && e.measure === m.measure);
    return last ? { ...m, equipment: last.equipment, load: last.load } : m;
}
function setOf(step, rest, saved) {
    const count = readAmount(step.name);
    const [label, ...notes] = step.detail.split(' · ');
    if (!count || !label?.trim())
        return null;
    const note = notes.join(' · ').trim();
    // The server's note is the weight's kind alone ("Dumbbell") when Garmin's name leaves it out: that is the equipment, not a note.
    const kit = /^(dumbbell|barbell|kettlebell)$/i.test(note) ? note : null;
    const pause = rest ? readAmount(rest.name) : null;
    const read = (0, staples_1.movementFor)(label, { timed: count.timed, kit });
    return { ...(kit || (0, staples_1.saysEquipment)(label) ? read : asLastTime(!read.equipment && (0, catalogue_1.onlyBody)(read.name) ? { ...read, equipment: 'bodyweight', load: 'body' } : read, saved)), sets: 1, amount: count.amount, kg: null, rest: pause?.timed ? pause.amount : null, note: kit ? null : note || null };
}
const same = (a, b) => (0, model_1.movementKey)(a) === (0, model_1.movementKey)(b) && a.measure === b.measure && a.note === b.note;
/** How many sets from `i` make one round, when the sets after them do the same again; 0 when nothing repeats. */
function roundAt(sets, i) {
    for (let n = 1; i + 2 * n <= sets.length; n += 1)
        if (sets.slice(i, i + n).every((s, k) => same(s, sets[i + n + k])))
            return n;
    return 0;
}
/**
 * Sets in the order they are done, as exercises. The same one again is one more set of it, and exercises taken in turn
 * (A, B, A, B, A, B) are a superset of A and B. Garmin holds a workout either way: as a repeat, or with each round written out.
 */
function fromSets(sets) {
    const out = [];
    for (let i = 0, n = 0; i < sets.length;) {
        const round = roundAt(sets, i) || 1;
        const again = (at) => sets.slice(at, at + round).findIndex((s, k) => !same(s, sets[i + k]));
        let end = i + round;
        while (end + round <= sets.length && again(end) < 0)
            end += round;
        // The last round can stop part way, unless what is left starts a superset of its own.
        if (end > i + round && !roundAt(sets, end)) {
            const part = again(end);
            end = part < 0 ? sets.length : end + part;
        }
        const found = [];
        for (const s of sets.slice(i, end)) {
            const its = found.find((f) => same(f[0], s));
            if (its)
                its.push(s);
            else
                found.push([s]);
        }
        if (found.length > 1)
            n += 1;
        found.forEach((its, k) => {
            const amounts = its.map((s) => s.amount), rest = its.find((s) => s.rest != null)?.rest ?? null;
            out.push({ ...its[0], sets: its.length, ...(amounts.some((a) => a !== amounts[0]) ? { amounts } : null),
                // Straight on to the next one, where the plan has no rest between them.
                rest: rest ?? (k < found.length - 1 ? 0 : null), ...(found.length > 1 ? { superset: `s${n}` } : null) });
        });
        i = end;
    }
    return out;
}
/** A planned strength session's exercises, in order; empty when the server sent none that can be read. */
function exercisesOf(steps, saved = []) {
    const sets = [];
    for (const item of steps) {
        const rows = item.kind === 'repeat' ? item.steps : [item];
        const once = rows.flatMap((row, i) => {
            if (row.kind === 'rest' || row.kind === 'recovery')
                return [];
            const after = rows[i + 1];
            return setOf(row, after && (after.kind === 'rest' || after.kind === 'recovery') ? after : undefined, saved) ?? [];
        });
        for (let n = item.kind === 'repeat' ? item.times : 1; n > 0; n -= 1)
            sets.push(...once);
    }
    return fromSets(sets);
}
function plannedFrom(s, saved = []) {
    if (s.type !== 'strength')
        return null;
    return { title: s.title, sessionId: s.id, exercises: exercisesOf(s.detail?.steps ?? [], saved) };
}
/** About how long it takes: the time it took last, else 40 s a set and its rest, to the nearest 5 minutes. */
function aboutMinutes(p, defaultRest, last) {
    if (last)
        return (0, model_1.minutesOf)(last);
    const secs = p.exercises.reduce((n, e) => n + e.sets * ((e.measure === 'time' ? e.amount : 40) * (e.perSide ? 1.5 : 1) + (e.rest ?? defaultRest)), 0);
    return Math.max(5, Math.round(secs / 300) * 5);
}
},

// -- mobile/src/features/strength/staples.ts
"features/strength/staples"(exports) {
exports.kitWords = exports.kitOf = exports.KITS = exports.isStaple = exports.saysEquipment = exports.matchesWords = exports.queryWords = exports.foldName = exports.plannedStaple = exports.SHOWN_STAPLES = exports.STAPLES = void 0;
exports.matches = matches;
exports.movementFor = movementFor;
// The exercises offered before a runner has any of their own: what runners do most, with what each is done with. Names are
// Garmin's or read as Garmin's by the server's matcher (garmin_mcp/exercise_names.py), so a log can go to Garmin later
// without renaming. The rest of Garmin's list is found by searching (catalogue.ts), and a name in neither can be typed.
const model_1 = use("features/strength/model");
const s = (name, equipment, load, group, amount, o = {}) => ({ name, equipment, load, group, amount, measure: 'reps', perSide: false, sets: 3, rest: null, ...o });
const side = { perSide: true };
const hold = { measure: 'time', rest: 60 };
exports.STAPLES = [
    s('Back squat', 'barbell', 'weight', 'Legs', 8),
    s('Split squat', 'dumbbells', 'each', 'Legs, single leg', 8, side),
    s('Reverse lunge', 'dumbbells', 'each', 'Legs, single leg', 8, side),
    s('Standing calf raise', 'bodyweight', 'body', 'Lower leg', 15),
    s('Deadlift', 'barbell', 'weight', 'Back of legs', 6),
    s('Romanian deadlift', 'dumbbells', 'each', 'Back of legs', 8),
    s('Glute bridge', 'bodyweight', 'body', 'Hips', 12),
    s('Plank', 'bodyweight', 'body', 'Core, timed', 45, hold),
    s('Goblet squat', 'dumbbell', 'weight', 'Legs', 10),
    s('Step-up', 'dumbbells', 'each', 'Legs, single leg', 8, side),
    s('Single-leg glute bridge', 'bodyweight', 'body', 'Hips, single leg', 12, side),
    s('Side plank', 'bodyweight', 'body', 'Core, timed', 30, { ...hold, ...side }),
    s('Bulgarian split squat', 'dumbbells', 'each', 'Legs, single leg', 8, side),
    s('Hip thrust', 'barbell', 'weight', 'Hips', 8),
    s('Seated calf raise', 'dumbbell', 'weight', 'Lower leg', 12),
    s('Single-leg calf raise', 'bodyweight', 'body', 'Lower leg, single leg', 12, side),
    s('Kettlebell swing', 'kettlebell', 'weight', 'Back of legs', 12),
    s('Dead bug', 'bodyweight', 'body', 'Core', 10, side),
    s('Bird dog', 'bodyweight', 'body', 'Core', 10, side),
    s('Push-up', 'bodyweight', 'body', 'Upper body', 10),
    s('Bent-over row', 'dumbbells', 'each', 'Upper body', 10),
    s('Overhead press', 'dumbbells', 'each', 'Upper body', 8),
];
/** The ones shown before a search; the rest are found by typing. */
exports.SHOWN_STAPLES = 8;
const plannedStaple = (x) => {
    const { group: _group, ...rest } = x;
    return { ...rest, kg: null, note: null };
};
exports.plannedStaple = plannedStaple;
/** Lower case, no accents or punctuation, no plural s: "Step ups" finds "Step-up". */
const fold = (t) => t.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, ' ').trim()
    .split(' ').filter(Boolean).map((w) => (w.length > 2 && w.endsWith('s') && !w.endsWith('ss') ? w.slice(0, -1) : w));
const SHORT = { rdl: ['romanian', 'deadlift'], db: ['dumbbell'], bb: ['barbell'], kb: ['kettlebell'], bw: ['bodyweight'], pushup: ['push', 'up'], stepup: ['step', 'up'] };
const foldName = (t) => fold(t).join(' ');
exports.foldName = foldName;
const queryWords = (q) => fold(q).flatMap((w) => SHORT[w] ?? [w]);
exports.queryWords = queryWords;
const matchesWords = (words, have) => words.every((w) => have.some((h) => h.startsWith(w)));
exports.matchesWords = matchesWords;
/** Whether every word typed begins a word of the exercise's name, equipment or group. */
function matches(query, m) {
    return (0, exports.matchesWords)((0, exports.queryWords)(query), fold([m.name, m.equipment, m.group].filter(Boolean).join(' ')));
}
const EQUIPMENT = [
    [/\b(dumbbells?|db)\b/i, 'dumbbells', 'each'], [/\b(barbell|bb)\b/i, 'barbell', 'weight'], [/\b(kettlebells?|kb)\b/i, 'kettlebell', 'weight'],
    [/\bcable\b/i, 'cable', 'weight'], [/\bsmith[- ]machine\b/i, 'Smith machine', 'weight'], [/\bmachine\b/i, 'machine', 'weight'], [/\b(band|banded)\b(?!-)/i, 'band', 'body'],
    [/\b(body[- ]?weight)\b/i, 'bodyweight', 'body'], [/\bweighted\b/i, 'weighted', 'weight'],
];
/** Whether a name says what it is done with. */
const saysEquipment = (text) => EQUIPMENT.some(([re]) => re.test(text));
exports.saysEquipment = saysEquipment;
const SIDED = /\b(single[- ](leg|arm)|one[- ](leg|arm)|split squat|lunges?|step[- ]?ups?|side plank|bird dog|dead bug|pistol)\b/i;
/** One dumbbell held, not a pair. */
const ONE_HELD = /\b(goblet|single[- ]arm|one[- ]arm|suitcase|seated calf)\b/i;
/**
 * A name on its own (the plan's step, or typed), as an exercise: the staple of that name where there is one, else what its
 * words say. Equipment named at the front moves to the brackets ("Dumbbell step-up" is Step-up, dumbbells). With nothing
 * to go on it takes a weight: a column left blank is better than one that isn't there.
 */
function movementFor(raw, hint = {}) {
    const text = raw.trim().replace(/\s+/g, ' ');
    const kit = EQUIPMENT.find(([re]) => re.test(text)) ?? EQUIPMENT.find(([re]) => !!hint.kit && re.test(hint.kit));
    let name = kit ? text.replace(kit[0], ' ').replace(/\s+/g, ' ').trim().replace(/ (with|on|and|with a)$/i, '') : text;
    // "Kettlebell swing" is the movement's own name; with only the equipment there is no name left.
    if (!name || /^swings?$/i.test(name))
        name = text;
    name = name.charAt(0).toUpperCase() + name.slice(1);
    const words = fold(name).join(' ');
    const same = exports.STAPLES.filter((x) => fold(x.name).join(' ') === words);
    const known = same.find((x) => !kit || (x.equipment ?? '').startsWith(kit[1].replace(/s$/, ''))) ?? (kit ? undefined : same[0]);
    const timed = hint.timed ?? known?.measure === 'time';
    if (known)
        return { name: known.name, equipment: known.equipment, load: known.load, measure: timed ? 'time' : 'reps', perSide: known.perSide };
    const one = !!kit && kit[1] === 'dumbbells' && ONE_HELD.test(name);
    return {
        name, equipment: kit ? (one ? 'dumbbell' : kit[1]) : same[0] ? null : timed ? 'bodyweight' : null,
        load: kit ? (one ? 'weight' : kit[2]) : timed ? 'body' : 'weight', measure: timed ? 'time' : 'reps', perSide: SIDED.test(name),
    };
}
const isStaple = (m) => exports.STAPLES.some((x) => (0, model_1.movementKey)(x) === (0, model_1.movementKey)(m));
exports.isStaple = isStaple;
/** The choices of an exercise's Equipment: bodyweight first, as it is the one most often changed from or to. */
exports.KITS = [
    { id: 'body', label: 'Bodyweight', equipment: 'bodyweight', load: 'body' },
    { id: 'dumbbell', label: 'One dumbbell', equipment: 'dumbbell', load: 'weight' },
    { id: 'dumbbells', label: 'Two dumbbells', equipment: 'dumbbells', load: 'each' },
    { id: 'barbell', label: 'Barbell', equipment: 'barbell', load: 'weight' },
    { id: 'kettlebell', label: 'Kettlebell', equipment: 'kettlebell', load: 'weight' },
    { id: 'vest', label: 'Weighted vest', equipment: 'weighted vest', load: 'weight' },
    { id: 'machine', label: 'Machine', equipment: 'machine', load: 'weight' },
    { id: 'cable', label: 'Cable', equipment: 'cable', load: 'weight' },
    { id: 'other', label: 'Other weight', equipment: 'weighted', load: 'weight' },
];
const kitOf = (m) => exports.KITS.find((k) => k.equipment === m.equipment && k.load === m.load) ?? null;
exports.kitOf = kitOf;
/** The Equipment row's value: "Bodyweight", "Two dumbbells", or the exercise's own word ("Band"). */
const kitWords = (m) => (0, exports.kitOf)(m)?.label ?? (m.equipment ? m.equipment.charAt(0).toUpperCase() + m.equipment.slice(1) : m.load === 'body' ? 'Bodyweight' : 'Weight');
exports.kitWords = kitWords;
},

// -- mobile/src/features/strength/sync.ts
"features/strength/sync"(exports) {
exports.isPending = exports.pendingCount = exports.markChanged = exports.newSync = exports.SEND_MAX = exports.SYNC_PATH = void 0;
exports.adopt = adopt;
exports.requestFor = requestFor;
exports.applyReply = applyReply;
exports.SYNC_PATH = '/app/api/strength/sync';
/** As many as the server takes in one call. */
exports.SEND_MAX = 50;
const newSync = (owner = null) => ({ owner, rev: 0, pending: {}, known: {} });
exports.newSync = newSync;
const without = (of, id) => { const { [id]: _gone, ...rest } = of; return rest; };
/** A workout saved, edited or deleted here. Always later than the server's own time for it, however slow this clock is. */
const markChanged = (s, id, now) => ({ ...s, pending: { ...s.pending, [id]: Math.max(now, (s.known[id] ?? 0) + 1) } });
exports.markChanged = markChanged;
/** Saved workouts the state has never heard of (saved before there was a sync, or its last write was lost): they are to be sent. */
function adopt(s, saved) {
    const lost = saved.filter((w) => s.known[w.id] == null && s.pending[w.id] == null);
    return lost.length ? { ...s, pending: { ...s.pending, ...Object.fromEntries(lost.map((w) => [w.id, w.endedAt ?? w.startedAt])) } } : s;
}
const pendingCount = (s) => Object.keys(s.pending).length;
exports.pendingCount = pendingCount;
const isPending = (s, id) => s.pending[id] != null;
exports.isPending = isPending;
function requestFor(s, saved) {
    const have = new Map(saved.map((w) => [w.id, w]));
    return { since: s.rev, owner: s.owner,
        changes: Object.entries(s.pending).slice(0, exports.SEND_MAX).map(([id, at]) => ({ id, at, workout: have.get(id) ?? null })) };
}
/** The answer, on what is here now, which may have changed since the question was sent. */
function applyReply(s, saved, sent, reply) {
    // Signed out by an expired session and in again as someone else: theirs is fetched, and the other runner's goes.
    if (reply.other)
        return { state: (0, exports.newSync)(reply.owner), put: [], drop: saved.map((w) => w.id), again: true };
    let pending = s.pending, known = s.known;
    // Taken, unless it was changed again while the question was on its way.
    for (const c of sent.changes)
        if (pending[c.id] === c.at) {
            pending = without(pending, c.id);
            known = c.workout ? { ...known, [c.id]: Math.max(c.at, known[c.id] ?? 0) } : without(known, c.id);
        }
    const put = [], drop = [];
    for (const id of reply.deleted ?? []) {
        // A deleted workout stays deleted, whatever was changed here since.
        pending = without(pending, id);
        known = without(known, id);
        if (saved.some((w) => w.id === id))
            drop.push(id);
    }
    for (const { id, at, workout } of reply.workouts ?? []) {
        known = { ...known, [id]: at };
        if (pending[id] == null) {
            put.push(workout);
            continue;
        }
        pending = { ...pending, [id]: Math.max(pending[id], at + 1) };
    }
    const state = { owner: reply.owner, rev: reply.rev ?? s.rev, pending, known };
    return { state, put, drop, again: !!reply.more || Object.keys(pending).length > 0 };
}
},

// -- mobile/src/features/strength/watch.ts
"features/strength/watch"(exports) {
exports.ADDING_NOTE = exports.fromPlan = exports.watchFigures = exports.loggedDuring = exports.recordingFor = exports.strengthOf = void 0;
exports.workoutOf = workoutOf;
exports.addingTo = addingTo;
const catalogue_1 = use("features/strength/catalogue");
const history_1 = use("features/strength/history");
const planned_1 = use("features/strength/planned");
const model_1 = use("features/strength/model");
const staples_1 = use("features/strength/staples");
/** The run endpoint's answer when it is a strength session, which has a page of its own; null for a run. */
const strengthOf = (detail) => (detail?.strength ? detail : null);
exports.strengthOf = strengthOf;
/** A watch and the app are started and stopped a few minutes apart. */
const APART_MS = 5 * 60 * 1000;
/** How long a workout and a recording ran together, in ms, that few minutes allowed for; 0 or less when they didn't. */
function together(w, a) {
    if (a.started_at == null || w.endedAt == null)
        return 0;
    return Math.min(w.endedAt, a.started_at + (a.seconds ?? 0) * 1000) - Math.max(w.startedAt, a.started_at) + APART_MS;
}
function most(list, by) {
    return list.reduce((best, x) => (by(x) > Math.max(0, best ? by(best) : 0) ? x : best), null);
}
/** The recording a saved workout was done beside. */
const recordingFor = (w, day) => most(day, (a) => together(w, a));
exports.recordingFor = recordingFor;
/** The saved workout that is a recording's: done at the same time, or for the same session of the plan. */
const loggedDuring = (a, saved) => most(saved, (w) => together(w, a)) ?? saved.find((w) => !!a.plan && w.sessionId === a.plan.session_id) ?? null;
exports.loggedDuring = loggedDuring;
/** Heart rate and calories, those there are. */
const watchFigures = (a) => [
    { label: 'Avg heart rate', value: a.hr }, { label: 'Max heart rate', value: a.max_hr }, { label: 'Calories', value: a.calories },
].flatMap((x) => (x.value == null ? [] : [{ label: x.label, value: String(x.value) }]));
exports.watchFigures = watchFigures;
/** The watch's sets as exercises to draw: one whose sets are partly counted and partly timed is two. */
function lifted(a) {
    const end = (a.started_at ?? 0) + (a.seconds ?? 0) * 1000;
    return a.exercises.flatMap((x, i) => [false, true].flatMap((timed) => {
        const sets = x.sets.filter((s) => (timed ? !s.reps && !!s.seconds : !!s.reps));
        if (!sets.length)
            return [];
        const m = (0, staples_1.movementFor)(x.exercise, { timed }), heavy = sets.some((s) => s.kg != null);
        const id = `w${i}${timed ? 't' : ''}`;
        return [{
                ...m, ...(heavy && m.load === 'body' ? { load: 'weight', equipment: null } : !heavy && !m.equipment && (0, catalogue_1.onlyBody)(m.name) ? { load: 'body', equipment: 'bodyweight' } : null),
                id, rest: null, note: null, sets: sets.map((s, n) => ({ id: `${id}s${n}`, kg: s.kg ?? null, amount: (timed ? s.seconds : s.reps), doneAt: end })),
            }];
    }));
}
/** The middle of a day where the runner is, for a recording that doesn't say when it began. */
const noon = (date) => { const [y, m, d] = date.split('-').map(Number); return new Date(y, m - 1, d, 12).getTime(); };
/** The recording as a finished workout, so it is drawn on the same page as one logged here. It is never saved as it is. */
function workoutOf(a, today) {
    const w = a.strength, start = w.started_at ?? noon(a.date ?? today);
    return { id: `watch-${a.activity_id}`, title: a.name, date: a.date ?? today, startedAt: start, endedAt: start + (w.seconds ?? 0) * 1000, clock: w.seconds ?? 0,
        runningSince: null, sessionId: w.plan?.session_id ?? null, defaultRest: 0, rest: null, exercises: lifted(w), feel: null };
}
const planOf = (a, saved) => (0, planned_1.exercisesOf)(a.strength.plan?.steps ?? [], saved);
const countOf = (list) => list.reduce((n, e) => n + e.sets, 0);
/** Whether the plan has more of it than the watch did: a session followed on the plan and not lapped set by set. */
const fromPlan = (a, saved) => countOf(planOf(a, saved)) > a.strength.exercises.reduce((n, e) => n + e.sets.length, 0);
exports.fromPlan = fromPlan;
/**
 * The workout to add its sets to, already as long as the watch says it took. It holds the plan's exercises, else the ones
 * the watch recorded, ticked so that what is left is to correct them; a set with a weight nobody has given stays open, and
 * ticking it asks for one.
 */
function addingTo(a, saved, opts) {
    const done = workoutOf(a, opts.today), plan = (0, exports.fromPlan)(a, saved);
    const p = { title: done.title, sessionId: done.sessionId, exercises: plan ? planOf(a, saved) : [] };
    const w = (0, model_1.startWorkout)(p, { now: done.startedAt, date: done.date, defaultRest: opts.defaultRest, last: (m) => (0, history_1.lastOf)(saved, m) });
    const exercises = plan ? w.exercises.map((e) => ({ ...e, sets: e.sets.map((s) => (e.load !== 'body' && s.kg == null ? s : { ...s, doneAt: done.endedAt })) }))
        : done.exercises.map((e) => ({ ...e, id: `${w.id}-${e.id}`, sets: e.sets.map((s) => ({ ...s, id: `${w.id}-${s.id}` })) }));
    return { ...w, exercises, clock: done.clock, runningSince: null, past: true };
}
/** What the page to add them on says first, over the sets it starts with. */
exports.ADDING_NOTE = 'Change or untick anything you did differently, then finish.';
},

// -- mobile/src/features/strength/weight.ts
"features/strength/weight"(exports) {
exports.DEFAULT_STEP = exports.WEIGHT_STEPS = exports.weightText = exports.weightUnitFor = exports.LB_PER_KG = void 0;
exports.fromKg = fromKg;
exports.toKg = toKg;
exports.LB_PER_KG = 2.2046226218;
const weightUnitFor = (unit) => (unit === 'mi' ? 'lb' : 'kg');
exports.weightUnitFor = weightUnitFor;
/** kg as a number in the unit. Pounds go to the nearest half, so 45 lb typed is 45 lb read back; kg to a hundredth (1.25 kg plates). */
function fromKg(kg, unit) {
    return unit === 'lb' ? Math.round(kg * exports.LB_PER_KG * 2) / 2 : Math.round(kg * 100) / 100;
}
function toKg(value, unit) {
    return unit === 'lb' ? Math.round((value / exports.LB_PER_KG) * 10000) / 10000 : value;
}
/** "22.5", "45": the figure alone. */
const weightText = (kg, unit) => String(fromKg(kg, unit));
exports.weightText = weightText;
/** The steps the − and + keys can take, and the one they take until the runner says. */
exports.WEIGHT_STEPS = { kg: [1, 1.25, 2.5, 5], lb: [2.5, 5, 10] };
exports.DEFAULT_STEP = { kg: 2.5, lb: 5 };
},

// -- mobile/src/features/strength/words.ts
"features/strength/words"(exports) {
exports.sessionLastDone = exports.lastRun = exports.workoutFigures = exports.startClock = exports.secondsWords = exports.setName = exports.RESTS = void 0;
exports.aboutLine = aboutLine;
exports.plannedNote = plannedNote;
exports.gridFor = gridFor;
// The logger's lines of words that need more than one workout, and the few figures round them: the same in both apps.
const format_1 = use("domain/format");
const history_1 = use("features/strength/history");
const model_1 = use("features/strength/model");
const planned_1 = use("features/strength/planned");
exports.RESTS = [0, 30, 60, 90, 120, 180];
/** A set's name for a screen reader: "Goblet squat, set 2". */
const setName = (e, i) => `${e.name}, set ${i + 1}`;
exports.setName = setName;
const secondsWords = (s) => (s < 60 ? `${s} ${s === 1 ? 'second' : 'seconds'}` : `${Math.floor(s / 60)} min${s % 60 ? ` ${s % 60} s` : ''}`);
exports.secondsWords = secondsWords;
/** "06:50": when it was started, on this device's clock. */
const startClock = (ms) => { const d = new Date(ms); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
exports.startClock = startClock;
const workoutFigures = (w, seconds) => [
    { label: 'Time', value: (0, format_1.mmss)(seconds) }, { label: 'Sets', value: String((0, model_1.doneCount)(w)) },
    { label: 'Exercises', value: String(w.exercises.filter((e) => e.sets.some((s) => s.doneAt != null)).length) },
];
exports.workoutFigures = workoutFigures;
/** The last saved workout of the same plan session's name: "last done Mon 21 Dec", and how long it took. */
const lastRun = (saved, title) => saved.find((w) => w.title === title && w.exercises.length) ?? null;
exports.lastRun = lastRun;
/** "About 35 min · 5 exercises", "About 35 min · 8 exercises, 4 supersets". */
function aboutLine(p, saved, defaultRest) {
    if (!p.exercises.length)
        return 'Strength';
    const pairs = (0, model_1.inGroups)(p.exercises).filter((g) => g.length > 1).length;
    return `About ${(0, planned_1.aboutMinutes)(p, defaultRest, (0, exports.lastRun)(saved, p.title))} min · ${(0, model_1.exercisesWords)(p.exercises.length)}${pairs ? `, ${pairs} ${pairs === 1 ? 'superset' : 'supersets'}` : ''}`;
}
/** "Weights come from last time. Rest 90 s between sets, 60 s for the plank." */
function plannedNote(p, saved, defaultRest) {
    const loaded = p.exercises.filter((e) => e.load !== 'body');
    const known = loaded.filter((e) => e.kg != null || (0, history_1.lastOf)(saved, e));
    const weights = !loaded.length ? null : known.length === loaded.length ? 'Weights come from last time.' : known.length ? 'Weights come from last time, where you’ve logged one.' : 'Add your weights as you go. They’re here next time.';
    const rests = new Map();
    // In a superset, the rest that counts is the one after its last exercise.
    for (const e of (0, model_1.inGroups)(p.exercises).map((g) => g[g.length - 1])) {
        const s = e.rest ?? defaultRest;
        rests.set(s, [...(rests.get(s) ?? []), e]);
    }
    const [main, ...others] = [...rests].sort((a, b) => b[1].length - a[1].length);
    const lower = (t) => `${t.charAt(0).toLowerCase()}${t.slice(1)}`;
    const odd = others.length === 1 && others[0][1].length === 1 ? `, ${(0, model_1.restWords)(others[0][0])} for the ${lower(others[0][1][0].name)}` : others.length ? ', unless an exercise says otherwise' : '';
    return [weights, main ? `Rest ${(0, model_1.restWords)(main[0])} between sets${odd}.` : null].filter(Boolean).join(' ');
}
const sessionLastDone = (saved, title) => { const w = (0, exports.lastRun)(saved, title); return w ? `last done ${(0, format_1.dayDate)(w.date)}` : null; };
exports.sessionLastDone = sessionLastDone;
/** Three gridlines round the values: equal steps, whole or half figures. */
function gridFor(values) {
    const min = Math.min(...values), max = Math.max(...values);
    const step = [0.5, 1, 2.5, 5, 10, 20, 25, 50, 100].find((s) => Math.floor(min / s) * s + 2 * s >= max) ?? Math.ceil((max - min) / 2);
    const low = Math.max(0, Math.floor(min / step) * step);
    return [low, low + step, low + 2 * step];
}
},
};

export const aboutLine = use("features/strength/words").aboutLine;
export const aboutMinutes = use("features/strength/planned").aboutMinutes;
export const addDays = use("domain/format").addDays;
export const addExercise = use("features/strength/model").addExercise;
export const ADDING_NOTE = use("features/strength/watch").ADDING_NOTE;
export const addingTo = use("features/strength/watch").addingTo;
export const addSet = use("features/strength/model").addSet;
export const adopt = use("features/strength/sync").adopt;
export const allSets = use("features/strength/model").allSets;
export const amountText = use("features/strength/model").amountText;
export const applyReply = use("features/strength/sync").applyReply;
export const AWAY_PAUSE_MS = use("features/strength/model").AWAY_PAUSE_MS;
export const bestLine = use("features/strength/history").bestLine;
export const CATALOGUE_SHOWN = use("features/strength/catalogue").CATALOGUE_SHOWN;
export const catalogueSize = use("features/strength/catalogue").catalogueSize;
export const columnHeads = use("features/strength/model").columnHeads;
export const currentSet = use("features/strength/model").currentSet;
export const dayDate = use("domain/format").dayDate;
export const DAYS = use("domain/format").DAYS;
export const DEFAULT_REST = use("features/strength/model").DEFAULT_REST;
export const DEFAULT_STEP = use("features/strength/weight").DEFAULT_STEP;
export const digitsToSeconds = use("features/strength/entry").digitsToSeconds;
export const doneCount = use("features/strength/model").doneCount;
export const doneLines = use("features/strength/model").doneLines;
export const dropIndex = use("features/strength/model").dropIndex;
export const editSet = use("features/strength/model").editSet;
export const elapsed = use("features/strength/model").elapsed;
export const endRest = use("features/strength/model").endRest;
export const entryChange = use("features/strength/entry").entryChange;
export const entryStep = use("features/strength/entry").entryStep;
export const entrySuffix = use("features/strength/entry").entrySuffix;
export const entryText = use("features/strength/entry").entryText;
export const exerciseFrom = use("features/strength/model").exerciseFrom;
export const exercisesDone = use("features/strength/history").exercisesDone;
export const exercisesOf = use("features/strength/planned").exercisesOf;
export const exercisesWords = use("features/strength/model").exercisesWords;
export const FEEL_WORDS = use("features/strength/model").FEEL_WORDS;
export const finish = use("features/strength/model").finish;
export const finishTime = use("domain/format").finishTime;
export const foldName = use("features/strength/staples").foldName;
export const fromKg = use("features/strength/weight").fromKg;
export const fromPlan = use("features/strength/watch").fromPlan;
export const gridFor = use("features/strength/words").gridFor;
export const historyOf = use("features/strength/history").historyOf;
export const inGroups = use("features/strength/model").inGroups;
export const isAmong = use("features/strength/catalogue").isAmong;
export const isDone = use("features/strength/model").isDone;
export const isPending = use("features/strength/sync").isPending;
export const isStaple = use("features/strength/staples").isStaple;
export const kitOf = use("features/strength/staples").kitOf;
export const KITS = use("features/strength/staples").KITS;
export const kitWords = use("features/strength/staples").kitWords;
export const lastLine = use("features/strength/history").lastLine;
export const lastOf = use("features/strength/history").lastOf;
export const lastRun = use("features/strength/words").lastRun;
export const LB_PER_KG = use("features/strength/weight").LB_PER_KG;
export const loadText = use("features/strength/model").loadText;
export const loggedDuring = use("features/strength/watch").loggedDuring;
export const loggedFor = use("features/strength/logged").loggedFor;
export const loggedLine = use("features/strength/logged").loggedLine;
export const longDate = use("domain/format").longDate;
export const markChanged = use("features/strength/sync").markChanged;
export const matches = use("features/strength/staples").matches;
export const matchesWords = use("features/strength/staples").matchesWords;
export const metaParts = use("features/strength/model").metaParts;
export const minutesOf = use("features/strength/model").minutesOf;
export const mmss = use("domain/format").mmss;
export const moveExercise = use("features/strength/model").moveExercise;
export const movementFor = use("features/strength/staples").movementFor;
export const movementKey = use("features/strength/model").movementKey;
export const NEW_TITLE = use("features/strength/model").NEW_TITLE;
export const newId = use("features/strength/model").newId;
export const newSync = use("features/strength/sync").newSync;
export const nudgeEntry = use("features/strength/entry").nudgeEntry;
export const nudgeRest = use("features/strength/model").nudgeRest;
export const onlyBody = use("features/strength/catalogue").onlyBody;
export const openSetWords = use("features/strength/model").openSetWords;
export const parseDate = use("domain/format").parseDate;
export const pause = use("features/strength/model").pause;
export const pendingCount = use("features/strength/sync").pendingCount;
export const placeExercise = use("features/strength/model").placeExercise;
export const plannedFrom = use("features/strength/planned").plannedFrom;
export const plannedListed = use("features/strength/catalogue").plannedListed;
export const plannedNote = use("features/strength/words").plannedNote;
export const plannedStaple = use("features/strength/staples").plannedStaple;
export const planScheme = use("features/strength/model").planScheme;
export const pressKey = use("features/strength/entry").pressKey;
export const previousText = use("features/strength/model").previousText;
export const queryWords = use("features/strength/staples").queryWords;
export const readAmount = use("features/strength/planned").readAmount;
export const readNumber = use("features/strength/entry").readNumber;
export const readTime = use("features/strength/entry").readTime;
export const recordingFor = use("features/strength/watch").recordingFor;
export const removeExercise = use("features/strength/model").removeExercise;
export const removeSet = use("features/strength/model").removeSet;
export const rename = use("features/strength/model").rename;
export const repeatOf = use("features/strength/model").repeatOf;
export const requestFor = use("features/strength/sync").requestFor;
export const REST_STEP = use("features/strength/model").REST_STEP;
export const restFor = use("features/strength/model").restFor;
export const restLeft = use("features/strength/model").restLeft;
export const RESTS = use("features/strength/words").RESTS;
export const restWords = use("features/strength/model").restWords;
export const roundHalfUp = use("domain/format").roundHalfUp;
export const run = use("features/strength/model").run;
export const savedLine = use("features/strength/model").savedLine;
export const saysEquipment = use("features/strength/staples").saysEquipment;
export const schemeText = use("features/strength/model").schemeText;
export const searchCatalogue = use("features/strength/catalogue").searchCatalogue;
export const secondsWords = use("features/strength/words").secondsWords;
export const SEND_MAX = use("features/strength/sync").SEND_MAX;
export const sessionLastDone = use("features/strength/words").sessionLastDone;
export const sessionsOf = use("features/strength/history").sessionsOf;
export const setEquipment = use("features/strength/model").setEquipment;
export const setExerciseRest = use("features/strength/model").setExerciseRest;
export const setName = use("features/strength/words").setName;
export const setNote = use("features/strength/model").setNote;
export const setsWords = use("features/strength/model").setsWords;
export const setText = use("features/strength/model").setText;
export const shortDate = use("domain/format").shortDate;
export const SHOWN_STAPLES = use("features/strength/staples").SHOWN_STAPLES;
export const STAPLES = use("features/strength/staples").STAPLES;
export const startClock = use("features/strength/words").startClock;
export const startWorkout = use("features/strength/model").startWorkout;
export const strengthCard = use("features/strength/history").strengthCard;
export const strengthOf = use("features/strength/watch").strengthOf;
export const supersetOf = use("features/strength/model").supersetOf;
export const supersetWords = use("features/strength/model").supersetWords;
export const swapExercise = use("features/strength/model").swapExercise;
export const SYNC_PATH = use("features/strength/sync").SYNC_PATH;
export const tickSet = use("features/strength/model").tickSet;
export const TIME_STEP = use("features/strength/entry").TIME_STEP;
export const toKg = use("features/strength/weight").toKg;
export const topSet = use("features/strength/history").topSet;
export const typeKey = use("features/strength/entry").typeKey;
export const untickSet = use("features/strength/model").untickSet;
export const watchFigures = use("features/strength/watch").watchFigures;
export const weekday = use("domain/format").weekday;
export const WEIGHT_STEPS = use("features/strength/weight").WEIGHT_STEPS;
export const weightText = use("features/strength/weight").weightText;
export const weightUnitFor = use("features/strength/weight").weightUnitFor;
export const withLogged = use("features/strength/logged").withLogged;
export const workoutFigures = use("features/strength/words").workoutFigures;
export const workoutOf = use("features/strength/watch").workoutOf;
