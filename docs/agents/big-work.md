# One Pull request for a big piece of work

The decisions behind a feature (ADRs, Glossary terms, specs, settled experiments) reach `main` in the same Pull request as the feature, so that the [changelog](../testing.md#changelog) gets one line that says what was added, and none for the decisions that led there.

This holds for any work that spans several Tasks: a `/wayfinder` map, a spec with Child Tasks, or a grilling whose result is built later.
A Task that is decided and built in one Session already does this, on its own branch.

## The shared branch

The work is collected on one branch, pushed to `origin`.

- **Which one:** the branch of the map's Task or the Parent Task. If that Task has none, make it from `origin/main` as `T-<number>/<short-title>`.
- **Where it is written down:** in the Task's text, as `Shared branch: <name>`, under **Notes** on a map. That line decides, so read it before you work on a ticket or Child Task, and add it if it is missing.
- **When building moves to another Task,** such as the spec's Parent Task, or cdeck later makes the same Task a Worktree on a branch of its own: merge the shared branch into that Task's branch and push. That branch is now the shared one. Change the line wherever it is written, and add it to the new Task.
- **Keep it current:** merge `origin/main` into it before building starts and before its Pull request. [Migration and ADR numbers](parallel-work.md#migrations-and-adrs) that were taken meanwhile are renumbered then.

## Working on a ticket or Child Task

1. **Start from the shared branch.** cdeck makes each new Worktree from `main`, which lacks the earlier decisions: run `git fetch origin`, then `git merge origin/<shared branch>`, before you read the ADRs or the Glossary.
2. **Put the result on the shared branch, without a Pull request to `main`.** Once the user has agreed to a decision, or a slice's tests pass, commit it and run `git push origin HEAD:<shared branch>`. If the push is refused, another Session was first: fetch, merge and push again, never with force. Where the building is [stacked](#stacked-when-it-is-too-large-to-review-at-once), a slice goes there by a Pull request instead.
3. **Finish the Task** when its work is on the shared branch. It doesn't wait for the Pull request.

What a ticket only found out goes in its Note, as before: `--category research`, or `decision` for what was settled.

### Runs

A Child Run without a blocker starts from `main` too, and its Agent sees only its own Task.
So the text of each Child Task that a Run will carry out begins with: "First run `git merge origin/<shared branch>`: it holds the decisions this builds on."
A Breakdown writes its Child Tasks itself, so say in the Parent Task's text that each of them must begin with that line, and check it at the plan Gate.
Before the Runs are Dispatched, run `git fetch origin` in any Worktree, as their Sandbox may not reach GitHub.
The shared branch must by then be the Parent Task's own branch, which the Combine step merges the children onto, and its Worktree must be up to date with `origin`.

Don't make a Child Task blocked by a decision ticket that is finished: its Run would [wait until that ticket's branch is in `main`](../board.md#unmerged-blockers).

## The Pull request

One Pull request goes from the shared branch to `main`.

- **Title:** what someone who uses cdeck gets, such as "Intake: a place for Tasks you haven't taken on yet". Not "ADR-0082: …", "Decide …" or "Accept …".
- **Description:** links the ADRs, and says in which order to read a large diff.

### Stacked, when it is too large to review at once

Choose this with the user before building starts, as a slice already on the shared branch can't be a part any more.
Each part is one slice, or a few that belong together, on a branch of its own with a Pull request **into the shared branch**.
The decisions need no part: they are on the shared branch already, and the user agreed to each.

- The user reviews and merges each part on GitHub (cdeck's **Merge** only merges into the default branch). Open the next part once the one before is merged, so that it shows only its own changes.
- Never point a part at `main`: every Pull request merged there adds a line to the changelog. Never point it at another part's branch: that branch is deleted when it is merged, which can close the part on top of it.
- The last Pull request, from the shared branch to `main`, lists the parts. Besides them it holds only the decisions and merges of `main`.
- Work that a Combine step merged is on the shared branch all at once, so it can't be stacked: the description gives the reading order instead.

## When nothing gets built

A decision that stands alone, such as an idea turned down or work put off for long, gets a Pull request to `main` of its own with the label `skip-changelog`.
The label must be there before the merge: `gh pr create --label skip-changelog`.
