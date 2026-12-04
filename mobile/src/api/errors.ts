// The typed errors every server call ends in (api/client.ts says which is which).

export class NotSignedIn extends Error {
  constructor() { super('Not signed in'); }
}

/** Garmin needs the runner to sign in again; Daash itself is reachable. */
export class ReconnectNeeded extends Error {
  constructor(public provider = 'Garmin') { super(`${provider} needs you to sign in again.`); }
}

/** The server didn't answer in time (the request was abandoned). */
export class TimedOut extends Error {
  constructor() { super('Daash took too long to answer. Try again in a moment.'); }
}

/** The request never reached Daash. */
export class Offline extends Error {
  constructor() { super('You’re offline. Showing what’s on your phone.'); }
}

export class ApiError extends Error {
  /** body: the rest of the server's answer, for a route that says more than an error (Not feeling 100%'s watch_failed). */
  constructor(message: string, public status: number, public retryable: boolean, public body: Record<string, unknown> = {}) { super(message); }
}

export const SERVER_TROUBLE = 'Daash didn’t answer. Try again in a moment.';
