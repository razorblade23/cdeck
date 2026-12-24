# Agent steps run in parallel, and conflicts are shown, not prevented

Status: accepted. Amends ADR-0012, ADR-0013 and ADR-0024.

Amended by [ADR-0068](0068-a-merge-steps-conflict-may-be-resolved-by-an-agent-and-agents-are-told-of-parallel-work.md) (not built yet): a prompt may name the Project's Parallel work, and a Merge step may have an Agent resolve its Conflict. There are still no path holds.

ADR-0012 counted every Agent step under one limit, so a read-only triage waited behind a 40-minute implement. Read-only and file-changing steps now have a limit each, and nothing predicts or holds the paths a step may touch. cdeck instead shows which branches really conflict, when you review.

**A limit for each kind.** In each Project, the Agent step limit (`CDECK_AGENT_STEP_LIMIT`, still 1 by default) now counts only Agent steps that may change files. A new Read-only step limit (`CDECK_READ_ONLY_STEP_LIMIT`, 3 by default) counts Agent steps that may not, and Model steps on Claude. The optional ceiling still covers both kinds across all Projects, and local Attempts keep their own cap (ADR-0028). A Queued Run holds back only newer ones that compete with it, under the same limit or the ceiling. A Run going straight on to its next step may pass older Queued Runs only if that step counts under the same limit as its last one: otherwise it would take a place it never gave up.

**No path holds.** The limit of 1 never prevented merge conflicts. Each Task's branch starts from the default branch, unless it is stacked, so two unmerged branches conflict as easily when their steps ran one after the other. Waiting helps only if it lasts until the first branch is merged, which only you do. Dependencies that are planned stay with `blocked_by` (ADR-0024).

**Conflicts are shown.** The Run page's Evidence, when opened, trial-merges the Task's branch with the branch of every other Task in its Project that isn't in Done, whether a Run or a Session worked on it. It names the Tasks and files that conflict, and says nothing of files that merge cleanly. A branch that contains the other, such as a stacked one, is left out. The trial touches no branch or checkout. It holds and fails nothing, sends no Notification and marks no Card.

**The branch check tolerates parallel work.** ADR-0013 fails a file-changing step after which another branch has moved, so two parallel steps that commit would fail each other. A move is now ignored if the branch belongs to another Task that had an Agent step, a Combine step or a Session live during the Attempt, and the move only added commits. A deleted or rewritten branch, a tag, the default branch and an idle Task's branch still fail the step, and you may still Accept.

**Child Runs side by side.** ADR-0024's children ran one at a time only because of the limit. Those that build on no other now run together as far as the limit allows, and the plan Gate says how many that is. Stacked ones still wait for their blocker.

## Considered Options

- **Holding declared paths until the branch is merged**: it would prevent the conflicts, but unattended work would stall until you merge, and a step that declared nothing would block its whole Project. Declarations are guesses, and of the last 100 merged Pull requests 35% of all pairs, and 55% of consecutive ones, share a file, though sharing one often merges cleanly.
- **Holding declared paths until the step ends**: cheap, but the waiting step would still start from a default branch without the other's work.
- **Listing shared files instead of conflicts**: needs no trial merge, but `GLOSSARY.md`, `index.css` and the docs would be on nearly every list.
- **One limit, set higher**: no new setting, but room for a triage would also be room for another implement.
- **Read-only steps in a clean checkout of the default branch**: they would never see your unfinished edits, but at the cost of a checkout per step. Parallel Runs add nothing to the problem, as file-changing steps only run in their own Task's Worktree.
- **Telling read-only steps about other Unfinished Runs**: triage might notice work in hand, but the list would be out of date by the time anything acted on it, and it would put other Issues' text into every prompt.
- **Ignoring every move of another Task's branch**: simpler, but a step that deleted or rewrote another Task's work would go unnoticed.

## Consequences

- A step that adds commits to a branch another Task is working on at that moment is no longer caught.
- A step that amends or rebases its own commits can still fail a parallel one, which you may Accept.
- cdeck keeps no history of Sessions, so one that both began and ended during an Attempt isn't known to have been live. Its commits still fail the step, which you may Accept.
- More steps start at once, so several can start just under the Plan threshold and pass it together. ADR-0017 is unchanged: the hold applies as each step starts, and the limits bound how far it is passed.
- Changes that merge cleanly but break each other are not found, and neither is uncommitted work.
- A squash-merged branch can't be told from an unmerged one, so it can be named until its Task reaches Done.
- The trial merge needs git 2.38, where Worktrees need 2.31. With an older git, Evidence says that conflicts can't be checked, and the rest works.
