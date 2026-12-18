# A Project with no GitHub repo merges a Task with git

Status: accepted. Amends ADR-0042 and ADR-0040.

ADR-0042 made every Merge go through a GitHub Pull request, so a Project with no GitHub repo had no **Merge** button, and its Tasks needed a merge by hand in a terminal before the Runs that waited for them could begin. T-661 gives such a Project the button.

**Who gets it.** A **Local merge** is offered only to a Project whose `github_repo` is unset. A Project with a GitHub repo keeps merging through a Pull request, and gets no choice. The Merge method setting, the Merge step and **Let Runs merge without you** stay GitHub-only: they remain unavailable for such a Project, as before.

**Where it goes.**

- **With no `origin`**, into the branch the main checkout has checked out. It is refused, with the reason, where the main checkout's `HEAD` is detached or is the Task's own branch.
- **With an `origin` that is not on GitHub**, into `origin`'s default branch, and the result is pushed. The Task's own branch is never pushed.

**How it is made.** Always a merge commit with two parents, even where the target has not moved, with the message `Merge branch '<branch>' (T-<n> <title>)`. It is built without touching any checkout, by `git merge-tree --write-tree` and `git commit-tree`, from the branch's head the dialog was shown. No squash and no rebase, and no method to choose.

**How it is written.**

- With an `origin`: it is fetched, the commit is built on `origin`'s default branch as it now is, and pushed to it without forcing. A refused push (not a fast-forward, no rights, a hook, protection) or an `origin` that can't be reached merges nothing, shows git's own words and leaves the Task as it was. It never falls back to a merge made only here.
- With no `origin`: `git merge --ff-only` of that commit in the main checkout. Uncommitted changes that don't overlap are carried along. If git would overwrite some, nothing is merged and the message says to commit or stash them in that directory, then merge. cdeck never commits, stashes or discards for you. A live Session in the main checkout does not refuse the press: the dialog warns that the merge will change its files under it.
- A conflict refuses the press as it does for a Pull request ("Resolve it in a Session, then merge"): no ref and no checkout changes, and no Agent resolves it.

**How the Task is finished.** In the Project's Sync turn, by the path a merged Pull request takes: the Task and the Child Tasks it combined go to Done, their Worktrees are removed and the Queue looks again. The finish takes a record of a merge, which a Pull request or a Local merge produces, so none is faked. A Local merge is recorded on the Task as cdeck's own act: the time of the merge and the merge commit, with no Pull request link. That is what ADR-0040 reads to free the Runs that wait for it, so they begin even where git can't be read for it. A Parent Task with Child Tasks still open is merged but not finished, with the same note as a merged Pull request.

**The default branch without `origin`.** ADR-0040's second test, "the tip is in the history of the commit a new Worktree would start at", and the checks for new commits, conflicts and the diff, named the default branch of `origin`, and failed for a Project with none. Where no `origin` is known the default branch is now the branch the main checkout has checked out, as a new Worktree already started at its `HEAD`. This is made in one place, the ref the default branch is read from.

## Considered Options

- **A choice of Local merge for a Project with a GitHub repo too**: one more way to reach the default branch around the checks and rules of GitHub, which ADR-0042 chose not to go around. A Pull request stays the only way there.
- **Merging in the main checkout when `origin` exists**: it would move the user's checkout under them, and a push is what `origin` needs anyway.
- **A squash or a rebase**: they rewrite what the Task's branch holds, and with no Pull request nothing would record that the branch was merged, so ADR-0040's history test would fail. A merge commit leaves the branch's tip in the history.
- **Stashing or committing the user's changes**: cdeck doesn't touch work it didn't make.
- **A fast-forward where the target has not moved**: it leaves no commit that says the branch was merged, and no message with the Task's number.
- **A local-only merge when the push is refused**: it would leave the Project's `origin` and its checkout disagreeing, and go around the rules of `origin`.

## Consequences

- A Merge in a Project with no GitHub repo changes the main checkout's branch and files where it has no `origin`, and `origin`'s default branch where it has one: both can't be taken back by cdeck.
- A Task finished by a Local merge has no Pull request link, so the Parent Task note on a Card, which reads that link, doesn't show for a Parent merged with Child Tasks open; the dialog's note does.
- The Merge button now needs git, not GitHub, to be asked: the dialog reads `origin` for its default branch.
