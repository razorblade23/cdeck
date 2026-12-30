# A step can keep its own model, whatever is chosen at Dispatch

Status: accepted (T-1152), not built. Amends [ADR-0033](0033-each-agent-offers-its-own-models.md): a model chosen at Dispatch no longer reaches a step marked to keep its own. It is part of the review ladder (T-920), whose spec will say how it is built.

A model chosen at Dispatch wins over the `model:` of every step of its Agent. So choosing Opus for a hard Task also runs the full test suite and the Pull request's description on Opus, though both name Haiku. Choosing Haiku to save money also runs the review on Haiku, and that review decides whether a Run merges without you. The review ladder chose the model of each checking step by experiment, and a choice about who does the work would silently undo that.

**A Workflow file can mark a step to keep its model**, with `keep_model: true` beside its `model:`. A model chosen at Dispatch then doesn't reach that step. Without a `model:` there is nothing to keep, so the file has an error. A step that isn't marked behaves as before, so no existing file changes its meaning.

**The shipped Workflows mark the steps that check or only report**: every review, the step that marks Codex's findings, the Page check, the full test suite and the Pull request's description. The last two are marked for their cost. The choice still reaches the steps that think and write, such as the brief, the grilling, the spec, the breakdown into Child Tasks, implement and fix, and the Agents that resolve a Conflict or fix failed checks.

**The Dispatch sheet names the steps that keep their model** once you choose one. To run such a step on another model, you change the Workflow file: Dispatch has no second choice that overrides it.

**The author and the reviewer may run on the same model**, with no rule and no warning. By default they already do: Sonnet at high effort does both. No experiment supports a general rule on different models. Who wants a second view adds Codex as the reviewer, which was measured to find much more.

## Considered Options

- **The Dispatch choice wins everywhere**, as before: one simple rule, but a cheap choice weakens the check that an unread merge relies on, and a costly one is spent on running tests.
- **A step's own `model:` always wins**, and Dispatch replaces only the Default model: no new setting, but choosing Opus for a hard Task would no longer reach `implement`, which names Sonnet.
- **cdeck exempts review steps by itself**: no new setting either, but a rule you can't see in the file, and it leaves out the suite.

## Consequences

- Copies of the shipped Workflows gain nothing until their steps are marked (T-1153).
- The model named in a Verify block already won over the Dispatch choice, and still does.
- The models that a review's prompt names for its own subagents were never reached by the Dispatch choice.
- That Sonnet at high effort reviews code Sonnet wrote at high effort was never measured, nor was Sonnet reviewing what Opus wrote. Look at both again after real Runs.
- Few Runs are affected today: 58 of 369 had a model chosen at Dispatch, and one since 21 December 2026.
