# Run children

One action on a Parent Task carries out its `ready-for-agent` Child Tasks in the order their blockers set, and combines their work on the Parent Task's branch. You confirm the plan once. The decision and its reasons are in ADR-0037; terms are those of `GLOSSARY.md`. For the steps it is made of, see [Delegating](spec.md#delegating-adr-0024), [Joining](spec.md#joining-adr-0024) and [Combining](spec.md#combining-adr-0029) in the Workflow spec.

## Using it

**Run children** is a button in the panel of a Parent Task that has an open Child Task, under the heading **Child Tasks**, and an icon in its Card's action bar, in the desktop and the phone layout. It opens a dialog that shows:

- the Child Tasks that will be carried out, in order, each with its text as its Run will hold it (body, Notes with their Categories and Superseded marks and, for a Linked Task, its Issue's Comments) and the Child Tasks it builds on;
- the Child Tasks left out, each with its reason;
- the Workflows to choose from, with the one you chose last in this Project first;
- the choice **Merge when all children are done**, [below](#merging-when-all-children-are-done);
- a checkbox to [let an Agent resolve conflicts](#letting-an-agent-resolve-conflicts), unticked each time the dialog opens.

**Run children** in the dialog begins the Run. Nothing else does: an Agent can't.

## What is carried out

The set is the direct Child Tasks of the Parent Task, Local or Linked, that are open and have the Label `ready-for-agent`. A Child Task is left out if it:

- is in Done;
- is in [Intake](../board.md#intake) (`task_in_intake`): take it on first;
- has no `ready-for-agent` Label;
- has a live Session, a Claim by a Session or an Unfinished Run;
- is itself a Parent Task with open Child Tasks;
- is Blocked by a Task that is neither in the set nor in Done;
- is Blocked by a Child Task that is left out. The reason names the cause, down the graph;
- is a Linked Task whose Issue can't be read or is not open.

A blocker in Done adds no base: its work is taken to be in the default branch.

A Child Task in Done is only listed, and never counts as left out for [Merge](#merging-when-all-children-are-done), so the rest of a set can be run and merged. Its work is in the Pull request only if its branch was merged into the default branch before, or is on the Parent Task's branch: a Child Task you moved to Done whose branch was never merged is not in the Pull request, and nothing here merges it.

A Child Task [in Intake](../board.md#intake) is listed as left out until you take it on. It doesn't count as an open Child Task, so it doesn't keep you from Merging, and a Parent Task with no other Child Tasks offers no Run children.

The order is by blockers, and otherwise the order the Child Tasks were made. A Child Run waits for the Child Runs of all its blockers to Complete and builds on all of them (see [Delegating](spec.md#delegating-adr-0024)).

## The Workflow

You choose one Workflow for the whole set. It is offered if a Delegate step may name it (it has no Delegate step of its own, can't change an Assessment and names the Project) and it can run on every Child Task in the set: one with an Issue step is ruled out if any of them is a Local Task, and one with a step that changes files where Parallel Sessions are off. The choice is remembered for the Project and offered first next time. The Run holds the Workflow as it was when you confirmed: an edit of its file after that is not in the Child Runs.

## The Run

Run children begins an ordinary Run on the Parent Task, with the name **Run children** and a definition cdeck supplies in code: delegate, join, combine and notify (with a merge step between combine and notify if you chose Merge, and `resolve: {}` on the combine step and on the Delegate step if you chose to let an Agent resolve conflicts). Its Run page, outline, Desk entries, Cancel, Retry and Accept are those of any Parent Run, and each Child Run is an ordinary Child Run. The Parent Run's Delegate step takes the Child Tasks and their text from the Run itself.

**Your confirmation is the Approval** of the Parent Run and of every Child Run, which records it as the confirmation of Run children. A Child Run holds the text that was shown. A Linked Child Task holds its Issue as it was read for the dialog, its Comments included, and nothing begins if that changed.

The Combine step's result lists the Child Tasks it combined (`combined`, with each `task_id`), which is how the Child Tasks are known when the combined Pull request is merged: that moves them to Done, and then the Parent Task ([Done when the Pull request was merged](../board.md#done-when-the-pull-request-was-merged)).

## Merging when all children are done

The dialog has one more choice, **Merge when all children are done**, unticked every time the dialog opens and never remembered. Ticked, the definition has a [Merge step](spec.md#merging-adr-0042) between the Combine step and the Notify step, and your one confirmation carries the whole chain through to the default branch: the Child Runs, the Combine step, the merge of the Parent Task's Pull request, and then the Parent Task and the Child Tasks that were combined in Done, with a Run waiting on the Parent Task begun at once, as for any [merge](../board.md#done-when-the-pull-request-was-merged). The Approval you gave covers the merge.

It can be chosen only when the Merge step would merge. Otherwise the box is disabled and the dialog says why (`merge_unavailable` of the plan, with its `reason` and `message`):

- `switch_off`: the Project's switch **Let Runs merge without you** is off. Turn it on in Edit project.
- `no_repo`: the Project has no GitHub repo.
- `track_off`: the Parent Task, a Child Task to be carried out or one whose work is in the Parent's branch already is on a [Track that may not merge without you](tracks.md#may-merge-without-you), or is on none. The message names the Task.
- `child_left_out`: a Child Task is left out for another reason than being in Done. The message names it, since a Merge would leave it out of the Pull request.

This is no refusal: Run children can still begin without the Merge. The choice is looked at again when you confirm, with the rest of the plan and with other changes locked out: if the switch was turned off, the repo cleared or a Track stopped allowing it since the dialog showed it, nothing begins (`merge_unavailable`). The Merge step then holds back as any other: it is Skipped, with its reason, if the Combine step left a Child Task out or a Child Task was Cancelled (nothing is merged, and the Task waits To review with its Merge button), and a Merge step in a child's own Workflow is always Skipped as it belongs to a Child Run, so the set ends in one Pull request.

## Letting an Agent resolve conflicts

**Let an Agent resolve conflicts** in the dialog says that an Agent may resolve the Conflicts the Combine step meets (ADR-0038), and the Conflicts a Child Run meets when it merges its blockers' branches (ADR-0049).
After the Combine step a Gate follows, where you keep or refuse what it made.
A Child Run's Resolution has no Gate: its Agent works in a `cdeck:blockers` step and the Child Run goes on.
The Agent has no network and may be unable to run tests.

The Run page shows the Agent's work on the Combine step, an Attempt for each merge that conflicts.
Once all is merged the Run waits [At a Gate](using.md#gates-and-answers): `go` keeps the result, and `no` or Cancel puts the Parent Task's branch back to where it was before the step.
With no Conflict there is neither an Agent nor a Gate.
Unticked, a Conflict fails the Combine step with `combine_conflict`.

- Ticked, the Run's Combine step and its Delegate step both have [`resolve: {}`](spec.md#letting-an-agent-resolve-conflicts-adr-0038), with the defaults.
  Each Child Run keeps a copy of the Delegate step's `resolve:` as it was when the Child Run began.
  Unticked, a Conflict between a Child Run's blockers fails it with `blockers_conflict`.
  No Grants, limits, Agent or model can be chosen here; a Workflow file can set them.
- The choice is held in the Run, so a Retry keeps it.
  The Project doesn't remember it, and it is no part of the plan's digest.

## When it is refused

- **The Parent Task is in [Intake](../board.md#intake)** (`task_in_intake`).
- **Parallel Sessions are off** in the Project (`parallel_sessions_off`): every Child Run and the Combine step need a Worktree.
- **The Parent Task has an Unfinished Run** (`run_unfinished`), or is in Done (`task_done`) or Blocked (`task_blocked`) by a blocker not in Done. Dispatch queues a Blocked Task's Run instead; Run children is refused, and a blocker in Done whose branch isn't merged yet doesn't refuse it.
- **Nothing can be carried out** (`nothing_to_run`). The dialog shows why for each Child Task.
- **No Workflow can run on every Child Task** (`no_workflow`), or the one sent is not among those offered (`workflow_not_offered`).
- **Merge was chosen where it can't be** (`merge_unavailable`): the switch is off, the Project has no GitHub repo, a Child Task is left out, or a Track may not merge without you. Nothing begins.
- **The plan changed** (`plan_changed`): the Child Tasks, their text, Labels or blockers are not what the dialog showed. Nothing begins, and the dialog reads the plan again. The plan is checked with other changes locked out, against a digest of everything shown.

## The calls

- `GET /api/tasks/{id}/run-children`: the plan, with a `digest`, a `refusal` where there is one, the Workflows offered and `merge_unavailable` (null when Merge can be chosen). The choice is not in the digest.
- `POST /api/tasks/{id}/run-children` with `workflow_id`, `digest` and optionally `merge` and `resolve_conflicts` (each false unless said): begins the Run and answers with it. Refused for an Agent, whatever it sends.
