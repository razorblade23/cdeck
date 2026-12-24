# A step may write the Pull request's description, from the history cdeck gives it

Status: accepted, built (T-1020).

The default description of a Task's Pull request was the `summary` of its latest Agent step. That step is seldom the one that did the work. After a full test suite the description was a test report, after a fix it said "fixed 3 of 3", and after a review with no `summary` it was empty.

Three things change:

- **The marker.** An Agent step may say `pull_request: { body: <field> }`: that text field of its `output` is the description. cdeck still writes the `Closes` lines itself, before it. The step must have `changes_files: false`, as it runs after the tests and what it changed would be merged untested. A written description counts only while no later Step of the Task has changed files.
- **The history.** `{{ history }}` gives a step what happened on the Task so far, built by cdeck from its own records: every finished Step with its output, in every Pass, with the Verify results, the combined Child Tasks, the Child Runs and the earlier Runs. A `<step>.<field>` can't do this, as it may name only a Step certain to have run and reads only the last Pass.
- **The fallback.** With no such description, it is the `summary` of each Step that changed files, in order, and never that of a Step that didn't.

A Step **changed files** if the Task's branch stands elsewhere after it than before it. What its definition allows is not enough: the step that runs the full test suite may write files, but its report describes no change. A Merge step is the exception: resolving a Conflict with the default branch (ADR-0068), with its Verify rounds, does not make a written description out of date, as when you press for it, while a round that fixes failed checks does.

## A failed description step doesn't stop its Run

By then the work is reviewed and tested, and only a text is missing. So where the step Fails, by a limit, a crash, an output that doesn't fit or an empty field, the Run goes on to its next Step and the fallback is used. The Step is shown as failed, with why. It is the only kind of Step whose failure doesn't fail its Run. As it may have given nothing, no other Step may name its fields. Cancel still ends the Run, and so does everything else that stops one.

## Considered Options

- **cdeck builds the whole description from its records**: no tokens and no failure, but it lists what steps said rather than saying what the change is, and it can't read the diff.
- **A new Step kind**: its own schema, editor panel and Attempts, for what is an Agent step with one more key.
- **Reading a field with a fixed name, such as `pr_body`**: a file would change what it does by what it calls a field, and a misspelt name would go unnoticed.
- **Letting a step name Steps that may not have run**: each Workflow would have to list its own Steps in the prompt, in every Pass and branch, and Child Runs and earlier Runs would still be missing.
- **Failing the Run with the step**: a Plan limit on a text would hold up tested work until you Retry.
- **`optional: true` on any step**: every later reference would have to allow for a missing value. Nothing else needs it yet.

## Consequences

- The history is capped, by cutting its long values, so a very long Run is told in less detail, but every Step is named.
- The history holds what Agents wrote, so what is in it may reach GitHub in the description. You approve that with the Workflow, as you do for the summaries.
- Workflow files copied before this have no such step and get the fallback.
- An already open Pull request keeps its description (ADR-0020 and ADR-0042 are unchanged: the step only writes text, and opens nothing).
