# A waiting Run needs its blockers merged, not only Done

Status: accepted, all built. Builds on ADR-0039. Amended by [ADR-0050](0050-a-project-with-no-github-repo-merges-a-task-with-git.md): a Local merge counts as a merge, and without `origin` the default branch is the checked-out one. Amended by its addendum [Your own act asks first](#addendum-your-own-act-asks-first): an act of yours that starts or Cancels a waiting Run asks first, and an Agent's is refused.

A new Worktree starts from the default branch. A Run that waits for a blocker is there to find the blocker's work, and Done doesn't promise that: an Agent may finish a Task with `cdeck task finish` while its Pull request is open, and an Issue can be closed before its branch is merged. Starting then would spend a Run on old code, which is what the blocker was set to prevent.

**An Unmerged blocker holds the Run.** A blocker in Done is **Unmerged** while its own branch holds commits that haven't reached the default branch. It stops being so when either is true:

- its Pull request was merged into the default branch, after the Task last left Done. A Child Task combined into its Parent Task's branch counts as merged with the Parent Task's Pull request;
- the tip of its branch is in the history of the commit a new Worktree would start at. This covers merges made without a Pull request, Projects without GitHub, and a branch with no commits of its own.

A squash merge leaves no trace in the history, so there only the Pull request tells. If neither can be read, the blocker holds: waiting is cheap, and running on old code isn't.

**Your own act overrides it.** A blocker you move to Done yourself in cdeck's pages frees the Run, merged or not, and so does removing or deleting the blocker. An Agent's finish, and a Sync of a closed Issue, do not. A Task with no branch of its own has nothing to merge, so Done is enough. So it is for Tasks that were in Done before cdeck recorded who finished them.

*Amended by [Your own act asks first](#addendum-your-own-act-asks-first): your own act still frees the Run, but cdeck asks first, naming the Runs it starts, and refuses an Agent.*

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

## Addendum: Your own act asks first

Status: accepted, all built. Amends **Your own act overrides it** above, and ADR-0039's **A dropped blocker Cancels it** where the Cancel is your act.

**Context.** An act of yours freed or Cancelled Queued Runs without a word: removing a blocker, deleting one, moving an Unmerged blocker to Done, or giving a blocker in Done the `wontfix` Label. So the user kept stale blocking links only to hold Runs: T-700 kept its links to T-661 and T-690 only so that Runs 114 and 115 would not start. A blocking link said one thing and was kept for another.

**Decision.** The pages ask before an act of yours starts a Run past a blocker that is open or Unmerged, or Cancels Runs through `wontfix`, naming each Run and the Task it is Queued on. That covers removing a blocker, deleting one (or a Parent Task with it), putting a Task in Done by a move, a Swap or a finish, finishing as `wontfix` (the Child Tasks it finishes as `wontfix` included) or finishing a Task that carries `wontfix`, and adding `wontfix` to a Task in Done. The API refuses such a request with `queued_runs` and the Runs, and does it once `runs_answered` holds every one of them; a Run that came along since is asked about again.

An Agent is refused outright, with `agent_forbidden` and the same Runs, whatever it answers, and so is the whole command line, as every `cdeck task` request is an Agent's: `cdeck task block --remove`, `cdeck task finish --wontfix`, `cdeck task finish` of a Task carrying `wontfix`, and `cdeck task label` adding `wontfix` to a Task in Done. There is no flag to override it: you do it on the board.

What isn't your act on one Task goes on as before, with no question. A Pull request merged, a Combine and a merge without one free the Runs, as does a finish of a Task with no branch of its own or whose work is merged. An Agent's plain `cdeck task finish` is never refused for the Runs: it frees none its Unmerged work holds. A Sync that closes an Issue as not planned still Cancels the Runs waiting for it.

**Why.** A blocker can go on holding Runs without a separate Hold to make, show and clear: the link means what it says, and you are told when your act would let go of it. Asking costs a click where a Run would start or end, and nothing elsewhere. An Agent can't see what you meant a link to hold, so a Run starting or ending is yours to choose.

### Considered Options

- **A Hold on a Run or a Task, apart from blockers**: says exactly what it means, but is a second thing to set, show and remember to clear, beside a blocker that already holds.
- **Asking with a flag on the command line, for an Agent to pass**: an Agent would pass it as readily as it runs the command, and the question would mean nothing.
- **Asking on merges too**: a merge is the normal way a blocker frees its Runs, and is what they waited for.

### Consequences

- A blocker you no longer need, kept to hold a Run, can be removed: removing it asks before the Run starts.
- An Agent that works through tickets can't drop one as `wontfix` while Runs wait for it, and asks you to do it on the board.
- The Runs Cancelled by a Sync of an Issue closed as not planned are still Cancelled with no question, as nobody acted in cdeck.
