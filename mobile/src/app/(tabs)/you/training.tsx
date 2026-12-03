// The old Training settings page (units, week start, zones, threshold pace) is gone: those rows are on You itself (the owner's
// answer, 3 Dec). The route stays so an old deep link to /you/training still lands somewhere: it goes back to You, the
// stack's anchor (dismissTo, not a replace, so You is not stacked on top of You).
import { useRouter } from 'expo-router';
import { useEffect } from 'react';

export default function YouTraining() {
  const router = useRouter();
  useEffect(() => { router.dismissTo('/you'); }, [router]);
  return null;
}
