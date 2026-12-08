// Step 1, the goal. Opened from Plan's "Create a plan" (?from=plan) it starts the
// steps there, signed in already, with Cancel back to Plan. From the Coach's "Build it in Plan"
// (Dec 8, ?coach=1) the race is filled in as far as the message said: race_name, race_km, race_date.
import { Stack, useIsFocused, useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect } from 'react';
import { Pressable } from 'react-native';

import { localToday } from '../../data/today';
import { useOnboarding } from '../../features/onboarding/OnboardingProvider';
import { coachGoal } from '../../features/onboarding/model';
import { GoalStep } from '../../features/onboarding/views';
import { MIN_TOUCH } from '../../ui/Button';
import { Text } from '../../ui/Text';

export default function GoalScreen() {
  const ob = useOnboarding();
  const router = useRouter();
  const focused = useIsFocused();
  const { from, coach, race_name: raceName, race_km: raceKm, race_date: raceDate } =
    useLocalSearchParams<{ from?: string; coach?: string; race_name?: string; race_km?: string; race_date?: string }>();
  const fromPlan = from === 'plan';
  const { setOrigin } = ob;
  useEffect(() => { if (fromPlan) setOrigin('plan'); }, [fromPlan, setOrigin]);
  return (
    <>
      {fromPlan ? (
        <Stack.Screen options={{
          headerLeft: () => (
            <Pressable testID="ob-cancel" accessibilityRole="button" onPress={() => router.back()}
              style={{ minHeight: MIN_TOUCH, minWidth: MIN_TOUCH, justifyContent: 'center' }}>
              <Text variant="t15">Cancel</Text>
            </Pressable>
          ),
        }} />
      ) : null}
      <GoalStep initial={coach === '1' ? coachGoal(raceName, raceKm, raceDate) ?? ob.goal : ob.goal} today={localToday()} brand={focused} onContinue={(g) => { ob.setGoal(g); router.push('/onboarding/paces'); }} />
    </>
  );
}

