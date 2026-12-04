# Screen reader walkthroughs (VoiceOver and TalkBack)

**Status: every flow below needs a device run.** None of this has been heard on a phone
yet. What's checked in Jest is what the screen reader *should* find:

- `src/focus.test.tsx` walks every screen: reading order (what the screen is before any
  action), a name on everything focusable, no two controls with the same name, the primary
  action reachable, sheets presented as native sheets;
- `src/__matrix__/*.txt` (from `src/matrix/`) is the full list of what each screen offers a
  screen reader, in order, in every theme, text size and Coach state. The lines a tester
  should hear below come from those files.

Run each flow on an iPhone with VoiceOver and an Android phone with TalkBack, at the
default text size and again at the largest size (Settings → Accessibility → Larger Text /
Font size), in dark (the app's only look). Swipe right (next) through each screen from the top unless a
step says otherwise. Use sample data (Expo Go, or `EXPO_PUBLIC_DAASH_FIXTURE=1`; see
`EXPO_GO.md`): the numbers below are the London persona's. The sample is dated from the
phone's own day, so every date, weekday, week number and count of days below is *read from
today's date* and is written here as a placeholder (`<weekday> <day>`, `N`); the race is the
London Marathon on its own Sunday in April. The persona's other numbers (readiness 26,
HRV 49 ms, a 3 × 2 km session) don't move with the day. Write down anything that's said
differently, said twice, skipped, or can't be reached.

How the words are written: *"…"* is what should be said. VoiceOver adds the role ("button",
"heading", "selected"); TalkBack adds "button", "heading", "double-tap to activate". Those
are left out below unless they matter.

## 0. Every screen

- The tab bar: *"Today, tab, 1 of 4"* (Today, Plan, Progress, You; 5 with the Coach on,
  which sits before You). The selected tab says
  *"selected"*. With the keyboard up the tab bar is hidden and can't be reached.
