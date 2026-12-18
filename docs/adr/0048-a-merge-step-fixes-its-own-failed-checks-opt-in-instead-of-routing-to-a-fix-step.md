# A Merge step fixes its own failed checks, opt-in, instead of routing to a fix step

Status: accepted. Amends ADR-0042. See also [ADR-0038](0038-an-agent-may-resolve-a-combine-steps-conflicts-and-a-gate-always-follows.md), whose `resolve:` block this one is shaped like.

## Context

Workflows can't loop. ADR-0042 allows one Merge step on a path, with only a Condition or a Notify step after it. A `checks_failed` outcome that a Workflow could route on, to a fix step and back to a Merge step, would have loosened those tree rules, and would have meant pasting each round by hand into every shipped file.

## Decision

A Merge step may have an opt-in `fix_checks:` block, shaped like the Combine step's `resolve:`: `rounds` (1 to 3, default 2), `grants`, `limits`, `agent` and `model`, with `{}` for all defaults. It has no `prompt`: cdeck builds it. The docs call this "fixing failed checks", never a Resolution (that stays the Combine step's) and never a fix loop.

On `merge_check_failed` the step runs a bounded number of Agent Attempts on the Task's branch, pushes each new commit, waits for the checks of that commit, and merges only that exact commit. Unlike a Resolution there is no Gate after it, and the Agent may not ask.

Before a round, a failed check does not end the wait while another check on that commit is still running, so the Agent is handed every failure at once. If the 60 minutes run out with checks still running after a failure, the step Fails with `merge_check_failed`. The step's output always has `fixes`, a list that is empty where no round ran.

## Why

The tree rules stay as they are. The bound is real: `rounds` is at most 3. The manual stop is gone: a Run no longer waits for you to fix a failed check in a Session and Retry. The Project's switch to let Runs merge without you, together with the Workflow's opt-in, are the consent.
