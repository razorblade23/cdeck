// Changes are pushed to the page (see useLiveUpdates). Should that connection break, this slow
// poll keeps the board moving.
export const SLOW_POLL_MS = 60_000

// While a Steering message is Pending, whether the Agent has taken it in is only seen by reading.
export const STEERING_POLL_MS = 2_000
