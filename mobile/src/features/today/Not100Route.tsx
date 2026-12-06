// The Not feeling 100% sheet's screen, shared by Today's card and a Plan session's screen: it loads the server's choices for
// one session (features/today/not100.ts), draws them (Not100Sheet.tsx) and sends the one picked. The two routes only say which
// session, where it was opened from (the server counts that) and where to go after a change.
import { useEffect, useState } from 'react';

import { useFlags } from '../../flags/FlagsProvider';
import { Not100SheetView } from './Not100Sheet';
import { useNot100 } from './Not100Provider';
import { loadNot100, type Not100Option, type Not100Sheet } from './not100';

/** The session the sheet is for: its day, its Garmin schedule id and whether the server stands the button out. */
export type Not100Target = { date: string; scheduleId: number | null; prominent: boolean };

export function Not100Route({ target, from, initialOff = false, onClose, onChanged, onAsk }: {
  /** Null: the server doesn't offer it for this session (or it isn't there any more). */
  target: Not100Target | null;
  from: 'today' | 'session';
  initialOff?: boolean;
  onClose: () => void;
  /** The change went through (the toast says what changed): where to go next. */
  onChanged: () => void;
  /** With the Coach on: open it with the server's question ready. */
  onAsk?: (o: Not100Option) => void;
}) {
  const { flags } = useFlags();
  const n100 = useNot100();
  const [sheet, setSheet] = useState<Not100Sheet | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!target) return;
    let live = true;
    loadNot100(target.date, target.scheduleId, { prominent: target.prominent, coach: flags.coach_enabled, from })
      .then((s) => { if (live) setSheet(s); })
      .catch((err) => { if (live) setError(err instanceof Error ? err.message : 'Try again in a moment.'); });
    return () => { live = false; };
  }, [target?.date, target?.scheduleId]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Not100SheetView
      sheet={sheet}
      error={error ?? (target ? null : 'Nothing to change here.')}
      busy={busy}
      initialOff={initialOff}
      onCancel={onClose}
      onAsk={target && flags.coach_enabled ? onAsk : undefined}
      onConfirm={async (body, label) => {
        if (!target) return;
        setBusy(true);
        setError(null);
        try {
          await n100.apply(target.date, { ...body, schedule_id: sheet?.schedule_id ?? target.scheduleId ?? null }, label);
          onChanged();
        } catch (err) {
          setError(err instanceof Error ? err.message : 'Try again in a moment.');
          setBusy(false);
        }
      }}
    />
  );
}
