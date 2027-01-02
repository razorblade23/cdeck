# Using Workflows

A **Workflow** is a file of Steps that cdeck carries out on a Task, and a **Run** is one carrying out of it.
This page is about using them in cdeck.
To write one, see the [file format](spec.md#workflow-files-adr-0014) and the [example](README.md); the terms are those of the [glossary](../../GLOSSARY.md#workflows).

A Run never moves a Card, counts toward the WIP limit or stops a Session.
It is about one Task, a Task has at most one unfinished Run (Queued, Running, At a Gate, [At a Join](#child-runs) or [Asking](#asking)), and no Run begins on a Task in Done.

## Dispatch

A Task that is [Blocked](../board.md#blockers) can be Dispatched, and a Trigger's Label can be added to it: the Run [waits in the Queue](#queued-runs) for its blockers.

A Task in [Intake](../board.md#intake) is not Dispatched, by any of the ways below, nor is a Run of it retried: each is refused with `task_in_intake`. Take it on first.

### Take on and Turn down

These are the two ways a Task leaves [Intake](../board.md#intake)
([ADR-0082](../adr/0082-tasks-you-did-not-make-wait-in-intake-until-you-take-them-on.md)), both for
you only: an Agent is refused with `agent_forbidden`. A Task that is not in Intake is refused with
`not_in_intake`. In the pages they are [buttons of the Task panel](../board.md#a-task-in-intake-opened).

`GET /api/tasks/{id}/take-on` is what you read before the press:

- `approved`: the Task's text as it is now, which Take on is held to, as at a Dispatch;
- `comments`: a Linked Task's [Comments](../comments.md#comments) as `GET /api/tasks/{id}/comments`
  gives them, with their times and `hidden_count`, from the same reading of GitHub as `approved`,
  which is where the Task panel gets them; null for a Local Task;
- `kept`: whether the Issue and its Comments are as cdeck read them before, and GitHub was not
  asked;
- `workflow_id` and `workflow_name`: the Workflow that would begin, or null with `no_run_reason`
  saying why none will;
- `takes_along`: the numbers of the Tasks below it that are taken on with it;
- `held_by`: the Tasks a Run would wait for, and `merges_without_you` as on the Dispatch sheet.

cdeck [keeps in memory](../comments.md#comments) the Issue and Comments of a Linked Task in Intake
as it last read them, so that a later reading is answered at once, and
[reads them ahead](../board.md#intake-on-the-board) as you open Intake. The Notes are never kept. With
`?check=true` GitHub is read again, which is what the Task panel asks for behind a kept text, and
what it reads takes the kept text's place. If GitHub can't be read (`github_unreadable`) the kept
text stays; an Issue found closed (`issue_not_open`) keeps none. Requests at the same time for one
Issue share one read of GitHub.

`POST /api/tasks/{id}/take-on` takes that text as `approved`, and `triage` (false for **Take on
without Triage**). It is answered at once, with status 202 and `take_on`, what the Task now says of
it, and it is carried out in the background: you can take on the next Task meanwhile. The press
itself only reads cdeck's database: GitHub, git and tmux are asked afterwards. These are refused at
once:

| Reason | The press |
| --- | --- |
| `agent_forbidden` | is an Agent's |
| `task_not_found` | names no Task |
| `not_in_intake` | is on a Task that is not in Intake |
| `task_in_intake` | is on a Child Task that is in Intake with its Parent Task, which the message names |
| `approval_required` | has no `approved` |
| `already_taking_on` | is on a Task that is being taken on |
| `cdeck_stopping` | arrives while cdeck is stopping |

Then the Task goes to the bottom of Later, or becomes Open under its Parent Task, is recorded as
taken on, and, with `triage`:

| The Task | What begins |
| --- | --- |
| has Child Tasks | nothing; every Task below it in Intake is taken on with it |
| has no Assessment | the Project's Triage Workflow |
| has an Assessment, and its Track [starts when taken on](tracks.md#start-when-taken-on) | the Track's Workflow |
| has an Assessment, and its Track doesn't, or is `human` | nothing |

The move and the Run are saved together. A Workflow that is not picked, missing, invalid or
[can't be used](#dispatch) on the Task doesn't keep it in Intake: the Task is taken on, and
`GET .../take-on` has said beforehand why no Run begins. The Run of a Blocked Task
[waits in the Queue](#queued-runs).

The save of the move is where the Take on ends: the Task is no longer marked, and pages are told right
after it. What follows goes on in the background: Notifications, git checks, making a Worktree and
starting the Run's first step. What goes wrong there shows on the Run, as after a Dispatch, and never
as a Task that was not taken on. A Run whose first step is an Agent or Model step shows Queued until
that step is started.

Until it has moved, the Task stays in Intake, and wherever it is read for a page (the board's
`intake`, the Task, a Parent Task's `children`) its `take_on` says where it stands:

- `{"state": "taking_on"}`: it is being carried out, or waits for its turn, as cdeck carries out 4
  at a time, each keeping its place until what follows its save has been begun;
- `{"state": "not_taken_on", "reason": …, "message": …}`: nothing moved and no Run began. Pressing
  again clears it;
- `null`: nothing was pressed, or the Task has left Intake.

While a Parent Task is being taken on, every Task below it in Intake, at any depth, says
`{"state": "taking_on", "with_number": …}`, with that Parent Task's number. If the Take on fails,
the Parent Task says why and the Tasks below it say nothing, also where one of them had a reason of
its own from before.

| `reason` | Why the Task was not taken on |
| --- | --- |
| `issue_changed` | its text is another than `approved`: the Issue and Comments, read from GitHub again, or the Notes, or a Local Task's title or Body |
| `issue_not_open` | its Issue is no longer open |
| `github_unreadable` | GitHub could not be read |
| `project_archived` | its Project was archived; it says so once the Project is unarchived |
| `database_busy` | cdeck's database stayed busy for about 2 minutes: take it on again |
| `take_on_failed` | something unexpected, which cdeck logs: try again |

While cdeck's database is busy, it repeats the whole Take on from its start, reading GitHub again
for a Linked Task, for about 2 minutes. They are counted from when cdeck begins on it, not from the
press, so the wait for its turn is left out. The Task says Taking on… meanwhile. Only a busy database is
tried again: any other reason ends the Take on at once.

A Take on never goes by kept text: it reads GitHub again, and what it reads is kept, so that after
`issue_changed` the Task opens with the new text at once.

Another rule that stops the move or the Run says its own reason. Delete, which Dismisses a Linked
Task's Issue, and a finish work while a Task is being taken on: it then says nothing, and no Run
begins. A Child Task finished or deleted meanwhile is left out of its Parent Task's Take on, and the
rest move. A Parent Task still begins nothing if its last Child Task is deleted meanwhile. A reason
is gone once its Task leaves Intake, and does not return with a Task that comes back.

A Take on that took longer than 3 seconds, or failed on a busy database however long it took, logs
one line in cdeck's log, as a warning, naming the Task and its Project and nothing of the Task's text:

```text
Take on of T-42 of ledger took 5.3 s: waiting for a place 0.0 s, GitHub 4.9 s, git 0.1 s, waiting for the database 0.2 s, starting the Run's step 0.1 s.
```

The total runs from the press until what follows the save has been begun, so it can end after the
Task has moved. The line is written then, and says `and failed on a busy database` after the total
where the database stayed busy, before the move or after it. The parts of repeated attempts are
added up. cdeck's own work is in the total and in no part.

| Part | The time spent |
| --- | --- |
| waiting for a place | from the press until one of the 4 places was free |
| GitHub | reading a Linked Task's Issue and Comments |
| git | asking whether the branches of the Task's blockers are merged, before the move |
| waiting for the database | waiting to write and saving the move, and, of an attempt that found the database busy, all but GitHub and git, and the rest before the next one |
| starting the Run's step | everything after the move is saved, with its own waits for git and the database |

All of this is kept in memory only. As cdeck stops, no Take on that has not saved yet saves any more,
whether it waits for its turn, for GitHub or for the database, also while the stop waits for a
working merge. A press that still arrives then is refused (`cdeck_stopping`). After the restart the Task is in Intake,
unmarked and unchanged, and you can press again. One that had saved is taken on, and its Run is
carried on as any begun just before a stop: a first step that had not started is started by cdeck's
next look.

`POST /api/tasks/{id}/turn-down` finishes a Task in Intake as `wontfix`, as `cdeck task finish
--wontfix` by you does, with the same questions about open Child Tasks (`children`) and Queued Runs
(`runs_answered`). Nothing is written to GitHub, so an Issue stays open there. It is refused with
`already_taking_on` for a Task that is being taken on, by itself or with its Parent Task. Delete,
which Dismisses a Linked Task's Issue, works in Intake too.

A Card has a **▷ Run** button, except in Done, while its Task has an unfinished Run, or where the Workflow of the Task's [Track](tracks.md) is `human`, whatever the Track is called.
It begins the Workflow of the Task's Track, the first rule of the Project's Tracks that matches its Assessment, or the Project's Triage Workflow while the Task is untriaged, and opens the sheet below, which also says which Workflow it will run and why (the Track and what set the Assessment).
It is disabled, with the reason in its tooltip, when the Track's Workflow is empty, or the picked file is invalid, no longer names the Project, or can't be used on this Task.
On a Track whose Workflow is `human`, a line under the Card's controls says that it runs none.
Nothing falls back to another Workflow.
The picks are in the Project's settings.

**Run another Workflow**, in the Card's [**⋯** menu](../board.md#more-ways-to-start), Dispatches any Workflow by hand.
It is shown only where **▷ Run** is, so a Task on a Track whose Workflow is `human` needs another Assessment, or the Project other Tracks, before a Workflow can be Dispatched from its Card.
It lists the Workflows that name the Task's Project, with any file whose `projects` can't be read.
One that can't be used stays in the list, disabled, with its reason:

- the file is invalid;
- it has an Issue step, which needs an Issue, and the Task is a Local Task.
  Naming `{{ task }}` or `{{ issue }}` in a Step's text does not count: both give a Local Task's own text;
- it has a Step that changes files, and [Parallel Sessions](../worktrees.md) are off for the Project.

Picking one opens a sheet with the outline of its Steps and the **text you approve**: the Task's title, body, [Notes](../comments.md) with each one's number, [Category](../comments.md#categories-and-superseded-notes) and who wrote it and, for a Linked Task, the Issue's visible Comments.
A Superseded Note is folded to one line that says what superseded it and that it is left out: no Step is given it.
A Category or mark changed between reading and Dispatching is refused as changed text is.
Anyone, an Agent included, may have written that text, so read it.
It is shown exactly as written, with no [markdown rendering](../markdown.md#where-it-is-not), so nothing in it is hidden.
**Dispatch** begins the Run with exactly that text and opens its [page](#the-run-page).
If the text has changed since the sheet read it (a Note added, an edit, a new Comment), or a Linked Task's Issue is no longer open, nothing starts.
A Local Task is held to this exactly like a Linked one, and nothing is read from GitHub for it.

The sheet also has a **Model** picker, Default first.
It starts at Default each time the sheet opens, as nothing remembers the last choice.
The picker offers the models of each Agent the Workflow's Agent steps use (a step or file with no `agent:` is Claude Code), each group under the Agent's name, or just that Agent's models where it uses one.
One model is chosen in all, and it is used by the Agent steps of its Agent, over their own `model:`; the steps of another Agent keep their own `model:`, or else their Agent's Default model.
A [Retry](#a-run-that-failed-or-was-cancelled) keeps it, and the [child Runs](breakdown.md) and the [follow-on Run](tracks.md#what-approves-the-next-run) of a Run inherit it, with its Agent.
`▷ Run` on a Card opens this sheet too.
With Default, each Agent step uses its own `model:`, or else its Agent's [Default model](../sessions.md#default-model), or else the Agent's own.

A Run keeps its own copy of the Workflow file and of the Task's text, so editing either, or adding a Note, doesn't change a Run already begun.
Only a [Retry or an Accept](#a-run-that-failed-or-was-cancelled) takes in the Task's text again.

### Run Next

**▷ Run Next** at the head of the [Next Column](../board.md) Dispatches its Tasks with one confirmation, so that a night's work is lined up by one press (ADR-0062).
It is a Dispatch for each ticked Task, exactly as `▷ Run` on its Card would do it: the Workflow is the Task's [Track](tracks.md) pick, or the Project's Triage Workflow while the Task is untriaged, and a Triage Run passes its Approval on once to the Track's Workflow as ever.
Your confirmation is the Approval of each Run, for the text the dialog read: the Task's title, body, Notes and, for a Linked Task, the Issue's title, body and Comments as GitHub had them.
The Runs begin in the Column's Card order, so the [Queue](#queued-runs) takes them in the order you set; a Blocked Task's Run waits in it for its blockers.
The dialog lists each Task of Next in Card order with the Workflow its own `▷ Run` would begin (the Project's Triage Workflow for an untriaged Task, otherwise the Track's, with the rule that matched), all ticked, each of which you can untick; a Blocked Task says it will wait for its blockers. A Task left out is listed apart, muted, with its reason (below). It says that Gates and questions will wait for you. **Run n Tasks** Dispatches the ticked Tasks one after another in Card order. Each Run shows on its Card at once; a Task added to Next afterwards is not in it.
If Next, any listed Task's text or Workflow file, whether a Task waits for blockers, or a reason for leaving one out changed since the dialog was read, nothing begins and the dialog reads the list again and says so. If a Dispatch fails part-way, the Runs already begun stay, the rest are not begun, and the dialog names the Task that failed and why.
Nothing else is new: no Run of a new kind, no group of Runs to open or Cancel, and no start time. Each Run is Cancelled on its own, and the step limits and the Plan-limit hold pace them as any others. A Gate or an Asking in any of them waits for you.

The API has `GET /api/projects/{id}/run-next`, which lists `tasks` (in Card order, each with its Workflow, the rule that matched and whether its Run will wait for blockers) and `left_out` (Task, reason code and message) with a `digest`, and `POST` of the same path, with `task_ids` and that `digest`.
A Task is left out, with a reason code and message, where `▷ Run` on its Card could not run it or it is not Run Next's to run: `unfinished_run`, `human_track` (the Track is `human`), `parent_task` (a Parent Task with Child Tasks: use Run children), `track_no_pick`, `track_pick_unusable` (these two with the words the Card shows, among them a Workflow that needs Parallel Sessions where they are off) and `issue_unreadable`. A Blocked Task is listed, with `waits` set, and its Run begins Queued with no Step reached. A Task that becomes runnable or left out changes the digest.
The digest covers each listed Task's place in Card order, its Workflow and that file's content as a Dispatch would hold it, whether its Run waits for blockers, the text its Run would hold, and the left-out list.
A POST whose digest is not that of a fresh list is refused `plan_changed`, and a Task id that was not listed `invalid_input`; nothing begins in either case.
The POST answers with the Runs begun and, if a Dispatch failed after some had begun, `failed` naming that Task, the reason and its message; the Runs begun stay and the Tasks after it are not begun.
The POST is for you only: a request marked as an Agent's is refused, and `cdeck task` has no command for it.

## Following a Run

### On the Card

A Card shows its Task's latest Run in one line, and pressing the line opens the Run's page.
While the Run is unfinished (Queued, Running, At a Gate, At a Join or Asking), the line is first in the Card's [row of controls](../board.md#card-controls), in the place of **Start** or **Resume**, which the Card leaves out.
Once the Run has ended, and also while the Task has a live Session or is in Done, the line is under the title.
The line begins with the Run's state; only a Run that needs you is tinted:

| Run | The Card shows |
| --- | --- |
| Running | **Running**, in blue, then the Step it is on, such as **Running** · polish |
| Queued | **Queued**, then the Step it is on and what it waits for, where known, such as **Queued** · polish · waiting for its Worktree |
| [At a Join](#child-runs) | **At a Join**, in blue |
| [Asking](#asking) | **Has questions**, tinted amber |
| At a Gate | **At a Gate**, tinted amber |
| Failed | **Failed**, tinted rose |
| Completed or Cancelled | A quiet line, such as **Last Run: Completed** |

A Card whose latest Run is a [Child Run](#child-runs) also has a line under the title that opens its Parent Run, and a Card whose latest Run began Child Runs a line, such as **3 Child Runs**, that opens that Run's page, where they are listed.

### In the header

The [Desk](../desk.md), where cdeck opens, lists the Runs that need you, across all Projects: those whose Task's latest Run is At a Gate, [Asking](#asking), Failed, or Cancelled by something other than you.
An Asking Run reads **Has questions**, and each opens its page.
The **Desk** button in the header carries their number, with the Sessions that are waiting on you.
A Failed or Cancelled Run stays listed until its Task has a newer Run, reaches Done or is deleted, or its Project is archived.
If the Task leaves Done while that Run is still its latest, it is listed again.
The **Workflows** button carries no count.

### Notifications

With [Notifications](../notifications.md#enabling) enabled, a browser is told when a Run reaches a Gate, each time it starts [Asking](#asking), when it fails or is Cancelled by something other than you, when a Notify step runs, and once when an Agent step comes [near its Time limit](#extending-a-running-steps-time). The Notification of a Gate, of Asking, of a failure and of a near limit disappears in every enabled browser once you have answered, carried on, retried, cancelled or extended, or the Attempt has ended: see [settled](../notifications.md#what-notifies).
Each is titled with the Task's id and title and says in one short line whether you are needed; a Notify step's message is cut to one line of 200 characters, so keep it short and leave details to the Run page. Tapping one opens that Run's page, at `/runs/<id>`; the near-limit one lands on the step's **+15 min** and **+30 min**.
Unlike those about Sessions, they show even while you are looking at cdeck, and neither `CDECK_NOTIFICATION_DELAY_SECONDS` nor turning off the Session watch affects them.

### The model

The Dispatch sheet has a **Model** picker, Default first. A model you choose is used by the steps of its Agent, over their own `model:`.
A step with [`keep_model: true`](spec.md#keeping-a-steps-model-adr-0078) keeps its own, and once you choose a model the sheet names those steps.
To run one of them on another model, change the Workflow file.

### Queued Runs

A Run Dispatched on a Blocked Task (or begun by ▷ Run) is Queued from the start, and **reaches no Step at all**, not even a Gate or a Notify step, for any Workflow, Triage and other read-only ones included.
It is the Task's one unfinished Run and you can Cancel it, but it takes no place under any limit and holds up no other Run, so a younger Run that is free passes it.
It survives a restart of cdeck.

**What holds it.**
Every blocker not in Done holds it, and so does one in Done whose branch isn't merged yet, unless you put it there yourself (see [Unmerged blockers](../board.md#unmerged-blockers)).
The Dispatch sheet says which ones, with no extra confirmation.
While it waits, the Card and the Desk say "waiting for T-4", "waiting for T-4 and 2 more", or "waiting for T-4 to be merged" where every one is in Done but unmerged; the Run's page and the sheet name each with its title.
The blockers are read afresh until its first Step begins: one you add holds it, one you remove or delete no longer does, and one that leaves Done holds it again.

**When it starts.**
When the last blocker is in Done and merged, the Run takes its turn by its Priority and when it was begun, as any Queued Run does, and the limits, the Plan threshold and a live Session hold it then as they hold any Run.
Until cdeck's next look it shows Queued with no reason, and a Run behind it in the Queue, begun meanwhile, doesn't take the place it could use.
No Notification is sent when it starts.
Once its first Step has begun no blocker stops the Run, and a Retry never looks at them.

**What it holds.**
It keeps the Task's text, Notes (with their Categories and marks) and Workflow file as they were when you Dispatched, however long it waits.
To give it newer text, Cancel it and Dispatch again.
Its page says so if the Task's text, Notes, their Categories or marks, or Issue Comments have changed since, as a Gate does (or that this can't be told, where the Issue can't be read), and that doesn't stop it.

**An older branch.**
A Task that already has a branch keeps it, and cdeck merges nothing into it.
If a blocker is in Done and known to be merged (its Pull request was merged, or the branch's last commit is in your local copy of the default branch), whoever moved it there, but the Task's branch holds neither the blocker's last commit nor the commit its Pull request was merged as, the page of the Run warns that the branch lacks that work.
It goes on saying so after the Run has begun, until the Run is finished, and it is read again when a blocker is merged or the Run moves on.
A blocker you put in Done with nothing showing it merged gives no warning.
That includes one you moved to Done and that was squash merged, as cdeck doesn't ask GitHub about Tasks you moved there yourself and git can't tell.
Nor does one whose branch is gone and whose Pull request wasn't recorded.
Child Runs show none.
The warning doesn't stop the Run.

**A dropped blocker** is one in Done with the `wontfix` Label, whichever came first and whoever did it: you, an Agent running `cdeck task finish --wontfix`, or a Sync of an Issue closed as not planned.
It never holds a Run.
When a blocker becomes dropped while a Run waits, the work the Run was to build on will never exist, so cdeck Cancels the Run at once, even while other blockers are still open.
The [Desk](../desk.md) lists it as needing you, naming the blocker, a [Notification](../notifications.md) is sent, and you may Dispatch again.
A blocker already dropped when the Run was begun, or when you added it, is ignored, a `wontfix` on a blocker not yet in Done Cancels nothing, and neither a Run that has begun its first Step nor a Child Run is ever Cancelled this way.

**Asked first.**
Removing a blocker that is the last to hold a waiting Run, deleting such a blocker (or a Parent Task with its Child Tasks when one of them is), or giving a Task in Done the `wontfix` Label while Runs wait for it, is refused until you answer.
So is putting a Task in Done yourself, by a move, a Swap's destination (in a move, a new Task, Start, Resume or New session) or a finish, where that frees a Run the Task would otherwise hold as unmerged, or Cancels Runs because it carries `wontfix`, the Child Tasks it finishes as `wontfix` included.
A Task with no branch of its own, or whose work is merged, frees its Runs in Done as it always did, with no question.
A move to Done asks about open Child Tasks (`children_open`) first, and a Swap about which Task to swap out first, and about the Runs last, naming everything the whole request would do.
The API answers 409 with the reason `queued_runs` and `runs`, each Run with the Task it is Queued on and whether it would start or be Cancelled (`effect`), and the message names them, as "Run 114 on T-690".
The request goes ahead once `runs_answered` holds every one of them (on a delete, a query parameter given once for each Run); a Run that came along since is asked about again, and one no longer affected needs no answer.
A Run still held by another blocker, open or unmerged, is not named, and a Run that `wontfix` Cancels is named as Cancelled whatever else holds it.
An Agent is refused outright, with `agent_forbidden` and the same `runs`, whatever it answers: you do it on the board. For a finish that is only `--wontfix`, or a Task carrying `wontfix`, that Cancels waiting Runs; an Agent's plain finish is never asked, and holds the Runs while its work is unmerged.
A delete names no Run on a Task it deletes, whatever the delete does to it, and one refusal covers every Task deleted together.
A Pull request merged, a Combine, a merge without one and an Issue closed as not planned never ask.
Taking `wontfix` off never asks, and what affects no waiting Run is done at once, for you and an Agent alike.
On the page, **Remove** in the Task panel's **Blocked by** row and adding `wontfix` in its **Labels** row then open the Runs dialog, the same at every width: each Run as "Run 114 on T-690" over its Task's Card, "It then takes its turn in the Queue." for one it would start, and two buttons, the act with what it does, as **Remove and start Run 114 on T-690**, **Remove and start Runs 114 and 116** or **Finish as wontfix and Cancel Run 114 on T-690**, and **Keep the blocker**, which sends nothing and leaves the blocker and the Labels as they were.
**Delete** in the Task panel first asks its usual question. Only if the delete would then start a Queued Run does the same dialog follow, once for the Task and every Task deleted with it, headed as `Delete "…"? It would start Run 114 on T-690`, with **Delete and start Run 114 on T-690** (or **Delete and start Runs 114 and 116**) and **Keep the blocker**, which leaves the Task where it is; a delete that starts no Run asks only as before.
Confirming sends the request again with those Runs answered; if more came along meanwhile, the dialog opens again with the new list.
A move to Done on the board or in the Focus view, by a drag, the Task panel's **Move** or a Swap's destination (in a move, a new Task, Start, Resume or New session), asks in the same dialog after the Child Tasks and Swap questions, with **Move to Done and start Run 114 on T-690**, or **Finish as wontfix and …** where it Cancels Runs; the last request carries every answer given.
**Keep the blocker** there sends nothing more: a dragged Card is back where it was.

**Other ways to begin.**
A Label (Trigger) you add to a Blocked Task makes such a Run too, with no note on the Card, holding the text the Label approved (a Linked Task's Issue is read when the Run is made, not again when it starts).
Taking the Label off doesn't Cancel it.
A Follow-on Run waits the same way if its Task became Blocked during the Run before it.
A Child Run of Run children keeps waiting for the Child Runs of its blockers.

An Agent step waits, and its Run is **Queued**, while:

- a cancelled Agent step on its Task is [still stopping](#a-cancelled-step-that-is-still-stopping);
- it changes files, or runs on a local Backend, and as many Agent steps that change files are running in its Project as the [Agent step limit](../setup.md#workflows) (`CDECK_AGENT_STEP_LIMIT`) allows, 1 by default (Sessions don't count), so a Run waits for another Project's step only through the ceiling.
  A Local Attempt waits for the cap on local Attempts instead.
  It says it waits for a free place;
- it is read-only (an Agent step with `changes_files: false`, or a Model step on Claude) and as many such steps are running in its Project as the Read-only step limit (`CDECK_READ_ONLY_STEP_LIMIT`) allows, 3 by default.
  It says it waits for a free place for read-only steps, on the Card, the Run's page, the Queue, the Desk and the Dispatch sheet.
  A read-only step doesn't wait for a step that changes files, nor the other way round;
- as many steps of both kinds are running across all Projects as the optional Agent step ceiling (`CDECK_AGENT_STEP_CEILING`) allows.
  The Card says it waits for a free place across all Projects, and the Run's page says so too;
- its Task has a Session, or cdeck can't tell whether it has one;
- the optional [Plan limit hold](#plan-limits) applies;
- the Task's Worktree is still to be made, for a Step that changes files.

It then starts by itself.
A Run never stops a Session.
While a Step is running, you can't open a Session on its Task or remove the Task's Worktree.

Queued Runs start by [Priority](tracks.md#priority), highest first, and oldest first within one, across all Projects, where they compete for a place.
A Run has the Priority [set on its Task](../board.md#priority), or the one its Task's Track has now, and `normal` while the Task is untriaged, so a Project where none is set runs oldest first.
A [Child Run](#child-runs) has its Parent Run's instead.
The oldest is the one begun first, so a Run you Answer or Retry takes its old place again, not the last one.
The order is strict: a Low Run waits for as long as higher ones keep coming.

- A Run ahead of another is one of a higher Priority, or an older one of the same.
- A Run you have just Dispatched, Answered, Retried or Accepted, or that a Trigger began, doesn't take a free place that Queued Runs ahead of it could use: it leaves one for each of them that competes with it, and starts only if one is left over.
  They compete in their shared Project under the same limit (both read-only, or both changing files), under the ceiling, or both on local Backends.
  A Run on another Project never holds one back while the ceiling has room for both, nor does a read-only Run hold back a file-changing one, or the other way round.
  A Run held back for one ahead of it shows what its own step waits for, `a free place` or `a free place for read-only steps`.
  It is Queued, waiting for a free place, even while one is free for a moment.
  So with two free places and two such Runs ahead, it waits, and with three it starts.
  This holds for the Project's limits, the ceiling and the local limit.
- With no such Run ahead and nothing else to wait for, the Step starts at once.
  Where it still needs the Task's Worktree made, it does so only after a Dispatch, a Trigger or an Answer to an Asking Run.
  After an Answer at a Gate, carrying on without an Answer, a Retry or an Accept, the Run shows Queued until cdeck next looks at it, which makes the Worktree and starts the Step.
- **The exception:** a Run going straight on by itself from one Agent step to its next, with only Condition or Notify steps between, may take the free place ahead of Queued Runs of its own Priority or lower, however old, but only where its next step counts under the same limit as the step it just finished (changing files, read-only, or local); a step of another kind queues by Priority and age.
  A Queued Run of higher Priority that could use the place gets it: the Run going on shows Queued, waiting for a free place, and goes on by itself when its turn comes, with its Worktree and earlier output as they were.
  The step that is running is never stopped.
  A higher Run that can't start, or competes for no place with it, doesn't make it wait.
  A Verify round, and the Agents of Merge and Combine steps, queue by Priority and age, as a step of another kind does.
  An Answer, carrying on without one, a Retry or an Accept is not going straight on, and neither is passing an Issue step, which is written a moment later, by when a Queued Run ahead of it may have the place.
  If the next Step has to wait, for a Worktree among other things, the Run is Queued and takes its turn by Priority and age.
- A Queued Run that can't start for a reason of its own (a cancelled step still stopping, its Task's Session, or a Worktree that can't be made while its Project is busy, such as while a Session is being opened) holds up no other.

Moving a Task to Done Cancels its unfinished Run, whether you or Sync moved it.
Deleting or Dismissing a Task Cancels it too, and removes all the Task's Runs and their logs (a log an Agent is still writing is left on disk).
A Project with an unfinished Run, or a cancelled step still stopping, can't be archived or have its working directory changed.

### A cancelled step that is still stopping

Cancel, by you or by cdeck, shows the Run as Cancelled at once, but ending the Agent can take a while.
Until it has stopped, even if cdeck restarts meanwhile, the step counts as running:

- You can't open a Session on its Task, Resume included, or remove the Task's Worktree.
  cdeck says that the cancelled step is still stopping.
- You can't [open a Pull request](../worktrees.md#opening-a-pull-request) for the Task, as the Agent may still be committing to its branch.
  One that is already open is still linked.
- It keeps its place under the limit of its own kind, the [Agent step limit or Read-only step limit, and the ceiling](../setup.md#workflows), in its Task's Project.
- A new Run on the Task, by Dispatch, Retry or Trigger, is Queued even if the limit has room, and starts by itself.
- If the Task is in Done, its Worktree is removed once the step has stopped, on the terms of [removal on Done](../worktrees.md#removal-on-done).
- A Task without a Worktree can be deleted or Dismissed at once, though its Agent still counts under the limit until it stops.
  One with a Worktree can't be until the step has stopped.
- The Project can't be archived or have its working directory changed.
- Of a Combine step that an Agent resolves Conflicts for, the branch is put back to before the step once the Agent has stopped, however the Run was Cancelled, and until then a Session can't be opened, the Worktree of a Done Task is kept and a Retry is refused.

The cancelled Run's Card and page show nothing more of this, and there is no way to hurry it: an Agent that doesn't end when asked is killed.

A cancelled Attempt's cost appears once its step has stopped, if the Agent reported one, and so do its turns, duration, tokens and Plan limit readings, which count for the [Plan limit hold](#plan-limits) like any other.
The Run and the Attempt stay Cancelled.
What the Agent didn't report stays unknown.
A cancelled Codex step reports no usage of its own, but its tokens are read from its conversation file, so they and its conversation id are kept.

## The Run page

Every Run has a page of its own at `/runs/<id>`, which fills the window in the [phone layout](../phone.md#phone-layout) and is the middle pane of the Desk in a wider one (see [panes](../desk.md#panes)).
You can link to it and reload it; an id that names no Run shows "This Run was not found."
Everything that shows a Run opens it: the Card's Run line, the Desk, the Workflows page's Runs and Queue tabs, the Dispatch sheet after **Dispatch**, and a Notification.
**Close**, and the browser's back button on a phone, return to the page you came from, or to the Desk where the page was the first this tab showed.

Its top names the Task, the Workflow it picked with its number of Gates ("Small change · 2 Gates") and the Run's state, and the Track with the rule that matched ("Track: small · rule 3"), the Assessment the Run began with (Kind · Effort · Areas) and why it is so: Triage's reason, the Escalate's, or "You changed the Assessment". A long reason shows its first two lines, and all of it when pressed, as the top stays in place while the timeline scrolls. An Escalate that revised the Assessment but kept the Track is listed under the header, one line each, with the Assessment before and after and its reason.
**Tracks** beside the Track opens the edit form of the Run's Project, where its Tracks are.
It has **Close**, and with **Cancel Run** while the Run is unfinished.
In the phone layout the top is compact: the title on two lines (press a longer one to see all of it), **Close** as an icon, and one line with the Workflow, the state and **Details**, which opens the whole Workflow name, the Track, **Tracks**, the Assessment, the whole reason and **Cancel Run** in place.
Cancel asks first, stops the Agent step, which can [take a while](#a-cancelled-step-that-is-still-stopping), and leaves what it had done.
Below come why a Queued Run is so, who Cancelled a Run that can't be retried, the model it was Dispatched with unless that was Default, such as "Model: Sonnet", and, for a Task with several Runs, a picker of the earlier ones.

Once the Run has an Attempt, the page shows its total cost: the estimated cost of all its Attempts, those before a Retry included, but not of the Task's other Runs.

- Where only some costs are known, the total is "At least" the known sum.
  It says how many Attempts ended with no cost reported, and whether one is still running.
- Where no cost is known, it reads "Total cost unknown".

The timeline is a vertical list of the Steps the Run reached, in order, with no graph.
Each Step is a dot on a line down the left, in the colour of its state: green Succeeded, blue Running, amber Waiting and red Failed; a Skipped or Cancelled Step, and one not reached, is a ring.
A Condition says which branch it took.
A [Repeat step](spec.md#repeat-steps-and-passes-adr-0063) is one Step with its Passes under it, each a fold headed "Pass 1 of 2", the latest open and the earlier ones folded.
A Pass lists its Steps as the Run list does, each with its own Attempts, Result, cost and Verify rounds, which stay when the next Pass runs.
A Step the Pass has not yet reached is a ring marked "to come", and a Step the Repeat's `until` Skipped by ending early is a ring marked Skipped, with the reason.
When the Repeat ends with its Passes spent, it is Failed with the reason "The Repeat ran all its Passes without its `until` matching", and the Run can't be Retried from there: no Pass is left to carry on in. A [Guard](spec.md#guards-adr-0063) on `met` ends the Run Completed with its message instead. A Retry of a Step that Failed in a later Pass carries on in that Pass and keeps the Passes before it. A Gate or an Asking in a Pass asks again in each Pass, and the page above it says which Pass it waits in.
The running Step is open, with its live activity and, for an Agent step, its [time against its Time limit](#extending-a-running-steps-time) and the Steering composer, which says that the Agent acts on a message after its current tool call; the other Steps keep their detail folded under **Details**.
**Show Steps not reached** adds the rest, which stay hidden otherwise.
A Step with structured output has it under **Result**.

### Is it ready to merge

At the top of the page a short list says why the Run is or isn't [ready to merge](spec.md#ready-to-merge-adr-0073). The [Merge dialog](../worktrees.md#merging-a-task) shows the same list.

| The Run | First line | The list |
| --- | --- | --- |
| Ready | "Ready to merge", in green | review, tests, Verify commands, commits since the review |
| Ready, and the Run has merged it | "Was ready to merge", in green | the same |
| Not ready | "Not ready to merge:" and the reason, in amber | the same |
| A commit made since it was judged | that the verdict no longer holds | the same, as far as known |
| Ended and not judged | "Not judged" | only what is known: what never ran is left out |

- A review and a test line stands for each step the Merge step's [`reviewed` and `tested`](spec.md#ready-to-merge-adr-0073) name. Where a Workflow with a Merge step lacks a key, a line says "This Workflow doesn't say which step reviews the work." or "... tests the work."
  Each of the two links to the public page [Update your Workflow copies](https://razorblade23.github.io/cdeck/workflows/update-copies/).
- A line says when the default branch has moved on without a Conflict. It doesn't change the verdict: nothing is tested again.
- There is no list on an unfinished Run that is not judged, or where nothing is known of an ended one.
- Over the API it is `GET /api/runs/{id}/readiness`, null where there is nothing to show; `GET /api/tasks/{id}/merge` has the same as `readiness`, of the Task's newest Run.

### Findings

A Run whose Workflow has a step with [`findings:`](spec.md#findings-adr-0070-adr-0075) shows a section **Findings** below its Steps, on the phone and on the desktop. A Run of any other Workflow shows none.

- The findings are listed under each step's name, with the Pass the list is from where the step is in a Repeat. Each step's list is that of its latest Pass that gave one; a step that is running again shows the list before until it returns a new one.
- The lists of two steps are never merged, so a fault that two steps found shows twice.
- Under a step, open findings come first, then deferred ones. The rejected and fixed ones are folded under their counts, such as "1 rejected, 2 fixed".
- Each finding shows its number and title, its grade (**Blocking** or **Tidy-up**, none for the others), its state, where it is and what is wrong. A rejected or deferred one shows its reason. One you [overruled at a Gate](#gates-and-answers) also says **Overruled by you**.
- A step with [`settles:`](spec.md#settling-the-tidy-ups-adr-0075) changes what its earlier step's list shows, once it has Succeeded: a tidy-up it fixed is folded with the fixed ones, one it disputed is rejected with its reason, and one it left out reads **Not fixed** and still counts as open.
- The heading counts the open findings of all steps. Before any step gave a list the section says "No findings yet.", and a step whose list is empty says "No findings.".

A deferred finding also links to [its Task](#deferred-findings-become-tasks): **Task T-12** for the one made of it, **Covered by T-12** for one that already covered it. A press opens the Task on the board.

The other fields of a finding, such as its trigger and outcome, are in the step's **Result** under **Details**.

### Deferred findings become Tasks

When a Run ends, **Completed**, **Failed** or **Cancelled**, cdeck makes a Local Task of each finding that is `deferred` in the latest list of each step, by the step itself or by [you at a Gate](#gates-and-answers). No step of the Workflow does this, and a Run that stops early loses none.

- The Task is in [**Intake**](../board.md#intake), until you take it on, with the Label `needs-triage`, which cdeck set. It has no Parent Task and no Assessment, and no Run begins on it by itself.
- Its title is the finding's. Its text has the finding, why it was deferred, and the Task and Run it came from.
- It is [Blocked](../board.md#blockers) by the Task it came from, unless the finding's `older` is true: a fault older than the change waits for nothing.
- `covered_by` makes none where it names an unfinished Task of the Project, as `T-12` or `12`. Where it is empty, names no Task, or names one in Done or the Run's own, a Task is made.
- A finding makes one Task, known by the Run, the step and the finding's number. A Retry makes no second one, and neither does deleting the Task that was made.
- Deleting or Dismissing the Run's Task makes none, as its Runs go with it.

The Tasks are saved together with the Run's end: should cdeck stop in between, neither is saved.

### Activity lines

With **Activity lines** set to a local Backend in [Settings](../setup.md#backends), a running Agent step (Claude Code or Codex) gets a one-line summary of what it is doing now, such as "running tests on the marker helper".
It shows above the live log on the running Step's row in the timeline, and on the Run's item under the Desk's **In progress**.
A Child Run's line shows on its [Parent Run's item](../desk.md#in-progress) there.
Hover it (on a desktop) for its age; it shows no time.
Until the first line is made, and while the setting is Off, both look as they always have.
The Card's Run line does not show it.

It is a direct call to the Backend, not a Step: it has no Attempt, no Retry and never runs on Claude.
For each running Agent step a round starts at most a minute after the previous one ended, and only if the Agent has used a tool or written text since the last line, whether or not anyone is looking at the Run.
It shares the cap on local Attempts but yields to Model steps: a round starts only when a place is free and no local Model step is Queued, and is skipped, never queued, otherwise.
Only the latest line is kept, with the Attempt, and it is not shown once the Attempt has ended.
If the Backend doesn't answer within a minute or its answer is no line, the previous line stays, the failure goes to the server log only, and the next round tries again later; the Step and Run are not affected.
Each failed round in a row doubles the wait before the next (2, 4, 8 minutes, then 10 at most), and one line sets it back to a minute; the wait is kept in memory only, so a restart clears it.
The answer is limited to about 100 tokens, with the model's thinking turned off.
A line may be a minute or two old, older while the Backend keeps failing, and is cut to 80 characters.

Under a Delegate step the timeline lists its [Child Runs](#child-runs), each with its Task, its state, its branch base and its time.
The base is the commit its branch builds on, such as the tip of the Child Run it was stacked on, "starts from the default branch" for one that builds on nothing, or "base set when it starts" while it is Queued.
The time is how long it has run or took, and "not started" while it is Queued.
Each is a link to that Child Run's page.

### Evidence

Above the timeline, a fold named **Evidence** shows what cdeck chooses for what the Run is, whatever the Workflow file says.
It reads nothing until you open it, and then once: the page's refreshing does not read it again.

- **At a Gate**: the Delegate list or the Track change, the spec and Comments of a Linked Task's Issue, with a warning if the Issue changed since you approved it, and the [Plan limit](#plan-limits) readings.
- **Asking**: the questions, and the Task's text, Notes included, with the same warning.
- **Failed**: the reason and the limits the Step ran under.
  **Retry** and **Accept** stay pinned at the bottom, or on a phone are in the **Failed** tab.
- **Any other Run that reached a Step that changes files**, running or ended: the files its Task's branch changes against the default branch, each with the lines added and removed and the totals; the latest Agent step's summary; Plan limit readings; and **Merge** with **Open draft** (see [Merging a Task](../worktrees.md#merging-a-task)), and the link to the Pull request GitHub shows for the branch, beside them.

Above the changed files, that Evidence names the other Tasks whose branch conflicts with this Run's Task branch ([ADR-0035](../adr/0035-agent-steps-run-in-parallel-and-conflicts-are-shown-not-prevented.md)), one line each, such as "Conflicts with #356 Task title in `workflows/runs.py`", with every file that clashes.
A line links to the Task's latest Run page if it has one.
cdeck compares the branch with that of every other Task of the Project that is not in Done and still has its branch, whether a Run or a Session worked on it, even if its Worktree directory is gone, by a trial merge of their committed work (`git merge-tree`), which touches no branch, index or checkout.
Only files that both branches change are named, and two branches where one holds the other (stacked or combined) are skipped.
Uncommitted work, and changes that merge cleanly but break each other, are not seen.
A branch that was squash merged cannot be told from one that was not, so it can be named until its Task reaches Done.
A Task in Done, or with no branch, shows none.
Nothing is shown when there are no conflicts.
This only informs: it puts no marker on a Card, sends no Notification and never holds or fails a Run.

The check needs git 2.38 or newer.
With an older git, or when a branch can't be read, a sentence says that conflicts with other Tasks can't be checked, and the conflicts found for the other branches are still shown.
The check never makes the request fail.

It shows no CI checks and no acceptance criteria.
The diff comes from `GET /api/runs/{id}/evidence` (its `conflicts` and `conflicts_unchecked` hold the above), which is empty for a Task with no Worktree branch, and answers a 502 if git cannot read the branch.

An Agent step has a fold for each Attempt, named "Attempt N", or "Verify round N of M" for a [Verify round](spec.md#verify-rounds), with its time and its estimated spend against its limits (while it runs, the time so far, as on its row), and inside it:

- what it ran with: the Backend and model where known, and the Thinking level where its step names one ("Thinking level high"), before its turns and tokens;
- turns and tokens, and the [Plan limit](#plan-limits) readings where there are any;
- why it ended (in a sentence for a failed or unavailable verifying), and for one Stopped by Plan limit the reset time if known;
- for one that [asked](#asking), its questions and your Answer, if you gave one;
- the log, read-only: what the Agent said, the tools it used and what it was denied, and any [Steering message](#steering-a-running-step) you sent and any [time you added](#extending-a-running-steps-time) ("You added 15 min · limit now 75 min"), in line with their time.
  While the Attempt is running and its log is open, the page reads the log every 2 seconds, and nothing while the page is hidden;
- a composer, while the Attempt can be [steered](#steering-a-running-step);
- **Resume in a Session**, once the Run has ended.
  After you confirm, the Task moves into Now, as for any [Resume](../sessions.md), and the Attempt's conversation continues under your usual Session permissions, no longer the Step's sandbox.
  The Session opens with the Attempt's own Agent, and the confirmation names it: a Codex Attempt resumes with `codex resume <id>`.
  An Attempt that has no conversation id (a Codex step that died before Codex gave one) offers no Resume.

After the fold of an Attempt whose work was checked by [Verify commands](spec.md#verify-commands) comes what became of it, on wide and phone layouts alike.
Where they passed, a line says "Verified: 2 commands passed".
Where they failed, a fold, closed until you open it, names what failed ("Verify failed: npm test, uncommitted files") and holds each failing command with its exit code (or that it timed out), its folder where that isn't the Worktree's top, and the end of its output, then any uncommitted files.
It stands before the Verify round that follows, and after the last Attempt where none does.
While the commands run there is no line.

The Step of an Agent's resolving of Conflicts (a Combine step's Gate, **Merging blockers**, a Merge step) has a fold, **How an Agent resolved the Conflicts**: each Resolution's two branches with the Tasks on each, its files with the Agent's reason and how each differs from either side, and the other files the Agent changed.
A [Merge step](#merging-by-itself) shows it whether it is running, Succeeded, Skipped or Failed, also where the branch was put back, and says of each Resolution how it was tested: by the Verify commands, by a GitHub check, not yet, or not at all.
Its Attempts, Verify rounds included, have their folds as above, a resolving one naming the merge and its files.
After a Retry the earlier Resolutions stay listed, without that line until the step lists them again.

A Run that reached a Step that changes files carries a notice to review its code like a stranger's pull request, with [**Merge**](../worktrees.md#merging-a-task) where that applies.

For a Parent Task whose latest Run has a Completed Combine step, the Pull request's Description is pre-filled to close the Parent Task's Issue and every combined Child Task, list the combined and the left-out ones (the left-out under **Not included**, with no `Closes`), then, if an Agent resolved Conflicts, list them under **Conflicts resolved by an Agent**, then give the summaries of the steps that changed files.
Where a step of the Workflow [wrote the description](spec.md#writing-the-pull-requests-description-adr-0067), its text stands after the `Closes` lines in place of all that.
Such a step that Failed is shown as failed on the Run page, with why, and the Run goes on.
Both buttons stay disabled while the Run is unfinished; **Open draft** opens a draft against the default branch, and **Merge** merges it.
See [Opening a Pull request](../worktrees.md#opening-a-pull-request).

A Child Run's page starts with a link to its Parent Run and says which Answer approved it.
A Parent Run's page lists its Child Runs, each with its state and a link.
**Cancel Run** on a Parent Run says that its unfinished Child Runs are cancelled too.

What needs you is pinned at the bottom.
In the phone layout it has a tab of its own instead, **Questions**, **Gate**, **Failed** or **Cancelled**, beside **Run**, which holds the rest of the page: see [Phone](../phone.md#bottom-tabs).
What you typed and haven't sent stays while you are on the Run's page, also as the window is resized.

### A Run a Guard stopped

A Step of a version 2 Workflow may have a [Guard](spec.md#guards-adr-0063). When it doesn't match, the Run ends **Completed**, not Failed, and the Run page shows it on that Step, where a Notify step's output shows: **The Guard of this step stopped the Run**, the Guard's message, and a line **Skipped:** naming the Steps the Run never came to. The same message is the Run's Notification.

## Steering a running step

While the current Attempt of an Agent step, of a Combine step an Agent resolves Conflicts for, or of a Merge step's round, is Running, its fold has a composer, **Steer this step**, on wide and phone layouts alike.
Type a Steering message and **Send**.
Once it is accepted, it leaves the box, also where the page was resized across 600px meanwhile.
What you typed after it while it was being sent stays.
If you changed the text in any other way meanwhile, all of it stays.
A refused message stays.
**Send** is disabled while a message to that Attempt is on its way.
The Agent reads it once its current tool call finishes and acts on it in the same conversation: the step doesn't restart, no new Attempt begins, and no Notification is sent.
It widens nothing: Grants, limits, the sandbox, the output schema and `fails_on` stay as approved.

- The message shows in the log, in line with the Agent's text and tool calls, with its time.
  It is **Pending** until the Agent's own stream shows it went into the conversation, then **Delivered**.
  Writing it to the Agent isn't enough.
- The composer goes while a message is Pending, and comes back once it is Delivered, so there is at most one Pending message at a time, even where two are sent at once.
  While one is Pending, the page reads the Run every 2 seconds, as it does an [open log](#the-run-page).
  On an Attempt that has ended, a message never shows as Pending: if nothing says the Agent took it in, it is Not delivered.
- A message and the end of the step can cross.
  The step's supervisor closes the Agent's input at its first result that no written message is still waiting behind, and a message it hadn't written by then, or that comes later, is **Not delivered**: the log shows it so, and it never starts a Retry or anything else.
  A message written just as a turn ends starts one more turn, as in Claude Code: that turn's structured output is the Attempt's (a last turn with none fails the Attempt with `no_structured_output`, as a single-turn step would, and an earlier turn's is never used instead), its cost and turns are counted in the Attempt, and the time and spend limits cover the whole Attempt.
- **Later Attempts carry them over.**
  When the Step gets a new Attempt, after your Answer to an Asking Run or after a Retry, its prompt includes every Steering message from the Step's earlier Attempts, oldest first and each marked delivered or not, after the rounds of questions and Answers.
  They are never carried into other Steps.
  A Step that was never Steered has the prompt it always had.
- There is no composer while the Run is Queued, Asking, At a Gate or At a Join, once the step has been cancelled, or where the step's supervisor can't take messages.
  The API refuses a message in those cases, with the reason, and writes nothing.
  A message names the Attempt it is for (`attempt_id`, as an Answer does) and is refused with 409 unless that is the Run's running Attempt.
  A message has 1 to 2,000 characters; the composer shows the count and won't send more.
  You can't edit or withdraw a message once sent.

A Steering message is a file in the Attempt's directory, as Cancel is, which the supervisor writes to the Agent; nothing is stored in the database.
It is kept with the Attempt's log (`steering_sent`, `steering_delivered` and `steering_not_delivered` events in `events.jsonl`).
The supervisor is detached, so a message sent just before cdeck restarts still goes through.

## Extending a running step's time

While an Agent step's current Attempt is Running, its row in the timeline shows how long it has run against its [Time limit](../../GLOSSARY.md), in whole minutes and read again every 15 seconds: "42 min of 60 min · 18 min left", "under 1 min left" in the last minute, and "time limit reached" while the step is being stopped for it.
With no Time limit it shows only "42 min".
Once the Attempt ends, its fold shows the time it took, as before.
The Run's item under the Desk's [In progress](../desk.md#in-progress) shows the same, shorter: "42 of 60 min".

The step is **near its limit** with 10 minutes or less left, or a fifth of the limit or less where the limit is under 50 minutes.
The time left then shows in amber, on the Run page and on the Desk item, and cdeck sends one [Notification](#notifications) for the Attempt, such as "8 min of 60 min left on implement. Add time to keep it running.".

**+15 min** and **+30 min** beside the time raise the limit at once, with no question: the time line shows the new limit ("of 75 min"), and the amber goes if the step is no longer near.
Press them as often as you like.
Only the time limit changes: spend, turns, tokens, Grants and the sandbox stay as approved.

- The new limit is the Attempt's own, so the Evidence of a failed Run shows it, and a **Retry** starts with it, which you can lower in the Retry form.
- An extension that takes the step out of near its limit lets it notify once more; otherwise an Attempt notifies once.
  Ended or cancelled Attempts never notify.
- The buttons are not shown for a step with no Time limit, an Attempt that has ended, one past its limit, or a step started by an earlier cdeck whose supervisor can't take more time.
  While the step is being cancelled they are disabled, with the reason.
- The API is `POST /api/runs/{id}/extend` with `{attempt_id, minutes}`, 1 to 240 minutes, for you alone.
  It answers 409 with the reason unless the Attempt named is the Run's running one and can be extended, and returns the Run.
  An Attempt's `can_extend` says whether it can be now, and `extend_blocked` why not while it is being cancelled.

Like a Steering message, an extension is a file in the Attempt's directory, `time-limit.json`, which the step's supervisor reads as it runs and moves its deadline by ([ADR-0044](../adr/0044-a-running-steps-time-limit-is-extended-through-a-file.md)).
It logs a `time_limit_extended` event.
An extension made in the last instant before the old deadline may come too late, and the step then ends with `time_limit`, and a Retry starts with the extended limit.

## Gates and Answers

At a Gate the page shows a sheet that puts the evidence first, in the phone layout in the **Gate** tab, with the timeline in **Run** beside it.
In order: what the Run wants (the Gate's message, rendered as [markdown with nothing left out](../markdown.md#where-it-is-rendered)); what each Answer will do, in plain words; the evidence, each part folded until you open it (the Track, with a **Tracks** button as at the top of the page, the Workflow and how many Gates it has, and, where there is one, the list of Child Tasks, or for a Track change the Assessment before and after (open), the rule that matched, the reason and the Workflow that would run); then, pinned at the bottom, an optional **Note** and one button for each answer the file lists.
Pressing one answers at once, without a confirmation, and **the Answer is final**.
The note goes with it, and later Steps can use both.
A Gate with exactly two answers can also be answered from its [Notification](../notifications.md#answering-from-a-notification), with no note, unless it is an Approval for a Delegate step, has an answer that overrules findings, or is one cdeck wrote itself.

What an Answer will do is written by cdeck where it knows: at a Gate a [Delegate step](spec.md#delegating-adr-0024) names in `approved_by`, how many Child Tasks it creates, the Workflow of the Child Runs, that they run one at a time (or up to N at a time) and how many are stacked on an earlier one; at the Gate for a Track change, the old and new Track and the Workflow picked for the new one.
At the Gate after an Agent resolved Conflicts, what becomes of the branch.
An Answer that the Gate's [Guard](spec.md#guards-adr-0063) stops shows its `does`, else that the Run ends there, also where a Delegate step names the Gate.
At any other Gate it is the `does` the file gives that answer, written as `{answer: no, does: Nothing is written.}` in place of `no` in `answers` (see [the file reference](spec.md)).
An Answer that nothing says anything of is simply not listed there.

At a Gate with an answer that has [`findings`](spec.md#overruling-findings-at-a-gate-adr-0075), the sheet lists the open blocking findings under **Blocking findings**, above the evidence, with a line that says what each answer does to them. Each has its step, where it is, what is wrong and, for wrong behaviour, the trigger, path and outcome. Press **Wrong** or **Defer** to mark one, and press it again to take the mark off. The marks go with your Answer and are held, like the note, while the page is open.
The step tree, the step cards and the values a Condition may read show the names only.

At a Gate that a [Delegate step](spec.md#delegating-adr-0024) names in `approved_by`, cdeck itself shows, in the evidence, the Workflow the Child Runs will carry out and the Child Tasks as they will be made, whatever the Gate's message says.
Your Answer there is the Approval of every Child Run.

A warning, which doesn't stop you, says if the Issue's title, body or Comments now differ from the Run's copy.
No warning shows if cdeck can't read the Issue, or it has been closed.

After a Combine step in which [an Agent resolved Conflicts](spec.md#letting-an-agent-resolve-conflicts-adr-0038), cdeck adds a Gate of its own, which no Workflow file lists and none can leave out.
Review the code before you answer.
For each Conflict the sheet shows:

- both branches, each with the Child Tasks whose work it held;
- each file that was in Conflict, with the Agent's reason and two differences, folded until you open them: one from each side to the Agent's result.
  Work the Agent dropped shows as removed lines in the difference from the side it came from, also where the file was taken whole from the other side, which `git show` of the merge says nothing about;
- apart from those, the other files the Agent changed, each with its difference from how git merged it.

A file that was added or deleted, or is the same as on one side, is said in words, as is a binary file, which has no lines to show.
Of a difference longer than 20,000 characters only the beginning is kept, with a note of how many lines are left out.
The differences are stored with the Run before it reaches the Gate, so they don't follow what you change later, and they can still be read after `no`.
The sheet says if the branch has moved since cdeck left it: `go` then takes the branch as it is.
Once the Gate is answered or Cancelled its Step in the timeline keeps all of this, also after a Retry, which brings a Gate of its own.

You can't edit the result in the sheet.
To correct it, open a Session on the Task, commit there, end the Session and answer `go`.

- **go** keeps the merges and carries the Run on.
  Commits you made on the branch meanwhile are kept, and are part of the step's result.
- **no** puts the branch back to where it was before the step, which drops all its merges, and fails the Run at the Combine step.
  Your note is kept with the Answer.
- **Cancel** puts the branch back too.

If you have committed on the branch, changed a file or checked out another branch in the Worktree, `no` and Cancel leave all of it alone, and the Combine step says so and names the commit the branch began at.
A Session that is open alone changes nothing about that.
After a `no` with your commits on the branch, the Resolution stays, and the message says that a Retry takes it without another Gate, as you have seen it; a Resolution that no Gate has shown always gets one.
If the Worktree was removed meanwhile, `no` and Cancel leave the branch as it is and say so.

`go` is refused, with the reason, and the Run stays At the Gate with nothing changed:

- while a Session is open on the Task (`session_open`), or if cdeck can't tell (`sessions_unreadable`);
- if the Worktree has uncommitted or untracked files, or its state can't be checked (`worktree_dirty`).
  If the Worktree was removed meanwhile, the branch alone is judged;
- if the branch no longer holds the commit of every combined Child Task, also one no branch holds, which the message names (`child_commit_missing`), or is gone (`branch_gone`).

None of these refuses `no`.

A Gate waits as long as you leave it, with no default, timeout or reminder, and keeps its Task from having another Run until you answer or Cancel.
You can only answer in cdeck, not on GitHub.

## Child Runs

A Workflow with a [Delegate step](spec.md#delegating-adr-0024) hands the Tasks that its creating step made to another Workflow.
At the Gate before the creating step you see the list, and your Answer begins one Child Run on each Child Task, in the order of the list.
The Parent Run goes on once they are Queued.

- The children run as any Runs do, with no special case: independent ones run side by side as far as the Agent step limit (one per Project by default), the ceiling and the Plan threshold allow, so one at a time at the default, in the order of the list.
  The Gate says "one at a time", or "up to N at a time", N being the Agent step limit, or the ceiling if that is lower.
  A child that builds on another waits for it.
  Each shows as Queued, with what it waits for, until its turn.
- Each child has the [Priority](tracks.md#priority) of the Parent Run's Task, whatever its own Task's Track says, so the whole set moves through the Queue together. Only a Priority [set on the Child Task](../board.md#priority) wins over it.
  A child waiting for the one it builds on holds back no other Run, whatever its Priority.
- A child holds the title and body cdeck wrote.
  If someone edited the Issue first, it begins all the same, and its Task gets a note that it did.
- Cancelling the Parent Run cancels the children that haven't ended.
  Cancelling one child leaves the Parent Run, and the other children, going.
- A failed Child Run is [retried](#a-run-that-failed-or-was-cancelled) like any Run while its Parent Run is unfinished, as when it waits At its Join.
  Once the Parent Run has ended, the Retry is refused (`run_not_retryable`): its commits would land on a branch no Join combines, so Retry the Parent Run instead.
  The page of a Failed child whose Parent Run was Cancelled has no **Retry**, and says "Failed, and its Parent Run was Cancelled. Retry the Parent Run to carry it on." with a link to the Parent Run.
  One whose Parent Run Failed or Completed has no **Retry** either, and says "Failed, and its Parent Run has ended, so it can't be retried on its own." with the same link.
- A Workflow may then have a [Join step](spec.md#joining-adr-0024).
  The Parent Run is **At a Join** until every child is Completed or Cancelled, and shows that on its Card, on its page and in the Runs tab, in a group of its own.
  It is not waiting for you, so it adds nothing to the Desk's **Needs you**, and it holds no place under the limit, so the children run in turn as before.
  A Failed child holds the Join until you Retry it.
  A Parent Run cancelled at a Step after its Join, such as Combine, Review or Merge, can be [retried](#a-run-that-failed-or-was-cancelled) from that Step, and nothing is done to its children: their work is already combined or counted.
  One cancelled At a Join is [retried with the Child Runs its Cancel took with it](#a-run-that-failed-or-was-cancelled), and waits At the Join for them again.
  One cancelled before any child was cancelled with it can't be retried, nor can a Child Run cancelled on its own.
  A child that is Asking keeps it waiting until you answer.
  Cancelling the Parent Run cancels the children that haven't ended.
- The Steps after the Join can read how it went: `outcome` is `completed` when every child Completed and `some_cancelled` when any was Cancelled, including one cdeck cancelled because its Task reached Done.
  `summaries` has each child's last summary.
- A Child Run whose item was blocked by an earlier one waits as **waiting for the Child Run it builds on** until that one Completes, and its branch then starts from that one's branch, so the children form a stack of branches.
  A Child Run that finishes without a commit of its own counts as Failed.

The shipped [Breakdown Workflow](breakdown.md) uses all of this: one `go` at its plan Gate creates the Child Tasks, runs the `implement` Workflow on each as a stack, waits At a Join, combines the children's branches into one, and reviews that branch against the spec, which stays a Note on the Task, in a [Repeat that ends](README.md#the-review-repeat), before it Notifies you.
Where every child Completed, what blocks goes to an Agent step that fixes it on that branch and commits, at most twice.
Its Merge step, where the review and the Page check were `clean` (or overruled by you) and the suite passed, merges the one Pull request for the whole Breakdown if the Project allows it and the Task's Track, and the Track of each Task whose work is on the branch, [does too](tracks.md#may-merge-without-you); otherwise that stays yours (with **Merge**).

### Merging blockers (`cdeck:blockers`)

Where a Delegate step has [`resolve:`](spec.md#letting-an-agent-resolve-conflicts-adr-0038) and a Child Run's blockers conflict, the Child Run's page has a step labelled **Merging blockers** just before its first step that changes files; it exists on that Run only, and no Workflow file lists it.

- Each Attempt is a fold that names the merge it was for (the blocker's branch and the Child Task's) and the Agent's reason for each file in Conflict, or why it could not resolve them.
  There is no composer and no question: the Agent can't ask, and its time limit can't be extended.
- No Gate follows and a success sends no Notification and adds nothing under Needs you.
- It fails all or nothing, with `blockers_conflict` and the Agent's reason: every merge is put back, unless you committed on the branch meanwhile, when it is left alone and the message names the commit it began at.
  Files in `.claude/`, `.codex/`, `.agents/` or `.mcp.json` start no Agent: only you can resolve them, in a Session.
- Uncommitted or untracked files in the Worktree fail it with `worktree_dirty`, and any other move of the branch, such as a reset or another branch checked out, with `branch_moved`.

## Merging by itself

A Workflow can end with a **Merge step**, which merges the Task's branch through its Pull request ([the spec](spec.md#merging-adr-0042)).
It does so only if the Project allows it: **Let Runs merge without you**, under the **Merging** heading of Edit project, is off for every Project until you turn it on, and is unavailable, with the reason, for one with no GitHub repo.
The Task's Track must allow it too, with **May merge without you** on it in Edit project, off until you tick it: see [May merge without you](tracks.md#may-merge-without-you).
The switch's text says what it allows: code nobody has read can reach the default branch.
The Dispatch sheet says, in a line, when the Run may merge without you (the Workflow has a Merge step, the switch is on, the Project has a repo and the [Tracks allow it](tracks.md#may-merge-without-you); otherwise it says nothing), so that you know what your Approval covers; put a Gate before the Merge step to approve each merge from cdeck.

- A Merge step can name the steps that say the work is good, `reviewed:` and `tested:`. It then merges only work that they passed, the very commit that was tested, and each Run is stored as [ready to merge or not](spec.md#ready-to-merge-adr-0073), also where it merges nothing.
  In the editor the Step's card says what they name; you change them in the file.
- While the switch is off, the Tracks don't allow it, the Project has no repo, or the Run is a Child Run, the step is Skipped, with its reason on the Run page, and the Task waits To review with its Merge button.
  Turning the switch off, or clearing a Track's box, while a Run is under way stops the merge at once.
- A Merge step **waits for the checks** of the commit it merges, unless the Project's **Wait for checks** (on by default, under Merging on Edit project) is off. So does [your own **Merge**](../worktrees.md#waiting-for-checks-at-your-press).
  The Run stays Running, and its page says "waiting for checks" and since when.
  It merges once they passed, but no sooner than 60 seconds after it began to wait, so that every check has time to appear; it Fails if one failed, and gives up after 60 minutes (the Run is listed under Needs you; Retry starts a fresh wait).
  If no check appears in the first 60 seconds, it takes it there are none and merges.
  With the setting off it reads no checks, and GitHub may still refuse the merge.
  See [Waiting for checks](spec.md#waiting-for-checks).
- A Merge step **holds back rather than guesses**: it Fails, lists the Run under Needs you and sends a Notification, and leaves the branch as it is, when the branch conflicts with the default branch, changes anything under `.github/`, has uncommitted work, moved after the Run's last step that changes files, or has a check that failed, and when git or GitHub can't say whether any of that is so.
  The failure says what to do.
  Deal with the cause, in a Session on the Task, then **Retry from** the step: it takes the branch as it then stands.
  Where the step names a testing step with `tested` and the branch has moved since that ran, the button reads **Retry from** that step instead: the tests run again on the branch, then what follows them, and a Gate in between asks again.
  The earlier rows stay in the timeline, as replaced by a Retry.
  Inside a Repeat the tests are not run again: the page says so, the Retry fails once more, and you merge by hand.
  See [Retry after the branch moved](spec.md#retry-after-the-branch-moved).
  If you merge by hand instead, a Retry finds the branch merged and goes on without merging again, even after the Task was finished by that merge.
  A merge that GitHub took but has not made, as with a merge queue, Fails the step with words saying so; once GitHub merges it, a Sync finishes the Task.
- With [`resolve:`](#a-merge-steps-conflicts), a Conflict with the default branch doesn't fail the step at once: an Agent resolves it, and the step merges the result only if Verify commands or a GitHub check passed on it (a skipped or neutral check doesn't count).
  With neither, the step is Skipped with that reason and the Resolution stays on the branch for you to look at and Merge.
  Where no step did it, the Merge dialog offers [**Let an Agent resolve it**](../worktrees.md#let-an-agent-resolve-a-conflict), a Run that resolves and tests and merges nothing.
  See [Resolving a Conflict](spec.md#resolving-a-conflict-adr-0068).
- The Run page shows the merged Step with a link to its Pull request, the merge commit (short) and the method.
  A Merge step that was Skipped is shown with its reason; any other Skipped Step stays hidden, as before.
  A Failed one shows its text as other Steps do, with Retry.
- In the editor a file with a Merge step opens in the tree, as a card, and is saved as it was; a misplaced one is flagged on the Step that breaks the rule.
  **Add Step** offers a **Merge step** among the kinds: its panel says the method and the waiting come from the Project, and that it is Skipped while the switch is off or the Task's Track may not merge, and has the switches for [resolving Conflicts](#a-merge-steps-conflicts) and [fixing failed checks](#a-merge-steps-failed-checks).
  Where it is put is checked when you save, by the file validator, and the reason is shown on the Step: only a Condition or a Notify Step may come after it, it is the only one on a path, and an Agent Step that changes files, or a Combine Step, must come before it on every path (a Condition whose every branch has one counts).
- The Task goes to Done when the Run ends, not at the merge: moving a Task to Done cancels its Run.
  A Sync that sees the merge before then leaves the Task alone, and a Run that waited for the Task begins as soon as it is in Done.
- The shipped `trivial`, `small` and `breakdown` Workflows hold a Merge step, only where their checks passed (the full test suite `passed`, the review, and the Page check, `clean` or overruled by you, and for `breakdown` no Child Task left out), so turning on **Let Runs merge without you** and ticking **May merge without you** on your Tracks is all it takes.
  Each of those steps has `resolve: {}` and `fix_checks:`. A Project with no checks on GitHub needs `verify` commands under `resolve:`, in its own copy of the file, for a resolved Conflict to be merged without you.
  A blocked, escalated, failing or questioning path never reaches it, and the Run's Notification says so (a suite that was `not_run` fails the Run).
  `implement.yaml` has none: it runs no checks, and as a Child Run's Workflow its step would always be Skipped.
- **Run children** can add a Merge step to the Run it begins: tick **Merge when all children are done** in its dialog (unticked each time, and disabled with the reason when the switch is off, a Task's Track may not merge, the Project has no repo, or a Child Task is left out for another reason than being in Done or in Intake).
  One confirmation then carries the children through to the merge.
  A Child Task cancelled or left out makes the Merge step Skipped, and the set stays one Pull request for you to Merge.
  See [Run children](run-children.md#merging-when-all-children-are-done).

## Asking

An Agent step whose Workflow file [says so](spec.md#asking-adr-0021) can have questions for you.
The Run is then **Asking**, and the bottom of the page, or on a phone its **Questions** tab, shows the questions as plain text, a box for your reply and three buttons, which on a phone stay at the foot while the questions scroll:

- **Answer** sends what you typed.
  It is disabled while the box is empty.
- **Go with recommended** sends `Go with recommended`, followed by anything you typed, such as an exception.
  It is always there, whether or not the questions recommend anything: cdeck can't tell.
- **Carry on without answering** sends nothing, and ignores what you typed.
  The Step succeeds with its output as it stands, no Attempt is added, and the Run carries on to the next Step, so the Workflow file decides what happens with the questions, such as adding them to the Task as a Note.
  For a Combine step the page says under the button that it fails the step, and puts the branch back, instead.

Each acts at once, without a confirmation, and **is final**.
A press for questions that have since been dealt with, such as on a second device, is refused: the page says why and still shows what you typed, so that you can copy it.
To drop the Run instead, **Cancel** it.
An Answer holds up to 10,000 characters, the phrase of **Go with recommended** included; where your text leaves no room for the phrase, that button is disabled and says so.

As at a Gate, a warning, which doesn't stop you, says if the Issue's title, body or Comments now differ from the Run's copy.
If they matter, Cancel and Dispatch again.

After **Answer** or **Go with recommended**, the same Step runs again as a new Attempt, in a new conversation that is given the Step's prompt and every earlier round of questions and Answers.
It has its own limits, cost and log, and [waits its turn](#queued-runs) like any Agent step.
If it still has questions you are asked again; otherwise the Run carries on from the new result.

The Agent of a Combine step that [resolves Conflicts](spec.md#letting-an-agent-resolve-conflicts-adr-0038) may ask too, where the two sides of a Conflict contradict each other, with a recommended answer to each question.
Then nothing is half merged: the branch and the Worktree are as just before that merge, the merges resolved earlier stay, and you may open a Session.
Your Answer, in the same dock, starts a new Attempt on that Conflict, which is told the earlier questions and Answers; if you resolved the Conflict in a Session meanwhile, no Agent runs.
If you commit on the branch while the Run is Asking, cdeck never puts the branch back past that commit, and says so if the step later fails, naming the commit the branch began at.
Each round's questions and your Answer stay on the [Run page](#the-run-page), with the Attempt that asked.
A [Retry](#a-run-that-failed-or-was-cancelled) of a later failure keeps every round.

An Asking Run waits as long as you leave it, with no default, timeout or reminder, and keeps its Task from having another Run until you answer or Cancel.
Nothing is written to GitHub because a step asked.
Answering keeps the Issue text you approved.

A Run that is Asking shows **Has questions** on its Card, [on the Desk](#in-the-header) and on the Runs tab.
Each time it starts Asking it sends a [Notification](#notifications), which names the Task and does not hold the questions.

## A Run that failed or was cancelled

The bottom of the page, or on a phone its **Failed** or **Cancelled** tab, shows which Step the Run failed at and why, or which Step it was cancelled at and who cancelled it.

- **Retry from** that Step runs it again.
  For an Agent step that is a new Attempt, with a new conversation.
  For an Agent step with limits you can first raise its limits: `minutes`, `usd` and `turns` for Claude Code, `minutes` and `tokens` for Codex (which is how a step that failed as `token_limit` gets more); a field left empty keeps the last limit.
  Asking for a limit the step's Agent doesn't take (`tokens` of Claude Code, `usd` or `turns` of Codex) is refused with `limit_not_taken`, and nothing is retried.
  - An Agent step that failed before it had an Attempt has no last limit: Retry runs it under the limits in the Run's copy of the Workflow file, with the defaults where that gives none.
  - Such a step has no limit fields, so you can't see or raise its limits on the Run's page.
  - Raised limits are kept by the Attempt that runs under them.
    If the Step fails again before that Attempt begins, they are lost: the next Retry uses the last Attempt's limits, or the file's if there is none.
  - A Step that failed after an [Answer](#asking) before its new Attempt began is treated the same: Retry uses the file's limits, not those of the Attempt that asked, and shows no limit fields.
  - A Retry keeps every earlier round of questions and Answers in the new Attempt's prompt.
- A Combine step whose Conflicts [an Agent may resolve](spec.md#letting-an-agent-resolve-conflicts-adr-0038) is retried by merging the children again from the start, so an Agent resolves each Conflict anew.
  The page offers the limits of the step's Agent to raise, which hold for each Attempt of that Retry, also where no Agent has yet been at work on it, when the step has `resolve`.
  After a `no` with a note, the Agent is given the note, which is about all the Conflicts of the step.
  A Conflict in `.claude/`, `.codex/`, `.agents/` or `.mcp.json` fails the step with `combine_conflict` without an Agent, naming the files, and only you can resolve it, in a Session: merge the child's branch there, then Retry.
  A Resolution that stays on the branch (as after a `no` with your commits on it) is taken up again by the Retry, with or without a Gate as it says.
  What you merged by hand first is not merged again.
  Its failure says what became of the branch: that it is back where it was before the step, or that cdeck left it alone because you had changed it, with the commit it began at.
- A Child Run that failed with `blockers_conflict` is retried by merging its blockers again from the start (ADR-0049).
  Its `cdeck:blockers` step ("Merging blockers") stays as it ended, with its Attempts; an Agent starts only if a merge still conflicts, and then in a new step, `cdeck:blockers:2` and on, so every try keeps its history.
  After a merge you made by hand in a Session and committed, no Agent runs and no step is added.
- **Accept these changes and carry on** is offered only where a Step failed solely because of changes to branches or tags other than the Task's own.
  It lists each one's old and new value, counts the Step as succeeded and carries on without running it again.
  cdeck restores nothing.
  For a Combine step an Agent resolved Conflicts for, whose merges were put back as it failed, Accept puts what the Agent resolved back onto the branch, then goes on to the merges that are left and the Gate.
  It is refused, with the reason and nothing changed, if the branch has moved or the Worktree has unfinished work, and it is offered only where the step failed for those branches or tags alone.
  If the Step's result also [asks](#asking), the Run is Asking instead.
  Most of what you and other Agents do in the repository meanwhile is not counted: new branches and tags, commits added to any branch (so a `git pull` that only fast-forwards or merges is fine), and a deleted branch whose commits are still on another one.
  What fails the step is a branch deleted with commits no other branch has, a moved or deleted tag, a rewritten branch, and a commit of the step itself on another branch.
  A branch rewritten by another Task of the Project that was busy meanwhile with a step, a Combine step or a Session is not counted either, except that a Session that began and ended during the step is not known.
  On a `cdeck:blockers` step whose Attempt failed only with `refs_changed`, Accept puts back what the Agent resolved, finishes the merges that are left and the Child Run goes on; it is offered exactly when Retry is for that Child Run.

For a Linked Task both are an Approval, like Dispatch: **Text you approve by retrying** shows the Issue and the Notes as they are now, and they are refused if they change again or the Issue is closed.
The same holds for a Local Task, whose text is its own: Retry and Accept send the text shown and are refused without it.
Editing, removing or breaking the Workflow file doesn't stop either, as the Run has its own copy.
If the Issue's text can't be read, the dock says why and neither button works.

Both are refused for a Task in Done or with another unfinished Run, and the page then shows no **Retry** for it: the Run says whether a Retry is on offer (`retry` of the Run, ADR-0047), and the page only shows that.
Nothing is retried by itself.

A Cancelled Run is retried in the same way, with the same limits and the same Approval, whether you cancelled it, cdeck did because its Task went to Done (once the Task has left Done) or something else did.
There is no **Accept** for it.
A Run Cancelled before it reached a Step, or Given up as a Failed Child Run, has no Step to retry from, so it has no dock and Retry refuses it: Dispatch the Workflow again.
A Child Run Cancelled with its Parent Run shows no Retry: its Run page says "Cancelled because its Parent Run was Cancelled. Retry the Parent Run to carry it on." and links to the Parent Run.
A Parent Run you Cancelled while it waited At its Join can be retried: its Retry also brings back the Child Runs its Cancel took with it, and the Parent waits At the Join for them again.
One press approves the Parent's text and the text of every child that comes back, and it is all or nothing: if any of that text changed since you were shown it, nothing is restored and you look again.
Each child carries on from the Step where it ended, one that was waiting its turn goes back to waiting for what it builds on, and they keep their places in the Queue.
A child you Cancelled yourself before the Parent, one whose Task is in Done or deleted or has a later Run, one whose own Retry would be refused (such as one cancelled at a Combine step whose branch is yet to be put back), and any child that builds on one of these stay Cancelled: the Join counts them as Cancelled, and Combine lists them as left out.
The Parent's Retry form keeps the Parent's own text and limit fields, and adds what the one press approves.
Under **Come back with this Retry** it lists each returning child by its Task title, with its text collapsed as a Linked Task's is; the children have no limit fields.
Under **Stays Cancelled** it lists each child that doesn't return with the reason, such as "builds on Child 4, which stays Cancelled".
Where Child Runs were cancelled with the Parent but none comes back, a warning says so and that the Join goes on without them; the Retry is still allowed.
If any text or the set of returning children changed since the form was read, nothing is restored: the form reads the list again and you Retry again once you've looked it over.
A Parent cancelled before this existed has no child to bring back and isn't offered a Retry: it shows no Retry button, and its note says to Dispatch the Workflow again.
A Failed Child Run can't be retried while its Parent Run is Cancelled; once the Parent is back At its Join, it can.
A Cancelled Run that has begun Child Runs at any other Step, a Cancelled Child Run on its own and a Run Cancelled at the Gate cdeck adds for a Track change or for a [Close suggestion](tracks.md#a-close-suggestion-adr-0089) or a [blocker suggestion](tracks.md#a-blocker-suggestion-adr-0089) can't be retried either: Dispatch the Workflow again.
A Failed or Cancelled Run can be retried or accepted only while it is its Task's latest Run: after a later Run, the older one shows no Retry and takes no Accept.
What **Retry from** does depends on where the Run was:

- **An Agent step that was Queued or Running** gets a new Attempt, with a new conversation.
  If the cancelled one is [still stopping](#a-cancelled-step-that-is-still-stopping), the Run is Queued and starts by itself.
- **An Agent step that was [Asking](#asking)** runs again as a new Attempt.
  Earlier answered rounds stay in its prompt; the unanswered questions stay with the old Attempt.
- **A Gate** waits for your Answer again, and its [Notification](#notifications) is sent again.
- **An Issue step** is carried out again.
  A Comment already posted by that Step of the Run is not posted twice.
- **A [Merge step](#merging-by-itself)** begins again, and takes the Task's branch as it stands at the Retry, as after a failure: commits pushed to it since the Cancel are merged too, without the step saying the branch moved.
  Look at the branch before you retry.
  A commit the tests didn't see is not merged: the Merge step Fails, and a [Retry of it](#merging-by-itself) tests it.
  Where the merge was already made when the Run was Cancelled, nothing is retried: the Task is finished at the next Sync.

The branch, tag and configuration checks that follow a file-changing step are not run on a cancelled Attempt, and a Retry compares against the branches and tags as they are when it begins.

## Verify commands

An Agent step that changes files may carry a `verify:` block: commands, such as a repository's lint checks, that cdeck itself runs on the step's work once the Agent has finished, so the check doesn't rest on the Agent doing what its prompt asks.

```yaml
verify:
  rounds: 2
  commands:
    - { run: uv run ruff check ., dir: backend }
    - { run: uv run ruff format --check ., dir: backend }
    - { run: npm run lint, dir: frontend }
```

- Each command has a `run` and an optional `dir`, relative to the Worktree's root.
  All of them run, and the step also fails verification if it left uncommitted or untracked files.
- If any fails, the Agent is sent back to fix it, at most `rounds` times (1 to 3, 2 if not said).
  After that the step fails as `verify_failed`.
- **Retry** of a `verify_failed` step runs the commands again before any Agent, so you can fix the branch in a Session first.
  **Accept** is not offered for it.
- The commands run in cdeck's Sandbox with the step's own Grants, so grant what they read.
  Without a network Grant nothing can be downloaded: dependencies such as `.venv` and `node_modules` must already be in the Worktree.

The shipped Workflows have no active `verify:` block, as the commands and folders are those of one repository.
The build step of [`implement.yaml`](implement.yaml), the implement, fix and tidy steps of [`small.yaml`](small.yaml) and [`trivial.yaml`](trivial.yaml) and the fix step of [`breakdown.yaml`](breakdown.yaml) hold a commented example instead.
Fill in your Project's own commands in your copy and uncomment it.
Without it, cdeck itself runs no check after the Agent: only the prompt asks the Agent to run them.

Every field and rule is in the [file format](spec.md#verify-commands).

## The Workflows page

**Workflows** opens it, at `/workflows`.
The button is in the header, beside **Desk** and **Board**, and carries no count.
In the [phone layout](../phone.md#bottom-tabs) it is the **Workflows** bottom tab instead, and the page's own header has a **Board** button that goes there.

| Tab | What it lists |
| --- | --- |
| **Runs** | One Project's Runs, grouped: At a Gate, Has questions (the Asking ones), At a Join, Running, Queued and Finished, the last holding the 20 begun most recently. Each shows its Task, Workflow, latest Step, state and the time since it began, or that it took. |
| **Queue** | One Project's Queued Runs in the order they will run, each with its place, its [Priority](tracks.md#priority) where that isn't Normal, what it waits for and how long since the Run began. |
| **Workflows** | Every Workflow file, whatever its Project, [grouped by Project](#the-workflows-tab): its name (the file's `name:`, or else its id) with the file name under it, description, Projects, whether it is usable (and the error if not), its [Trigger](#triggers) and **Edit**. **New Workflow** [makes a file](#creating-renaming-duplicating-and-deleting). |

Each group on the Runs tab carries the number of its Runs.
A Run waiting on you is edged in amber, a Failed one in red.

Runs and Queue have a Project switcher, beside the page's title.
The Project chosen is the one the Board shows next, and the other way round.
The Agent step limit and the Read-only step limit count each Project alone, but the ceiling counts all, so a Project's Queue can wait on another's Run only through the ceiling.
Pressing a Run opens its page.

### The Workflows tab

The files stand under headings, each with the number of its files:

- one for each Project, in the order of the Project switcher, with the files that name only it (an archived Project's after the others);
- **Shared**, with the files that name several Projects;
- **Other**, with the files whose Projects can't be read and those whose only Project is none of cdeck's.

Each file and Draft is listed once, and a heading with nothing under it is left out.
A [Draft](spec.md#drafts) for a file that is there stays on that file's card; one for a new file goes by the `projects` its text names, or under **Other** if they can't be read.
The files are listed once the Projects are read too. If they can't be, the files are one list with no headings.

Each heading, **Shared** and **Other** included, folds and opens its group, and keeps its title and number when folded.
At first only the group of the current Project is open, the one the Board and the **Runs** and **Queue** tabs show; with no group for it, all are folded.
A group you folded or opened stays so until you reload the page, and the others follow the current Project when you change it.
A folded heading also says how many of its files are not usable, have a Draft or have warnings, as "1 not usable · 1 Draft".

A file with a [Verify command](spec.md#verify-commands) whose `dir` a Project it names doesn't have lists a warning on its card for each such Step, `dir` and Project, in amber.
It is not an error: the file stays **Usable** and can be Dispatched, since a Task may create the directory.
A Draft for a new file has no warnings on its row; the check in the editor gives them.

## Editing a Workflow file

**Edit** on the **Workflows** tab opens any file, valid or not, on the desktop and on a phone, as a [tree of its Steps](#the-step-tree) or as its YAML in a plain text box.
**Tree** and **YAML** switch between them, and unsaved changes are carried across.
What you save is the text of the YAML view, comments and formatting included; [editing a Step](#editing-a-step), [the settings and Grants](#editing-settings-and-grants) or [changing the Steps](#adding-moving-and-deleting-steps) in the tree changes that text.
You can still edit the files on disk: they are read afresh.

The heading is the Workflow's name as saved (its `name:`, or else its id), with the file name under it, as on the list.
Both change when you save, not as you type.

- The text is checked as you type, with the same checks and the same error as the list.
  **Valid** or the error stands above the box; the tree [shows it at its Step](#errors-in-the-tree) where it can.
- [Warnings of a missing Verify directory](#the-workflows-tab) are listed under **Valid**, in Tree and in YAML, and follow the text as you have it: correct the `dir` and the warning goes.
  They neither stop a save nor ask about it.
- **Save** writes the file.
  It stays at the foot of the window while the Steps scroll, with **Unsaved changes** beside it, in amber, until you save.
  A text with an error is not saved: cdeck shows the error and asks, and **Save anyway** saves it all the same.
  An invalid file can't be Dispatched.
- A save that [widens a Grant or a Trigger](#confirming-a-save-that-widens) lists what changes and writes nothing until you press **Confirm and save**.
- If the file has changed on disk since you opened it, the save is refused.
  **Overwrite** writes yours over it; **Reload** reads it again, dropping your changes after asking.
- These three questions are asked in one dialog over the editor, at the top of the window on a phone, wherever you had scrolled to.
  Its buttons stay in view while a long text scrolls above them.
  **Cancel**, which has the focus, Escape and Android's back write nothing and keep your text, and an opened Draft; **Save** asks again.
  While your answer is carried out the dialog stays open and can't be closed.
  If that save is refused for another reason, the same dialog asks the next question.
  Changing the text withdraws the question.
- A save that fails for any other reason, as when cdeck can't be reached, says why above **Save**.
  A file removed or renamed meanwhile can't be saved: copy your text elsewhere.
- The text box is never refreshed behind your back.
- With unsaved changes you are asked before you leave: by another tab, **← All Workflows**, anything in the header or the bottom tabs that opens another page, the browser's or Android's back button, a tapped Notification, or closing or reloading the page.
- A save keeps the file's name and extension, writes through a symlink to its target, and keeps CRLF line endings where the file has them.
- A file whose [name isn't allowed](spec.md#workflow-files-adr-0014) opens read-only: [rename it](#creating-renaming-duplicating-and-deleting) first.
  A file that isn't UTF-8 text can't be edited here.

A Run keeps the copy of the file it began with, so saving changes nothing about Runs already begun.

### The Step tree

The tree shows the Steps of the text as you have it, from top to bottom, the same at every width.
Here you can [add, move and delete Steps](#adding-moving-and-deleting-steps) and [edit](#editing-a-step) each kind of Step, as well as [the Workflow's settings and Grants](#editing-settings-and-grants); change anything else in the YAML view.

- Each card has the Step's id and kind, then a plain sentence about the Step from the latest check of the text ("Runs the implement skill."), and its essentials: an Agent step's skill, whether it changes files; the value a Condition reads; an Issue step's comment; the labels a Task step adds and removes and its Note; a Notify step's message; a Gate's message and answers.
- Every other field a Step sets (its model, Grants, limits, `ask`, `fails_on`, `assess`, prompt and the like) is folded under **More** just below its card, which stays open or closed as you left it while you edit. Which fields a kind shows openly is kept in one list (`stepFields.ts`); everything else goes under **More**, whose button counts them, and long values are cut short there. A list shows as separate items (each Grant on its own), simple settings such as `limits` as pairs (`minutes 60 · usd 10`), an empty list as none, and anything nested, such as `output`, as cut-short JSON. The YAML view shows them whole.
- The sentence is the kind's name until the first check answers, and stays as it was while a check runs or fails, or when the text does not parse; each answer after an edit updates it, one that finds a problem included.
- A card whose Step reads the output of other Steps ends in a **Reads** line naming them, from the latest check, which updates and is kept as the sentence is.
  Tapping a name opens that Step, in the panel on a desktop and in the sheet on a phone; a Step that reads nothing has no such line.
- The open Step's panel (a sheet on a phone) ends with **Used by**: the Steps that read this one, by a `{{ step.field }}` in their text, a Condition's `value`, a Join's `delegate` or a Combine's `join`, from the latest check.
  Each is a button that opens that Step; where none reads it, the panel says so.
  Like the sentences, it stays as it was while a check runs or fails.
- While a Step is open, the cards at the other end of its connections are marked, from the same check, at every width: a card whose output the open Step reads says **→ Read by the open Step** and has a solid bar on its left, and a card that reads the open Step says **← Reads the open Step** and has a dashed bar. A Step on both ends shows both. Closing the Step clears the marks.
- A Condition's cases and `otherwise` are indented below its card, hung from it by one line down their whole length, and each can be folded away.
  Each branch's heading says what it tests, such as "`brief.outcome` is `done`" ("The value is `done`" while the Condition's value is not set), and the last one says "Otherwise".
  Folded, a branch says how many Steps it holds, those of the Conditions inside it included ("3 Steps", "No Steps").
  An empty branch says "No Steps: the Run goes on after `decide`", naming its Condition.
- Only `true` and `false` are read as booleans, as cdeck reads them, so `yes` and `no` are text.
- A file the tree can show opens in it, valid or not.
  A Step still missing fields is shown with what it has.

Some files open in the YAML view instead, which says why, and **Tree** stays unavailable until that is put right:

- the text can't be read as YAML;
- it is not the shape of a Workflow: `steps` is not a list, a Step has no id or kind, or a field the tree shows holds the wrong sort of value;
- a key is written twice in one mapping, or a `<<` merge key is used.
  cdeck accepts both, but only the YAML view can edit them.

#### Editing a Step

Tap a Step's card to open it in a panel at the side, or on a phone in a sheet at the bottom.
**Done**, Escape or Android's back button closes it.
**Documentation**, at its head, opens the public page about that kind of Step in a new tab.

| Step | What you can edit |
| --- | --- |
| Agent step | [every field](#an-agent-steps-fields): skill, prompt, changes files, Grants, output fields, limits, model, [**Only Notes of some Categories**](#the-notes-settings), `fails_on`, `ask` and [`assess`](#a-steps-assessment) |
| Model step | [**Only Notes of some Categories**](#the-notes-settings), prompt, **Backend**, model, output fields, the time limit (minutes), `fails_on`, `ask` and [`assess`](#a-steps-assessment) |
| Condition step | the value it reads and its cases, [as below](#a-conditions-value-and-cases) |
| Notify step | its message |
| Gate | its message and answers |
| Issue step | the comment |
| Task step | the labels to add, the labels to remove, the Note, [its Category and whether it supersedes](#the-notes-settings) |
| Combine step | its **Join**, chosen among the Join steps that come before it on every path, and whether an Agent may [resolve its Conflicts](#a-combine-steps-conflicts) |
| Delegate step | **Child Tasks from**, chosen among the Task steps before it on every path; **Workflow of the Child Runs**, chosen among the Workflow ids; **Approved by**, chosen among the Gates before it on every path; and whether an Agent may [resolve the Conflicts](#a-delegate-steps-conflicts) its Child Runs meet. Delegate can be added in **Add Step**, written with the three fields empty |
| Join step | **Waits for**, chosen among the Delegate steps before it on every path. Join can be added in **Add Step**, written with the field empty |

- A Model step's **Backend** picker lists Claude, which leaves out `backend:`, and the Backends set in [Settings](../setup.md).
  A name the file has that Settings lacks stays in the list marked as not set, and the file is invalid until it is set or changed.
  A new Model step starts empty and shows its errors at the field they are about, like any Step.
- A new Combine step starts with no Join.
  Its picker lists only the Join steps before it in its list, or in a list that holds the Condition it is in; a Join inside a branch is not offered to a step after the Condition.
  With none to offer it says "No Join before this step".
- Every Step's panel starts with its **Id**, which you can rename.
  The id is written as you type it, and every field that names the Step follows: `{{ }}` references in prompts, messages and comments, a Condition's value, a Join's Delegate, a Combine's **Join** and a Task step's `create.from`.
  An id that is empty, is not allowed or is another Step's is refused under the field, and the file keeps the id it had.
  Where a reference sits in an anchor or alias the rename is refused too, with a pointer to the YAML view.
- What you type goes into the file's text at once, as an unsaved change: it shows in the YAML view, is checked and is saved with **Save** like one made there.
- Only what you change is written anew.
  Comments, key order, block scalars and `[]` and `{}` lists stay as they were.
  Comments of something you remove stay in the file.
  Text is quoted where cdeck would otherwise read it as something else, and text of several lines becomes a block; a `>` block you edit is folded again.
- Emptying an Issue step's comment, an Agent step's skill, prompt, model or a limit, or removing the last label of one of a Task step's lists, removes the key.
  A new Issue step starts with an empty comment, which the file is invalid until it has.
  Other fields stay, empty, and the file is invalid until they are filled in.
- Where an anchor or alias has a part in a field, the field can't be changed here, and says so: edit it in the YAML view.
  So too for the rare change the editor can't make without harm to the rest of the file.
- A file that can't be saved here can't be edited in the tree either.

#### The Notes settings

- **Only Notes of some Categories**, on an Agent or Model step, is the file's [`notes`](spec.md#the-notes-a-step-is-given-adr-0084).
  Ticking it writes every Category, for you to untick those to leave out; unticking it takes `notes` out, so that the step gets every current Note.
  With every Category unticked the step is given only your Notes and Carry-over Notes, which it always gets.
- **Category of the Note**, on a Task step, is **Plain** unless chosen.
  With a Category there is **Supersedes earlier Notes of this Category** ([the two keys](spec.md#a-task-steps-category-and-supersedes)).
  Choosing **Plain** takes both keys out.
  The card shows both.

#### Offered values

Typing `{{` in a prompt (a Model step's too), a message or an Issue step's comment lists below the box the [values](spec.md#grants-and-values) that Step may name.
Choosing one writes the whole reference, such as `{{ triage.comment }}`.

- `issue`, `task.title` and the local context names (`open_issues`, `files`, `commits`, `glossary`, `kinds`, `areas`, `history`, `parallel_work`, `open_tasks`; see [Context for Model steps](spec.md#context-for-model-steps), [Parallel work](spec.md#parallel-work) and [Open Tasks](spec.md#open-tasks)) are always listed.
- [`your_words`](spec.md#your-words) is listed in a prompt only.
- `<step>.<field>` is listed for each output field of an Agent step, and `answer` and `note` of a Gate, of the Steps certain to have run, as for [a Condition's value](#a-conditions-value-and-cases).
  A reference needs no `enum` or required field.
- A field whose name a reference can't hold, one with a space, `-` or `.`, say, is not listed.
- Typing on after `{{` narrows the list.
  Escape closes it until you type again.
- The YAML view offers nothing.

#### An Agent step's fields

- **Changes files** is on unless the file says `changes_files: false`.
  Ticking it removes the key.
- **Grants** are ticked from those the file's `grants` defines.
  A Grant the Step names but the file doesn't define is marked, and can be unticked.
  Grants are defined in [Settings and Grants](#editing-settings-and-grants).
- **MCP servers** ([ADR-0058](../adr/0058-a-workflow-file-may-give-agent-steps-mcp-servers-contained-by-cdeck.md)) are ticked from those the file's `mcp_servers` defines, as Grants are.
  One the Step names but the file doesn't define is marked, and can be unticked.
  Unticking the last removes `mcp_servers` from the Step.
  A save that ticks a server the Step didn't name before [asks you to confirm](#confirming-a-save-that-widens), as before.
  The servers are defined in [Settings and Grants](#editing-settings-and-grants).
- **Output fields** write the Step's `output`, a JSON Schema, for you.
  Each has a name, a type (text, choice, number, whole number, true or false, list or object), whether it is required, and for a choice its values.
  **Add field** adds a required text field to be renamed.
  - Anything else in the schema, such as a `description` or what a list holds, is kept as written.
    Changing a choice to another type removes its values (`enum`).
    A schema of a type not listed shows as **Other**.
  - A name is written as you type it.
    The Step's `fails_on`, `ask` and `assess` follow it; `{{ }}` references and Conditions elsewhere don't, and the check says which no longer fit.
    While what is in the box can't be the name (empty, another field's, or only digits), the file keeps the name the field had, and the box says so.
  - Removing a field leaves `fails_on`, `ask` and `assess` as they are, so untick what named it.
- **Limits** are minutes, cost in USD and turns.
  Text that is not a number is not written.
- **Fails on** ticks the values of each choice, or true-or-false, field that fail the Step.
  For a field of another type you write the values.
- **Ask** names the questions field (a required text field) and ticks the values of a required choice field that mean the Step is asking.
- A list or block that loses its last entry (`grants`, `limits`, `fails_on`, `ask`) is removed.
- A Step with [`verify:`](spec.md#verify-commands) lists its commands on its card. Its panel adds, changes and removes them, each a command and the folder it runs in (up to 10). Taking out the last one takes `verify:` out, with its `rounds`, `minutes` and `model`, which only the YAML view edits. Where the block has an anchor or alias, the panel points to the YAML view.

#### A Step's assessment

Agent steps and Model steps have an **Assessment** section for their [`assess:`](spec.md#assessments-adr-0061), which says what the Step's output tells of the Task: its Kind, Effort and Areas.

- **Add assessment** writes an empty `assess:` with `when`, `kind` and `reason`, so the file is invalid until they are filled in, and the check shows its errors at the section.
  **Remove assessment** removes the whole key.
- **Assess when** ticks, like **Fails on**, the values of each output field that assess the Task; only required choice fields are listed, with their values to tick, as the check accepts no other; a field the file names that does not qualify is still shown, to untick.
- **Kind field**, **Effort field**, **Areas field**, **Reason field** and **Overlaps field** each pick one output field.
  They list every output field, not only those that qualify: the kind is a text field or a choice of Kinds, the effort a choice of Efforts, the areas a list of text, the reason a required text field and overlaps a required list of whole numbers, and the check says at the picker when the one chosen is not.
  **None** for effort, areas or overlaps removes the key, which is optional.
- Renaming an output field renames it in `assess:` too.
  Removing one leaves `assess:` as it is, and the check then reports at the section.

#### A Combine step's Conflicts

**Let an Agent resolve Conflicts** in a Combine step's panel writes [`resolve: {}`](spec.md#letting-an-agent-resolve-conflicts-adr-0038).
Turning it off removes the key with all its settings.
While it is on, the panel has the four settings, and the Step's card in the tree says that an Agent may resolve Conflicts and that a Gate then follows.

- **Grants**, **Limits** and **Model** work as [an Agent step's](#an-agent-steps-fields) do.
  The limits shown are those the Agent takes (minutes, cost in USD and turns for Claude Code, minutes and tokens for Codex), and any other the file gives, to be taken out.
- **Agent** is the file's unless you pick one.
- Taking out the last setting leaves `resolve: {}`, so it stays on.
- An empty `resolve:` shows as off, with its error, until you turn the switch on or take the key out in the YAML view.

#### A Delegate step's Conflicts

**Let an Agent resolve Conflicts** in a Delegate step's panel writes `resolve: {}`, from the same control as a Combine step's, with the same four settings.
The Agent resolves the Conflicts a Child Run meets when merging its blockers, and cannot ask.
No Gate follows, so the Resolution counts at once, and the Child Run's own tests, review and Merge checks verify it.
The Step's card in the tree says that an Agent may resolve Conflicts and that no Gate follows.
Adding a Grant here asks for the usual confirmation when you save.

#### A Merge step's Conflicts

**Let an Agent resolve Conflicts** in a Merge step's panel, under **Conflicts**, writes [`resolve: {}`](spec.md#merging-adr-0042).
Turning it off removes the key with all its settings.
While it is on, the panel has **Rounds** (1, 2 or 3; 2 is the default and is not written), the same **Grants**, **Limits**, **Agent** and **Model** as [a Combine step's](#a-combine-steps-conflicts), and **Verify commands** as [an Agent step's](#an-agent-steps-fields), written under `resolve:`.
Taking out the last setting leaves `resolve: {}`, so it stays on.

#### A Merge step's failed checks

**Let an Agent fix failed checks** in a Merge step's panel, under **Failed checks**, writes [`fix_checks: {}`](spec.md#merging-adr-0042).
Turning it off removes the key with all its settings.
While it is on, the panel has the same settings as a Combine step's Conflicts, from the same controls, and **Rounds**.

- **Rounds** offers 1, 2 and 3; 2 is the default and is not written, so `fix_checks: { rounds: 3 }` shows 3 and picking 2 again takes the key out.
  A number the file gives that is not offered is shown, to be changed.
- **Grants**, **Limits**, **Agent** and **Model** work as [a Combine step's](#a-combine-steps-conflicts) do.
- Taking out the last setting leaves `fix_checks: {}`, so it stays on.
- An empty `fix_checks:` shows as off, with its error, until you turn the switch on or take the key out in the YAML view.

#### A Condition's value and cases

- **Reads** offers the values a Condition here may read: each required choice (`enum`) in the output of an Agent step, and the `answer` of a Gate, of the Steps certain to have run.
  Those are the Steps before it in its list and before each Condition around it; what is made inside a branch isn't read after the Condition.
- Cases are chosen from the values of the field read, so none is misspelled.
  **Add case** adds an empty one for a value that has none, each case can be given another value, keeping its Steps, and ✕ removes it, telling you first if it has Steps.
- A case that isn't one of the values, for instance after you change what the Condition reads, is marked so.
  cdeck's check says what is wrong with it until you change or remove it.
- A new Condition has an empty `otherwise`.
  One written without it gets it in the YAML view.

#### Adding, moving and deleting Steps

- **Add Step**, at the end of every list, branches and empty ones included, asks for the kind.
  The kinds are listed in groups (Work, Decide, Record, Child Tasks, Ship), each with what it does and when to use it.
  The groups, order and texts come from the schema cdeck serves (`/api/workflow-schema`: `x-groups`, and each kind's `description` and `x-use-when`), not from the editor.
  **Add Step above**, in an open Step's panel, puts the new one before it.
  The new Step opens.
  Below the kinds, **Patterns** are listed, each with its sentence (from `/api/workflow-patterns`).
  Choosing one adds all its Steps at once, with ids that clash with none of the file's; the fields that name each other point at those ids.
  The other required fields are left empty, so the check shows errors at them, and the Pattern's first Step opens.
- A new Step has an id of its own, such as `gate-1`, and empty fields, so the file may be invalid until you fill them in.
  Ids are changed in the YAML view.
- **Move up** and **Move down** in the panel change places with the next Step of the same list.
  **Move to…** lists every place the Step may go, in any list or branch, empty ones included, each named by its list and the Steps either side.
  It warns, under the place and before you choose it, when the move would break a reference (a value made in a branch read after the Condition, or a Step read before it runs); the move is still allowed.
  Between lists the Step is written anew, so one with a comment on it, in it or above it, or written on one line in `{ }`, is not moved: the panel says to use the YAML view.
  In the phone sheet it works the same.
  There is no dragging.
- A Step's comments move with it: those within it, those directly above it and those indented under it.
  A comment above it that a blank line sets apart stays where it is.
- **Delete Step** takes the Step out.
  For a Condition with branches it tells you first that they, and the Steps in them, go too.
  Comments of what is deleted stay in the file.
- As with fields, where an anchor or alias has a part in the Steps concerned, the change isn't made and the panel says to make it in the YAML view.
  So too for moving a Step in a `[]` list that has comments in it.

#### Editing settings and Grants

**Settings and Grants**, above the tree, opens them in the same panel or sheet as a Step.
What you change there is written to the text as [a Step's fields](#editing-a-step) are, and saved the same way, with the same check, version check and [confirmation](#confirming-a-save-that-widens).

| Part | What you can edit |
| --- | --- |
| Workflow | its name, description and Projects, which are ticked among your Projects; and its Agent, Claude Code or Codex, for each Agent step that names none (`agent:` at the top of the file; "Not set" removes it, and Claude Code is used) |
| Trigger | add or remove it, its label, and whether it is enabled |
| Grants | define, rename and remove them; each one's domains, read paths, caches (each a variable's name and its path inside the step's [private cache](spec.md#grants-and-values)), web tools, Unix sockets and command timeout in minutes |
| MCP servers | define, rename and remove them; each one's command (one argument to a box), environment variables, Grants of the server (ticked among [those a server can have](#grants-of-a-server)) and tools |

- A Project the file names that isn't in the list, such as an archived one, is shown ticked after the others.
  To name it again once unticked, use the YAML view.
- A key the file didn't have is put where the [format](spec.md#workflow-files-adr-0014) lists it, so a new name or Trigger doesn't land below the Steps.
- Emptying the name or description removes the key, as does emptying the command timeout, removing a Grant's last domain, read path or cache variable, or unticking web tools or Unix sockets.
  Enabling a Trigger removes `enabled: false`.
  Removing the last Grant removes `grants`.
- A command timeout that isn't a number stays in its field and out of the file.
- A Grant's domain may be an `IP:port`, such as `172.18.0.5:8080`, to reach a container your compose file runs.
  Give the container a fixed address in the compose file (`ipv4_address` on a network with a `subnet`), for the grant names that address, not the container; one Docker picks at start changes between runs.
  A domain with a colon that isn't an IPv4 address and a port makes the file invalid.
- A Grant is renamed as you type its name.
  While what is in the box can't be the name, the file keeps the name the Grant had, and the box says so.
  A new or other name must begin with a letter, hold only letters, digits, `_` and `-`, and not be another Grant's.
- Renaming or removing a Grant leaves the Steps that name it as they are.
  The check then says the file is invalid until you change them: the Grants of an Agent step, and of a Combine step's `resolve:`, are [ticked in the tree](#an-agent-steps-fields).
- An MCP server is renamed and removed as a Grant is, and the Steps that name it are left as they are.
  A new one starts with an empty command, to be filled in; the file is invalid until it is.
  Its environment values are literal and not secret, as the file's schema says.
  Removing the last tool removes `tools`, so the Step gets all of the server's again; removing the last variable removes `env`.
  A key `mcp_servers` the file didn't have is put after `grants`, before the Steps.
  Saving a file that adds a server, changes any field of one, or has a Step name a server it didn't ask for [asks you to confirm](#confirming-a-save-that-widens).
- <a id="grants-of-a-server"></a>**Grants of the server** lists only the file's Grants [a server can have](spec.md#mcp-servers-adr-0058): none with caches, web tools or a command timeout, and a line under the list says when some are left out.
  A ticked Grant stays listed until you untick it, saying why it can't stay (or that the file doesn't define it).
  Where you give a Grant that a server uses one of those three, a warning under that field names the server; the edit is still written, and nothing is unticked for you.
- A part of the wrong shape, such as `projects` that is not a list, says so in the panel: edit it in the YAML view.
  The same goes for what an anchor or alias has a part in.

#### Errors in the tree

An error about one Step is shown on that Step's card, in the same words as in the list, and the line above the tree names the Step.
A folded branch that hides the card says that it has the error.

Any other error stands at the top: one about the file's name or YAML, its settings or a Grant's definition (such as a refused read path), or the list of Steps itself.
The YAML view always shows the error at the top.
Only the first error is reported, so another may appear once it is put right.

The panels show it at the field too, down to the item of a list or the case of a Condition:

- in the [panel](#editing-a-step) of the Step it is about, or at the top of that panel where no field there is the one;
- in [**Settings and Grants**](#editing-settings-and-grants), for one about the name, description, Agent, Projects, Trigger or a Grant.
  It stays at the top of the page as well.

#### A Grant that opens cdeck itself

> **A Grant can open cdeck itself to an Agent step** (ADR-0013, ADR-0022).
> An Agent step given certain Grants can reach cdeck's own API, which has no login.
> Through it the step could write Workflow files, Dispatch, answer Gates and open Terminals, which is a shell outside the sandbox.
> This exists today; the write endpoints add self-widening of Grants.
> cdeck will **not** refuse such Grants.
> The widening confirmation is no defence, as a request to the API can confirm itself.
>
> - With no domain Grant and no web tools: not reachable (documented, and observed by the containment prototype).
> - `domains` naming `localhost` or `127.0.0.1`: reachable by shell commands (from docs and source, not run).
> - `domains` naming the machine's tailnet IP with `tailscale serve` on: probably reachable (inferred).
> - `web_tools: true`: WebFetch may read, though not write, through the tailnet HTTPS name (inferred).
> - A bare `*` domain: untested.

### Confirming a save that widens

cdeck compares the file on disk with what you save, and asks you to confirm a save that:

- adds a [Grant](spec.md#grants-and-values), or gives one another domain or read path, web tools, Unix sockets, a longer command timeout (giving a command timeout where there was none counts) or another or a changed entry of `caches`;
- takes from a Grant a command timeout of less than 10 minutes.
  Without one, Claude Code gives a command 2 minutes unless the Agent asks for longer, and lets it ask for up to 10;
- makes an Agent step, a Combine or Delegate step's `resolve:`, or a Merge step's `resolve:` or `fix_checks:`, name a Grant it did not before, a Step with a new id included;
- adds a Trigger, switched on or off, switches one on or gives it another label.
  A change of case only is not another label.

Other narrowing or removing is not asked about, and neither are changes to a Step's limits or to `changes_files`, or to anything else in the file.

The [dialog](#editing-a-workflow-file) lists every change, however many there are, with **Confirm and save** and **Cancel** under the list.

Where the file on disk is not valid, everything in what you save counts as added, so saving something invalid first doesn't get around the question.
With **Save anyway**, what can be read of the Grants and the Trigger is compared as usual.
A text that can't be read as YAML is saved without asking, as it can't run, and the next valid save counts everything as added.

[Creating](#creating-renaming-duplicating-and-deleting) a file that has a Grant or a Trigger, as one from a template may, asks in the same way, everything in it counting as added.

The confirmation is there so that you don't widen anything unawares.
It is no defence against a request to the API, which can confirm itself.

## Creating, renaming, duplicating and deleting

**New Workflow** on the **Workflows** tab asks for a file name, without `.yaml`, what to start from and the Projects.
It writes the file and opens it.
**Rename**, **Duplicate**, **Copy to Project…** and **Delete** are on an open file.

What you can start from:

- **Minimal file**: a valid file of one Notify step.
- **A Starting point**: one of the reference files cdeck ships (`triage`, `triage-local`, `trivial`, `small`, `implement`, `breakdown`) as written, with your Projects in place of its own.
  Each shows its one-line description and what it needs: the skills it names, Parallel Sessions where a Step changes files or delegates, and the Grants it defines.
  A need that a Project you ticked lacks is warned about under the list (Parallel Sessions off, a skill the Agent does not list for it).
  The file is still created: set it up afterwards.
  A Starting point with Grants or a Trigger is written only once you press **Confirm and create**, the Grants being listed.
  Its comments are kept, so change what you want to differ for your Project.
  `triage-local` is invalid until the Backend `local` is set in Settings, so it is refused until then, with that error.
  The [example `triage.yaml`](README.md#triageyaml) only triages: it changes no files, and assesses a Task, which the Project's Tracks route to a Workflow.

- **Rename** changes the file name, which is the Workflow's id.
  The extension and permissions stay.
  Where the `name:` in the file was the old id, it becomes the new one; any other `name:` is kept, so change it under [Settings and Grants](#editing-settings-and-grants).
  Use it also to fix a name that isn't allowed.
- **Duplicate** asks for the copy's name, with `<name>-copy` filled in, and opens the copy.
  It copies the file as saved, comments and formatting included, except that a [Trigger](#triggers) is given `enabled: false` so that the two don't clash, and a `name:` becomes the copy's id, so that the two are told apart in the list.
  A file without `name:` is shown by its file name anyway.
  A `name:` that can't be changed without rewriting the file (it is made with YAML aliases) is kept as it is.
  Where the Trigger can't be switched off without rewriting the file (it is made with YAML aliases or merge keys), the copy is refused: give it `enabled: false` in the original first.
- **Copy to Project…** makes a copy for one Project: its `projects:` holds only the Project you choose.
  Use it for a Workflow whose Steps depend on a repository, such as one with [Verify commands](#verify-commands).
  It asks for the Project and the copy's name, filled in as `<name>-<project>`: the Project's name in lower case, with each run of characters a file name may not have made one `-`, none at either end, and `copy` if nothing is left.
  A name you typed yourself stays when you choose another Project.
  The copy is made as **Duplicate** makes one, with the same refusals, and is refused too where `projects:` can't be changed without rewriting the file (it is made with YAML aliases, or is a `[…]` list with a comment inside) or the file can't be read as YAML.
  If the original doesn't name the Project, or isn't a valid Workflow, the Grants, MCP servers and Trigger the copy gives it are listed first, and it is written once you press **Confirm and copy**.
  The copy opens.
  A copy that is not valid for its one Project, as where `assess` lists by hand the Areas of several, is written all the same and opens with its error.
  The original and the Project's Tracks stay as they are, so [pick the copy in the Project's Tracks](tracks.md).
  An Agent is refused, as for the other three.
- **Delete** asks first.
  There is no undo.
- A name that isn't allowed, or is taken by a `.yaml` or `.yml` file, is refused: nothing is written over.
- A rename, deletion or **Copy to Project…** is refused if the file has changed on disk since you opened it; **Reload**, then try again.
- With unsaved changes you are asked before any of the four loses them.
- Of a file that is a symlink, the link is renamed or deleted, not the file it points to, and the `name:` in that file is never changed.
- Runs already begun are not affected.

### Starting points

cdeck ships six Starting points, the [example files](README.md): `triage`, `triage-local`, `trivial`, `small`, `implement` and `breakdown`.
`GET /api/starting-points` lists them, each with its `id`, its `description` and its `needs`.
`GET /api/starting-points/{id}` serves one file's text, the same bytes as the reference file; an unknown id answers 404.
The description is the file's own `description:`, with its lines joined.
The needs are worked out from the file, not written down a second time:

- `skills`: the skills its Steps name, in order of first use.
- `grants`: the Grants the file defines.
- `parallel_sessions`: whether a Step changes files or delegates, so the Project needs [Parallel Sessions](../worktrees.md) on.

Each is served from a copy in the backend of the file in `docs/workflows/`, which a test keeps the same.

## Moving your own Workflow files

To use a file with an Issue step on Local Tasks too, replace each `type: issue` step that has a `comment` with a Task step that has the same text as its `note`: the text is then added to the Task in cdeck and nothing is posted on GitHub.
The [example Workflows](README.md) do this.

An Issue step only comments on the Issue now.
Labels and Child Tasks are cdeck's own (ADR-0036), and a [Task step](spec.md#steps) writes them in cdeck, so an Issue step that still has `add`, `remove` or `create` makes its file invalid.
You get the error in the Workflows list, in the editor and when you Dispatch, naming each such step and showing the steps to write instead, so you can copy them from the message.
Your files are never changed for you.

| An Issue step with | Write instead |
| --- | --- |
| `add` or `remove` | A Task step with the same `id` and the same `add` and `remove` |
| `create: {from, add, max}` | A Task step with the same `id` and the same `create`. Its items now become Child Tasks of the Run's Task, and `blocked_by` may be one earlier item or a list of them. A Delegate step's `tasks` names it as before |
| `comment` and either of the above | The Task step as above, then an Issue step after it that keeps the `comment` |

For example, this step

```yaml
- id: ask
  type: issue
  comment: "{{ triage.comment }}"
  remove: [needs-triage]
  add: [needs-info]
```

becomes

```yaml
- id: ask
  type: task
  remove: [needs-triage]
  add: [needs-info]
- id: ask-comment
  type: issue
  comment: "{{ triage.comment }}"
```

The labels a Task step writes are cdeck's own: they are on the Task, not on the Issue in GitHub, and nothing needs creating in the repository.
A Trigger fires only on a Label you add yourself, so a step that labels a Task never begins another Run.

A Run that began with the old file and is between steps when you upgrade fails at the old Issue step with the same explanation, and writes nothing to GitHub.
Its page and record open as before.
Fix the file and Dispatch again.
Runs that have ended keep their record, including the Issues an old creating step made.

## Triggers

A Trigger begins a Run without a Dispatch when you add its Label to a Task in cdeck.
It is set in the [Workflow file](spec.md#triggers-adr-0036-adr-0018):

```yaml
trigger:
  label: needs-triage
```

> **Only your own Label in cdeck fires.**
> A label added on GitHub, by anyone, never begins a Run: cdeck does not read an Issue's labels after copying them once.
> Nor does a Label that an Agent, a Task step, an Assessment or an Issue closing set.
> That is what keeps a Run, which reads text others may have written, from beginning without you.

- Add the Label in the Task's Labels list, Linked or Local.
  The Run begins straight away, without waiting for a Sync.
  Where the picker offers a Label that a live Trigger names, it says which Workflow adding it begins.
- If the Task already has the Label from an Agent, cdeck or the copy of its Issue's labels, the Labels list offers **Make it yours (begins the Workflow)**: one action that makes it yours and fires.
  A Label that is already yours does nothing; remove it and add it again to run again.
- The Run holds the title and body as cdeck held them when you added the Label, and leaves out Comments and Notes written or edited after that, and ignores Superseded marks set after it.
  For a Linked Task the Issue is read as the Run begins: if its title or body were edited since, no Run begins and the Card's note says why.
- Several Labels added each get a Run, which [queue](#queued-runs) in the order added.
  A restart between adding a Label and its Run beginning loses nothing and begins one Run.
- A Label added to a Task in [Intake](../board.md#intake) is set and begins nothing, not even once the Task is taken on. The Card shows the same quiet note.
- A Label on a Task that has an unfinished Run or is in Done, or whose Workflow can't be used on it, or whose Issue is closed, begins nothing and is not queued.
  The Task's Card then shows a quiet note under its title, naming the Label and why no Run began; press its **×** to dismiss it.
  Add the Label again to try again.

The Workflows tab shows each Trigger as **Live**, **Disabled** (`enabled: false`) or **Clashing**.
Two enabled Triggers for one label on one Project clash, and neither fires there; Dispatch still works.
An invalid file's Trigger doesn't fire, and fixing the file doesn't fire it for Labels already there.

A [Draft](../../GLOSSARY.md) an Agent submitted shows on its file's row, marked **Draft** with the Task and the reason.
A Draft for a new file is a row of its own, marked as a Draft, with no Edit.
**Open draft**, on the row of a file that has a Draft or of a Draft for a new file, opens the file in the editor with the Draft's text as unsaved changes: the file on disk and its version are untouched, and nothing is written until you save, so you can look it over and adjust it with the usual tools. Above the tree, a summary of the Draft says the Steps it adds, removes and changes, the Projects it adds and removes, and, set apart as a warning, what it widens: the Grants, MCP servers and Triggers it adds. It is of the Draft as submitted, and does not follow your edits. **Reload** brings the file as it is, without the Draft's text and summary. On a phone it is the same, in the same editor. A Draft for a new file opens as an empty file with the Draft's text as unsaved changes, with no file actions (rename, duplicate, copy to a Project, delete) until it is saved.
A Draft is **stale** when the file has changed since it was written. **Open draft** then asks first, naming the file: saving the Draft would replace the changes made to the file since. If you open it anyway, the summary compares the Draft with the file as it is now, and says the file has changed. A fresh Draft opens without the question.
**Save** of an opened Draft is the usual save: the version check, the validity check and the widening confirmation all apply, and a new file's Draft is made as a new file by the same checks as **New Workflow** (a name already taken refuses it). Only once the save has succeeded is the Draft discarded, and its summary goes. A refused save keeps both the Draft and the text in the editor. Leaving the editor without saving keeps the Draft, to open again.
**Discard**, on any row with a Draft (a new file's too), asks first, with a confirmation that names the file and says the Draft cannot be brought back and the file is left as it is. Confirming drops the Draft and its marker from the row; cancelling keeps it.
A Draft never shows on the Board or a Task's Card, and is never listed to run, Trigger or Dispatch.

## Plan limits

Agent steps draw on the same 5-hour and weekly [Plan limits](../sessions.md#context-use-and-plan-limits) as your Sessions of the same Agent.
Claude Code and Codex each have limits of their own, which cdeck keeps and shows apart.
cdeck sets no spend limit across Runs.
Each Attempt has time and spend limits of its own, and its cost is an estimate.
Where the Agent reported readings of the Plan limits, the Attempt shows them as at its start and end, which is not its own use alone.

### Holding Steps back

[`CDECK_PLAN_HOLD_PERCENT`](../setup.md#workflows) is off unless set.
With it set, an Agent step doesn't start while either Plan limit of its own Agent reads at or above it: a Claude Code step is held only by Claude Code's readings and a Codex step only by Codex's.
The one threshold applies to both.
The Run is Queued, the Run page says when the limit resets, and the Step starts by itself.
A hold never stops a running Step and sends no Notification.

cdeck runs nothing to find out the figures.
For each limit of the step's Agent it takes the highest that a live Session of that Agent reported, or else the final reading of the Agent's latest Attempt that has one, if that finished within 30 minutes.
A Codex Attempt's reading is the last one in its conversation file.
A limit past its reset time is ignored, and with nothing known **nothing is held**.

### When the Agent's login fails

A login is renewed by the Agent itself, also in the middle of a step, so you should rarely see this.
Where it can't be renewed, or there is none, the step fails with "The Agent's login did not work." and the Agent's own message.
Log in again on cdeck's machine: `/login` in any Claude Code Session, such as a [New session](../sessions.md#new-session), or `codex login` for Codex.
Then [Retry](#a-run-that-failed-or-was-cancelled).
Logging in doesn't mend every such failure: the Agent's message says more.

### Stopped by Plan limit

An Agent step that the Agent could not go on with because a Plan limit was reached ends **Stopped by Plan limit**: the Run is Failed, with the reset time if known, and the usual failure Notification is sent.
cdeck doesn't wait for the reset and carry on by itself.
[Retry](#a-run-that-failed-or-was-cancelled) after it.

An Agent step whose file names a [`fallback`](spec.md#fall-back-at-a-plan-limit-adr-0081) doesn't fail there: cdeck makes one more Attempt of the step with the second Agent, with the same prompt and Grants.
That Attempt says why it was made, above its turns and tokens.
The Run fails only if it fails too, and no Notification is sent before that.
A Retry starts with the first Agent again.

How cdeck recognises such a hit is [not yet confirmed against a real one](https://github.com/razorblade23/cdeck/issues/222), so one may show as an ordinary failure, or the other way round.
