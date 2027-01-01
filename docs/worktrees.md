# Parallel Sessions

**Parallel Sessions** is a switch on a Project, off by default, that gives each of its Tasks a **Worktree**: a checkout of its own, on its own branch, which the Task's Sessions run in. With it on, several Tasks of one Project can have a Session at once, with no cap of its own; the WIP limit applies as before, and a Task still has at most one Session.

## The switch

Turn it on under **Edit project**; a new Project has it off. It needs a working directory in the checkout of a git repository, and is shown as unavailable, with git's reason, for the saved working directory of any other Project, so save a new directory before switching it on. While it is on, changing the working directory to one that is not in a git repository is refused: switch it off first, which can be saved together with the new directory. You can change the switch at any time, and live Sessions keep running where they are.

A Task in [Intake](board.md#intake) gets no Worktree: whatever would make one is refused there.

With it on, the first **Start** or **Resume** of a Task makes its Worktree, and no other Session is stopped or stands in its way, not even one still running in your main checkout from before. With it off, no Worktree is made, but a Task that has one keeps using it. A Task without one runs in the Project's working directory. New Starts and Resumes are then refused while another Task of the Project has a Session, whether in a Worktree or in the main checkout; if there are several, **Stop them and continue** names and stops them all.

## Changing the working directory, and archiving

A Project keeps its working directory for as long as it has a Worktree. Saving a different one is refused, naming a Task that has a Worktree and where it is, and nothing else in that edit is saved; this is so with the switch off too. Saving the same directory, and changing anything else, is not refused. Without a Worktree the directory can be changed as usual. It also can't be changed while a Start or Resume of one of the Project's Tasks is under way, as that may be making a Worktree, or while a Worktree of the Project is being removed: try again once it is over.

A Worktree whose directory you deleted yourself doesn't block the change, which forgets it: the Task's next opening that needs a Worktree makes one. cdeck then also removes the registration your repository still has of that directory. One it can't remove, as a locked one, is left and doesn't block the change either. When a Worktree is [made again](#recreating-a-deleted-worktree) with the branch such a registration holds, cdeck removes it then if it can; a locked one refuses that opening with git's reason (see `git worktree unlock`). A broken one, whose directory is still there, does block it. cdeck forgets the Task's branch only if git confirms that the new directory is in another repository than the old one. Otherwise it remembers it, also when git can't tell, as when the old directory is gone or the new one is in no repository: a later Worktree of the Task uses that branch if the repository has it, and makes a new one if not. No branch is deleted from git.

A Project with Worktrees can be archived on the same terms as any other, when none of its Tasks is in Now or has a live Session, and its Worktrees and branches are left as they are.

## Where Worktrees and branches are made

cdeck makes a Worktree with `git worktree add`, in a directory of its own in `$XDG_DATA_HOME/cdeck/worktrees`, or else `~/.local/share/cdeck/worktrees`, outside your repository. Its branch is named `T-<task number>/<title>`, such as `T-42/fix-the-login`, the title cut short and reduced to lowercase ASCII letters, digits and hyphens, with a number added if that name is taken, as it may be when another Project that shares the repository has a Task of the same number and title. A title with none of those letters or digits gives `T-<task number>` alone; where the repository has a branch of just that name, git can't make one under it, so another Task of the same number gets `T-<task number>-<title>`. The directory is named after the branch, without the `cdeck/` of an older one, with hyphens for slashes and a random suffix. A Task that already has a branch keeps it, also one named `cdeck/<task number>-<title>` by an earlier cdeck. A new Worktree takes over no existing branch, directory or Worktree; only a [recreated](#recreating-a-deleted-worktree) one uses the branch its Task already has. Your repository's git hooks run as for any `git worktree add`.

The new branch starts from the default branch of the remote `origin`, which cdeck fetches first, so a Worktree starts from up-to-date code and not from what your main checkout has checked out. cdeck asks `origin` which branch is its default, or, if it can't be asked or doesn't say, goes by the repository's `origin/HEAD`. The branch starts from the commit at `HEAD` of the Project's working directory instead when there is no `origin`, the fetch fails, or the default branch is unknown or not among those fetched. The fetch and the question are each given up after 60 seconds, and cdeck answers no password or passphrase prompt, so a remote that needs one counts as unreachable.

A new Worktree holds what is committed on that branch: uncommitted changes, untracked files and ignored files, such as installed dependencies, stay in your main checkout. To have ignored files such as `.env` copied, list them in a `.worktreeinclude` file at the top of your main checkout, in the pattern syntax of `.gitignore`:

```
.env
.env.local
config/secrets/
```

Only files that git ignores **and** `.worktreeinclude` matches are copied, as they are in your main checkout at that moment. A symbolic link is copied as a link, not followed. A file the new Worktree already has is not overwritten, and files of a repository nested inside yours are left. Without a `.worktreeinclude` nothing is copied. If a file can't be copied, as when it is unreadable or a committed link would put it outside the Worktree, no Worktree is made. Nothing is copied into a Worktree after it is made. cdeck runs no setup commands and links no directories.

If the working directory is a subfolder of the repository, Sessions run in the same subfolder of the Worktree, and are refused if the Worktree has none, as when nothing in it is committed. [Starter skills](sessions.md#settings) are still listed from the Project's working directory, so a skill that is not committed there may be offered and be unknown in a Worktree.

## In the Task panel

The Task panel of a Task that has a Worktree has a **Worktree** row, which shows the branch and unfolds. In it are the **Worktree directory** and the **Worktree branch**, each with a **Copy** button, and [**Remove Worktree**](#removing-a-worktree), with the switch off too. The row is open at first while the Worktree holds unfinished work, which is said under it whether it is folded or not. Should copying fail, the text is left selected, to copy by hand. The directory is the top of the Worktree, also when Sessions run in a subfolder of it, and the branch is the one the Worktree was made on, even if you have switched branches inside it since. A Task without a Worktree has no such row.

## Opening a Pull request

**Merge** is a button in the Task panel of a Task that has a Worktree, under its **Worktree** row, folded or not, and in the [Run page](workflows/using.md#the-run-page) of a Run that reached a Step that changes files. It works for any Task with a Worktree branch, whether or not it has had a Run. Its dialog merges the Task's Pull request (see [Merging a Task](#merging-a-task)) or only opens one, as a draft, with **Open draft**. Only you press either.

The dialog has the **Title**, filled with the Task's, and the **Description**: `Closes #N` for a Linked Task, followed by the text a step of the Task's Workflow [wrote as the description](workflows/spec.md#writing-the-pull-requests-description-adr-0067). Where there is none, or it [no longer counts](workflows/spec.md#writing-the-pull-requests-description-adr-0067), the `summary` of each step that changed files follows instead. For a Parent Task whose latest Run has a [Completed Combine step](workflows/using.md), the Description has `Closes #N` for the Parent Task's Issue and for each combined Sub-issue, one per line. Where no step wrote the rest, it then holds, in order: the combined Sub-issues as `#<number> <title>` (a Child Task made by a Task step as `T-<number> <title>`); a **Not included** list of the left-out Sub-issues the same way, with no `Closes` (absent when none were left out); a **Conflicts resolved by an Agent** list, with the two branches of each Conflict, its files and any other file the Agent changed (absent when an Agent [resolved none](workflows/spec.md#letting-an-agent-resolve-conflicts-adr-0038)); and then the summaries, as above. Merging that one Pull request closes them all, and the Child Tasks keep their own branches, Worktrees and buttons. Edit both as you like; a title is required. **Open draft** pushes the Task's branch as it is to `origin`, never forcing, and opens a draft Pull request against the default branch of the Project's GitHub repo, as the user `gh` is logged in as. Uncommitted changes or untracked files in the Worktree only bring a warning: they are not in the Pull request, as cdeck never commits or stashes for you.

While the Task has its Worktree, if GitHub already shows an open Pull request for the branch, a **Pull request** link is shown beside the button, and **Open draft** is not offered. The Card shows the link too, once cdeck has found or made the Pull request. cdeck asks GitHub only when the Task panel or Run page shows the action, so until then a link on a Card may be of one since merged or closed.

For a Project with no GitHub repo, **Open draft** and the Pull request link are not offered, and **Merge** [merges with git](#merging-a-task-with-git). The action is disabled, with the reason, when:

- the Task has an unfinished Run (Queued, Running, At a Gate or Asking);
- a [cancelled Agent step on the Task is still stopping](workflows/using.md#a-cancelled-step-that-is-still-stopping), as its Agent may still be committing to the branch;
- the branch has no commits that the default branch lacks, or cdeck can't tell (if the Worktree also holds uncommitted work, the reason says so: commit it first);
- the Worktree's directory is gone;
- on the Run page, the Task no longer has a Worktree.

These reasons hold where a Pull request is already open too, as they do for Merge.

If GitHub can't be asked about the branch, that is said in its place. A push that fails, as when the remote branch has diverged or you lack the rights, opens nothing. If the push succeeds and GitHub then refuses the Pull request, the branch stays pushed. Opening one moves no Card, labels no Issue and changes nothing about when the Worktree is removed.

## Merging a Task

**Merge** is the main button of the dialog above, with **Open draft** beside it ([ADR-0042](adr/0042-cdeck-merges-a-pull-request-by-your-press-or-a-merge-step.md)). It is for any Task with a Worktree branch, whether a Run or a Session worked on it. For a Project with no GitHub repo it [merges with git](#merging-a-task-with-git) instead, and is hidden for a Task with no branch. An Agent may not press it (`agent_forbidden`).

Looking at the dialog reads and writes nothing: while it reads it says "Looking at the branch and asking GitHub…" with the loading ring, and if GitHub can't be asked it says that, with **Look again**. It asks GitHub its questions all at once, and git its own one after another beside them, rather than waiting for one answer after another. Its focus starts on **Cancel**, as a Merge can't be taken back, and Enter in a field sends nothing. It shows:

- the state of the **checks** of the open Pull request's head: none, running, passed or failed (or that GitHub could not be asked);
- the **warnings**: changes under `.github/` (or a diff of the branch that could not be read), uncommitted or untracked work in the Worktree, checks still running, a failed check, and, for a Child Task, a Parent Run that is not finished yet (merging then brings the Child Task's work into the default branch before the Parent Task's). Each is shown and you can still Merge;
- the **merge method**: the ones the repository allows, starting at the Project's [Merge method](#the-merge-method) (the first the repository allows, if it no longer allows that one), which you may change for this Task alone: the Project keeps its own. If GitHub can't be asked which are allowed, all three are offered and GitHub decides at the merge.

**Why the Run is or isn't ready** stands at the top of the dialog, from the Task's newest Run ([ADR-0073](adr/0073-a-run-is-ready-to-merge-when-it-reaches-its-merge-step-and-cdecks-checks-pass-there.md)), as on the [Run page](workflows/using.md#is-it-ready-to-merge). Where the Run is [not ready](workflows/spec.md#ready-to-merge-adr-0073), the reason comes first and the button is **Merge anyway** in place of **Merge**. No reason is asked of you, and the press is otherwise the same, with the same refusals. Below the list are the findings as counts in one line, naming only those still open and those you overruled.

A press of **Merge anyway** that merged adds one Note to the Task, by cdeck and of the [Category](comments.md#categories-and-superseded-notes) `report`: the commit that went in, why the Run was not ready, and the findings still open. It makes no Tasks of those findings. A refused press adds none, and neither does **Finish Task**. A commit made since the Run was judged ends the verdict: the list stays, as far as known, and the button is **Merge**. A Task with no Run, or whose newest Run has nothing to show, has no list.

Merge is **refused**, with the reason, when the branch conflicts with the default branch ([let an Agent resolve it](#let-an-agent-resolve-a-conflict), or resolve it in a Session, then merge), when the open Pull request does not merge into the default branch (merge that one on GitHub), and for each reason the action is disabled for above (an unfinished Run, a step still stopping, no new commits, the Worktree gone). A Pull request that is already open, draft or not, is merged as it is: its title and description are not asked for, GitHub keeps its own, and **Open draft** is not offered.

Merge pushes the branch as it is, never forcing, opens the Pull request ready for review (or marks the draft as ready) and merges it by the method, telling GitHub which head commit it expects: the one the dialog was shown. If the branch moved since, or GitHub's copy differs, nothing is merged and the dialog says so. A refusal by GitHub (a required check, a rule, a stale head) is shown in GitHub's own words and the Task stays as it was. A request GitHub takes but does not make (a merge queue, auto-merge: `gh pr merge` exits 0 without merging) is refused in words saying so when GitHub answers that the Pull request is still open: nothing is recorded, and once GitHub merges it a Sync finishes the Task. Only a GitHub that could not be asked leaves the merge taken as made. cdeck never deletes a branch and never uses administrator rights, auto-merge or a merge queue's bypass to pass a rule.

While it works, the button says **Merging…** (**Finishing…** for Finish Task) and a line with the loading ring above the buttons says what is under way: pushing the branch, opening the Pull request and merging it; merging the open Pull request, marking the draft ready first where it is one; or finishing the Task. After 10 seconds the line also says how long it has taken. **Open draft** says the same while it pushes and opens the draft. A press does not read the checks again, as they never refuse it and the dialog has shown them.

If the branch moves while the dialog is open (as on the [Run page](workflows/using.md#the-run-page), which stays open while a Session works), nothing is merged: the dialog says so and reads again, keeping what you typed, and Merge is pressed again for what it now shows. If GitHub already merged the head, the dialog says so and its button is **Finish Task**, which only finishes the Task. What a merge that did not finish the Task said stays under the button after the dialog is closed.

After a merge cdeck reads the merged Pull request back and finishes the Task as a [Sync does](board.md#done-when-the-pull-request-was-merged), its combined Child Tasks included, in the Project's Sync turn. It removes the Worktrees of Tasks that went to Done, as a Sync does, and has the Queue looked at, so that a Run that waited for the Task begins with no Sync. A Sync afterwards finds nothing left to do. Moving the Task to Done cancels its unfinished Run, which is why a Merge is refused while one is unfinished.

Where reading the merged Pull request back fails, the merge stands, the dialog says the next Sync will finish the Task, and it does. A Parent Task with Child Tasks still open is merged but not finished, as in a Sync, and the dialog says so. If GitHub merged but its answer was lost, a second press finds the Pull request already merged at that head and finishes the Task without merging again.

### Let an Agent resolve a Conflict

Where Merge is refused for a Conflict with the default branch, the dialog offers **Let an Agent resolve it**, for a branch a Run made and one you made in a Session, with a GitHub repo or without ([ADR-0068](adr/0068-a-merge-steps-conflict-may-be-resolved-by-an-agent-and-agents-are-told-of-parallel-work.md)). It begins a Run of cdeck's own, **Resolve the Conflict**, and the dialog then offers **Open the Run**. That Run [resolves and tests as a Merge step does](workflows/spec.md#resolving-a-conflict-by-hand): the default branch is merged into the Task's branch, an Agent resolves the Conflict, cdeck commits and runs the Verify commands. It **pushes nothing and merges nothing**: once it has ended, look at the branch and press **Merge**. With no GitHub repo the default branch is what a [Local merge](#merging-a-task-with-git) goes into.

Where an Agent can't resolve it now, the dialog says why in place of the button:

| Reason | What it takes |
| --- | --- |
| A live Session on the Task (`live_session`) | End it. An Agent never changes files under you. |
| Uncommitted or untracked files in the Worktree (`worktree_dirty`) | Commit or discard them. |
| A Conflict in `.claude/`, `.codex/`, `.agents/`, `.mcp.json` or `.github/` (`conflict_only_yours`) | Resolve it yourself in a Session. |
| **Parallel Sessions** are off (`parallel_sessions_off`) | Turn them on: the Agent works in the Task's Worktree. |
| The open Pull request merges into another branch (`wrong_base`) | Merge it on GitHub. |
| The Task is in Done (`task_done`) | Move it out of Done. |

A press is refused too with an unfinished Run (`run_unfinished`), where there is no Conflict (`no_conflict`), where git can't tell (`conflict_unchecked`), where the branch or its Worktree can't be used (`resolve_unavailable`) and where the branch moved as you pressed (`branch_moved`). An Agent may not press it (`agent_forbidden`). Over the API it is `POST /api/tasks/{id}/merge/resolve`, which answers with the Run's `run_id`; `GET /api/tasks/{id}/merge` says in `resolve` whether it is offered and why not.

Where the branch holds a Resolution that the default branch lacks, and nothing tested its newest commit, the dialog says **Not tested** (`resolution_tested` in the assessment). Tested means the Verify commands passed on that very commit, or a GitHub check succeeded on it (skipped and neutral ones don't count); a commit of yours on top is not tested by what tested the one below it. This counts a Merge step's Resolutions too, such as one it was Skipped over as untested. It is a warning: you can still Merge. A [Merge step](workflows/spec.md#resolving-a-conflict-adr-0068), of this Run or a later one, does not merge such a commit.

### Merging a Task with git

A Project with no GitHub repo has a **Merge** button too, which makes a **Local merge** ([ADR-0050](adr/0050-a-project-with-no-github-repo-merges-a-task-with-git.md)). A Project with a GitHub repo has no such choice. The dialog is the same one, with no title, description, checks, merge method or **Open draft**. It says which branch it merges into, and whether it pushes to `origin` and to which host (the host of the remote's URL), and, while it works, "Merging into main…" or "Pushing main to origin…".

- **With no `origin`** the merge goes into the branch the main checkout has checked out. It is refused, with the reason, when that checkout's `HEAD` is detached or is the Task's own branch. The merge is a fast-forward of the checkout to a new merge commit: its files are updated, and uncommitted changes that don't overlap are kept. If they overlap, nothing is merged and the message says to commit or stash your changes in that directory, then merge: cdeck never commits, stashes or discards them. A live Session in that checkout does not refuse it: the dialog warns that the merge will change its files under it.
- **With an `origin` that is not on GitHub** the merge goes into `origin`'s default branch, fetched first, and the new commit is pushed to it, never forcing. The Task's branch is not pushed, and the main checkout is not touched. A push that is refused, or an `origin` that can't be reached, merges nothing and shows git's words.
- The merge is always a commit with two parents, even where the target has not moved: `Merge branch '<branch>' (T-<n> <title>)`. There is no squash or rebase, and the Project's Merge method does not apply. A conflict with the target refuses the press ("Resolve it in a Session, then merge"), changing no ref and no file.
- The refusals that hold for a Pull request hold here too (an unfinished Run, a step still stopping, no new commits, the Worktree gone, a branch that moved since the dialog was shown). Uncommitted or untracked work in the Task's Worktree is a warning, as is a Child Task's Parent Run that is not finished yet. There is no warning for `.github/`.
- The Task is finished as after a merged Pull request: it goes to Done with its combined Child Tasks, its Worktree is removed and the Queue looks again, so that a Run waiting for it begins. The merge and its time are recorded as cdeck's own, which frees the Run ([Unmerged blockers](board.md#unmerged-blockers)). A Parent Task with Child Tasks still open is merged but not finished.
- Where there is no `origin`, the default branch the new-commits check, the conflict check and the diff read is that checked-out branch.

### The Merge method

**Edit project** has a **Merging** heading with the choice **Merge method**: merge commit (the default for every Project, existing ones included), squash or rebase. The repository decides how it wants to be merged, so you set it once for a Project instead of at every press. The Merge dialog starts at it, and so do the [Merge steps](workflows/spec.md#merging-adr-0042) of Runs. Above it is the switch **Let Runs merge without you** (off by default; see [Merging by itself](workflows/using.md#merging-by-itself)).

- The choice offers only the methods the repository allows. They are read from GitHub when Edit project is opened, and only then: the form opens at once and the choice fills in when GitHub answers, and saving never asks GitHub at all. If GitHub can't be asked, all three are offered and the form says so; GitHub decides at the merge.
- If the saved method is no longer allowed, it is still shown, marked **no longer allowed**, with a note of the method the dialog starts at instead (the first the repository allows). Choose another to stop seeing the note.
- For a Project with no GitHub repo the choice is unavailable, with the reason, and the API refuses to set a method (`project_without_repo`). A [Local merge](#merging-a-task-with-git) is always a merge commit. Clearing the repo later leaves the saved method.
- Any other value than `merge`, `squash` or `rebase` is refused (`merge_method_unknown`). An Agent may not set it (`agent_forbidden`).

### Letting Runs merge without you

**Edit project**'s **Merging** heading also has the switch **Let Runs merge without you**, off for every Project. With it on, a Run that reaches a [Merge step](workflows/spec.md#merging-adr-0042) merges its Task's branch through its Pull request by the Project's merge method, with the same module as the button. The step holds back rather than guesses: it Fails where the button only warns (changes under `.github/`, uncommitted work, a failed check, a branch that moved after the Run's last step that changes files, and whatever git or GitHub could not tell), and on a conflict, as the button is refused. The step waits for running checks, unless **Wait for checks** (on by default, next to the switch) is off: see [Waiting for checks](workflows/spec.md#waiting-for-checks). The Run is then listed under Needs you, and a Retry takes the branch as it then stands, testing it again first where it [moved since the tests](workflows/spec.md#retry-after-the-branch-moved).

- The switch is unavailable, with the reason, for a Project with no GitHub repo, and the API refuses to turn it on (`project_without_repo`); clearing the repo later leaves the saved value, and the step is Skipped anyway. An Agent may not set it (`agent_forbidden`).
- The Task is finished once the Run has ended, however it ended, as a Merge from cdeck finishes it. A Sync that sees the merge while the Run is going leaves the Task alone.
- Only a Merge step of a Run, not of its Child Runs, merges; see the spec for the rest.

### Working through a `dev` branch

cdeck has no setting for the branch that work goes into: it follows the one `origin` names as its default. To collect work on a branch such as `dev` before it reaches `main`, make `dev` the default branch on GitHub. New Worktrees then start from it, Pull requests go into it, a merge into it frees the Runs that [wait for it](board.md#unmerged-blockers), and `Closes #N` closes the Issue when it is merged there. Bring `dev` into `main` yourself, with a Pull request on GitHub.

## Reuse and Resume

A Task has one Worktree, and every later Session of it runs there, with the uncommitted changes the last one left. Its branch is fixed when it is made: renaming the Task changes nothing, and if you switch branches inside the Worktree, cdeck leaves it so.

**Resume** of a conversation begun in the main checkout makes a Worktree and continues the conversation there. Uncommitted changes in the main checkout stay there.

cdeck removes the Worktree of a Task that is [Done](#removal-on-done), if nothing would be lost, and that of a Task you [delete or Dismiss](#deleting-or-dismissing-a-task-with-a-worktree), asking before unfinished work is discarded. Remove any other you no longer need with [**Remove Worktree**](#removing-a-worktree). A Task whose Worktree directory is there but broken, or belongs to another repository than the working directory's, is refused a Start or Resume, with the reason, and never runs in your main checkout instead.

## Removal on Done

A Task that enters **Done** has its Worktree removed if it holds no [unfinished work](#removing-a-worktree) and the Task has no live Session, with the switch on or off. This is so however it gets there: a move on the board or in the Focus view, a Swap that sends it to Done, or a Sync of its closed Issue. As with **Remove Worktree**, the ignored files go with the directory, the branch is kept, and a directory you deleted yourself is only forgotten. A move that is refused or fails removes nothing.

A Task that leaves Done while cdeck is checking its Worktree for unfinished work keeps the Worktree. One moved out of Done while git is already removing the Worktree may still lose it.

With unfinished work, or if cdeck can't check, the move still succeeds, the Worktree is kept, and the Task panel says that it holds unfinished work, for as long as the Task is in Done. The Worktree is also kept, without that note, if git refuses the removal, as for a locked one, and while cdeck can't tell which Sessions are live.

While a [cancelled Agent step is still stopping](workflows/using.md#a-cancelled-step-that-is-still-stopping) on the Task, as just after a move to Done cancelled its Run, the Worktree is kept, and cdeck tries the removal once on the same terms when the step has stopped. It notices that only while it runs, or when it next does, and not with `CDECK_RUN_OBSERVER_ENABLED=false`.

A Task with a live Session keeps its Worktree. When the Session of a Done Task ends, however it ends, cdeck tries the removal once on the same terms: after **Stop**, a move to Done that stops it, or **Stop it and continue**, and when it ends by itself. cdeck notices the latter only while it runs, and not with `CDECK_SESSION_WATCH_ENABLED=false`. For a Task that is not Done, a Session ending removes nothing.

Otherwise cdeck does not look at a kept Worktree again in the background, so the note stays after you have committed or discarded the work: remove the Worktree with [**Remove Worktree**](#removing-a-worktree), which also serves when an attempt was missed. A removal on Done can't go ahead while a Start or Resume, another removal of a Worktree or a change of the working directory is under way in the Task's Project. What calls for it, such as a move, **Stop** or **Sync**, doesn't wait for that: it answers at once, and cdeck makes the attempt in the background once the Project is free, on the same terms. Should cdeck stop before then, the attempt is missed. With the Project free, the attempt is made before the answer, which then takes as long as git does. Either way, open pages are updated when the Worktree is removed or unfinished work is noted, including when the Start or Resume that stopped the Session with **Stop it and continue** is then refused.

## Removing a Worktree

The Task panel of a Task that has a Worktree and no live Session offers **Remove Worktree**, in its **Worktree** row, with the switch off too. It removes the Worktree's directory, with the files git ignores in it, such as installed dependencies, and keeps the Task's branch: no removal deletes a branch. The Task then has no Worktree. With the switch off its next Start or Resume runs in the main checkout; with it on, that makes a Worktree again with the Task's branch, as [after a deletion](#recreating-a-deleted-worktree). A Project whose Worktrees have all been removed can change its working directory.

A Worktree holds **unfinished work** if it has uncommitted changes or untracked files (ignored files don't count), or commits that no local branch contains (a tag or remote-tracking branch doesn't count) and that are held by one of these: a detached `HEAD`; the autostash of a rebase or merge; the record of the commit where a rebase or bisect in progress began; or one of the Worktree's own refs (`refs/worktree/*`, `refs/rewritten/*`, `refs/bisect/*`). It also holds unfinished work if cdeck can't check, as when git fails or the repository is gone. Commits that only `ORIG_HEAD` or another such pseudo-ref holds don't count, as ordinary commands such as a rebase leave those behind. cdeck asks before discarding unfinished work, and removes nothing if you decline. A Worktree whose directory you deleted yourself holds nothing to lose: removing it needs no confirmation, and only forgets it and removes your repository's registration of it. cdeck removes a Worktree through the repository its `.git` file leads to, so removal works also when the Project's working directory is gone, as a folder your main checkout no longer has. Only if that repository is certainly gone, as when it was moved or deleted, does a confirmed removal delete the directory itself; if git can't be asked for another reason, such as a broken config or a timeout, the removal is refused with git's reason.

A Worktree directory that has lost its `.git` file leads to no repository, so it counts as holding unfinished work. A confirmed removal then asks the repository of the Project's working directory: if that has this exact directory registered as a Worktree, and not locked, cdeck deletes the directory and that registration, keeping the branch. Otherwise nothing is deleted. If the registration is locked, unlock it (see `git worktree unlock`). If the repository doesn't have the directory registered, as after `git worktree prune`, or can't be asked, as when the working directory is missing, delete the directory by hand; **Remove Worktree** then only forgets it. If the directory fails to delete, the Task keeps its Worktree, though part of the directory may be gone.

The removal is refused, with the reason, while an Agent step is running on the Task, a [cancelled one still stopping](workflows/using.md#a-cancelled-step-that-is-still-stopping) included, while the Task has a live Session, and while cdeck can't tell which Sessions are live, even if you confirmed. It is also refused while a Start or Resume in the Project, another removal of one of its Worktrees or a change of its working directory is under way: try again once it is over. A Start or Resume asked for during a removal waits for it. If git refuses the removal, as for a locked Worktree (see `git worktree unlock`) or a file it isn't allowed to delete, it fails with git's reason and the Task keeps its Worktree. A confirmed discard overrides unfinished work but never a lock.

**Link to issue** deletes the Task already holding that Issue, if there is one, so it is refused while that Task has a Worktree, even one whose directory you deleted: remove that Task's Worktree first. It is likewise refused while that Task has a live Session. A refused Link changes nothing.

## Deleting or Dismissing a Task with a Worktree

**Delete** in the Task panel, which dismisses the Issue of a Linked Task, removes the Task's Worktree too, with the switch off as well, and keeps its branch. If the Worktree holds [unfinished work](#removing-a-worktree), cdeck asks a second time before discarding it; confirming that the Task's Session will be stopped does not confirm this. Declining cancels the whole deletion: the Task, its Worktree and its Session stay, and no Issue is dismissed.

A live Session is stopped before the Worktree is removed. cdeck checks for unfinished work before stopping it and again afterwards, so if Claude Code leaves work behind as it stops, you are asked then: the Task and its Worktree stay, and the Session stays stopped.

A Task with a Worktree also can't be deleted while an Agent step is running on it, or a [cancelled one is still stopping](workflows/using.md#a-cancelled-step-that-is-still-stopping): nothing is deleted and no Issue dismissed.

The deletion also fails, deleting nothing and dismissing no Issue, if git refuses the removal, as [for **Remove Worktree**](#removing-a-worktree): a confirmed discard overrides unfinished work but never a lock. A Session already stopped stays stopped, and **Resume** continues its conversation. A Task with a Worktree can't be deleted while a Start or Resume in its Project, a removal of one of its Worktrees or a change of its working directory is under way: try again once it is over. A Start or Resume asked for during the deletion waits for it.

## When Sync closes a Task

**Sync** never deletes a Task: only your **Delete** or **Dismiss** does. An Issue closed as not planned or as a duplicate moves its Task to **Done** as any close does, and gives it the `wontfix` Label as cdeck's, because its Notes and Labels exist nowhere else. A Parent Task with open Child Tasks stays where it is, as for an Issue closed as completed (see [Finishing and deleting a Parent Task](board.md#finishing-and-deleting-a-parent-task)).

The Task's Worktree then follows the rules of any Task in [Done](#removal-on-done): it is removed if it holds no [unfinished work](#removing-a-worktree) and the Task has no live Session, and kept, with a note, otherwise. The branch is kept, and a Session that is live goes on. Sync discards no work. The removal is made once the rest of the Sync is saved, and an error in it fails no Sync. A Sync that fails to apply moves no Task and removes no Worktree.

Reopening the Issue brings the Task back to the bottom of Later if you had taken it on or [an open Task you have taken on is below it](board.md#intake), and otherwise to Intake, as for any closed Issue, and takes off the `wontfix` that Sync gave it. One you or an Agent set stays. A Task that was Blocked by it is told, while it is in Done as `wontfix`, that its blocker was dropped, not done.

An Issue reopened and closed again between two Syncs counts as closed anew, which Sync tells by its close time: its Task moves to **Done**, or stays there, finished at the new close time, and closed as not planned or as a duplicate it has `wontfix`. A Linked Task's title and body follow its Issue whether it is open or closed.

## Recreating a deleted Worktree

If a Task's Worktree directory is gone, as after you deleted it or ran `git worktree remove`, the Task's next **Start** or **Resume** makes it again, with the switch on or off, in a new directory with the Task's branch checked out. The branch is used as it is, even if it has been merged, and Resume continues the Task's conversation there. Nothing is fetched for it. Of what the old directory held, only what was committed comes back; the files `.worktreeinclude` lists are copied from your main checkout, as into a new Worktree. A new branch is made, as for a new Worktree, only if the Task's branch is gone, as looked for in the repository of the Project's working directory.

If the repository still has the deleted directory registered as a Worktree, cdeck removes that registration. When the Task's branch is used, it also removes a registration that holds that branch if its directory is gone, lies in cdeck's own Worktrees directory and is not locked, as one left when a Worktree was removed while the working directory was missing. It removes no other registration and never runs `git worktree prune`. The Start or Resume is refused, with git's reason, if a registration in the way is locked (see `git worktree unlock`) or if the branch is checked out elsewhere, as in your main checkout or in a Worktree outside cdeck's directory.

## When a Start or Resume fails

If the Worktree can't be made or used, the Start or Resume is refused with the reason: the board and the Task stay as they were, and no Session has been stopped. Making one happens after every other check, and can take a while, with the fetch to wait for and, in a large repository, many files to write; `git worktree add` is given up after 2 minutes. Changes you make to the board meanwhile win, as during a launch.

If making the Worktree or launching Claude Code fails, cdeck removes what that attempt made: the new Worktree, with anything written in it meanwhile, and its new branch, unless a commit was added to it. A Worktree and branch that were there before are not touched: after a failed recreation the branch stays, though the deleted directory's registration may be gone, and the Session does not run in your main checkout instead. If a request fails during or after the launch and the new Session can't be stopped, its new Worktree and branch are left, as the Session may still be running there; cdeck's log names them. A failed request never stops the Session of a newer Task that has been given the id of a deleted one. Should the removal fail, or cdeck be killed in the middle of an attempt, a directory and branch may be left behind, which cdeck's log names after a failed removal; the next attempt makes new ones.
