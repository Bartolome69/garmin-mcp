// The connection banner and the "why not" state (milestone 14): they name the provider the
// server said needs a new sign-in, never one the runner hasn't connected, and show for
// nothing but that or a missing sign-in.
import { describe, expect, it } from '@jest/globals';
import { render, screen } from '@testing-library/react-native';

import { ThemeProvider } from '../theme/ThemeProvider';
import { FAILURE_WORDS, FailureBanner, LoadState } from './StateViews';

const draw = (ui: React.ReactElement) => render(<ThemeProvider initial="dark">{ui}</ThemeProvider>);

describe('the connection banner', () => {
  it('names the provider the server named', async () => {
    await draw(<FailureBanner failure="reconnect" provider="COROS" />);
    expect(screen.getByTestId('failure-banner')).toHaveTextContent(/COROS needs you to sign in again/);
    expect(screen.queryByText(/Garmin/)).toBeNull();
  });

  it('says Garmin when the server named none (Garmin is the account)', async () => {
    await draw(<FailureBanner failure="reconnect" />);
    expect(screen.getByTestId('failure-banner')).toHaveTextContent(/Garmin needs you to sign in again/);
  });

  it.each(['offline', 'server', null] as const)('is not there for %s', async (failure) => {
    await draw(<FailureBanner failure={failure} provider="COROS" />);
    expect(screen.queryByTestId('failure-banner')).toBeNull();
  });

  it('signed out names no provider', async () => {
    await draw(<FailureBanner failure="signedOut" provider="COROS" />);
    expect(screen.getByTestId('failure-banner')).toHaveTextContent(/You’re signed out/);
    expect(screen.queryByText(/COROS|Garmin/)).toBeNull();
  });
});

describe('nothing to show yet', () => {
  it('a reconnect names the provider in its title and its line', async () => {
    await draw(<LoadState what="today" failure="reconnect" provider="COROS" error="COROS needs you to sign in again." onRetry={() => {}} testID="x" />);
    expect(screen.getByText('COROS needs you to sign in again')).toBeTruthy();
    expect(screen.getByText('Your plan is safe. Sign in on COROS’s page and Daash picks up where it left off.')).toBeTruthy();
  });

  it('the words for Garmin are as they were', () => {
    expect(FAILURE_WORDS.reconnect.title('today')).toBe('Garmin needs you to sign in again');
    expect(FAILURE_WORDS.reconnect.body()).toBe('Your plan is safe. Sign in on Garmin’s page and Daash picks up where it left off.');
  });
});
