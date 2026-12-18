# A waiting Run needs its blockers merged, not only Done

Status: accepted, all built. Builds on ADR-0039. Amended by [ADR-0050](0050-a-project-with-no-github-repo-merges-a-task-with-git.md): a Local merge counts as a merge, and without `origin` the default branch is the checked-out one.

A new Worktree starts from the default branch. A Run that waits for a blocker is there to find the blocker's work, and Done doesn't promise that: an Agent may finish a Task with `cdeck task finish` while its Pull request is open, and an Issue can be closed before its branch is merged. Starting then would spend a Run on old code, which is what the blocker was set to prevent.

**An Unmerged blocker holds the Run.** A blocker in Done is **Unmerged** while its own branch holds commits that haven't reached the default branch. It stops being so when either is true:

- its Pull request was merged into the default branch, after the Task last left Done. A Child Task combined into its Parent Task's branch counts as merged with the Parent Task's Pull request;
- the tip of its branch is in the history of the commit a new Worktree would start at. This covers merges made without a Pull request, Projects without GitHub, and a branch with no commits of its own.

A squash merge leaves no trace in the history, so there only the Pull request tells. If neither can be read, the blocker holds: waiting is cheap, and running on old code isn't.

**Your own act overrides it.** A blocker you move to Done yourself in cdeck's pages frees the Run, merged or not, and so does removing or deleting the blocker. An Agent's finish, and a Sync of a closed Issue, do not. A Task with no branch of its own has nothing to merge, so Done is enough. So it is for Tasks that were in Done before cdeck recorded who finished them.

**Blocked keeps its meaning.** A Task is Blocked until its blockers are in Done, for its Card, for Start, for `cdeck task list --ready` and for Run children. Only what holds a Run is stricter.

**Sync goes on asking.** Sync reads merged Pull requests only for Tasks not in Done. It now also asks about an Unmerged blocker in Done that holds a Run, and only records the answer: it moves no Card.

## Considered Options

- **Done is enough, whoever set it**: one meaning of Blocked and nothing new to store, but an Agent finishing early would start the next Run on old code.
- **Making an Unmerged blocker keep the Task Blocked everywhere**: one rule, but an Agent that works through tickets on one branch, as `/implement-spec` does, finishes each and takes the next that is not Blocked. It would stop after the first.
- **Refusing an Agent's finish while the branch is unmerged**: breaks the same flow.
- **Starting from the blocker's branch, as Child Runs do**: no wait for you, but the next Pull request would carry the first one's commits.
- **Only a merge, with no override by hand**: strict, but work you gave up on or merged elsewhere would hold a Run until you removed the blocker.

## Consequences

- A Run can wait on a Task that shows as Done. Its Card, page and the Queue say that the blocker's branch isn't merged yet, so that it doesn't look stuck.
- cdeck records whether you put a Task in Done yourself, and when the Pull request it acted on was merged.
- Work an Agent did for a blocker on another branch, such as its Parent Task's or your main checkout's, can't be seen, and neither can work left uncommitted. Such a blocker frees the Run when Done.
- A merge is seen at the next Sync, every 5 minutes by default.
- With Sync off, or a branch deleted before its merge was read, the Run waits until you remove the blocker or move it out of Done and back.
