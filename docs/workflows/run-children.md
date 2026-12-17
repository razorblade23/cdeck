# Run children

One action on a Parent Task carries out its `ready-for-agent` Child Tasks in the order their blockers set, and combines their work on the Parent Task's branch. You confirm the plan once. The decision and its reasons are in ADR-0037; terms are those of `GLOSSARY.md`. For the steps it is made of, see [Delegating](spec.md#delegating-adr-0024), [Joining](spec.md#joining-adr-0024) and [Combining](spec.md#combining-adr-0029) in the Workflow spec.

## Using it

**Run children** is a button in the panel of a Parent Task that has an open Child Task, under the heading **Child Tasks**, and an icon in its Card's action bar, in the desktop and the phone layout. It opens a dialog that shows:

- the Child Tasks that will be carried out, in order, each with its text as its Run will hold it (body, Notes and, for a Linked Task, its Issue's Comments) and the Child Tasks it builds on;
- the Child Tasks left out, each with its reason;
- the Workflows to choose from, with the one you chose last in this Project first.

**Run children** in the dialog begins the Run. Nothing else does: an Agent can't.

## What is carried out

The set is the direct Child Tasks of the Parent Task, Local or Linked, that are open and have the Label `ready-for-agent`. A Child Task is left out if it:

- is in Done;
- has no `ready-for-agent` Label;
- has a live Session, a Claim by a Session or an Unfinished Run;
- is itself a Parent Task with open Child Tasks;
- is Blocked by a Task that is neither in the set nor in Done;
- is Blocked by a Child Task that is left out. The reason names the cause, down the graph;
- is a Linked Task whose Issue can't be read or is not open.

A blocker in Done adds no base: its work is taken to be in the default branch.

The order is by blockers, and otherwise the order the Child Tasks were made. A Child Run waits for the Child Runs of all its blockers to Complete and builds on all of them (see [Delegating](spec.md#delegating-adr-0024)).

## The Workflow

You choose one Workflow for the whole set. It is offered if a Delegate step may name it (it has no Delegate step of its own, can't change a Track and names the Project) and it can run on every Child Task in the set: one with an Issue step is ruled out if any of them is a Local Task, and one with a step that changes files where Parallel Sessions are off. The choice is remembered for the Project and offered first next time. The Run holds the Workflow as it was when you confirmed: an edit of its file after that is not in the Child Runs.

## The Run

Run children begins an ordinary Run on the Parent Task, with the name **Run children** and a definition cdeck supplies in code: delegate, join, combine and notify. Its Run page, outline, Desk entries, Cancel, Retry and Accept are those of any Parent Run, and each Child Run is an ordinary Child Run. The Parent Run's Delegate step takes the Child Tasks and their text from the Run itself.

**Your confirmation is the Approval** of the Parent Run and of every Child Run, which records it as the confirmation of Run children. A Child Run holds the text that was shown. A Linked Child Task holds its Issue as it was read for the dialog, its Comments included, and nothing begins if that changed.

The Combine step's result lists the Child Tasks it combined (`combined`, with each `task_id`), which is how the Child Tasks are known when the combined Pull request is merged: that moves them to Done, and then the Parent Task ([Done when the Pull request was merged](../board.md#done-when-the-pull-request-was-merged)).

## When it is refused

- **Parallel Sessions are off** in the Project (`parallel_sessions_off`): every Child Run and the Combine step need a Worktree.
- **The Parent Task has an Unfinished Run** (`run_unfinished`), or is in Done (`task_done`) or Blocked (`task_blocked`) by a blocker not in Done. Dispatch queues a Blocked Task's Run instead; Run children is refused, and a blocker in Done whose branch isn't merged yet doesn't refuse it.
- **Nothing can be carried out** (`nothing_to_run`). The dialog shows why for each Child Task.
- **No Workflow can run on every Child Task** (`no_workflow`), or the one sent is not among those offered (`workflow_not_offered`).
- **The plan changed** (`plan_changed`): the Child Tasks, their text, Labels or blockers are not what the dialog showed. Nothing begins, and the dialog reads the plan again. The plan is checked with other changes locked out, against a digest of everything shown.

## The calls

- `GET /api/tasks/{id}/run-children`: the plan, with a `digest`, a `refusal` where there is one, and the Workflows offered.
- `POST /api/tasks/{id}/run-children` with `workflow_id` and `digest`: begins the Run and answers with it. Refused for an Agent.
