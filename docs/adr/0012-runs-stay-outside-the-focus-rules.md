# Runs stay outside the focus rules

A Run never moves a Card, never counts toward the WIP limit and never Swaps, whether its Agent steps triage or implement. Now is what you are working on, and a Run does not take your attention. What unattended work could collide with, or use up, is limited separately.

Each Agent step says whether it may change files, which it may unless it says otherwise. One that may runs only in the Task's Worktree, so a Workflow containing one is refused at Dispatch on a Project with Parallel Sessions off: nobody is watching, so it must not touch your checkout. One that may not runs where a Session would, alongside work on other Tasks, and may therefore see half-finished edits. One setting caps how many Agent steps run at once in each Project, 1 by default, and an optional ceiling caps them across all Projects, to protect the machine and the Plan; Sessions don't count.

A step waits while its Task has a Session or the Project's limit or the ceiling is full, then begins by itself. A Run never stops a Session, and a waiting Run, or one between Agent steps, doesn't stop you opening one.

## Considered Options

- **A Run follows the rules for Start**: Now would show all the work in hand, but a full Now would make a Run wait, fail or Swap one of your Tasks out without you.
- **A Run moves its Card when it finishes**: finished work would stand out, but Columns would stop being your own plan. The Run's marker on the Card shows this instead.
- **File changes in your checkout, with the directory to itself**: unattended implementing would work in every Project, but it would commit to whatever branch is checked out, possibly with your uncommitted edits.
- **File changes in your checkout only when it is clean**: safer, but you could still switch branches or start editing under a running step.
- **One cap across all Projects**: simplest, but Runs in unrelated Projects held each other up, and raising it also loosened the limit within one Project.
- **Every Agent step takes the Project's directory**: nothing could collide, but triage would stall whenever you worked in the Project.

## Consequences

- Non-git Projects, and repositories that don't work in a fresh checkout, get no unattended file changes.
- Switching Parallel Sessions off during a Run makes its next file-changing step fail.
- A Task's Worktree isn't removed while an Agent step is running in it, as with a live Session.
- A cancelled Agent step counts as running until it has stopped, which is when its supervisor has gone (ADR-0011): it keeps its place under its Project's limit and the ceiling, and its Task's Worktree. A new Run on the Task waits for it even where the limit has room. A Task without a Worktree can still be deleted, and its Agent counts under them until it stops.
- Running tests can itself change files, so a step that may not change files can find a check failing. ADR-0013 says how that limit is enforced.
