# Board

The Board is at `/board`; cdeck opens on the [Desk](desk.md) at `/`.

## Task numbers

Every Task has a number, written `T-42`, which names it within its Project. Each Project counts its own: a new Project starts at `T-1`, and two Projects may each have a `T-1`. A Project made before cdeck counted per Project goes on above the highest number cdeck had given out by then, to any Project. It is shown before the title on the Card, at the top of the Task panel, in the title of the [Focus view](focus-view.md#focus-view) and in the corner of an item of the [Desk](desk.md), where it opens the Task, in both layouts. A number is never given to another Task: not after its Task is deleted, and not after cdeck restarts (but see [Renumber](#renumber) for its one limit). Where Tasks of several Projects are listed, each is shown with its Project's name. `#42` always means an Issue. Writing `T-42` in text that is [rendered as markdown](markdown.md#task-numbers) opens the Task with that number in the text's Project.

cdeck stores the number with each Task, unique within its Project, apart from the Task's id, which is its own internal key and is not the number ([ADR-0066](adr/0066-each-project-counts-its-own-task-numbers.md)). The interface shows the number, and reads a `T-42` in a text as the number in that text's Project; the id is only what it opens a Task by. Wherever the API gives a Task's id it gives that number beside it (`number`, `parent_number`, `task_number` and so on), and `GET /api/projects/{project_id}/tasks/by-number/{number}` finds a Project's Task by it, answering 404 when the Project has no such number.

### Renumber

**Renumber** gives a Project's Tasks the numbers 1 to n in the order they were made, Done ones included, so that a Project with high numbers gets low ones of its own. Other Projects are untouched, and so is every Task's id. It is for you only: an Agent can't do it, and `cdeck task` has no command for it. You do it from **Edit project**, under **Task numbers**, on the phone and in a wider window alike.

**Renumber…** opens a dialog with the preview, and changes nothing. It says how many Tasks there are, their old and new range, how many mentions in how many texts are rewritten (**Show the mentions** lists each text by its Task's old number, with each mention's old and new number), what [keeps the old numbers](#renumber), and that the database is backed up first and there is no button to undo it. If Renumber would be refused, the dialog says why and its **Renumber** button is disabled. What changes while the dialog is open, such as a Run ending, shows in it.

Only **Renumber** in the dialog does it; **Cancel**, which has the focus, and Android's back change nothing. It acts on the Project as saved: it neither saves the form nor loses what you typed in it. A failure, such as of the backup, shows in the dialog. Once done, the dialog closes, the panel says the new range and where the backup is, and the Board and every open page show the new numbers without a reload.

It is also in the API, which the dialog uses:

- `GET /api/projects/{project_id}/renumber` is the preview, and changes nothing: how many Tasks (`task_count`), the old and new range (`old_first`, `old_last`, `new_first`, `new_last`), the mentions to rewrite (`mention_count`, and `texts` with the old and new number of each), what keeps old numbers (`keeps_old_numbers`), and, if Renumber would be refused now, why (`refusal_code`, `refusal_reason`).
- `POST /api/projects/{project_id}/renumber` does it, and answers the same with `backup_path`.

**Old numbers stay as aliases.** An old number still finds its Task, in `cdeck task`, `cdeck run` and a `T-42` in text, and what is shown names the Task by its new number. No new Task takes an alias, so the Project's next numbers may jump over some. Deleting a Task keeps its aliases reserved. One limit: the number of a Task deleted *before* its Project was renumbered has no alias, so the Project may give it out again.

**Mentions are rewritten** in the titles and texts of Local Tasks, and in the Handoff notes and Notes of all the Project's Tasks, those in code included. What counts as a mention is what [links](markdown.md#task-numbers): not `NOT-42`, a path or a branch name. Mentions of numbers that are not the Project's Tasks stay.

**These keep the old numbers**, and the aliases resolve them: commits and Pull requests, existing branches and Worktrees, files (such as exported Tasks), the titles and texts of Linked Tasks, which are GitHub's, and Runs, which are records.

**A backup is made first**, also when the [daily backups](setup.md#backups) are off, and if it fails nothing changes. All changes are made together or not at all.

It is refused, with nothing changed, when:

- a new number would equal a number or an alias of the Project, as one `T-` number could then mean two Tasks (`renumber_overlap`): so the numbers must all be above the count of Tasks, and a Project already numbered from 1 can't be renumbered;
- a Task of the Project has a live Session (`project_has_session`);
- a Run of the Project is unfinished, or a cancelled Agent step is still stopping (`project_has_run`);
- the Project is archived (`project_archived`) or has no Tasks (`renumber_no_tasks`);
- the backup fails (`backup_failed`).

## Project colours

Each Project has a colour. It is assigned automatically, one of six by the order the Projects were created, repeating beyond six, until you choose another on the Edit project page: one of the six, or any custom colour. The page warns about a colour that is hard to read on a Card or close to the colour of a state, but lets you save it. It shows, in both layouts:

- as a stripe down the left of each of the Project's Cards, in every Column;
- as the tint of the Project's name on a Card that shows it, as those in **Now** do;
- as the border of the Project switcher, wider on the left, in the colour of the Project selected in it, on every screen that shows it.

## Board layout

A wider window shows **Now** across the top and **Next**, **Later** and **Done** side by side below it. **Now**'s Tasks sit side by side too, the top one on the left, in columns of equal width, and a single Task takes the full width. Where the window has no room for them side by side, they wrap onto further rows. In the phone layout they stay stacked. The Task panel takes the Board's place above 900 px (see [In a wide window](#in-a-wide-window)), and opens over the board from 601 to 900 px and full screen below that: see [Task panel and dialogs](phone.md#task-panel-and-dialogs).

**Done** shows the 20 Tasks you finished last, the newest on top, however long ago that was. When it holds more, a line under its heading says so, such as `Last 20 of 134`, with **Show all**, which brings in the rest and becomes **Show last 20**. Nothing else on the board changes while they load, and if they can't be loaded the last 20 stay and the line says so. The choice is kept while you stay on the Project's Board, and is not stored.

Each Column's heading carries the number of its Tasks, none at zero. **Done**'s counts all of them, also those not shown; **Now**'s carries its WIP status instead, in amber when over the target. In the phone layout the tabs carry the counts. An empty Column shows a dashed outline where a Card can be dropped.

The WIP limit is how many Tasks **Now** holds at most, across all Projects: 2 by default, set by [`CDECK_WIP_LIMIT`](setup.md#settings). The target is one fewer, never below 1, so the status reads **1 of 1** with one Task by default, and is amber with two. A Task entering a full **Now** asks for a **Swap**: another Task leaves it in the same step. If the limit was lowered while **Now** held more Tasks than the new one, those stay, but no single Swap can make room: the entry is refused (reason `now_over_limit`) with **Now holds 3 Tasks, more than the WIP limit of 1. Move Tasks out of Now first.** Once few enough are left, a Swap is offered again.

## Intake

**Intake** is a fifth Column of each Project, for Tasks you have not taken on yet ([ADR-0082](adr/0082-tasks-you-did-not-make-wait-in-intake-until-you-take-them-on.md)). You [take a Task on or turn it down](workflows/using.md#take-on-and-turn-down). What you didn't put on the Board yourself arrives there: every Issue new to cdeck that Sync brings in, whoever filed it (yours included), every [deferred finding's Task](workflows/using.md#the-tasks-made-of-deferred-findings), and every Task an Agent makes, unless it is a Child Task of one you have taken on. A sub-issue of a Task on the Board keeps that Parent Task, stays in Intake and becomes an Open Child Task when you take it on. A reopened Issue's Task goes to Later if you had taken it on, and otherwise to Intake. One you hadn't taken on goes to Later too, and is then taken on, if a Task that is taken on, in Done or not, is below it at any depth, as in Intake it would take that Task off the board, now or once reopened. An Issue closed, or a Pull request merged, moves a Task in Intake to Done as any other. Intake is not one of the Board's Columns ([below](#intake-on-the-board)), and nothing is put into it by hand: **Move**, a drag, a Swap, the **+** form and Promote offer the other Columns only, and the API refuses `intake` from them. It has an order of its own, new Tasks at the bottom.

A Task records when it was **taken on** (`taken_on_at`). A Task you make in cdeck is taken on as it is made, and so is a Child Task made under a Task that is taken on. A Task in Now, Next or Later is always taken on; so was every Task there was when this came, and none moved. A Task you move out of Done yourself is taken on.

A Child Task is **in Intake** if it, or any Parent Task above it, is in that Column. Nothing begins work on such a Task: Dispatch, a Trigger, Run children, a Retry, resolving a Conflict, Start, Resume, a new Worktree, Claim, an Agent's move and your own are all refused with the reason `task_in_intake`, which says which Task to take on first. A Trigger's Label added there is set and begins nothing, then or later, and the Card gets the note of a Trigger that began no Run. Run children leaves such Child Tasks out and says so.

An Agent may still show the Task, add Notes and Labels, edit a Local Task's text, set parents and blockers, and finish it. A Task that is taken on, in Done or not, or has such a Task below it at any depth, can't be put under a Parent Task in Intake, where it would be off the board once open (`parent_in_intake`): not by you, an Agent or Sync's copy of a sub-issue link, which waits until you take the parent on. The Parent Task choice does not offer one. An Agent also can't take an open Task an Agent made out of its Parent Task, which would put it on the board, unless it is in Intake (`agent_forbidden`); it may move it under another Parent Task. You can't create a Child Task there either; an Agent can, and its Task is in Intake, not taken on.

A Child Task in Intake whose Parent Task is not **doesn't count as an open Child Task** of it until you take it on. It doesn't keep the Parent Task out of `--ready`, doesn't make a finish ask about open Child Tasks, doesn't stop a closed Issue or a merged Pull request from moving the Parent Task to **Done**, and isn't in the Parent Card's `3/8 done`. A Parent Task whose only Child Tasks are in Intake is an ordinary Task to **▷ Run**, [Run Next](workflows/using.md#run-next) and [Run children](workflows/run-children.md). The Task panel still lists it under its Parent Task, as **Intake**. When the Parent Task goes to Done the Child Task stays in Intake, and taken on after that it has a Card of its own in Later. For a Parent Task that is itself in Intake all its Child Tasks count: turning it down or finishing it asks about them, its Card counts them, and Take on takes them along.

### Intake on the Board

While it holds a Task, the Board offers Intake, with the number of its Cards. Nothing shows while it is empty.

- **A wider window** has a button, **Intake 6**, above **Now**. It unfolds the Cards there, in a grid, and folds them again.
- **The phone layout** has a tab, **Intake (6)**, after **Next**, **Later** and **Done**.

Intake is folded when you come to a Board, and the phone's tab is not chosen, unless you come from the Desk's [line of Intake](desk.md#intake). When it empties, it folds, and a phone that was on its tab shows **Next**.

A Card in Intake has its Task's title, where it came from, how old the Task is, and its Labels, with the Parent Task it is under and the note of a Trigger that began no Run, where there are any. After a press of **Take on** it also says **Taking on…**, with the loading ring, until the Task has moved, or **Not taken on:** and the whole reason, in red, if it couldn't be. A Child Task taken along with its Parent Task says **Taking on… with T-40**, naming it, here where a [Label filter](#filtering-by-label) gives it a Card, and in its Parent Task's list of Child Tasks. The count includes the Task until it has moved. It has no Start, **▷ Run** or **Move**, and is not dragged. Where it came from is the server's `source`:

| The Task | Its Card says |
| --- | --- |
| Linked to an Issue | `#42 by octocat`, or `#42` where the author's account is deleted |
| made of a [deferred finding](workflows/using.md#the-tasks-made-of-deferred-findings) | `Finding from T-1100` |
| made by an Agent with `cdeck task create` | `Made by an Agent` |
| any other, such as one whose Issue is gone | nothing |

A Child Task inside a Parent Task in Intake has no Card of its own. The [Label filter](#filtering-by-label) applies to Intake as to the Columns: it also shows a matching Child Task, after the Task that holds it, and the button or tab reads such as `Intake 2 of 9`.

`GET /api/projects/{project_id}/board` lists these Cards as `intake`, beside the Columns; with `with_children` it has every Task stored there.

**Reading ahead.** Each time you open Intake (unfold it, choose its tab, or come from the Desk's line), the page asks cdeck once to read ahead for the Project (`POST /api/projects/{project_id}/intake/read-ahead`, for you only), and cdeck answers at once. In the background it then reads the Issue and Comments of each Linked Task that has a Card in Intake and no [kept](comments.md#comments) text, 3 at a time and apart from the places for Take ons, so that the first opening of one doesn't wait for GitHub. A Child Task inside a Parent Task, a Local Task and a Task outside Intake are not read, and a Project without a GitHub repo asks GitHub nothing. A Task that leaves Intake before its turn is not read, and one that leaves during its read keeps no text. A read that fails is only logged: nothing is shown of it, the others go on, and opening that Task reads GitHub as usual. No open page is told of a change. Nothing is read ahead on a timer or at a Sync, and it ends when cdeck stops.

### A Task in Intake, opened

The [Task panel](#the-task-panel) of a Task in Intake shows **Take on** and **Turn down** where Start and **Move** would be, and, in the phone layout, pinned at its foot. The arrow beside **Take on** holds **Take on without Triage**. See [Take on and Turn down](workflows/using.md#take-on-and-turn-down).

- The title, the Body, every Comment and every Note are shown whole, none shortened or left out, and a Linked Task's title and Body are those of its Issue as cdeck last read it from GitHub. That is the text a press is held to. A [Superseded Note](comments.md#categories-and-superseded-notes) is shown whole too, under its line, and there are no filters.
- A Linked Task opened before, or [read ahead](#intake-on-the-board), shows the text cdeck [kept](comments.md#comments) at once, with the buttons usable, and cdeck checks GitHub for newer text meanwhile. Newer text takes its place as below; a closed Issue turns **Take on** off and says why; and where GitHub can't be reached the kept text stays usable, with a grey line that it could not be checked.
- The buttons can be pressed once it has loaded. Above them the panel says what Take on will begin, or why it will begin no Run; which Child Tasks it takes along; what a Run would wait for; and whether that Run may merge without you (for an untriaged Task that the Run triages first: whether [any Track allows it](workflows/tracks.md#may-merge-without-you)).
- A press of **Take on** or **Take on without Triage** is [answered at once](workflows/using.md#take-on-and-turn-down): the panel closes and you are back at Intake, unfolded (on the phone its tab chosen), with the focus on the Task's Card, which says where it stands. No next Task opens. A refused press leaves the panel open, with the reason above the buttons.
- The Card is marked from that answer, without waiting for the Board to be read again. A reading begun before the answer does not take the mark off, and a later one decides.
- If the Card that has the focus leaves Intake, the focus goes to the Card in its place. After the last one it goes to the Task's Card where it now is, and on the phone, where that is out of sight, to the **Next** tab. A Task opened from the [Blocked view](#the-blocked-view) closes back to the map.
- Opened while it is being taken on, the panel says **Taking on…** above the buttons, and **Take on**, its menu entry and **Turn down** are off. A Task that was not taken on says **Not taken on:** and the reason there. A Child Task taken along with its Parent Task says **Taking on… with T-40** there, no longer asks you to take that Task on first, and has **Turn down** off.
- Where the text of an opened Task becomes another than the one you were shown there, by a Take on that found it changed, by the check of a kept text or by a change made elsewhere, the new text is shown and the buttons are off until you press **Read the new text**. A Task opened only after that shows the new text with the buttons on.
- Under **Turn down** it says that the Task goes to Done as `wontfix`, and, for a Linked Task, that the Issue stays open on GitHub. The questions about open Child Tasks and Queued Runs are those of any finish.
- A Child Task that is in Intake with its Parent Task says so and leads there; it can be turned down by itself.
- Nothing is run or added in it: there is no **Run children** and no field for a new Child Task.

## New session

**Now**'s heading carries **New session**, with a chevron for the [Agent and model pickers](sessions.md#choosing-a-model): it makes a Local Task in **Now** and opens a [Session on it with no prompt](sessions.md#new-session). The Task counts towards the [WIP limit](#board-layout) like any other, so a full Now asks for a Swap.

## Adding a Task

The **+** in a Column's heading opens a form right under the heading, above the Cards, with a title and an optional body. The new Task goes to the Column's end, or in **Done** to the top, as Done lists the newest finished first. In **Next**, **Later** and **Now** it also has **File**, at any width: it opens your device's file picker, and you can choose several files and press it again for more. The files are listed with their sizes, and each can be removed. One over 30 MB is refused and not listed. **Done** has no **File**, as files of a Task in Done are [removed](terminal.md#other-files).

**▷ Run Next** is in **Next**'s heading, before the **+**, in the wide layout and on the phone (at the head of the Next tab, as tall as the other phone buttons), with the number of Tasks it can run: it counts the Cards that have no unfinished Run and whose `▷ Run` would begin a Workflow, other than Parent Tasks, whatever a Label filter shows. It is disabled, with the reason in its tooltip, where Next has no Tasks or none can be run. It is for you only: an Agent can't do it, and `cdeck task` has no command for it. The dialog it opens, the Tasks it leaves out and why, and what happens when a Dispatch fails are in [Run Next](workflows/using.md#run-next).

**Add** makes the Task and only then uploads the files, one after another. Until you press it nothing is on the server, and a full Now (at the [WIP limit](#board-layout)) asks for a Swap with your files kept. You can still add and remove files while it asks: those listed when the Task is made are uploaded. Each file that arrives is kept for the Task as an [ordinary file](terminal.md#other-files), images too, and its path is added to the Task's body as a paragraph of its own:

```
Attached file: `/home/you/.local/share/cdeck/files/…/screenshot.png`
```

If a file doesn't arrive the others still do, and the form stays open with the Task already made. It lists the files that failed, and why. **Try again** uploads only those, and **Close** leaves the Task without them. While files are on their way or have failed, cdeck asks before you leave the Board or close the page.

[**Publish as Issue**](#publishing-a-local-task-as-an-issue) sends the body as it is, paths included: edit it first if you don't want them in the Issue.

## Card controls

A Card keeps to its title, [its own Priority](#priority) where one is set, and one row of controls under it, the controls shown as icons that name themselves in a tooltip: on hover or keyboard focus, or by touch on a press held for a moment, which then doesn't also press it. The row holds, as they apply:

- the [Session state](sessions.md#session-state), then **Open terminal** and **Stop**, while a Session is live; in the [phone layout](phone.md#phone-layout) the state is a line of its own above the icons, so that they keep to one row;
- otherwise, while the Task has an unfinished Run and isn't in Done, the [Run's line](workflows/using.md#on-the-card), in words, in the place of **Start** or **Resume** and of the **⋯** menu. Only the Card leaves those out: the Task panel, the Focus view and the Terminal page offer them as before;
- otherwise **Start** or **Resume**, the one filled button a Card has;
- **▷ Run** ([Workflows](workflows/using.md)), outlined, unless the Workflow of the Task's Track is `human`;
- the Track the Project's rules give the Task's Assessment, as a chip (`untriaged` without an Assessment) that opens the **Assessment** form: Kind and Effort as selects, the Project's Areas as tick pills, an optional reason, **Save Assessment**, **Clear Assessment** (which makes the Task untriaged) and **Cancel**. The Track can't be set, and the form can't be opened while the Task has an unfinished Run: the chip is disabled and its tooltip says why. Its colour is [a state](#the-tracks-chip), which its tooltip says first, then what the Assessment is and where it came from. A long name is cut to one line, whole in the tooltip. A refusal shows under the form, with its reason. Under the row the Card says the Assessment in a line, "technical · small · ui → rule 3, small" (Kind · Effort · Areas, then the place and name of the rule that matched), and, where `▷ Run` can begin nothing, why (a `human` Track, a Track with no Workflow, or a Workflow that is invalid or doesn't name the Project);
- **Pull request**;
- at the right end of the row's last line, never parted and in the wide layout never on a line alone, **⋯** ([More ways to start](#more-ways-to-start)) and, in the [phone layout](phone.md#move), **Move**. The Task panel has **Move** at every width.

The Track's form opens under the whole row. **⋯** and **Move** open a menu over the Cards below, or above where there is no room, so the Card keeps its height. One is open at a time: it closes on a choice that ends it, on Escape, on a press elsewhere and when the focus leaves it. The Task panel and the Focus view keep their controls in words.

### More ways to start

**⋯** holds what is rarely chosen, in up to two parts:

- **Start with**: the [Agent and model pickers](sessions.md#choosing-a-model). Where the Card offers **Resume** it is called **Start fresh with**, and has **Start fresh** under the pickers. It is there only where the Card offers **Start** or **Resume**.
- **Run another Workflow**: every Workflow that names the Project. One that can't be used stays listed, disabled, with its reason. It is there only where the Card has **▷ Run**.

With neither part, as in Done or while the Task has an unfinished Run, there is no **⋯**. A choice other than the defaults marks it with a dot and shows under the row, as "Starts with Codex · GPT-5" or "Start fresh uses Codex · GPT-5". It goes back to the defaults after a start, once the Card no longer offers one, and on a reload.

### The Track's chip

The first of these that applies gives its colour, on its text and edge:

| State | Colour |
| --- | --- |
| The latest Run is At a Gate or Has questions | Amber |
| The latest Run is Running | Blue, with a light going round the edge |
| The latest Run is At a Join or Queued | Blue |
| The latest Run Failed | Rose |
| The Assessment waits for your Dispatch, and the Card has **▷ Run** | Amber |
| The Task is untriaged | Grey, with a dashed edge |
| Anything else, such as a Session with no Run | Grey |

The light stands still, as a whole edge, where the device asks for reduced motion.

## Suggestions of Triage

While a Run waits At the Gate of a [suggestion of Triage's](workflows/tracks.md#a-close-suggestion-adr-0089), the [Run's line](workflows/using.md#on-the-card) of the Card says the question in place of **At a Gate**: **Duplicate of T-12?**, **Already done?**, **Not worth doing?** or **Blocked by T-12?**. With several related Tasks it names the first: "Duplicate of T-12 and 1 more?". The line stays amber and opens the Run.

A Task in Done that accepting a suggestion closed says why: "Closed as a duplicate of T-12", "Closed as already done" or "Closed as not worth doing". On its Card this is the quiet line of the Run, and in the Task panel a line under the title, where **T-12** opens that Task. It is read from the Run's record, so it goes once the Task has a newer Run or was taken out of Done.

## Priority

A Task has a [Priority](workflows/tracks.md#priority), which decides where its Queued Run stands in the [Queue](workflows/using.md#queued-runs). You can set one on a single Task, `urgent`, `high`, `normal` or `low`, in the Task panel or with `PUT /api/tasks/{id}/priority` (`{"priority": "high"}`), and take it off again there or with `null`. It wins over the Track's and, on a Child Task, over its Parent Run's. It can be set whatever the Task's Runs are doing, and a Queued Run moves at once. It changes neither the [Assessment](workflows/tracks.md) nor the Track, and is no part of the text approved at Dispatch. An unknown level is refused, and an Agent may not set or take off a Priority (`agent_forbidden`).

A Task is read with `priority`, `own_priority` (the one set on it, or null) and `priority_source`, where the Priority comes from:

- `task`: it is set on the Task;
- `parent`: the Task's unfinished Run is a [Child Run](workflows/using.md#child-runs), and this is its Parent Run's; `priority_parent_number` is the Parent Task's number;
- `track`: it is the Priority of the Task's Track, named in `track`;
- `default`: `normal`, as the Task is untriaged.

In the [Task panel](#the-task-panel), **Priority** is a row that folds, and says the level with its source: "Urgent, set by you", "High, from Track bug", "Low, from the Parent Run of T-40" or "Normal, as the Task is untriaged". A long one wraps. Unfolded, it names the Task's Track where the source doesn't, and has one button each for `Urgent`, `High`, `Normal` and `Low`, before them the way back to no Priority of its own: **From Track bug**, **From the Parent Run** or **None of its own** (for an untriaged Task, or a Child Task with a Priority of its own and an unfinished Run, which may go back to either). The pressed one is what is set on the Task. A press saves at once, also while the Task has an unfinished Run. A refusal shows under the row as text.

A Card says a level only where the Task has its own, as "High priority", under its title, and also where that is Normal. A Priority never changes the order of the Cards.

## The Task panel

The panel reads top to bottom, in one column up to 1199 px:

1. **The path** to the Task, such as `T-40 › T-41`, ending in its own number, with **Close** beside it. Each part of the path opens that Task in the same panel and shows its title in a tooltip, whether or not that Task has a Card. This row stays at the top as you scroll.
2. **The title**, in full, on a faint tint of the Project's colour. A Local Task has **Edit** (a pencil) beside it.
3. **The state markers** (see below), that its Issue is still open, and whose Claim it is, with **Release**.
4. **Start** or **Resume** as the one large button, or for a live Session its state, **Open terminal** and **Stop**. **Move** stands beside them and changes the Task's Column, as in the [phone layout](phone.md#move). The Agent and model pickers are on the line below. A live Session also has [**Continue fresh**](sessions.md#continue-fresh) under its controls, with its Context use after it, as **Ctx 42%** (a Codex Session has the figure alone).
5. **The body**, shortened (see below).
6. **Child Tasks**, with **Run children** (see [Child Tasks in the panel](#child-tasks-in-the-panel)).
7. [**Priority**](#priority), **Parent Task**, **Blocked by**, **Labels** and, if the Task has one, its **Worktree**, each a row that unfolds. Folded, the row says in short what is in it: the Priority and its source, the parent's number and title, how many blockers and how many Tasks it blocks, how many Labels, the branch. **Blocked by** is open at first while the Task is Blocked, and **Worktree** while it holds unfinished work. An error, a warning and the [Pull request](worktrees.md#opening-a-pull-request) (with **Merge**, see [Merging a Task](worktrees.md#merging-a-task)) show under the row, folded or not.
8. Its **Handoff note**, then the timeline of Notes and Comments. Both are always open. A Superseded Note is folded to one line there, and Notes of two or more Categories can be [filtered](comments.md#in-the-timeline).
9. On a Local Task of a Project with a GitHub repo, **Publish as Issue** and **Link to issue**.
10. **Delete**, at the very end.

**Edit** puts the title and the body in one form, with **Save** and **Cancel**. Only what you changed is sent, so a title or body you left alone is not overwritten if it changed elsewhere meanwhile. If you changed the body, the path of a file added to it since you pressed **Edit** is kept, at its end. Any other change made to the body meanwhile is not merged: yours replaces it. While it saves, the fields can't be changed. If saving fails, the form stays with what you typed and says why. Except for a Task in Done, it also has **File**, which chooses, lists, removes and refuses files as in the [**+** form](#adding-a-task). **Save** saves your changes first and then uploads the files, so that each file's path is added after the body you saved. With no changes to the text it only uploads them, and **Cancel** uploads nothing. Listed files count as unsaved text. While they upload, the form can't be changed or cancelled. If one doesn't arrive, the form stays open, lists those that failed and why, and offers **Try again** and **Close**, and cdeck asks before you leave the page. The title and body of a Linked Task come from its Issue, so it has no **Edit**. Under its title the panel links to the Issue and names who filed it, as in `issue #42 by octocat`, whatever Column the Task is in. Every Sync reads the author's login and saves it on the Task, so a Task Linked before cdeck kept it gets it at its next Sync. An Issue of a deleted account has no author, and neither has a Task you have just [Published](#publishing-a-local-task-as-an-issue), until the next Sync.

**Add a Note** and a Note's **Edit** have **File** too, on Local and Linked Tasks alike, as Notes are only in cdeck; not on a Task in Done. It chooses, lists, removes and refuses files as in the [**+** form](#adding-a-task). Saving saves the Note first and then uploads the files, and each file's path is added at the end of that Note as a paragraph of its own, not to the Task's body. A Note still needs some text. Adding a file's path does not mark a Note as edited, but **Save Note** on an existing Note does, as before, even with the text unchanged. It keeps, at its end, the path of a file added to the Note since you pressed **Edit**; a path that you removed stays removed. Any other change made to the Note meanwhile is not merged: yours replaces it. If the kept paths would make the Note longer than 200,000 characters, it is not saved: the Note stays as it was, and the form stays with what you typed and says why. While the files upload, the text can't be changed and there is no **Cancel**. If one doesn't arrive, the Note stays saved, and the form lists the failed files and offers **Try again** and **Close**. Listed files count as unsaved text, also while they upload or once they have failed, and cdeck asks before you leave the page with files on their way or failed. In the [Focus view](focus-view.md#focus-view) it asks with files chosen too, and also before **Hide details**, switching to another Task and **Done**. Deleting a Note, or a path in it, leaves the file until the Task's [other files](terminal.md#other-files) are removed. A file is refused, and not kept, if the Note would then be longer than 200,000 characters.

A long body shows its first 8 lines, and **Show all** shows the rest; **Show less** shortens it again. A long Note or Comment in the timeline is shortened in the same way to 5 lines, and of many Comments only the newest shows at first (see [Comments](comments.md)). A body that is only a line or two longer shows whole. Code, tables and diagrams wider than their column scroll sideways inside themselves, at every width. Following a link into the hidden part shows all of it, and so does reaching that part, or the lines that fade out above it, with the keyboard: what has the focus is then scrolled into view, clear of the row at the top. Opening a `<details>` in a body never hides what it holds: a body shown whole stays whole, with **Show less** if it is now long, and a shortened one shows all of it. A body that grows by itself, as when a diagram is drawn, is shortened as any other, unless you opened a `<details>` in it before.

What you fold, unfold or show stays so while the panel is open, through live updates too, and is not remembered: the next time the panel opens it starts afresh. Folding a part keeps what is typed in it.

While another Task you opened from the panel is being read, the one on screen stays, at every width. All of it but **Close** is dimmed and can't be typed in or used, and the top row says "Loading the Task you opened…". **Close**, and Back and Escape where they close the Task, still close it. They don't ask about unsaved text again. If the Task can't be read, the one on screen can be used again, with what you had typed in it, and the top row says why.

### In a wide window

Above 900 px, pressing a Card puts its Task in the place of the whole Board, Now included, under the Project's name. The page scrolls, not the panel. The Label filter, **Sync now** and **Archive project** act on the Board, so they go out of sight with it.

- **901 to 1199 px:** one column, in the order above.
- **From 1200 px:** two columns under the title and what goes with it. The wide one has the body, the Child Tasks, the Handoff note, the Notes and Comments, **Publish as Issue**, **Link to issue** and **Delete**. The one on its right has **Start** or **Resume** with **Move**, why either was refused, and the rows that unfold. The keyboard reaches the right one first.

A Task opens at its top, also when you go to another from the path, a Child Task or a link. **Close**, the browser's back button, Escape and **Board** in the header each go back to the Board, however many Tasks you went through. It is as you left it: the scroll position, the Label filter, **Show all** and a Task half written in a Column. The focus goes to the Task's Card, or if it has none, to the Card you first opened. In the [Blocked view](#the-blocked-view) it goes back to a Task number you pressed there.

- **Escape** does nothing while you type or a list has the focus, nor while a dialog, quick capture or a menu of the header is open. With **Move**'s Columns open and focused it closes only those.
- **Back** closes an open dialog or quick capture first, and the Task the next time.
- **Unsaved text** in the title and body form, the Handoff note or a Note is asked about before you close the Task, go to another one or leave the page for another of cdeck's. Deleting the Task asks only its own question. At 900 px and below, going to another Task asks too, but closing the panel gives that text up unasked.

Why a drag on the Board was refused stays with the Board, for when you are back. So does why a **Start** or **Resume** of another Task, or a **New session**, was refused: a Task shows only its own, with its **Start fresh**. Resizing the window keeps the Task open with everything typed and unfolded in it.

### State markers

The **state markers** are one wrapping row, on the Card and at the top of the panel, which shows only what applies to the Task: **Blocked** (a lock, in the danger colour, so that it is not taken for a Label; in the panel only, as a Card has the lock alone, see below), **Claimed** when a Session has [Claimed](task-command.md#claims) it, [how far its Child Tasks are](#how-far-the-child-tasks-are), as `3/8 done` with a small bar (on the Card only, as the panel says it at its Child Tasks), and what is going on below it. Each marker says what it means in its tooltip. Under them the panel says whose Claim it is and lets you **Release** it.

A Blocked Task's Card has the lock alone, without the word, in a small square at the right end of its first line, so that it takes no row of its own. Hover it, click or tap it, or move the keyboard's focus to it, and it names the blockers that are not in Done by their numbers, such as `Blocked by T-627, T-631`. Pressing it doesn't open the Task, and no drag starts from it.

## Labels

Every Task, Linked or Local, carries its own **Labels**, shown as chips on its Card and listed in the Task panel, under **Labels**, each saying in a few words, muted and on one line, whether you, an Agent or cdeck (a Workflow's Task step) set it and the day, such as `You, Dec 15`; the full time is in its tooltip. Add one in the panel's field and take one off with its **Remove** button. Labels are free-form, and are told apart without regard to case, so adding `Bug` where `bug` is already there changes nothing, including who set it, unless an Agent, cdeck or the copy of an Issue's labels set it: your adding it then makes it yours, as of now. Where a live [Trigger](workflows/using.md#triggers) names a Label, the picker says that adding it begins that Workflow, and a Label that is not yet yours has a **Make it yours** action that says the same.

The five Triage labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`) exclude each other: setting one takes any other off, and other Labels stay. You may remove the last one. Setting an Assessment that the Project's rules send to a Workflow of `human` sets `ready-for-human` as yours; setting that Label does not change the Assessment.

When an Issue first comes onto the board, its labels are copied onto its Task as Labels, marked as copied rather than set by you or an Agent. This happens once: a Task Linked before the copy existed gets it at its first Sync, a Label you remove afterwards does not come back, and later changes to the Issue's labels on GitHub change no Label. Linking a Local Task to an Issue by hand copies its labels too, and unlinking forgets the copy, so a Task Linked to a different Issue afterwards gets that Issue's labels. An Issue with several Triage labels is copied with one, the first present of `wontfix`, `needs-info`, `needs-triage`, `ready-for-human`, `ready-for-agent`, which keeps the most cautious reading. A Task that already has a Triage label keeps it, and the Issue's Triage labels are not copied. The copy begins no Run.

cdeck keeps nothing of an Issue's labels after the copy, and shows only its own Labels. Adding or removing a Label in cdeck writes nothing to GitHub. A [Trigger](workflows/using.md#triggers) fires only on a Label that you add in cdeck, never on the copy, a label on GitHub, or a Label set by an Agent or a Workflow.

## Parent Tasks and Child Tasks

A Task may sit under a **Parent Task** of the same Project, and a Child Task may have Child Tasks of its own, to any depth. In the Task panel, the **Parent Task** row offers every open Task of the Project, Child Tasks that have no Card included, so a tree can have three levels and more, and puts the Task under another, moves it to another or takes it out, and **Add a Child Task** creates a new Task under it. An Agent may set parents too. A parent from another Project, or one that would make a loop (a Task under itself or under one of its own Child Tasks), is refused with the reason, and is not offered. Nor is a Task in Done, or one that the rule for [blockers](#blockers) refuses. An open Task is never put under a Task in Done, which would leave it without a Card: the API refuses it, both for a new Task and for one moved there, with the reason `parent_in_done`, and a link copied from GitHub that would do so is skipped. A Task in [Intake](#intake) is refused as the parent of a Task that is taken on, in Done or not. Where GitHub's sub-issue link would do that, Sync does not skip it: it waits, and the next Sync after you have taken the parent on copies it, unless you set or removed the Task's parent yourself meanwhile. The Task stays where it is until then.

A Child Task that is neither in Now nor in Done is **Open**, a name for what is stored as Later, so the panel says Open. The path at the top of the panel shows every level above the Task.

### Child Tasks in the panel

The heading **Child Tasks** says [how far they are](#how-far-the-child-tasks-are). It folds the list, which is open at first unless all are done.

Each Child Task is one button, which opens it in the panel: an icon for where it is, its number, its title and, at the end, its place (**Now** or **Open**) or the state of its latest Run. While that Run is **Queued**, **Running**, **At a Join**, **At a Gate**, **Failed** or Asking (**Has questions**), or once it is **Completed** while the Child Task is Open, the state stands there in its colour in place of **Now** or **Open**; the icon and the title's weight still tell one in Now. A Completed Run doesn't move the Child Task to Done, which for its work waits for the merge, so the row reads **Completed** until then. A Cancelled Run, or none, leaves the place, as a Completed one does for a Child Task in Now. A Child Task in Done always reads **Done**. A Blocked one has a lock before that text, named Blocked, so a row is one line high unless its title wraps. The unfinished ones come first, and **Show 3 done** under them shows those in Done. If all are done, opening the list shows them at once.

**Add a Child Task** is a field at the end of the list. A Task with no Child Tasks has only a button of that name, which turns into the field. What the Task says of itself, such as that all its Child Tasks are done, and [**Run children**](workflows/run-children.md) show with the list folded too.

### How far the Child Tasks are

A Parent Task's Card and its **Child Tasks** heading say the same. Only the Task's own Child Tasks are counted, not theirs, and an open one is one that is neither in Done nor in Intake.

- **How many are in Done**, with a small bar, such as `3/8 done`.
- **How many open ones have a Completed Run**, after it: `0/12 done · 3 completed`, by each one's latest Run, whichever Workflow it was of. They don't count as done until they are in Done, which for a Run's work is once it is merged. Nothing is added at zero.
- **While the Parent Task has an unfinished Run**, and an open Child Task has a Run, the bar and both counts give way to the latest Runs of the open Child Tasks by state, such as `2 Running · 7 Queued · 3 Completed`. The states have the colours and order of the [Desk](desk.md)'s line for Child Runs. Unlike that line, it counts by the Child Task and not by the Parent Run, and leaves out those in Done.

### One Card per Parent Task

A Parent Task is one Card, and its Child Tasks have none of their own, except while they are in Now. Open and Done Child Tasks are not on the board and are not in a Column's count, except an Open one whose Parent Task is in Done: it is not inside anything then, so it has a Card of its own in Later, with the line `Under T-40`, which stays where it is; the Parent Task's Card shows [how far they are](#how-far-the-child-tasks-are). The Parent Task's place on the board decides where its Open Child Tasks are. Open one from its Parent Task's panel.

The Card of a Parent Task also shows what is going on anywhere below it, at any level: how many Tasks have a Session or a Run that needs you, how many have a live Session, and how many have a Run that is Queued, Running or At a Join. These share one row with the Card's other state markers, and each says what it means in its tooltip. Only those with something to count show.

A Child Task in Now is a Card like any other: it has a line `Under T-40` and the Parent Task's title, which opens the Parent Task in the panel, counts towards the WIP limit, and, if it has Child Tasks of its own, is a Parent Card as well. **Start** brings an Open Child Task into Now under the usual [WIP limit](#board-layout) and Swap rules. Moving it out of Now to Next or Later, or Swapping it out, puts it back inside its Parent Task as Open; moving it to Done leaves it there.

A Child Task that is Open cannot be put in Next or Later by itself, whether by dragging, **Move**, a new Task made there or an Agent: the API refuses with the reason. One that is in Done may be reopened by you with **Move** to Later or Next, where it is Open. Its Parent Task's place decides. Where a Task's parent changes, it moves off or onto the board at a defined place:

- A Task in Next or Later that is put under a parent leaves the board and is Open. One in Now or Done stays where it is.
- An Open Task taken out of its parent comes onto the board at the bottom of its former parent's Column, or of Later if that was not Next. One in Now or Done stays where it is.
- An Open Child Task of a Parent Task that is deleted or Dismissed comes onto the board the same way, unless the Parent Task has a parent of its own: they go under that one, and stay where they are.
- A Child Task in [Intake](#intake) stays there, whatever becomes of its parent: it was not taken on.

Child Tasks made before they had no place of their own, and sitting in Next, are moved to Open by a migration.

The Desk and the Focus view still show a Child Task directly, as a Session or a Run that needs you or is in progress, and name its Parent Task: a Desk row says `Under` the Parent Task's title, and the Focus view shows it after the title.

A Task never changes Project, so a Task and its parent stay in one.

### Finishing and deleting a Parent Task

When all of a Parent Task's Child Tasks are in Done, its Card and panel say so. Nothing moves it by itself: it stays where it is until you finish it.

Finishing a Parent Task that has open Child Tasks, at any level (those [waiting in Intake](#intake) under it don't count), asks whether to **Finish them as wontfix** (each gets the `wontfix` Label as yours) or **Leave it open**, which is the default. It is asked wherever a Task goes to Done: moving it on the board or with **Move**, **Done** in the [Focus view](focus-view.md), a Swap that sends it to Done, and `cdeck task finish`. The API answers with the reason `children_open`, listing the open Child Tasks, and the page repeats the request with your choice (`finish_children`, or `children` for the finish route). Finishing them is refused as a whole, naming which, with the reason `children_busy`, while any of them has a live Session or an unfinished Run; nothing is finished then. An Agent is refused with the reason `children_open`, whatever it sends: only you decide it.

Deleting a Parent Task, or Dismissing a Linked one, asks what becomes of its Child Tasks. **Keep** is the default: they pass to the deleted Task's own parent if it has one, and otherwise come onto the board as described above. **Delete them too** deletes every Task below it, at any level, Done ones included, and Dismisses the Issues of Linked ones. All of them are checked first. It is refused as a whole, naming which, with the reason `children_busy`, while any of them has a live Session, an unfinished Run or unfinished work in its Worktree, and then nothing is deleted. The Task itself is checked as when deleted alone.

A Sync that closes the Issue of a Parent Task with open Child Tasks, whatever the reason, moves none of them to Done: the Task stays where it is, and its Card says its Issue is closed but Child Tasks are still open. You finish it yourself, as above. A Sync that closes the Issues of a Parent Task and of all the Child Tasks it has open, whatever their numbers and at any depth, moves them all to Done together.

Notes that the deleted Tasks or their Notes had [superseded](comments.md#categories-and-superseded-notes) are current again, and the question names them.
Deleting a Task removes its Runs, its waiting Triggers and the rest that was [its Workflows'](workflows/spec.md#starting-and-ending-a-run).

Sync never deletes a Task. An Issue closed as not planned or as a duplicate moves its Task to Done with the `wontfix` Label as cdeck's, keeping its Notes, Labels, blockers and Child Tasks, and a Task it blocked says that its blocker was dropped, not done. Reopening the Issue takes that `wontfix` off again (see [When Sync closes a Task](worktrees.md#when-sync-closes-a-task)). The other way round, a Linked Task you finished in cdeck while its Issue is open says so, on its Card and in its panel, with a link to the Issue: Sync writes nothing to GitHub.

## Done when the Pull request was merged

A [Merge from cdeck](worktrees.md#merging-a-task) reads the merged Pull request back (a [Local merge](worktrees.md#merging-a-task-with-git) hands in its own record) and finishes the Task by the same code, so what follows holds for it too, and a Sync after it finds nothing left to do.

A Task whose unfinished Run has a [Merge step](workflows/spec.md#merging-adr-0042) that is running or has merged is left alone by a Sync, on both of its paths (a merged Pull request, and the Issue the merge closed): nothing is recorded, so that a later Sync still can, and the Task is finished when its Run has ended, as above. A Run whose Merge step Failed has ended, so a Sync acts as usual.

A Sync moves a Task to Done when a Pull request from its branch was merged, Linked or Local, and finishes it as any other finish does: its Claim ends, the Tasks it blocked are freed, its unfinished Runs are cancelled and its Worktree is removed as for any Done Task (see [Worktrees](worktrees.md#removal-on-done)). A Session still live does not hold the move back, as for an Issue closed as completed. A Pull request closed without merging changes nothing.

Only Tasks that are not in Done and have a Worktree branch are asked about, all of them in as few `gh` calls as possible (fifty branches to a call). A Pull request counts only if it is from the Project's own repo, not a fork, and was opened after the Task was made, so a merged Pull request on a branch name that an earlier Task used does not finish the wrong Task. It must also have been merged after the Task last left Done, by any path, so a merge finishes its Task once: a Task you finished by hand, or that a merge finished, and then reopened stays where you put it, until a newer Pull request from its branch is merged. Sync keeps the Pull request it acted on, which the Card's note uses.

A Parent Task with a Child Task still open is not moved, whatever merged: its Card says that its Pull request was merged but Child Tasks are still open, and you finish it yourself, as above. Where a Parent Task and its open Child Tasks were all merged in the same Sync, all go to Done together. If GitHub can't be asked about the Pull requests, the rest of the Sync goes on, no error is shown for it, and the next Sync asks again.

### The merge of a Parent Task's combined work

The one Pull request of a Parent Task's branch holds what its Combine steps put there ([Run children](workflows/run-children.md), a Breakdown, or work combined in more than one Run). When it is merged, the direct Child Tasks that a Completed Combine step of any of the Parent Task's Runs listed in `combined` and that were in the Pull request go to Done first, each finished as any finish does it, once, and then the Parent Task, if no Child Task is left open. A Child Task was in the Pull request if it was combined before the merge: where the repository holds both commits, the commit its Run ended with is in the history of the commit the Pull request was merged at, and otherwise the Combine step finished before the merge. A Child Task that was left out, Cancelled, made later, combined after the merge, or that left Done after the merge stays open, and so does the Parent Task, whose Card keeps its note that the Pull request was merged. A Child Task with a live Session or an unfinished Run is finished as one whose own Pull request was merged.

## Publishing a Local Task as an Issue

A Local Task in a Project with a GitHub repo has **Publish as Issue** at the bottom of its panel, above **Link to issue**. It opens a preview of what will be sent: the repository, the exact title and the exact body. Nothing else about the Task is sent, and nothing is sent until you confirm.

The body ends with a hidden marker, `<!-- cdeck publish ... -->`, which the preview shows. The preview also points out, and changes nothing about, `T-42` references, which mean nothing on GitHub, and `@name` or `@org/team` mentions, which would notify people or groups. If you want neither, edit the Task and read the preview again.

Publishing creates the Issue and Links the Task to it, as **Link to issue** does, with two differences: the Issue's labels are not copied over the Task's Labels, so cdeck's own stay, and its links are not read. The Task keeps its number, Column, Labels, Notes, Child Tasks, blockers, Session, Worktree and Runs: a Failed Run of the Task from before can still be Retried, with the Task's text as it now is, which the Run then holds, its Issue included. From then on GitHub owns the title and body, as for any Linked Task. Publishing is refused, with the reason `preview_outdated`, if the Task's title or body (or the repo, or an earlier Issue) changed since the preview was shown; the dialog then reads the preview again. It is also refused for a Linked Task (`task_already_linked`), for a Project with no GitHub repo (`project_without_repo`) and for an Agent.

A Publish takes a Sync's turn, so a Sync never sees the new Issue before the Task is Linked to it and never makes a second Task of it. If cdeck stops after creating the Issue and before Linking it, Sync leaves that Issue alone, because its marker names a Local Task of the Project. Publishing again shows the preview with the Issue's number, finds the Issue by its marker and Links it, sending nothing and creating no other. If the Issue's title or body are not the Task's (you edited the Task after the failed try), the preview shows the Issue's text as what the Task will have, says so, and Publishing keeps the Task's own text as a Note by cdeck before it Links the Task, so no text is lost.

## Filtering by Label

**Labels**, by the Project's name above the board, opens the Labels in use on the Project's open and Done Tasks, Child Tasks included, with any difference of case counted as one. Choose one or more, and take one off by choosing it again; **Clear** ends the filter in one step. It is the same in the phone layout.

A Task is shown when it has every Label chosen. A Card stays in its Column. A matching Child Task that has no Card is shown too, in the Column of its topmost Parent Task, naming its direct parent, and can be opened and Started, but not dragged to Next or Later. If that Parent Task is itself in Done, the open Child Task has a Card of its own in Later, so that open work is never hidden, and it is filtered like any Card. A matching Child Task in Done is shown in Done, and takes none of the [20 places](#board-layout) there: it is left out only if it was finished before the last of those 20 Tasks, unless all of Done is shown. A Parent Task that does not match is not shown because a Child Task does.

While it is on, a line above the Columns names the Labels and has **Clear filter**, and each Column's count says what it shows, such as `2 of 9`, out of everything it would show without regard to Labels, Child Tasks included. The filter looks only in the part of **Done** that is shown, so **Show all** also widens the search. **Now**'s WIP status still counts every Task. The filter is kept per Project until it is cleared or the page is reloaded, and is not stored. Cards are dragged to a place among all of a Column's Cards, not only those shown.

### Links copied from GitHub

An Issue's own links on GitHub carry over, once. When an Issue first comes onto the board, its **sub-issue** link makes its Task a Child Task of its parent Issue's Task, and each **blocked-by** link makes the Task of the Issue that blocks it a blocker, under the same rules as those you set by hand (see below). A Task Linked before the copy existed gets it at its first Sync after the upgrade, which can change an existing board visibly: a Task that is now a Child Task loses its Card, unless it is in Now, and is found inside its Parent Task. Linking a Local Task to an Issue by hand copies its links at the next Sync, and unlinking forgets the copy, as for labels.

Once is per link:

- A link is copied only when both Issues have a Task in the Project. If the other Issue has none yet, the link waits and is copied by the Sync that finds it has one. Waiting costs no request to GitHub.
- A link added on GitHub after an Issue's links were first read is a later change and is ignored.
- A parent you set or removed in cdeck is never replaced, also when you did it before the first copy. Likewise, a Task whose blockers you set or removed yourself gets none from GitHub that was not copied already. A link that was copied is never copied again, so a parent or blocker you remove afterwards does not come back.
- A link the rules refuse, such as one that would make a loop, is skipped for good and written to the server log. The Sync still succeeds.
- Links are read in one request for every hundred Issues whose links were not read yet, so a Sync with nothing new reads none. If reading them fails, or the repo has no sub-issues or issue dependencies, the Sync is not failed: those Issues are asked again at the next Sync, or have no links.

A running [Breakdown](workflows/breakdown.md) creates Child Tasks in cdeck directly, with a Task step: Local Tasks under the Run's Task, with the blockers it listed, and nothing on GitHub.

## Blockers

A Task may have any number of **blockers**, other Tasks of its Project. It is **Blocked** until every one of them is in Done, which cdeck works out by itself on every read, so nobody removes a blocker when the work is finished: a blocker that leaves Done blocks again, and a deleted Task no longer blocks anything. In the Task panel, the **Blocked by** row lists what blocks the Task, with the Column of each (**Open** for a Child Task that is neither in Now nor in Done), and a field adds another or removes one; **Blocks** lists the Tasks Blocked by it. An Agent may set and remove blockers too.

A blocker may be any Task of the Project, a sibling under the same parent included, but not the Task itself, one of another Project, one above or below it in the tree (that could never be finished first), or one that is already Blocked by it, directly or through others. A Parent Task counts as waiting for its Child Tasks, so a Blocked-by chain that comes back to a Task through the tree is a loop too, and is refused when a blocker is added, when a Task gets a parent and when a Task is created with a parent and blockers. A link copied from GitHub that would make such a loop is skipped. Setting a parent that would put a Task above or below one it blocks or is Blocked by is refused too. Each refusal says why. The field offers those of the Tasks the rules accept that are not in Done, Child Tasks that have no Card included, from the server (`/api/tasks/{id}/blocker-choices`). The rules accept a Task in Done too, so one may still be set through the API.

A Blocked Task's Card has a [lock that names its blockers](#state-markers), and its panel says **Blocked** in the state markers, with **Blocked by** open at first. A parent's list of Child Tasks marks the Blocked ones and puts the unblocked ones first. A blocker in Done that carries the `wontfix` Label frees the Task, but the Card and panel say it was dropped, not done. A Run already waiting for it is Cancelled (see [Queued Runs](workflows/using.md#queued-runs)). Where your own act would start or Cancel a waiting Run, by removing or deleting a blocker, putting it in Done or giving it `wontfix` there, cdeck asks first, naming the Runs, and refuses an Agent ([ADR-0040's addendum](adr/0040-a-waiting-run-needs-its-blockers-merged-not-only-done.md#addendum-your-own-act-asks-first)).

A Blocked Task is not shut out:

- **Start** (not Resume) asks first, naming the blockers not in Done, and goes on if you confirm. So does **Start fresh**, offered when a conversation can't be resumed, as it is a Start.
- **Dispatch**, on the Card or the page, and **▷ Run** make a Run that waits in the [Queue](workflows/using.md#queued-runs) with no Step reached, until every blocker is in Done and merged (see [Unmerged blockers](#unmerged-blockers)). The Dispatch sheet names the blockers it waits for, and says so where only a merge is missing. **Run children** is still refused on a Blocked Parent Task. A [Trigger](workflows/using.md#triggers) whose label is added to a Blocked Task makes a Run that waits in the same way, with no note on the Card, and so does a Follow-on Run on a Task that became Blocked meanwhile.
- A Child Run of a [Breakdown](workflows/breakdown.md) keeps its own rules: it waits for the Child Runs of its blockers.

### Unmerged blockers

A Run waiting for a blocker needs the blocker's work in the default branch, as that is where its new Worktree starts. So a blocker in Done that has a branch of its own is **Unmerged**, and keeps holding the Run, until one of these is so:

- you put it in Done yourself, from the board, **Move**, the Focus view or a Swap: you have the last word, merged or not, and cdeck asks first, naming the Runs it would start. An Agent's `cdeck task finish` and a Sync that moves it for a closed Issue do not count as you. Moving the Task out of Done forgets this;
- Sync saw a Pull request from its branch merged into the default branch, after the Task last left Done, with any kind of merge, a squash included. A merge into any other branch finishes a Task that isn't in Done, as before, but doesn't free a Run. A Child Task combined into its Parent Task's Pull request counts as merged with it;
- a [Local merge](worktrees.md#merging-a-task-with-git) made it, in a Project with no GitHub repo ([ADR-0050](adr/0050-a-project-with-no-github-repo-merges-a-task-with-git.md)): cdeck records its time and merge commit on the Task as its own act, so the Run is freed even where git can't be read;
- git shows the tip of its branch in the history of the commit a new Worktree would start at. That covers a branch merged without a Pull request, a Project with no GitHub repo, and a branch with no commits of its own. Where there is no `origin`, that commit is the `HEAD` of the main checkout, and the check reads the branch it has checked out.

A blocker with no branch has nothing to merge, so Done is enough, and so it is for Tasks that were already in Done when this was added. A blocker dropped as `wontfix` never holds a Run. If the branch can't be found, as when it was deleted before a merge was seen, the blocker stays Unmerged: waiting is cheap, and running on old code is not. Remove the blocker, or move it out of Done and back, to go on.

**Blocked** is not changed by this: the marker, the warning at Start, `cdeck task list --ready` and Run children still ask only whether the blockers are in Done, so an Agent working through tickets on one branch can take the next one without a merge between. The Card, the Desk, the Run's page and the Queue say "waiting for T-12 to be merged" for such a blocker.

cdeck sees a merge at the next Sync (every 5 minutes by default), where Sync also asks about such a blocker in Done, and about its Parent Tasks, although it asks about no other Task in Done, and in a Project with no repo, which has no Sync, on the same interval. It also asks git when a Run is begun on a Task with such a blocker, and when an Agent finishes a Task. It never asks git at every look of the Queue. It can't see work an Agent did for a blocker on another branch, such as its Parent Task's, or left uncommitted: such a blocker frees the Run once it is in Done.

## The Blocked view

**Cards | Blocked**, before **Labels** by the Project's name, switches the Board between its Columns and a map of its Blocked Tasks, which says what holds them up and what to do first. **Blocked** carries how many Tasks of the Project are Blocked and not in Done, Child Tasks without a Card included, and no number at zero. Tasks in [Intake](#intake) are not on the Board, so neither the number nor the map has them. The Board opens on **Cards**. The choice is kept per Project until the page is reloaded, also while you open a Run, a Terminal or the Focus view and come back, and is not stored. Back doesn't undo it.

The map is for reading: it starts, moves and links nothing, and blockers are changed in the Task panel. It holds every Blocked Task that is not in Done and every blocker of one that is not in Done, each once, and no Task of another Project. Those in Intake are left out: a Task on the Board that waits for one is still Blocked and on the map, and its **Blocked by** names that blocker as, say, `T-12 (in Intake)`, as its Card's lock does. A line goes from a blocker to each Task it blocks, and a dashed one from a Child Task to its Parent Task where both are on the map, as a Parent Task waits for its Child Tasks.

Tasks joined by lines are a group. Groups with something that needs you come first, then those with the most Blocked Tasks, then the one with the lowest Task number. In a window wider than 600 px a group goes from left to right, each Task in a column after everything it waits for, with the Tasks to begin with on the left. Hovering or focusing an item brings out its lines. A group wider than the page scrolls sideways by itself. The [phone layout](phone.md#the-blocked-view) has one column.

Each item has, as they apply:

- **Begin here**, on a Task that is not Blocked and whose next step is yours, unless it is a Parent Task whose open Child Tasks are all Blocked;
- its number and title, which open the Task;
- its place, its Parent Task, and the state of its Session and its latest Run;
- **Blocked by**, with every blocker not in Done, **Waits for** the Child Tasks inside it that are on the map, and that its Run also waits for a blocker in Done [to be merged](#unmerged-blockers). Each number opens that Task;
- **Holds up**, with how many Blocked Tasks wait for it, directly or through others;
- the next step.

The next step is worked out from what cdeck knows, and a Blocked Task has one only if it needs you. The first of these that applies is shown:

| When | It says |
| --- | --- |
| The [Desk](desk.md#needs-you) lists its Run or Session as needing you | A button that opens it: **Answer its Gate**, **Answer its questions**, **Look at the failed Run**, **Look at the cancelled Run**, **Answer its Session** or **Read its Session**. The item has an amber or rose edge, except for a Session that is Ready, as on the Desk. |
| Its Run is Running or At a Join, or it has a live Session | An Agent is working on it. |
| Its Run is Queued | What it waits for |
| Another Session has Claimed it | Claimed by that Session's Task |
| The Desk lists its Run under To review | **Review its Run**, a button that opens it |
| It has open Child Tasks | Next: finish its Child Tasks, with how many are done |
| All its Child Tasks are done | Next: finish it |
| Anything else | Next: start it |

If the Runs or the Desk can't be read, the map shows without next steps and says so. With the [Label filter](#filtering-by-label) on, it keeps each group with at least one Task that has every Label chosen, and keeps it whole, so that no chain is cut. The number on the switch still counts every Blocked Task.

Opening a Task leaves the map as it is, and closing it gives back the scroll position and the focus. After a Task number in an item the focus goes back to that number, however many Tasks you went through in the panel; where the map shows beside the panel, to the one you pressed last. If the number has gone, it goes to the title of the item it was in, or if that has gone too, to the item of the Task you closed or first opened, and the map scrolls to it if it is out of view. When a live update takes a Task off the map, what is left of its group stays in place, scrolled as it was, and the focus stays on the item that had it.

## Live updates

An open page keeps up with the board by itself, without reloading. A change made in another tab or on another device, the result of a Sync, a change of [Session state](sessions.md#session-state), and a Session that appears or ends, however it ends, show within about a second.

cdeck checks tmux for Sessions once a second for as long as it runs, and each page holds one connection to it (`GET /api/events`, server-sent events) over which it is told that something changed; the page then fetches what it shows again, [Comments](comments.md#comments), [listings of skills](sessions.md#how-skills-are-listed) and what the [Merge dialog](worktrees.md#merging-a-task) shows excepted. After a lost connection or a restart of cdeck, the page reconnects and catches up by itself: the fetches then under way are given up and begun anew, as one may be waiting on the lost connection. As a safety net, each page also fetches again every 60 seconds while it is visible, so that the board keeps moving should that connection be broken.

A change that arrives never cancels a fetch under way (a new connection does, as said above), so that a page with many changes coming in still finishes its reads. The page handles each thing it fetches on its own, so a slow one holds up no other:

- The first change after a quiet second is acted on at once.
- However many changes arrive while something is being fetched, it is fetched once more afterwards, so the last change always shows.
- Under a stream of changes, each thing is fetched again at most about once a second.

What isn't on screen is only marked as out of date, and fetched when it is next shown. Your own save is not held back by these rules. It is over when cdeck has answered it, and what the answer holds shows at once: a new or moved Card, a title and text, a Note, a Run's new state and that its Task has one. The rest, such as Blocked marks and other counts, follows as the boards are fetched again behind it, in place of any fetch already under way, so that none begun before the save puts the old state back. A few saves wait for more: files added to a Note until the Note is read, as the upload answers with neither, and **Continue fresh** with its **Cancel** and send until the list of live Sessions is read, which is where it says how it goes, and a request made with a Swap until the boards are read, as its answer doesn't say whether the Swap was still needed.

`CDECK_SESSION_WATCH_INTERVAL_SECONDS` sets the pause between two checks of tmux, and `CDECK_SESSION_WATCH_ENABLED=false` turns them off, which leaves a Session that ends by itself to the slow poll, stops the [Notifications](notifications.md#notifications) about Sessions and keeps cdeck from noticing such an end to [remove a Done Task's Worktree](worktrees.md#removal-on-done). [Handoff notes](handoff-notes.md#handoff-notes) are written all the same, as cdeck looks for the exchanges of ended Sessions apart from these checks, though just as often.
