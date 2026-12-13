// What the launch splash waits for besides the app being able to draw (ui/splash.ts): the first
// screen's first answer from the server, so the splash lifts onto a screen that is already
// filled in and current, not onto skeletons and a spinner.
let release: () => void = () => {};
export const firstScreenLoaded: Promise<void> = new Promise<void>((resolve) => { release = resolve; });

/** Today's first refresh has ended, with data or with a failure: either way there's nothing left to wait for. */
export function markFirstScreenLoaded(): void { release(); }
