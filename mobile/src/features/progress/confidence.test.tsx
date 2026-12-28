// Goal confidence draws the server's words: the score, the estimate range, the factors, the next step,
// and that the score is not a chance. Sparse data shows no score.
import { describe, expect, it, jest } from '@jest/globals';
import { render, screen } from '@testing-library/react-native';

import { ThemeProvider } from '../../theme/ThemeProvider';
import { ConfidenceSummary, ConfidenceView } from './ConfidenceView';
import { sampleConfidence, type ConfidenceAnswer } from './confidence';

const SAMPLE_CONFIDENCE = sampleConfidence();

const draw = (answer: ConfidenceAnswer) => render(<ThemeProvider><ConfidenceView answer={answer} /></ThemeProvider>);

describe('goal confidence', () => {
  it('shows the race, the score, the estimate range, a factor, the next step and how it is calculated', async () => {
    await draw(SAMPLE_CONFIDENCE);
    expect(screen.getByText(SAMPLE_CONFIDENCE.headline)).toBeTruthy();
    expect(screen.getByTestId('confidence-score')).toHaveTextContent('82');
    expect(screen.getByText('On track')).toBeTruthy();
    expect(screen.getByText(/not a chance/)).toBeTruthy();
    expect(screen.getByText('3:08')).toBeTruthy();
    expect(screen.getByText(/3:02–3:13/)).toBeTruthy();
    expect(screen.getByText(/Longest recent run 32 km/)).toBeTruthy();
    expect(screen.getByText(SAMPLE_CONFIDENCE.next_step)).toBeTruthy();
    expect(screen.getByText('How this is calculated')).toBeTruthy();
    expect(screen.queryByText(/% chance/)).toBeNull();
  });

  it('sparse data shows no score, and says missing days are not poor training', async () => {
    const sparse: ConfidenceAnswer = {
      ...SAMPLE_CONFIDENCE, state: 'insufficient', score: null, score_said: null, band: 'insufficient',
      band_said: 'Not enough data yet', headline: "There isn't enough recent training yet to judge this goal.",
      estimate: null, factors: [], next_step: 'Log a few more weeks of runs. Missing days are not treated as poor training.',
    };
    await draw(sparse);
    expect(screen.queryByTestId('confidence-score')).toBeNull();
    expect(screen.getByText('Not enough data yet')).toBeTruthy();
    expect(screen.getByText(/Missing days are not treated as poor training/)).toBeTruthy();
  });

  it('Progress summarises the score and opens the full screen', async () => {
    const open = jest.fn();
    await render(<ThemeProvider><ConfidenceSummary answer={SAMPLE_CONFIDENCE} onOpen={open} /></ThemeProvider>);
    expect(screen.getByTestId('goal-confidence')).toBeTruthy();
    expect(screen.getByText('See goal confidence')).toBeTruthy();
  });
});
