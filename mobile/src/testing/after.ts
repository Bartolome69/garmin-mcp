// After every test: the sample goes back to its own plan (a test that walked onboarding in sample mode
// leaves the plan it was given on every screen; the next test starts from the sample's own).
import { afterEach } from '@jest/globals';

import { resetSampleRemoval } from '../features/plan/sampleRemoval';
import { clearSamplePlan } from '../features/sample/plan';

// And a sample plan removed (Remove this plan, fixture mode) comes back.
afterEach(() => { clearSamplePlan(); resetSampleRemoval(); });
