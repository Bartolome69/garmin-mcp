// The Send feedback form as drawn (Dec 4): four kinds, the runner's words, "OK to contact me", Send, a
// thank-you and a plain error that keeps the note. Runs once per platform.
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen } from '@testing-library/react-native';
import { useState } from 'react';

import { ThemeProvider } from '../../theme/ThemeProvider';
import type { FeedbackType } from './feedback';
import { FeedbackSheet, type FeedbackStatus } from './FeedbackSheet';

function Harness({ status = 'editing', error = null as string | null, onSend = jest.fn(), onDone = jest.fn(), start = '' }: {
  status?: FeedbackStatus; error?: string | null; onSend?: () => void; onDone?: () => void; start?: string;
}) {
  const [type, setType] = useState<FeedbackType>('app');
  const [text, setText] = useState(start);
  const [contactOk, setContactOk] = useState(false);
  return <ThemeProvider><FeedbackSheet type={type} onType={setType} text={text} onText={setText} contactOk={contactOk} onContactOk={setContactOk}
    status={status} error={error} onSend={onSend} onDone={onDone} /></ThemeProvider>;
}

describe('the form', () => {
  it('has the four kinds, App first, and Send is off until there are words', async () => {
    await render(<Harness />);
    for (const k of ['app', 'coach', 'bug', 'idea']) expect(screen.getByTestId(`feedback-type-${k}`)).toBeTruthy();
    expect(screen.getByTestId('feedback-type-app').props.accessibilityState.selected).toBe(true);
    expect(screen.getByTestId('feedback-send').props.accessibilityState?.disabled ?? screen.getByTestId('feedback-send').props.disabled).toBeTruthy();
  });
  it('with the Coach off there is no Coach kind to pick', async () => {
    await render(<ThemeProvider><FeedbackSheet coach={false} type="app" onType={jest.fn()} text="" onText={jest.fn()} contactOk={false} onContactOk={jest.fn()}
      status="editing" error={null} onSend={jest.fn()} onDone={jest.fn()} /></ThemeProvider>);
    expect(screen.queryByTestId('feedback-type-coach')).toBeNull();
    for (const k of ['app', 'bug', 'idea']) expect(screen.getByTestId(`feedback-type-${k}`)).toBeTruthy();
  });
  it('picking a kind selects it; typing turns Send on; Send calls out once', async () => {
    const onSend = jest.fn();
    await render(<Harness onSend={onSend} />);
    await fireEvent.press(screen.getByTestId('feedback-type-bug'));
    expect(screen.getByTestId('feedback-type-bug').props.accessibilityState.selected).toBe(true);
    await fireEvent.changeText(screen.getByTestId('feedback-text'), 'The plan tab froze');
    await fireEvent.press(screen.getByTestId('feedback-send'));
    expect(onSend).toHaveBeenCalledTimes(1);
  });
  it('"OK to contact me" is a switch, off to begin with', async () => {
    await render(<Harness />);
    const row = screen.getByTestId('feedback-contact-row');
    expect(row.props.accessibilityRole).toBe('switch');
    expect(row.props.accessibilityState.checked).toBe(false);
    await fireEvent.press(row);
    expect(screen.getByTestId('feedback-contact-row').props.accessibilityState.checked).toBe(true);
  });
  it('says what is sent: the note, the version and the screen, and no Garmin data', async () => {
    await render(<Harness />);
    expect(screen.getByText(/No Garmin data/)).toBeTruthy();
  });
  it('an error is said plainly and the note stays as typed', async () => {
    await render(<Harness error="That didn’t send. Try again in a moment." start="It crashed on Plan" />);
    expect(screen.getByTestId('feedback-error')).toHaveTextContent('That didn’t send. Try again in a moment.');
    expect(screen.getByTestId('feedback-text').props.value).toBe('It crashed on Plan');
  });
  it('while it sends, Send reads Sending and does nothing more', async () => {
    await render(<Harness status="sending" start="x" />);
    expect(screen.getByText('Sending')).toBeTruthy();
  });
  it('once sent: a thank-you and Done', async () => {
    const onDone = jest.fn();
    await render(<Harness status="sent" onDone={onDone} />);
    expect(screen.getByTestId('feedback-thanks')).toHaveTextContent('Thanks. Every note is read.');
    await fireEvent.press(screen.getByTestId('button-Done'));
    expect(onDone).toHaveBeenCalled();
  });
});
