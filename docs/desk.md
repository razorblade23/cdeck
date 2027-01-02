# Desk

The **Desk** is where cdeck opens, at `/`: one place, across all Projects, for what needs you. The [Board](board.md) is at `/board`; **Desk** and **Board** in the header (in the [phone layout](phone.md#bottom-tabs), at the foot of the screen) switch between them, the one open lit. A path cdeck has no page for shows the Desk too.

The Desk has four sections, **Needs you**, **In progress**, **Queued** and **To review**, and under them [**Intake**](#intake) while a Project has something in it. They are read together from `GET /api/desk`, and follow [changes](board.md#live-updates) without reloading. Each section's heading carries the number of its items, none at zero. Each section folds from its heading, which is a button: folding hides the items and the line that says there are none, and keeps the heading and its count, so a folded "Queued 7" still says there are seven. **Queued** starts folded and the others open. The folds last until the page is reloaded: while you open a Run and come back, and when you change the Project. A folded section that holds the Run open beside the Desk, or one of its Child Runs, marks its heading as that Run's item would be and says so to a screen reader, but never opens by itself.

Each item marks its Project with the Project's colour, as its Cards on the Board do, and colours its state: Failed and Cancelled red, At a Gate, Has questions and a Session's Needs input amber, Running and At a Join blue, a ready Run's and a Session's Ready green, a Run not ready to merge amber where it needs you, and Queued and any other Run under To review not at all. A Child Run's Completed is green. A Failed or Cancelled item, and one At a Gate or with questions, also has an edge of that colour.

Each item has its Task's [number](board.md#task-numbers), as `T-42`, in its top right corner. Pressing the number opens that Task on its Project's Board, as a `T-42` in rendered text does, and Back returns to the Desk, after closing the Task's panel where that has a step of its own. Pressing the item anywhere else opens its Run or Terminal.

## Needs you

Each item names its Project and Task, and opens when pressed:

- **A Run**: a Task whose latest Run is [not ready to merge](#ready-to-merge), At a Gate (cdeck's own Gate for an Escalate that changes the Track included, once [Escalate](workflows/tracks.md) is built), [Asking](workflows/using.md#asking), Failed, or Cancelled by something other than you. It shows the Run's state (an Asking Run reads **Has questions**), its Track and its current Step. A Run At the Gate for a Track change shows the move, "trivial → large Track". One At the Gate of a [suggestion of Triage's](board.md#suggestions-of-triage) shows its question, as **Duplicate of T-12?**, in place of the state and the Step. It opens the Run's page, at `/runs/<id>`. A Failed or Cancelled Run stays until its Task has a newer Run or reaches Done, or the Task is deleted or its Project archived. It is listed again if the Task leaves Done while that Run is still its latest. For a Child Run it is the Child Run's own Task that counts, not its Parent's. A Run Cancelled because a blocker it waited for was dropped as `wontfix` is listed too, naming that blocker. A Run you Cancelled yourself is not, nor is a Child Run cancelled for its blocker's sake.
- **A Child Run** that needs you is listed on its own, labelled **Child of** its Parent's Task. A Parent Run that needs you nests [its Child Runs](#child-runs), as under In progress, whether or not they need you.
- **A Session** that is [Needs input or Ready](sessions.md#waiting-on-you). It opens its [Terminal](terminal.md#terminal). Sessions in any other state are not listed.

Straight after its state, each item says how long ago it began to need you: "At a Gate · 12 min ago", then "2 h 3 min ago" or "1 d 4 h ago", and "<1 min ago" at first. It is read again every 15 seconds and looks the same however old it is. It counts from:

- **At a Gate:** when the Run reached the Gate it waits at.
- **Has questions:** when the Attempt that asked them ended.
- **Failed or Cancelled:** when the Run ended, also after its Task has left Done.
- **Not ready to merge:** when the Run ended.
- **A Session:** when it became Needs input or Ready.

A Run that is Retried and fails again, or reaches a second Gate, counts from the latest one. An item whose time cdeck doesn't know leaves it out, and so do Child Runs nested under a Parent Run. The items are not sorted by it: Runs come first, then Sessions.

With nothing waiting it says **Nothing needs you.**

## In progress

Each item is a Task whose latest Run is Running or At a Join. It names its Project and Task, and shows the Run's state, its Track and its current Step. Pressing it opens the Run's page, where **Merge** is; the item has no Merge button of its own, and neither has the Card. A Parent Run At a Join is listed here even when all its Child Runs are Queued.

- A Run whose Agent step has an [Activity line](workflows/using.md#activity-lines) shows it under the item, led by a small moving blue icon for the kind of work the line describes. Its first word that names one decides: writing or changing files (writing, editing, fixing, adding…) shows a pencil that writes, running something (running, testing, building, installing…) a terminal whose cursor blinks, and reading (reading, investigating, searching, reviewing…) a magnifier that circles. Any other line shows a pulsing dot. With reduced motion set in the system, the icons hold still.
- A Run whose own Agent step is running shows, after its Step, how long that step has run against its [Time limit](workflows/using.md#extending-a-running-steps-time), "42 of 60 min", read again every 15 seconds, and only "42 min" where it has none. Near its limit the time left follows in amber, in words: "52 of 60 min · 8 min left". A Parent Run doesn't show its Child Runs' times.
- A Parent Run with no Activity line of its own, as while it is At a Join, shows the newest line among its Child Runs' running Agent steps. While two or more Child Runs are Running, the line starts with the title of the Task it is about: "Add the migration: running tests on the marker helper". The icon goes by the line, not the title. The Child Runs' own items show no Activity line.
- A Child Run is never listed on its own. Its Parent Run's item [nests it](#child-runs). A Child Run that needs you is also listed under Needs you.

With nothing in progress it says **Nothing in progress.**

## Queued

Each item is a Task whose latest Run is Queued, as an item of In progress is otherwise. It says what the Run waits for, on a line of its own under the item led by an hourglass: a free place (or a free place for read-only steps), its Session ending, its Worktree, the Plan limits, or the Child Run it builds on. A Queued Run with no Step yet waits for the Child Run it builds on, or else for a free place under the Agent step limit. The section starts folded. With nothing queued it says **Nothing queued.**

## To review

Each item is a Task whose latest Run Completed after reaching a Step that changes files, or that is [not ready to merge](#ready-to-merge) without needing you for it, while the Task is not in Done. It names its Project and Task, and shows the Track and the Step the Run ended at. It says **Pull request open** when the Task has a Pull request, as cdeck last knew it (it is not asked of GitHub on each read). Pressing it opens the Run's page, where **Merge** is; the item has no Merge button of its own, and neither has the Card.

The item leaves when the Task reaches Done or a newer Run begins. Opening a Pull request does not remove it. A Child Run is never listed here: its Parent Run's item nests it, as under In progress.

With nothing to review it says **Nothing to review.**

## Intake

The last section has one line for each Project with Tasks in [Intake](board.md#intake): its name and how many, as "cdeck · 6", with the Project's colour. The number is that of the Board's [**Intake 6**](board.md#intake-on-the-board), so it counts Cards: a Parent Task with its Child Tasks is one. Projects are in the order of the **Project** list. The heading carries the number of lines.

Pressing a line opens that Project's Board with Intake open: unfolded in a wider window, its tab chosen in the [phone layout](phone.md#the-board). Back returns to the Desk.

With nothing in any Project's Intake there is no section. No work waits on it, so it is not under Needs you, is not in the number on the Desk and sends no [Notification](notifications.md#what-notifies).

## Ready to merge

A Run whose Workflow has a Merge step is [judged](workflows/spec.md#ready-to-merge): ready to merge, or not. The Desk says which.

| The Run | Listed under | It says |
| --- | --- | --- |
| Ready | To review | **Ready to merge**, in green |
| Not ready, and it reached a Step that changes files | Needs you | **Not ready to merge** in amber, with the reason on a line of its own |
| Not ready, but it reached no such Step, or your Answer at a Gate ended it | To review | Completed, with no colour |
| Not judged, or its branch has commits since the verdict or can't be read | To review | Completed, with no colour |

- A Run is not judged if its Workflow has no Merge step, or if it began before cdeck made the verdict. A Child Run isn't either, and keeps its look under its Parent Run.
- An item not ready stays under Needs you until its Task has a newer Run or reaches Done. It sends no [Notification](notifications.md#what-notifies) of its own.
- A later commit ends the verdict. The item then moves to To review with no colour. To see this the Desk asks git once for each Project, however many Runs it lists.
- A Run that Failed at its Merge step is under Needs you as any Failed Run is, once, with the reason it isn't ready. A Run that Failed or was Cancelled before that step is not judged.

## Child Runs

A Parent Run's item, in any section, has a line under it that says how many Child Runs it has, then how many are in each state, in that state's colour and with what needs you first: "5 Child Runs · 1 Failed · 2 Running · 2 Queued". The Child Runs themselves are hidden until you press the line, and pressing it again hides them. It says the same either way.

- Shown, each Child Run has its Task, state and current Step, and opens that Child Run's page. Its number opens its own Task, not its Parent's. The line itself has no number. A Queued one also says what it waits for, as a Queued Run does.
- Each Parent Run is expanded on its own, and stays so until the page is reloaded: while you open a Run and come back, and when its item moves to another section. cdeck never expands one itself. A Child Run that needs you is listed under Needs you all the same.
- While the line hides the Child Run that is open beside the Desk, it is marked as that Child Run's item would be.

## Projects

Items of an archived Project, its Sessions too, are left out of every section. The **Project** list above the sections filters all of them to one Project. It shows all Projects until you choose one, and again after a reload.

The **Desk** button in the header carries the number of Needs you items, across all Projects whatever the filter, and none at zero. The **Sessions** button, an icon of stacked layers in a wider window, lists every live Session and carries no count.

## Panes

How the Desk and a Run share the window depends on its width, and changes as the window is resized:

| Width | Layout |
| --- | --- |
| 600 px or less | One pane, the [phone layout](phone.md#phone-layout): [bottom tabs](phone.md#bottom-tabs) Desk, Board and Workflows. A Run opens as a full screen at `/runs/<id>`. |
| 601 to 1199 px | Two panes, **Desk | Run**. The Run is in the right pane, and its evidence is a tab of that pane: **Run** and **Evidence** (the tab is there only when the Run has evidence to show). |
| 1200 px or more | Three panes, **Desk | Run | Evidence**. The evidence pane stays, and says so when the Run has none. |

In two or three panes the address of a Run, `/runs/<id>`, shows the Desk with that Run in the middle: opening an item, a Run's link and a tapped Run [Notification](notifications.md#notifications) all land there, and the item is marked on the Desk. With no Run open the pane says to pick one. **Close** on the Run goes back to the Desk with no Run in the pane. The evidence is the [same](workflows/using.md#the-run-page) as in the phone layout, but in a pane or tab rather than folded.

The Gate of a [suggestion of Triage's](board.md#suggestions-of-triage) shows the question, Triage's reason, each related Task with its title and Column (pressing one opens it), the Assessment and the Track the Task would have, all unfolded. Its two Answers are **Close as wontfix** and **Keep it**, or, for a Task said to be blocked, **Add blocker** and **Go on without it**. **Close as wontfix** asks what your own finish of the Task would ask, before anything changes: whether to finish its open Child Tasks too, and about Queued Runs it would start or Cancel. A refused Answer shows why, and the Gate stays.

**Retry** and **Accept** of a Failed Run, like the Gate's Answers and the Asking reply, stay pinned at the foot of the Run pane. In the [phone layout](phone.md#bottom-tabs) they are at the foot of a tab of their own, and a Failed Run that offers both Retry and Accept pins neither there: they follow each other in one page that scrolls. The evidence shows a Failed Run's reason and limits, and does not repeat them.

## Keyboard

On a desktop, in two or three panes, the Desk works from the keyboard. On a phone width none of these is active.

While a dialog, quick capture or a menu of the header is open, none of these keys acts on what is behind it, nor does one still held down as it closes. `Esc` in quick capture closes only that.

| Key | Does |
| --- | --- |
| `j` / `k` | Move the selection down or up the Desk's items, across all sections, skipping the items of a folded one (a Parent Run's line of Child Runs is a stop after it, followed by its Child Runs while they are shown; a Run shown in two places, as a Child Run is under its Parent and under Needs you, is one stop in each). It stops at the first and last, and starts at the first. The selected item has an outline and the focus. |
| `Enter` | Opens the selected item, as pressing it does (a line of Intake opens that Project's Board). On a line of Child Runs, shows or hides them. |
| `1` to `9` | At a Gate, selects the matching Answer (the outlined one). It does not send it. |
| `Ctrl+Enter` or `Cmd+Enter` | Sends the selected Answer with the note, or the reply of an Asking Run. It works while typing the note or the reply. With no Answer selected at a Gate it says to pick one. |
| `Esc` | Closes the Run pane, as **Close** does. |

A section's heading is not a stop of `j` and `k`: `Tab` reaches it, and `Enter` or a press folds or opens it. Folding the section that holds the selection moves the selection to the first item after it, or to none.

`Tab` goes from an item to its Task's number, and then to its line of Child Runs. `Enter` on the number opens the Task. `j` and `k` pass the numbers by.

No single key sends a final Answer: only `Ctrl+Enter` or `Cmd+Enter` does. While focus is in a text field (the note, a reply, a Project list) the single keys do nothing, so typing is never taken; `Enter` on a focused button or link presses that, and does not also open the selection.
