# Agent steps run in parallel, and conflicts are shown, not prevented

Status: accepted. Amends ADR-0012, ADR-0013 and ADR-0024.

Amended by [ADR-0068](0068-a-merge-steps-conflict-may-be-resolved-by-an-agent-and-agents-are-told-of-parallel-work.md): a prompt may name the Project's Parallel work, and a Merge step may have an Agent resolve its Conflict. There are still no path holds.

Amended 2027-01-01: the branch check judges a change by what it did, not by who may have made it. See [the amendment](#amendment-the-branch-check-looks-for-lost-work).

Amended by [ADR-0087](0087-a-tasks-priority-comes-from-its-track-and-orders-the-queue.md): Queued Runs are ordered by Priority before age, so a Run going straight on to its next step passes only Queued Runs of its own Priority or lower.

ADR-0012 counted every Agent step under one limit, so a read-only triage waited behind a 40-minute implement. Read-only and file-changing steps now have a limit each, and nothing predicts or holds the paths a step may touch. cdeck instead shows which branches really conflict, when you review.

**A limit for each kind.** In each Project, the Agent step limit (`CDECK_AGENT_STEP_LIMIT`, still 1 by default) now counts only Agent steps that may change files. A new Read-only step limit (`CDECK_READ_ONLY_STEP_LIMIT`, 3 by default) counts Agent steps that may not, and Model steps on Claude. The optional ceiling still covers both kinds across all Projects, and local Attempts keep their own cap (ADR-0028). A Queued Run holds back only newer ones that compete with it, under the same limit or the ceiling. A Run going straight on to its next step may pass older Queued Runs only if that step counts under the same limit as its last one: otherwise it would take a place it never gave up.

**No path holds.** The limit of 1 never prevented merge conflicts. Each Task's branch starts from the default branch, unless it is stacked, so two unmerged branches conflict as easily when their steps ran one after the other. Waiting helps only if it lasts until the first branch is merged, which only you do. Dependencies that are planned stay with `blocked_by` (ADR-0024).

**Conflicts are shown.** The Run page's Evidence, when opened, trial-merges the Task's branch with the branch of every other Task in its Project that isn't in Done, whether a Run or a Session worked on it. It names the Tasks and files that conflict, and says nothing of files that merge cleanly. A branch that contains the other, such as a stacked one, is left out. The trial touches no branch or checkout. It holds and fails nothing, sends no Notification and marks no Card.

**The branch check tolerates parallel work.** ADR-0013 fails a file-changing step after which another branch has moved, so two parallel steps that commit would fail each other. A move is now ignored if the branch belongs to another Task that had an Agent step, a Combine step or a Session live during the Attempt, and the move only added commits. A deleted or rewritten branch, a tag, the default branch and an idle Task's branch still fail the step, and you may still Accept.

**Child Runs side by side.** ADR-0024's children ran one at a time only because of the limit. Those that build on no other now run together as far as the limit allows, and the plan Gate says how many that is. Stacked ones still wait for their blocker.

## Amendment: the branch check looks for lost work

The rule above still failed steps for work that had nothing to do with them. A `git pull` in the main checkout moved `main` and failed two parallel steps at once, and a Session that made and removed branches for its subagents failed another Task's step. Between 2026-12-10 and 2027-01-01, 12 Attempts failed this way, about 2.6 hours of Agent time. cdeck can't tell who moved a branch, so it now fails a step only if work could be lost, or if the step's own commits landed on another branch.

For each branch or tag other than the Task's own:

| Change | Result |
| --- | --- |
| Branch or tag created | Passes |
| Branch only gained commits | Passes, whoever owns it |
| Branch deleted, its commit still on some local branch | Passes |
| Branch deleted, its commit on no local branch | Fails |
| Branch rewritten (the new tip doesn't contain the old), of another Task that was busy | Passes |
| Branch rewritten otherwise: an idle Task's, the default branch or one no Task owns | Fails |
| Tag moved or deleted | Fails |

**The step's own commits** are those on the Task's branch after the step that were on no branch before it: neither on the Task's as the step's first Attempt began, nor on another, as two steps may merge the same one. An existing branch that gained any of them fails the step, a busy Task's too, unless those commits are also on the default branch of `origin`. That exception is for a step that merged the default branch into its own after a pull. cdeck takes that branch as the repository has it noted (`refs/remotes/origin/HEAD`) and doesn't ask `origin`, because the check runs while the database is locked. Without it there is no exception.

Busy means what it did above. Moves cdeck recorded itself still pass (ADR-0038). What git can't answer counts as a failure. Only the changes that fail the step are listed; the others are shown nowhere. No branch is judged by its name.

What this costs:

- A step that adds commits to another branch without having them on its own goes unnoticed.
- A step that rewrites a busy Task's branch goes unnoticed.
- Without an `origin`, or where its default branch isn't noted, a step that merges into its own branch commits the default branch gained during the step can still fail. You may Accept.
- A branch you delete after a squash merge still fails a step that runs meanwhile, as its own commits are on no branch.

Keeping a step from writing other branches at all, in the Sandbox, was tried with `srt` and turned down. Git's own work in the step broke: `packed-refs.lock` could not be created, commits printed errors, and a rebase left a `CHERRY_PICK_HEAD` behind that blocked the next merge.

## Considered Options

- **Holding declared paths until the branch is merged**: it would prevent the conflicts, but unattended work would stall until you merge, and a step that declared nothing would block its whole Project. Declarations are guesses, and of the last 100 merged Pull requests 35% of all pairs, and 55% of consecutive ones, share a file, though sharing one often merges cleanly.
- **Holding declared paths until the step ends**: cheap, but the waiting step would still start from a default branch without the other's work.
- **Listing shared files instead of conflicts**: needs no trial merge, but `GLOSSARY.md`, `index.css` and the docs would be on nearly every list.
- **One limit, set higher**: no new setting, but room for a triage would also be room for another implement.
- **Read-only steps in a clean checkout of the default branch**: they would never see your unfinished edits, but at the cost of a checkout per step. Parallel Runs add nothing to the problem, as file-changing steps only run in their own Task's Worktree.
- **Telling read-only steps about other Unfinished Runs**: triage might notice work in hand, but the list would be out of date by the time anything acted on it, and it would put other Issues' text into every prompt.
- **Ignoring every move of another Task's branch**: simpler, but a step that deleted or rewrote another Task's work would go unnoticed.

## Consequences

- cdeck keeps no history of Sessions, so one that both began and ended during an Attempt isn't known to have been live. A branch it rewrote still fails the step, which you may Accept.
- More steps start at once, so several can start just under the Plan threshold and pass it together. ADR-0017 is unchanged: the hold applies as each step starts, and the limits bound how far it is passed.
- Changes that merge cleanly but break each other are not found, and neither is uncommitted work.
- A squash-merged branch can't be told from an unmerged one, so it can be named until its Task reaches Done.
- The trial merge needs git 2.38, where Worktrees need 2.31. With an older git, Evidence says that conflicts can't be checked, and the rest works.
