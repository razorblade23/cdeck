# Workflow version 2 adds Guards and a bounded Repeat

Status: accepted, built (T-898). The reference Workflows move to it in T-899; Workflows of several files (T-900) were [turned down](../../.out-of-scope/workflows-of-several-files.md). Amended by [ADR-0080](0080-a-step-can-say-when-it-runs-and-a-repeats-last-pass-can-end-at-its-check.md).

The reference Workflows have grown hard to read. In `trivial.yaml` most branches only say "if this isn't good, notify and stop", so the path that merges ends five Conditions deep. With no loop, a review, its fix and its recheck are written out step by step, and the full test suite, the Merge step and the Notify step are each copied for the second time round.

A `version: 2` file stays YAML and adds two things:

- A **Guard** on an Agent, Model, Condition, Gate or Repeat step (the others have no field to test): a condition for the Run to carry on after it. When it doesn't match, the Run ends as Completed with the Guard's message as a Notification, and the later Steps are Skipped, as a branch with only a Notify step does today. A step's `assess` (ADR-0061) is applied first, and the Guard is read only where the Run would go on to the next Step: an Escalate that changes the Track is not stopped by it. It ends Completed rather than Failed because what it stops for, such as a red test suite, needs a Session, not a Retry.
- A **Repeat step**: its own Steps, an `until` condition on their output, and a `max` from 1 to 3. `until` is checked after each Step whose output it names, so `[review, fix]` with `until` on the review's verdict ends right after a clean review. A spent `max` fails the step unless a Guard on it says otherwise. It may hold only Agent, Model, Condition, Gate and Notify steps, and no other Repeat step, so a Pass writes nothing outside its Task's branch and can always run again. A reference reads the latest Pass. Retry carries on in the Pass that failed. An Answer holds for its own Pass only, so a Gate in Pass 2 asks again.

A `version: 1` file stays valid without change and is refused if it uses either. Conditions stay, for real forks such as a Gate's answers.

## Considered Options

- **A new file format of cdeck's own**: a parser, an editor, error messages and docs to build, while the web editor (ADR-0060), Drafts and validation already read YAML, and a syntax by itself fixes neither nesting nor repetition.
- **`goto` or `next` between steps**: flat, but a graph that the tree view can't show as a list, and it allows a loop with no bound, which ADR-0018 keeps out.
- **Conditions whose cases share an ending step**: less nesting, but still a branch for every check.
- **Checking `until` only at the end of a Pass**: the body would have to be `[fix, review]` with the first review outside it, copied again.
- **Allowing Merge, Issue, Task, Delegate, Join or Combine steps in a Repeat**: each Pass would merge, comment, create Child Tasks or begin Child Runs again.
- **Version 2 as additions to version 1**: no version number to change, but every reader of a file would have to look for keys to know which rules apply.

## Consequences

- `max` of at most 3, with no Repeat nested in another, bounds the steps of a Repeat at three times its body.
- Your own Workflow files keep running as version 1 until you move them.
- A Pass's Answers are not carried to the next, so a Gate inside a Repeat may ask you up to `max` times.
