# A step can fall back to another Agent when a Plan limit is reached

Status: accepted (T-1173). Amends [ADR-0017](0017-unattended-work-is-limited-by-the-plan-not-by-dollars.md), where a step Stopped by Plan limit always failed the Run, and [ADR-0030](0030-codex-is-a-second-agent-chosen-at-start.md), where each Agent step has one Agent.

A Plan limit reached in the middle of a Run fails it, and the Run then waits for you until the limit resets, which can be days away. Plan limits belong to each Agent, so the other one can often still work.

**An Agent step may name `fallback: { agent, model, thinking, limits }`.** If an Attempt of it is Stopped by Plan limit, cdeck makes one more Attempt of the same step with these, with the same prompt and Grants. It says why it was made, as a local Model step's fallback does ([ADR-0028](0028-small-read-only-jobs-may-run-on-a-local-backend-as-a-model-step.md)). If it fails, the step fails. There is no second fallback, and a Retry starts with the first Agent again. Without the key nothing changes, and ADR-0017's "never waits and resumes by itself" still holds.

- **`agent` is another than the step's own**, or the file is invalid: the limit belongs to the Agent.
- **The step's Grants must be valid for both Agents**, which the file check refuses otherwise. A run-time refusal would come when nobody is there to read it.
- **Nothing of the first Agent carries over**: `model`, `thinking` and `limits` are the `fallback`'s, and what it leaves out is the second Agent's own default (for the model, your Default model for it). A model chosen at Dispatch, and a `verify.model`, never reach it.
- **Only a reached Plan limit starts it.** How a real hit looks is still unconfirmed (GitHub issue #222); one that isn't recognised fails the step, as before.
- **It doesn't start where the checks after the stopped Attempt found something** (ADR-0013). A new Attempt would take the changed branches or Agent configuration as its starting point, and the change would go unseen.
- **Each other Attempt of the step is its own**: an Answer or a Verify round starts with the first Agent, and falls back if that is still limited. A stopped Verify round is made again by the second Agent.

## Considered Options

- **Failing and waiting for a Retry**: nothing to configure, but an unattended Run stops for days while the other Agent has room.
- **Falling back on any failure**: it would get more Runs through, but hide a broken setup, such as a logged-out Agent or a prompt that fails.
- **Staying on the second Agent for the rest of the step**: one refused launch fewer, but the file would no longer say which Agent an Attempt runs on, and a limit that has reset would go unnoticed.

## Consequences

- A step may run on an Agent that handles its prompt or skill differently. A skill the second Agent lacks fails the Attempt as an unknown skill.
- A stopped Attempt's uncommitted changes stay in the Worktree, and the second Agent finds them.
- The Workflow editor shows `fallback` but doesn't edit it.
