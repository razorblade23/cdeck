# Phone

## Phone layout

A window 600 px wide or narrower gets the **phone layout**: that takes in a phone held upright, and a narrow desktop window too. Only the width decides it, so a tablet or a phone held sideways gets whichever layout its width calls for, and widening or narrowing a window switches at once.

In it the header of the Desk and the Board fits on one line, with controls at least 44px tall:

| Control | What it does |
| --- | --- |
| The Project switcher | Shows another Project's board. A long name is cut short. Before the first Project, **cdeck** stands in its place. |
| **Capture idea** | Drops an Idea into the Inbox, with the Project preselected. |
| **Sessions** | Opens the [Sessions](sessions.md#sessions) list, of every live Session. It carries no count. |
| **Menu** | Holds, in this order, the [**Desk**](desk.md#desk) (with the number of items that need you), **Board**, **Focus view**, **Inbox**, the [**Notifications**](notifications.md#notifications) controls, **New project**, **Edit project**, **Archived projects** and [**Settings**](sessions.md#settings). Before the first Project it has neither **New project** nor **Edit project**. [**Workflows**](workflows/using.md#the-workflows-page) is not in it: it is a [bottom tab](#bottom-tabs). While the Inbox, a Project's form, **Archived projects** or **Settings** is open, **Menu** and the row in it are lit. |

The [Workflows page](workflows/using.md#the-workflows-page) has a header of its own: **Board**, which goes back there, the title and, on the **Runs** and **Queue** tabs, the Project switcher.

A wider window has no **Menu**. The Desk, the Board and the Workflows page share one header, which holds **cdeck**, then **Desk** (with that number), **Board**, **Workflows** and **Inbox** as one group, **Focus view**, the Project switcher (from the first Project on; the Workflows page has it beside its title instead), and at the right end **Capture idea** with touch input (see below) and three icons: **Notifications**, a bell that is struck through while they are off, the [**Sessions**](sessions.md#sessions) list's and **More**. Each icon names itself on hover, on keyboard focus or when held. **More** holds **New project**, **Edit project**, **Archived projects** and **Settings**, or before the first Project only the last two. It closes when one of them is used, or on a press anywhere else, as the **Menu** does.

In a narrower window a long Project name is cut short, and buttons with an icon and a word show the word alone. How many rows the header takes, and what it gives up at which width, is in [DESIGN.md](../DESIGN.md#layout).

A violet light lies around the button of the page that is open and glides to the next one. **Desk** has it for a Run in the Desk's panes too. While a Project's form, **Archived projects** or **Settings** is open, **More** has it, and so has the row in it. These and the Inbox have no address: going back or forward to another page closes them. Opened from the Workflows page they lie over the Board, so that back returns to Workflows.

## Bottom tabs

In the phone layout, the Desk, the Board and the Workflows page have **bottom tabs**, **Desk | Board | Workflows**, pinned under the page, each an icon over its name, with the light around the one for the page you are on. While the Inbox, a Project's form, **Archived projects** or **Settings** is open no tab has it, and **Menu** has it instead. The **Desk** tab carries the number of items that [need you](desk.md#needs-you), and none at zero. A Run, the Focus view and a Terminal fill the screen and have no tabs.

A [Run](workflows/using.md#the-run-page) is a full screen that shows one thing at a time. While it needs you it has two tabs under its header: what waits, named **Questions**, **Gate**, **Failed** or **Cancelled**, and **Run**, with its notes, evidence and timeline. The page opens on what waits, at the full height, with what you answer with pinned at its foot; where there is too little height for that as well (a small screen with the keyboard open), it is scrolled to. When something you press on the Run is refused, the page scrolls to the reason, without moving the focus. Something new that waits selects its tab again; a mere refresh doesn't. With nothing waiting there are no tabs, and the timeline fills the page. What you typed, each tab's scroll position and its open folds stay as you change tab, and what you typed also when the window is widened or narrowed. Changing tab is not a step for Back. The Steering box stays at the foot of the screen while its step is shown. Back leaves the Run for the page before it, as it does any layer. The Gate of a [suggestion of Triage's](board.md#suggestions-of-triage) is read and answered in the **Gate** tab as on a wider screen, with the same buttons and questions ([Desk](desk.md)).

A wider window has no tabs: see [panes](desk.md#panes).

## The board

In the phone layout the board is one Column wide, with nothing to scroll sideways:

- **Now** is pinned above the other Columns: it stays there whichever of them you view, with its WIP limit status, such as **1 of 1**.
- **Next**, **Later** and **Done** are tabs below it, each showing how many Tasks its Column holds. One Column shows at a time, at full width, **Next** to begin with. Tap a tab to show its Column, or swipe: left for the Column after it, right for the one before. The tab you chose is not kept across a reload, or a switch to another Project. While the [Label filter](board.md#filtering-by-label) is on, a tab reads such as `Next (2 of 9)`.
- **Intake (6)** is a fourth tab while [Intake](board.md#intake-on-the-board) holds a Task, with no swipe or button needed to find it. A Board opens on it only when you come from the Desk's [line of Intake](desk.md#intake), and when it empties the Board shows **Next**. A press of **Take on** closes the panel [back at this tab](board.md#a-task-in-intake-opened), with the focus on the Task's Card.
- **New session** in **Now**'s heading makes a Task in Now and opens a [Session on it with no prompt](sessions.md#new-session); its chevron shows the [Agent and model pickers](sessions.md#choosing-a-model).
- **+** adds a Task to Now or to the Column you are viewing: its form opens under the **+**, above the Cards, and the Task goes [to the Column's end](board.md#adding-a-task), or to the top of **Done**. **Done**'s tab counts all its Tasks, but the Column shows the last 20, and **Show all** [brings in those before them](board.md#board-layout).

Cards and what is on them work as on a wider window, with bigger controls to tap, and each Card also has [**Move**](#move). With a mouse, a Card drags between Now and the Column you are viewing, as only those show. By touch, [hold a Card to drag it](#hold-to-drag) up or down its own Column.

### The Blocked view

The switch **Cards | Blocked** is a full row under the Project's name. The [Blocked view](board.md#the-blocked-view) is one column that only scrolls down. Each group starts with the Tasks to begin with, and what each holds up follows under it, indented, with a line down the left side. A Task with several blockers stands once, under the one that comes last, and after the others where that can be. The indent stops at three levels; from there **Blocked by** says what waits for what. The next step's button is as wide as the item, and it, the titles and the Task numbers are all big enough to tap. The Parent Task's number beside a Task's place is plain text here; the Task's panel leads to it.

## Move

In the [phone layout](#phone-layout), each Card has a **Move** button, which changes a Task's Column. The [Task panel](#task-panel-and-dialogs) has one at every width, beside **Start** or **Resume**. Tap it, then **Now**, **Next**, **Later** or **Done**; the Task's own Column is ticked and can't be picked. On a Card the Columns open in a menu over the Cards below; tapping **Move** again, tapping anywhere else or pressing Escape closes it and leaves the Task where it is. In the panel the Columns open under the row **Move** is in, and tapping **Move** again closes them, as does Escape while the keyboard's focus is on **Move** or on them; elsewhere Escape does nothing to them. An Open Child Task is not offered Next, which the server would refuse, so it has Now, Later (ticked) and Done. Why a **Move** of the panel was refused is shown under those controls, at every width. Picking a Column or closing them leaves keyboard focus on **Move**, also for a move to or from Done, where **Start** or **Resume** goes or comes back. In the phone layout its buttons are big enough to tap; in a wider window they are the size of the panel's other buttons.

- The Task goes to the bottom of the Column. In **Done** it goes to the top instead, as Done always lists the newest finished first.
- Moving into a full **Now** asks for a **Swap**, so that the WIP limit holds: pick the Task that leaves and where it goes, or **Cancel**.
- Moving a Task with a live Session to **Done** first asks whether to **Stop** the Session, **Keep it running** or **Cancel**.
- A move that fails says why, and the Task stays where it was.

In a wider window the Cards have no **Move**: drag them, by touch [holding them first](#hold-to-drag), or use **Move** in the Task panel.

## Hold to drag

By touch, press and hold a Card for a moment, until it fades, then drag it. A swipe that starts on a Card without that pause moves no Card: it scrolls, or in the phone layout changes tab. Holding a Card's Issue link, **Move**, or its Session state and controls picks nothing up; holding one of its [icons](board.md#card-controls) shows what it does instead. The lock of a [Blocked](board.md#state-markers) Card picks nothing up either: a tap on it is enough to show the blockers, until you tap elsewhere or scroll, and holding it shows them too.

- In the [phone layout](#phone-layout), dragging reorders a Card within its Column, Now included. To change its Column, use [**Move**](#move).
- In the wider layout, at any width that gets it, a held Card drags between Columns as with a mouse.
- **Done** stays in the order its Tasks were finished, the newest first.

A dragged Card, by mouse or touch, drops where the pointer or finger is, wherever on the Card you picked it up: onto the Card there, taking its place, or else into the Column there, at its end. Between two Cards of a Column it takes the place of the nearer one, as it does above the top Card of its own Column. Where Cards sit side by side, as **Now**'s can in a wider window, the nearer one is judged across or down, whichever way the Cards are apart, and the empty space after the last Card in its row counts as the Column's end, as the space below it does. Released outside every Column, it stays where it was.

A move made this way is like any other: moving into a full Now offers a Swap, and moving a Task with a live Session to Done asks whether to **Stop** it. This goes by what touches the Card, at any width: a mouse drags as soon as it moves, without holding, and in a narrow window too it drags between Columns.

## Task panel and dialogs

In the [phone layout](#phone-layout), tapping a Card opens its Task panel full screen. The path to the Task and **Close** stay at the top. Scroll it to reach everything in it, from the title, Start or Resume and [**Move**](#move), through the body, the Child Tasks, the rows that unfold and the Handoff note, to the timeline and **Delete** (see [the Task panel](board.md#the-task-panel)). Every control in it is big enough to tap. Why a move or a Start of its Task was refused is shown in the panel too; another Task's refused Start shows on the board once the panel is closed. A Task in [Intake](board.md#a-task-in-intake-opened) has **Take on** and **Turn down** pinned at the foot of the panel instead, where a thumb reaches them.

The dialogs, which ask for a [Starter skill](sessions.md#starter-skills-at-start), for a Swap, whether to Stop a Session on Done, whether to **Stop it and continue**, what to **Promote** an Idea into, and quick capture, fit the screen and scroll when they are taller than it. In browsers where the on-screen keyboard shrinks the page, scrolling reaches every button with the keyboard open too.

A wider window shows the panel by its width:

- **601 to 900 px:** the panel lies over the board, fixed to the window's right edge at its usual width (22rem), as tall as the window, and scrolls by itself, with the path and **Close** staying at its top. The Columns keep the widths they have with the panel closed, and there is no backdrop: what the panel leaves uncovered still works, including opening another Card's panel. What it covers, part of the header included, is reached by closing the panel. A Card released over the panel stays where it was. Why a move or a Start was refused, and that Sessions are unavailable, show inside the panel. That includes a Start pressed on another Task's Card, whose **Start fresh** is offered only once the panel is closed, or in that Task's own panel. Dialogs, header menus, the Sessions list, quick capture and tooltips show above it.
- **901 px and wider:** the Task takes the Board's place, as a page: see [In a wide window](board.md#in-a-wide-window).

Resizing across 600 or 900 px keeps the panel open with its unsaved drafts. Where the panel lies over the board, the Card of the Task it shows has a violet border.

## Back button

In the [phone layout](#phone-layout), Android's back button (or the browser's) closes the open Task panel, dialog or Sessions list instead of leaving the page. With a dialog over the panel, the first back closes the dialog and the next the panel. Closing a dialog this way is the same as its **Cancel**. With the on-screen keyboard open, Android's first back only closes the keyboard. Back does not close the **Menu**, [Select text](terminal.md#select-text) or the browser's own confirmation questions.

Above 900 px, where an open Task takes the Board's place, back closes it, after any dialog or quick capture over it: see [In a wide window](board.md#in-a-wide-window). Otherwise in a wider window, a phone held sideways included, back moves between pages: close the panel and dialogs with their buttons.

## Quick capture

With touch input (the same `pointer: coarse` condition as the [key bar](terminal.md#key-bar), at any width), the keyboard's Enter adds a new line in quick capture, so that an Idea can run over several lines, and the **Capture** button saves it. Without touch input, Enter saves and Shift+Enter adds a line. The text shown in the empty box says which applies. In the phone layout, and in the wider layout with touch input (the same condition, so a phone held sideways has it), **Capture idea** in the header opens quick capture. In the wider layout it is at the right end, before the icons, not behind **More**, and the button follows a change of touch input without a reload. Without touch input the wider layout has no button, and `i` opens quick capture. The empty Inbox says "Tap Capture idea" wherever the header has the button, and "Press i" otherwise.

Quick capture opens at once, on every page that has it, and an Idea can be typed before the Projects are there.
It says "No project" until they are.
Then the Project it starts from is chosen, unless you chose one yourself.
That is the Project shown, in the [Focus view](focus-view.md#focus-view) the current Task's, and on the [Terminal](terminal.md#terminal) page its Task's.
Once chosen this way, it stays while capture is open.
While the Idea is saved, the text and the Project can't be changed and the button says **Capturing…**.
Until the answer comes, neither **Cancel**, Escape nor Back closes quick capture.
If saving fails, the text stays, with the reason under it.
A save that gets no answer within 15 seconds counts as failed. cdeck may have saved the Idea all the same, so the reason says to check the Inbox first.

## Ideas, Projects and Sessions

You manage them in the phone layout as on a wider window, with each screen fitting its width:

- **Ideas**: choose **Inbox** in the **Menu**, or tap **Ideas** beside the Project's name on its board. Filter by Project, and **Edit**, **Promote** or **Drop** an Idea.
- **Projects**: **New project**, **Edit project** and **Archived projects**, where **Unarchive** is, are in the **Menu**. **Archive project** and **Sync now** are above the board.
- **Sessions**: tap **Sessions** in the header for the [Sessions](sessions.md#sessions) list. Tap a Session to open its Terminal; the icons beside it copy its attach command and **Stop** it. Copying works over plain http too; should it fail, the command shows in the row, selected, to copy by hand.

## The Focus view and the Terminal page

In the phone layout both fit the width of the screen.

The [Focus view](focus-view.md#focus-view)'s bar holds **Back to board** and **Capture idea**, shown as icons that name themselves when held, and **Sessions**, which opens the [Sessions](sessions.md#sessions) list. **Sessions** is the icon of stacked layers. The bar is one row, with the current Task's Session state and the [usage readout](sessions.md#context-use-and-plan-limits) in short between **Back to board** and the buttons, on up to two lines. The Session state is an icon and how long it has lasted: a pulse for Working and Running, a speech bubble with a question mark for Needs input and a tick for Ready. With more than one Task in Now, **Switch Task**, an icon of two arrows, one up and one down, switches to the next one, after the last back to the first; hold it to see which.

While the current Task has a live Session, its Terminal gets nearly the whole screen. The title row is one row of icons, with the Project's name over the title, cut to one line, and no Session state, as the bar has it. The icons are **Show details**, a chevron, **Done**, a tick, **Read-only**, a lock, and **Stop**. **Show details** opens the Handoff note, to read or edit, with the Task's body and the link to its Issue, and **Hide details** puts them all away again. The lock is open until **Read-only** is on; then it is shut and filled, and the whole row turns amber. Without a live Session, the Handoff note shows as on a wider window, with **Start**, or **Resume** and **Start fresh**, and the title row has its words.

The [Terminal](terminal.md#terminal) page's bar has two rows. The first holds **Back to board**, as an arrow, the Project's name over the title, **Read-only**, **Stop**, **Capture idea**, as a light bulb, and **Sessions**; the whole bar turns amber while **Read-only** is on. A refusal to **Stop** takes a line of its own under them. The second holds the Session state, then the model and the usage figures in short, and is left out when there is nothing to show.

While either bar [offers Continue fresh](sessions.md#the-offer-in-the-bars), or shows one under way or failed, its icon stands at the right end of the figures' row (unless the [Note didn't get through](sessions.md#sending-the-note-again)), the size of the bar's others, and the figures are centred in the room left and stay on one line if they fit. Hold the icon to see its name, and why it can't be pressed. What is going on, how it failed and **Send the Continuation Note**, at least 44px tall, are in a line under the bar. The Focus view's bar has two rows while the icon shows, like the Terminal page's, its icons above and the figures below.

## While the on-screen keyboard is open

With touch input, at any width, typing into a Terminal leaves only a slim top bar, the Terminal and the [key bar](terminal.md#key-bar), in the Focus view and on the Terminal page. The top bar shows the title and the Session state, and a read-only Terminal keeps its warning, shortened to a lock and **Read-only**. Close the keyboard, such as with Android's back button, to bring the rest back.

The browser doesn't say whether the keyboard is open, so cdeck guesses: a Terminal has the cursor, and the page is more than 150 px shorter than the tallest it has been at the same width. So if you turn the phone while the keyboard is open, close it and open it again should the bars stay.

## Installing

cdeck can be installed to your phone's home screen, with its own name and icon. It then opens like an app, full screen, on the board. Installing needs HTTPS, so set up [`tailscale serve`](setup.md#over-tailscale-with-https) first.

1. In Chrome on Android, open `https://machine.tailnet-name.ts.net`.
2. Open the browser's menu (⋮), choose **Add to Home screen**, then **Install**.

The installed app is the same cdeck: it needs to reach your machine over your tailnet, as there is no offline use. [Notifications](notifications.md#notifications) can be enabled in it.

## Pull-to-reload

Pulling down never reloads the page, on any screen at any width, so that scrolling and dragging can't reload it by accident. The page [keeps up by itself](board.md#live-updates). To reload it anyway, use the browser's reload button, or close the installed app and open it again.
