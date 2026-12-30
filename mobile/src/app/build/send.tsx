// The plan going onto the calendar: asked about every second while it shows. Android's back leaves it running.
import { useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { BackHandler } from 'react-native';

import { localToday } from '../../data/today';
import { useBuild, useLeaveBuild } from '../../features/planBuilder/BuildProvider';
import { landing, startClock } from '../../features/planBuilder/model';
import { SendView } from '../../features/planBuilder/SendView';
import { LoadState } from '../../ui/StateViews';
import { announce } from '../../ui/motion';

const LOOK_MS = 1000;

export default function BuildSend() {
  const b = useBuild();
  const router = useRouter();
  const leave = useLeaveBuild();
  const [problem, setProblem] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const { job, poll, did } = b;
  const state = job?.state;

  const finish = useCallback(() => {
    if (!job || job.state !== 'done') { leave(); return; }
    const to = landing(job, localToday());
    did('landing', { to: to.to === 'today' ? 'today' : to.week ? 'week' : 'plan' });
    if (to.to === 'today') router.dismissTo('/today');
    else router.dismissTo(to.week ? { pathname: '/plan', params: { week: to.week } } : '/plan');
  }, [job, leave, did, router]);

  useFocusEffect(useCallback(() => {
    const sub = BackHandler.addEventListener('hardwareBackPress', () => { finish(); return true; });
    return () => sub.remove();
  }, [finish]));

  // Opened fresh on this screen, or while it is going on: what the server has of the send.
  useFocusEffect(useCallback(() => {
    if (state && state !== 'sending') return undefined;
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    const look = async () => {
      const j = await poll();
      if (!live) return;
      setNow(Date.now());
      if (j?.state === 'none') { leave(); return; }
      if (!j || j.state === 'sending') timer = setTimeout(() => { void look(); }, LOOK_MS);
    };
    timer = setTimeout(() => { void look(); }, state ? LOOK_MS : 0);
    return () => { live = false; clearTimeout(timer); };
  }, [state, poll, leave]));

  useEffect(() => {
    if (state === 'done') announce('Your plan is on its way to your watch.');
    if (state === 'error') announce('The plan wasn’t taken.');
  }, [state]);

  if (!job || job.state === 'none') return <LoadState what="the send" failure={null} error={null} onRetry={() => {}} testID="build-send" />;
  return (
    <SendView job={job} clock={b.clock ?? startClock(job.sent ?? 0, now)} today={localToday()} now={now} busy={b.sending} problem={problem}
      onLeave={leave} onDone={finish} onBack={() => router.dismissTo('/build/7')}
      onRetry={() => { void b.send(true).then(setProblem); }} />
  );
}
