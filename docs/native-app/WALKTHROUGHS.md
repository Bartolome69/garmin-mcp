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
Font size), in light and dark. Swipe right (next) through each screen from the top unless a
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

- The tab bar: *"Today, tab, 1 of 3"* (4 with the Coach on). The selected tab says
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

1. Plan: *"Plan"* (heading), *"Plan view, Week"* (the Week / Block / Trends control),
   *"Week N of M · <phase>"* (heading; *"Before your plan"* before week 1, *"Week M of M ·
   Race week"* in the last), *"Previous week"*, *"Next week"*, the week line (*"Next week ·
   <range> · ..."* on the next week, the range on any other), *"This week"* (disabled,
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
   reply in order, source chips (*"Sources: Run · Garmin"*), charts as one summary
   (*"Peak heart rate per rep: 164, 165, 166, 168, 168, 172 bpm."*), *"Helpful"* / *"Not
   helpful"* (selected state said), then the prompt chips, the composer (*"Message the Coach"*,
   *"8 left today"*) and *"Send"* (dimmed and said as unavailable when empty).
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

## 7. Paywall → free week

1. From a lock (*"See Plus"* on Trends) or You → *"Get Plus"*. The paywall: *"Close"*, *"Daash
   Plus"*, *"See where your training is heading."* (heading), the preview (*"A preview of the
   prediction trend and race-day projection"*), each Plus item as one element (*"Advanced plan
   styles, More shapes for your training block, Coming in an update"*), *"Always free"*
   (heading) and its items, *"Try Plus free for 7 days"*, *"Restore purchases"*.
2. *"Try Plus free for 7 days"* opens the sheet: *"How your free week works"* (heading),
   *"Today: Everything in Plus unlocks"*, *"Day 5: We remind you the trial is ending"*, *"Day
   7: <store price> a month starts, unless you cancel"*, *"No payment due today. Cancel
   anytime."*, *"Start free week"*, *"Not now"*.
3. *"Start free week"* (the fake store in Expo Go): the sheet and paywall close and focus
   lands back on the feature that was locked, now open.

## 8. Milestone 14's device checks

These can't be shown in Jest or on the web build (its tab bar and switch are other views).

1. **Tab labels (Android).** With the Coach on (four tabs) and off (three): every tab shows
   its label under its icon, selected or not. iOS always does.
2. **The Coach switch (Android and iOS).** You → *"Coach"*: one element, *"Coach, switch,
   on"*. Double-tap: *"off"*, and the Coach tab goes. Without a screen reader, tap the row,
   then tap the switch itself: each tap toggles exactly once. Android: the on track is the
   text colour and the thumb the background colour, in light and dark; iOS: the system
   green. Notifications' four switches behave the same.
3. **The Coach's chips.** Signed in against the live server (five longer suggestions), at
   the default and the largest text size: every chip is whole, a long one wraps inside its
   chip, the chips keep to three rows over a conversation and scroll for the rest, and they
   step aside while the keyboard is up.
4. **Red and orange.** On a back-off day Today has no red at all (*"Make it easier"* is grey-filled);
   on any other day *"Go as planned"* is the one primary, in the orange accent (red is for
   destructive actions only). Today's date in the week strip and in Plan has no red ring or red
   text.

## After the run

Record per flow and platform: passed, or what was heard instead. Anything structural (an
element that can't be reached, wrong order, a missing name) is a bug against the screen;
copy that reads badly aloud goes to `DECISIONS.md` as an open question.

Maestro flows for the five end-to-end paths are in `mobile/e2e/` (also a device run, with a
development build: `maestro test mobile/e2e/`).