- The first thing on each screen is its title or what it is, never a button (a modal's
  *"Close"* first is the system's pattern).
- Section titles are headings: the rotor (iOS) / heading navigation (TalkBack) moves
  between them.
- A sheet keeps focus inside it; the screen behind is not reachable. **Escape** (iOS
  two-finger scrub, or a keyboard's Esc) and Android **back** close it.
- Charts are one element with a one-line summary, e.g. *"HRV over the last 14 nights. Your
  range 54–66 ms. Last night 49 · below."*
- With **Reduce Motion** on (iOS) / **Remove animations** (Android), the Plan week changes in
  place instead of sliding.

## 1. Today → Make it easier → confirm → on the watch

1. Today: *"<weekday> <day> <month> · Week N of 20"* (today's date; the week is the
   plan's own week, and before week 1 there is none: Today says *"Your plan starts Mon <day>
   <month>"* instead), the time it was last updated, *"London Marathon in N days"* (heading; N
   counted from today to the race's own date), *"Garmin readiness 26"*, *"Back off"*, *"Garmin readiness 26 · 2 of 3 below
   usual"*, *"How it works"*, then the three signals: *"Sleep 4:45, 2h under. Opens details"*,
   *"HRV 49 ms, below range. Opens details"*, *"Load 1.12, in range. Opens details"*, the
   explanation, *"Ask why"* (Coach on only), *"Make it easier"*, *"Other options"*, then the
   session (its type, *"On your watch · 07:02"*, its title, *"Today · N km · about N min ·
   pace"*; a day with nothing planned says *"Rest day"* and offers no *"Make it easier"*), the
   structure once, as one image (*"Session structure:
   Warm-up 15 min, 3 × 2 km · 2 min jog, Cool 10"*; the words drawn under the bar aren't read
   again), *"This week"*, *"N of N km · 11 active weeks"*, and the week strip, Monday to Sunday
   (*"Tuesday 1 December, Easy, done"* … *"<weekday D month>, <type>, planned, today"* …
   *"<weekday D month>, rest day"*). Each day is one element: a done day and a planned day are
   buttons (a run's detail, or the planned session), a rest day is read but is not a button.
   Between the session's type and its title there is one *"Share run"* button (the share icon),
   quiet and not the primary.
2. Double-tap *"Make it easier"*. The new week opens: *"New week"* (heading), what changes
   (each day as one element: *"FRI 27: 3 × 2 km at threshold, becomes Easy …"*), *"Rule used"*
   (heading) and the rule, then *"Review watch changes"*.
3. Double-tap it. The watch confirm sheet: *"1 change on your watch"* (heading), *"This is
   exactly what Forerunner 965 gets. Nothing else on the watch changes."*, the change (*"Replace,
   Fri 27, …"*), *"Connected to Garmin · synced 07:02"*, *"Confirm and send 1 change"*, *"Back"*.
   Focus can't leave the sheet.
4. Double-tap *"Confirm and send 1 change"*. Back on Today you should hear each change of the
   send announced once, without moving focus: *"Sending to Forerunner 965"*, then *"Changed ·
   arrives at next sync. Changed your mind? Remove from watch."*, then *"On your watch"* when
   the watch syncs. Each is said once, even with Plan or the Coach open in another tab.
5. The toast *"Changed your mind? · Remove from watch"* appears; with a screen reader on it
   stays until dismissed (it doesn't time out).

## 2. Life happened → new week → confirm

1. Plan: *"Plan"* (heading), *"Plan view, Week"* (the Week / Block control),
   *"Week N of M · <phase>"* (heading; *"Before your plan"* before week 1, *"Week M of M ·
   Race week"* in the last), *"Previous week"*, *"Next week"*, the days line (*"Next week ·
   <range>"* on the next week, the range on any other), the progress row (*"N of M km"*, *"N of M
   hard"*), *"This week"* (disabled,
   on this week) or *"Back to this week"* (a button, on any other), this week's seven days only (*"Mon <day>, Rest day,
   Rest · Recovery, Done"* … *"Sun <day>, Long <N> km easy, …"*), *"Swipe for
   other weeks. Hold and drag a session to move it."*, then *"Life happened"* and *"New
   workout"* last. The weeks either side are drawn for swiping but not read; *"Next week"*
   brings the next one's days, under its own heading.
   **Across the whole block (device check, round 2):** *"Next week"* from week 1 to the race week, 26 weeks
   at most, and *"Next week"* is disabled on the last; *"Back to this week"* from any of them. A week
   outside the five the plan sends is fetched as you reach it: the heading and the week line (*"<range> · <N>
   km planned"*) come first and are right, *"Loading this week"* is read once while the days load, then the
   days; a week that cannot be had says *"Couldn't load this week."* with *"Retry"*, *"You're offline. This week
   isn't saved on your phone yet."* with *"Try again"*, or *"This week isn't available from this server
   yet."* with no button. Check that the heading is announced once per week, that nothing is read from the
   weeks off screen, and that no other week's days are ever read under the heading.
   **Block for a plan that names no phase** (a Garmin-led plan): one row, *"Plan from Garmin Coach. Weeks 1
   to N, <range>. ... This is your current phase."*, and no peak week.
2. Double-tap *"Life happened"*. The sheet: *"What changed?"* (heading), the reasons as
   radio buttons, one *"selected"*: *"Not feeling 100%. Cold, tired, run down"*, *"Niggle or
   injury. Something hurts when you run"*, …; *"Since"*, *"Today"* (selected), *"Yesterday"*,
   *"Pick a date"*, *"See the new week"*, and the medical line *"Daash doesn't give medical
   advice. If you're unwell or hurt, check with a doctor or physio."*
3. *"See the new week"* opens the diff, then *"Review watch changes"* → the same confirm as
   flow 1. **Back** on the confirm says nothing was sent and stays on the diff.

## 3. Send fails → Resend

Use `EXPO_PUBLIC_DAASH_WATCH=fail` (the stand-in watch fails its first try).

1. Send a session from its detail (*"Send to watch"*) and confirm.
2. You should hear *"Not sent. Garmin didn't answer."* announced, and on the card: the reason
   in words, *"Resend"*, *"Trouble connecting?"*, *"Nothing changed on your watch."* No
   exclamation marks; the colour is never the only sign (an icon and the words). A retry Daash
   makes on its own that fails the same way isn't announced again.
3. Double-tap *"Resend"*: *"Sending to …"*, then *"Changed · arrives at next sync. Changed your
   mind? Remove from watch."*

## 4. Remove from watch

1. After a send, double-tap *"Remove from watch"* on the toast, or open a session that's on
   the watch and use *"Remove from watch"*.
2. The confirm sheet lists *"Remove, <day>, <session>"* and *"Confirm and send 1 change"*.
3. After it goes: the session stays in the plan and its status says *"Not on your watch"*.

## 5. Onboarding → the first workout lands

(In a development build: You → *"Debug"* → *"Try onboarding"*. In a published update or a
preview build there is no Debug row: You → *"Sign out"* ends on the welcome.)

1. Welcome: the app's name and line first, then *"Try a session first"* and *"Set up my
   plan"*, *"Sign in"*.
2. Goal (*"Step 1 of 3"*), paces (*"Step 2 of 3"*), result, then the reveal: *"Step 3 of 3 ·
   Your plan · N weeks"* (from next Monday to the race's week; 20 when the whole plan is still
   ahead), *"London Marathon, Sun <day> Apr"* (heading; the weekday is printed from the race's
   own date, a Saturday or a Sunday in London 2027), *"Phases: Base N weeks, Build N weeks, Peak N weeks,
   Taper N weeks"*, *"Predicted now, 3:20"*, *"Target, 3:15"*,
   *"Week 1"* (heading), each day as one element, then *"Send week 1 to my watch"*.
3. Confirm sheet: *"5 changes on your watch"*, one line per session, *"Confirm and send 5
   changes"*.
4. The landing shows *"Sending Monday's run to your watch"*; you should hear *"Sending to
   …"*, then *"Changed · arrives at next sync…"* or *"On your watch…"* as week 1 lands (or
   *"Not sent. …"*), then the success check (*"Done"*), then *"Week 1"* (heading) and each
   session as one element with its date and watch status (*"Mon <day> <month>, Easy 8 km, Easy · 8
   km · 5:10 to 5:20, On your watch · 20:14"*; the dates are next week's), and only then the notification ask: *"Allow
   notifications"*, *"Not now"*. The system's own permission prompt follows *"Allow
   notifications"*.

## 6. Coach: ask → proposal → confirm

(Coach on. Sample data uses the Coach's stand-in.)

1. Coach: the header *"Coach"*, *"Search the conversation"*, *"Conversation options"*, then
   the thread from the top: day separators are headings (*"Today · 07:00"*), each question and
   reply in order, source chips (*"Sources: Run · Garmin"*), *"Helpful"* / *"Not
   helpful"* (selected state said), then the prompt chips, the composer (*"Message the Coach"*)
   and *"Send"* (dimmed and said as unavailable when empty).
2. Type a question and send. While it streams you should hear *"Reading your data"* /
   *"Writing"* (a live status), **not** every word as it arrives. When it finishes, the reply
   is announced once: *"The Coach: …"*. While it streams, *"Send"* is *"Stop"*: double-tap it
   and the reply keeps what it had written, with *"You stopped this reply."*
3. A proposal card: *"Proposed change"* (heading), each changed day as one element, *"Review 1
   watch change"*, *"Not now"*. *"Review"* opens the same diff and confirm as flow 1.
4. **Keyboard** (check on both platforms, with and without a screen reader): with the
   composer focused, the header stays at the top, the list shrinks and stays on the newest
   message, the composer sits directly on the keyboard, and the tab bar is hidden. Dismissing
   the keyboard brings the tab bar back. Rotate an Android tablet with the keyboard up: no gap
   and no overlap.

## 7. Milestone 14's device checks

These can't be shown in Jest or on the web build (its tab bar and switch are other views).

1. **Tab labels (Android).** With the Coach on (four tabs) and off (three): every tab shows
   its label under its icon, selected or not. iOS always does.
2. **The Coach switch (Android and iOS).** You → *"Coach"*: one element, *"Coach, switch,
   on"*. Double-tap: *"off"*, and the Coach tab goes. Without a screen reader, tap the row,
   then tap the switch itself: each tap toggles exactly once. Android: the on track is the
   text colour and the thumb the background colour; iOS: the system
   green. Notifications' four switches behave the same.
3. **The Coach's chips.** On an empty conversation (New conversation, then confirm), at the
   default and the largest text size: every chip is whole and a long one wraps inside its
   chip. Chips show on an empty conversation only (calm restyle).
4. **Red and orange.** Today has no red at all. Its one primary is *"See the session"*, in the
   orange accent (red is for destructive actions only); *"Go as planned"* and *"Make it easier"*
   are in the *"Not feeling 100%"* sheet, where on a back-off day *"Make it easier"* is the
   sheet's one primary. Today's date in the week strip is an accent underline; in Plan it is a
   white 2 pt outline, never red.

## 8. The calm restyle (device checks)

Each screen of the restyle, heard top to bottom (dark, sample data, Coach on unless said):

1. **Today.** The caps line (*"<weekday> <day> · Week N of M · <phase>"*), the title, the
   watch name. On an easy day after the morning run: *"Done today"* card, then its status in
   words (*"On target"* or *"Slightly off, …"*), never colour alone. The next session card:
   *"Next · <day>"*, the watch status, *"Share run"* (small icon, 44 pt target), the type, the
   title, km and minutes, the workout bar (one element naming its steps), *"See the session"*,
   *"Not feeling 100%"*, *"Move"*. Readiness is one card of three columns (each a button that
   opens the readiness sheet, which now holds the coach line, *"Ask why"* and *"How it works"*).
   *"This week"*, *"N of M km"*, the strip (done day opens the run, planned day the session,
   rest days inert), the summary line.
2. **Run detail.** Header (*"<when> · <TYPE>"*, the name), the status word over the verdict,
   the stats card with *"Rep plan …"* and the Garmin credit, *"Planned and run"* (the rep chart
   is one element: its words are the server's caption), the step table (each row's words say
   on target, slow, quick or high heart rate; the legend is read once), Splits (closed, *"Show N
   rows"*), *"What it shows"*, *"Counts as done"*, then *"Ask the coach"* (Coach on only). Share
   is the header icon *"Share this run"*.
3. **Session detail.** The type, title, structure bar (*"Session structure: …"*), Easier /
   Harder, the coach note, *"Ask the coach"* (secondary), *"Send to watch"* (the one primary).
4. **Plan · Week.** *"Plan"*, the segmented control (*"Week"*, *"Block"*: two tabs; Trends moved
   to Progress), the week title (*"Week N of M · <phase>"*), the days line, previous / next
   week, the progress row (*"N of M km"*, *"N of M hard"*), the drag hint, each day (weekday,
   date, today said as *"today"*, the session, *"On your watch"* or its send state, the bar),
   the Next week card on this week, then *"Ask the coach"* (Coach on) or *"New workout"*,
   *"Life happened"* and *"Change or remove this plan"*. Long press still lifts a session; the
   accessibility actions still move it.
5. **Plan · Block.** The title (*"<race> · N weeks"*), the week line, the race day, the coach
   line (a button with the Coach on). The weekly km chart is one adjustable element: its label
   states every phase, the peak and race week; swipe up or down to move a week at a time, and
   the panel below follows (*"Week N · <days>"*, km, sessions, *"Open week N"*). The phases
   accordion is the readable list. The stats grid stacks into one column at large text.
6. **Progress.** The caps line, *"Progress"*, the race estimate (collapsible; the goal bar is one
   element stating the estimate, range and goal), the snapshot tiles, Fitness (Easy / Quality /
   Long when the data exists), Weekly volume (one element stating each week's km), PBs and
   firsts. There is no primary button on this screen.
7. **Coach.** *"Pilot · only you can see this"*, *"Coach"*, *"New conversation"*, *"More"*. Replies
   are plain text; your messages are bubbles; links under a reply (*"See the run"*, *"See the
   session"*); thumbs are named. The composer: *"Ask about your training"*, then *"Send"* (said
   as disabled until there are words; *"Stop"* while a reply streams).
8. **You.** The name and *"On Daash since <month>"* (or *"You"* with no profile), the watch card
   (*"Synced …"*, *"Refresh"* or *"Reconnect"*), Assistants (when the server sends any),
   Training (units, week start, zones, threshold pace, goal race), then the row cards (Coach,
   Connections, Runs, Settings, Privacy), *"Sign out"*.

## After the run

Record per flow and platform: passed, or what was heard instead. Anything structural (an
element that can't be reached, wrong order, a missing name) is a bug against the screen;
copy that reads badly aloud goes to `DECISIONS.md` as an open question.

Maestro flows for the five end-to-end paths are in `mobile/e2e/` (also a device run, with a
development build: `maestro test mobile/e2e/`).
