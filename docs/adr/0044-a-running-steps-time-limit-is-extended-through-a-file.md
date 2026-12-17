# A running step's time limit is extended through a file its supervisor re-reads

An Agent step's supervisor ([ADR-0019](0019-agent-steps-run-through-a-supervisor-and-an-adapter.md)) fixed its deadline as the step started, from the time limit in `request.json`. A step that is close to its limit and making progress could only be left to fail with `time_limit` and be Retried, which starts its work again.

You can now extend a running step's time limit. cdeck writes the new limit, in minutes from the step's start, to `time-limit.json` in the Attempt's directory, whole or not at all, as it writes `cancel` and Steering messages ([ADR-0027](0027-you-can-steer-a-running-agent-step.md)). The supervisor re-reads it each time round its loop and moves its deadline to the start plus that limit, logging a `time_limit_extended` event; a limit no later than the one it has is ignored. cdeck also stores the new limit as the Attempt's `limits.minutes`, so that the Run page, the Evidence and a Retry read it. A supervisor says it can take this with `extending` in `status.json`; one that doesn't is from an earlier cdeck, and cdeck refuses to extend its step and offers no buttons.

## Considered options

- **cdeck ends the step at the deadline itself**, the supervisor having none. Rejected: the supervisor is detached so that a step keeps its limit while cdeck is down or restarting.
- **A message over a socket or a signal to the supervisor.** Rejected: a file is what cdeck already uses to reach it, survives a restart of cdeck, and needs nothing listening.

## Consequences

- An extension is checked and stored under the database's write lock, so it never lands on an Attempt that has ended. One made in the last instant before the old deadline may still come too late for the supervisor, and the step then ends with `time_limit`; its stored limit is the extended one, which a Retry starts with.
- Only the time limit can be extended this way. Spend, turns and tokens stay as approved.
- cdeck notifies once per Attempt when it comes near its limit, marking that in the Attempt's directory (`time-limit-notified`); an extension that takes it out of that range removes the mark.
