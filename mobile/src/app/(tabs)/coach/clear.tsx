import { Redirect } from 'expo-router';

// Clearing the conversation went on Dec 26 (one running conversation): an old way here opens the Coach.
export default function CoachClear() {
  return <Redirect href="/coach" />;
}
