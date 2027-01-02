# cdeck merges a Pull request, by your press or by a Merge step you allowed

Status: accepted. Amends ADR-0010, ADR-0013, ADR-0020, ADR-0029, ADR-0036 and ADR-0037.

Amended by [ADR-0048](0048-a-merge-step-fixes-its-own-failed-checks-opt-in-instead-of-routing-to-a-fix-step.md): a Merge step may opt in, with `fix_checks:`, to having an Agent fix its failed checks.

Amended by [ADR-0086](0086-your-merge-waits-for-the-checks-too.md): your press waits for the checks too.

Amended by [ADR-0050](0050-a-project-with-no-github-repo-merges-a-task-with-git.md): a Project with no GitHub repo merges with git, by your press.

See also [ADR-0038](0038-an-agent-may-resolve-a-combine-steps-conflicts-and-a-gate-always-follows.md): an Agent may resolve a Combine step's Conflicts, with an opt-in and a Gate. That is not a Merge step's conflict with the default branch, which [ADR-0068](0068-a-merge-steps-conflict-may-be-resolved-by-an-agent-and-agents-are-told-of-parallel-work.md) lets an Agent resolve.

Amended by [ADR-0068](0068-a-merge-steps-conflict-may-be-resolved-by-an-agent-and-agents-are-told-of-parallel-work.md): a Merge step may opt in, with `resolve:`, to having an Agent resolve its Conflict with the default branch.

Amended by [ADR-0073](0073-a-run-is-ready-to-merge-when-it-reaches-its-merge-step-and-cdecks-checks-pass-there.md): the Merge step says whether a Run is ready to merge, also where it merges nothing, and the dialog says when it is not.

Amended by [ADR-0088](0088-a-run-merges-without-you-only-where-its-tasks-track-allows-it-too.md): the Task's Track must allow it too.

Only a merge into the default branch frees a Run that waits for a blocker (ADR-0040), and cdeck could only open a draft. Each Task therefore needed you three times on GitHub, and then a Sync, before the next one could begin. The last 40 Pull requests here were merged a median of 43 seconds after they were opened, none with a review on GitHub: what held up the work was that you had to be there, not the reviewing.

**You can Merge from cdeck.** The dialog that opened a draft now offers **Merge** too, for any Task with a Worktree branch, whether a Run or a Session worked on it. It opens the Pull request if there is none, marks a draft as ready, and merges it. cdeck then finishes the Task at once, as Sync does for a merge it finds, so a waiting Run needs no Sync. The state of the checks is shown but not waited for: you have the last word, and GitHub may still refuse.

**A Run may Merge without you, if two things say so.** They answer different questions:

- **The Workflow says when the work is good**, with a **Merge step** on the branch where its checks passed. A Completed Run doesn't say that: a Workflow also Completes after an Agent step that was blocked or whose tests failed.
- **The Project says whether it is allowed**, with a switch that is off by default and that only you can set. It is read when the step begins. While it is off the step is Skipped, and the Task waits To review as before. A Workflow file that is shared or copied can thus hold a Merge step without merging anything.

Where both do, the Approval that let the Run begin covers the merge. A Gate before the step asks you first.

**Run children asks in its dialog.** A choice there, unticked, adds a Merge step after the Combine step, and your one confirmation covers it. It needs the Project's switch. The step is Skipped if a Child Task that isn't in Done was left out or Cancelled. A Merge step in a Child Run's own Workflow is always Skipped, as its work reaches the default branch through its Parent Run.

**A Merge step holds back rather than guesses.** It Fails, which lists the Run under Needs you and leaves the branch as it is, when:

- the branch conflicts with the default branch. No Agent resolves it (ADR-0038 allows one only for a Combine step, with an opt-in and a Gate);
- the branch changes anything under `.github/`, which can run on GitHub with the repository's secrets;
- the Worktree has uncommitted work, or the branch moved after the Run's last Step that changes files;
- a check failed, or the checks took over 60 minutes.

It merges only the exact commit it looked at. No setting turns these off. You can still press Merge yourself, except on a conflict.

**It waits for checks** unless the Project's **Wait for checks** is off. If none has appeared after about a minute, it takes it that there are none and merges. Checks that have passed count only after the same minute, so that a slower check has time to appear.

**Always through a Pull request, into the default branch**, by the method the Project sets: merge commit by default, squash or rebase, among those the repository allows. cdeck deletes no branch.

## Considered Options

- **Opening the draft automatically after a Run**: one press fewer, but the next Task still waits for the merge, and code nobody has read is pushed for no gain.
- **Merging whenever a Run Completes, by a setting for each Track**: nothing to add to Workflow files, but it would merge blocked and failing work.
- **The Merge step alone, with no switch**: one key fewer, but copying someone's Workflow file would be enough to have code merged unread.
- **A target branch setting, such as `dev`, with a button to promote it**: cdeck follows the branch `origin` names as its default, so making `dev` the default on GitHub gives the same with nothing to build, and `Closes #N` goes on working. A second idea of where work lands would touch Worktrees, Evidence, conflicts and blockers.
- **GitHub's own auto-merge**: it would do the waiting, but it has to be allowed in the repository, isn't there for every private one, and merges at once where no check is required.
- **Merging locally and pushing**: works without GitHub, but leaves no record and goes around branch protection. ADR-0050 does it for Projects with no GitHub repo only.
- **Letting an Agent resolve conflicts**: fewer stops, but it would settle a disagreement with nobody looking, as ADR-0029 and ADR-0037 turned down. ADR-0038 allows it for a Combine step only, with an opt-in and a Gate, which a Merge step has no place for.

## Consequences

- With the switch on, code nobody has read can reach the default branch. ADR-0013's advice, to review it as you would a stranger's Pull request, then comes after the merge. For text that strangers may have written, a Gate before the Merge step is the protection.
- An Approval that carries over from Triage (ADR-0026) covers a Merge step in the Track's Workflow too.
- The switch is kept in cdeck's database. What reaches cdeck's API from outside a Session can set it, as with the Track picks (ADR-0026).
- A repository whose checks take over a minute to appear can be merged without them, unless GitHub requires them.
- The Task moves to Done only when the Run ends, as reaching Done cancels an Unfinished Run. After a Merge step a Workflow may only have Condition and Notify steps.
- The Merge step is Skipped for a Project with no GitHub repo. The button there merges with git instead (ADR-0050).
- Two Tasks that merge cleanly one after the other can still break each other. Only checks on the default branch would show it.
