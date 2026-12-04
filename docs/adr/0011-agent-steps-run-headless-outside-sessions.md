# Agent steps run headless, outside Sessions

A Workflow's Agent step runs the Agent headless, and what it starts is not a Session. This holds for every Agent step, implementing included. A Run has to know when a step ends and what came of it, so that it can branch and carry on: a headless call ends by itself and can return structured output. A Session is what you attend, with a Terminal and a Session state, and ends only when the Agent exits.

An Agent step runs in the directory the Task's Session would, its Worktree under Parallel Sessions. You watch it live and read-only, and cancelling the Run is the only way to end it early. While it runs, no Session can be opened on its Task. A cancelled step shows as Cancelled at once, but counts as running until it has stopped, which is when its supervisor (ADR-0019) has gone, also across a restart of cdeck: ending the Agent takes a while, and until then it can still be at work. There is no way to free the Task sooner, as an Agent that doesn't end when asked is sent SIGKILL anyway. An Agent step has no Session state and leaves the Handoff note alone, and its conversation stays with the Run. Once the Run has ended, you can Resume that conversation in an ordinary Session, which makes it the Task's last one.

ADR-0012 adds that a step which may change files runs only in a Worktree, and when a step has to wait. ADR-0013 adds what a step is allowed to do, and a confirmation before you Resume its conversation. ADR-0019 adds the interface the Agent's adapter gives it.

## Considered Options

- **A headless step as a kind of Session**: one list and one set of limits for every Agent at work, but Terminal, Session state, Notifications and Stop would each need an exception.
- **Implement in an interactive Session**: you could watch, steer and approve prompts, but it never ends by itself, Ready does not mean done, and structured output is only for headless calls.
- **A choice per Step**: the most flexible, but two behaviours to design, build and test.

## Consequences

- Nobody can steer an Agent step or approve a permission prompt, so its permissions are set before it runs, and anything else is denied.
- The Task's Handoff note says nothing about what an Agent step did.
