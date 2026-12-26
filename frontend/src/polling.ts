// Changes are pushed to the page (see useLiveUpdates). Should that connection break, this slow
// poll keeps the board moving.
export const SLOW_POLL_MS = 60_000

// For what is written without a change being pushed, and so only seen by reading: a running
// Attempt's log, and whether the Agent has taken in a Pending Steering message.
export const FAST_POLL_MS = 2_000
