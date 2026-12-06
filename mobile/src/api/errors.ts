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
  /** body: the rest of the server's answer, for a route that says more than an error (Not feeling 100%'s watch_failed).
   *  code: the server's word for why, when it says one (a refused memory line: "duplicate", "full", …); a string here is the code alone. */
  public body: Record<string, unknown>;
  public code?: string;
  constructor(message: string, public status: number, public retryable: boolean, body: Record<string, unknown> | string = {}) {
    super(message);
    this.body = typeof body === 'string' ? { code: body } : body;
    this.code = typeof this.body.code === 'string' ? this.body.code : undefined;
  }
}

export const SERVER_TROUBLE = 'Daash didn’t answer. Try again in a moment.';
