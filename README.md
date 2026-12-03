# cdeck

A self-hosted personal kanban board that runs a Claude Code session behind each task. Single user, reachable only over Tailscale. See [`project_plan.md`](project_plan.md) for the full design.

## Stack

- **Backend** (`backend/`): FastAPI, SQLModel/SQLite, managed with [uv](https://docs.astral.sh/uv/).
- **Frontend** (`frontend/`): Vite + React + TypeScript, TanStack Query.

In production FastAPI serves the built frontend, so the whole app is one process.

## Requirements

Python 3.12+, uv, Node 24+, tmux. [Parallel Sessions](#parallel-sessions) needs git 2.31 or newer. Sessions need [Claude Code](https://claude.com/claude-code) (`claude`). Syncing Issues needs the [GitHub CLI](https://cli.github.com/) (`gh`), logged in with `gh auth login`.

## Development

```sh
make install
make dev-backend    # terminal 1: API on http://127.0.0.1:8420
make dev-frontend   # terminal 2: UI on http://127.0.0.1:5173 (proxies /api, /ws)
```

After changing API endpoints, regenerate the frontend types while the backend is running:

```sh
make gen-api
```

Lint and test:

```sh
make lint
make test           # the backend's tests, and the frontend's
```

## Running it for real

```sh
make serve          # builds the frontend, then serves everything on :8420
```

Settings come from `CDECK_*` environment variables or `backend/.env` (see `.env.example`).

cdeck has no login and listens on `127.0.0.1` unless `CDECK_HOST` says otherwise.

### Allowed hosts

cdeck only answers for host names on its allow list, so that other websites open in your browser can't reach it, by DNS rebinding included. `localhost`, `127.0.0.1` and `::1` are always on it. `CDECK_ALLOWED_HOSTS` adds more, separated by commas, each without a scheme or port:

```sh
CDECK_ALLOWED_HOSTS=machine.tailnet-name.ts.net
```

This covers the whole app: API, pages and WebSockets. A request for any other host name is refused, and so is a request from a page whose origin differs from the host name and port the request is for. If you point `CDECK_HOST` at another address and browse to it, add that address (or the name you use for it) too.

### Over Tailscale with HTTPS

[`tailscale serve`](https://tailscale.com/kb/1312/serve) gives cdeck an HTTPS address on your tailnet while it keeps listening on localhost only. Browsers allow clipboard access over HTTPS, but not over plain HTTP to another machine.

1. Enable [HTTPS certificates](https://tailscale.com/kb/1153/enabling-https) for your tailnet. This publishes the machine and tailnet names in public certificate logs.
2. Set `CDECK_ALLOWED_HOSTS` to this machine's full Tailscale name, such as `machine.tailnet-name.ts.net`, and restart cdeck.
3. Run `tailscale serve --bg 8420`, then open `https://machine.tailnet-name.ts.net`.

Anyone on your tailnet who can reach that address can use cdeck. Use `tailscale serve`, never `tailscale funnel`, which publishes it to the internet.

## Project colours

Each Project has a colour, one of six, assigned automatically: there is nothing to choose, and it stays the same across reloads, browsers and renames. Projects created one after another get different colours, and beyond six the colours repeat. It shows, in both layouts:

- as a stripe down the left of each of the Project's Cards, in every Column;
- as the tint of the Project's name on a Card that shows it, as those in **Now** do;
- as the border of the Project switcher, wider on the left, in the colour of the Project selected in it, on every screen that shows it.

## Board layout

A wider window shows **Now** across the top and **Next**, **Later** and **Done** side by side below it. **Now**'s Tasks sit side by side too, the top one on the left, in columns of equal width, and a single Task takes the full width. Where the window has no room for them side by side, they wrap onto further rows. In the phone layout they stay stacked.

## Phone

### Phone layout

A window 600 px wide or narrower gets the **phone layout**: that takes in a phone held upright, and a narrow desktop window too. Only the width decides it, so a tablet or a phone held sideways gets whichever layout its width calls for, and widening or narrowing a window switches at once.

In it the board's header fits on one line:

| Control | What it does |
| --- | --- |
| The Project switcher | Shows another Project's board. A long name is cut short. Before the first Project, **cdeck** stands in its place. |
| **Capture idea** | Drops an Idea into the Inbox, with the Project preselected. |
| **2 waiting** | Shows how many Sessions are [waiting on you](#waiting-on-you), and opens the [Sessions](#sessions) list, with none waiting too (**0 waiting**). It reads **? waiting** while the Sessions can't be listed. |
| **Menu** | Holds, in this order, **Focus view**, **Inbox**, the [**Notifications**](#notifications) controls, **New project**, **Edit project**, **Archived projects** and [**Settings**](#settings). Before the first Project it has neither **New project** nor **Edit project**. |

A wider window has no **Menu**. Its header holds **cdeck**, the Project switcher (from the first Project on), **Focus view**, **Inbox**, **Notifications**, **More** and the [**Sessions**](#sessions) list's button. **More** holds **New project**, **Edit project**, **Archived projects** and **Settings**, or before the first Project only the last two. It closes when one of them is used, or on a press anywhere else, as the **Menu** does.

### The board

In the phone layout the board is one Column wide, with nothing to scroll sideways:

- **Now** is pinned above the other Columns: it stays there whichever of them you view, with its WIP limit status, such as **1 of 1**.
- **Next**, **Later** and **Done** are tabs below it, each showing how many Tasks its Column holds. One Column shows at a time, at full width, **Next** to begin with. Tap a tab to show its Column, or swipe: left for the Column after it, right for the one before. The tab you chose is not kept across a reload, or a switch to another Project.
- **+** adds a Task to Now or to the Column you are viewing. In **Done**, **Show all** brings in the Tasks finished more than 14 days ago, which the tab's count leaves out until then.

Cards and what is on them work as on a wider window, with bigger controls to tap, and each Card also has [**Move**](#move). With a mouse, a Card drags between Now and the Column you are viewing, as only those show. By touch, [hold a Card to drag it](#hold-to-drag) up or down its own Column.

### Move

In the [phone layout](#phone-layout), each Card and the [Task panel](#task-panel-and-dialogs) have a **Move** button, which changes a Task's Column. Tap it, then **Now**, **Next**, **Later** or **Done**; the Task's own Column can't be picked, and tapping **Move** again leaves the Task where it is.

- The Task goes to the bottom of the Column. In **Done** it goes to the top instead, as Done always lists the newest finished first.
- Moving into a full **Now** asks for a **Swap**, so that the WIP limit holds: pick the Task that leaves and where it goes, or **Cancel**.
- Moving a Task with a live Session to **Done** first asks whether to **Stop** the Session, **Keep it running** or **Cancel**.
- A move that fails says why, and the Task stays where it was.

A wider window has no **Move**: drag its Cards, by touch [holding them first](#hold-to-drag).

### Hold to drag

By touch, press and hold a Card for a moment, until it fades, then drag it. A swipe that starts on a Card without that pause moves no Card: it scrolls, or in the phone layout changes tab. Holding a Card's Issue link, **Move**, or its Session state and controls picks nothing up.

- In the [phone layout](#phone-layout), dragging reorders a Card within its Column, Now included. To change its Column, use [**Move**](#move).
- In the wider layout, at any width that gets it, a held Card drags between Columns as with a mouse.
- **Done** stays in the order its Tasks were finished, the newest first.

A dragged Card, by mouse or touch, drops where the pointer or finger is, wherever on the Card you picked it up: onto the Card there, taking its place, or else into the Column there, at its end. Between two Cards of a Column it takes the place of the nearer one, as it does above the top Card of its own Column. Where Cards sit side by side, as **Now**'s can in a wider window, the nearer one is judged across or down, whichever way the Cards are apart, and the empty space after the last Card in its row counts as the Column's end, as the space below it does. Released outside every Column, it stays where it was.

A move made this way is like any other: moving into a full Now offers a Swap, and moving a Task with a live Session to Done asks whether to **Stop** it. This goes by what touches the Card, at any width: a mouse drags as soon as it moves, without holding, and in a narrow window too it drags between Columns.

### Task panel and dialogs

In the [phone layout](#phone-layout), tapping a Card opens its Task panel full screen. Scroll it to reach everything in it, from Start or Resume, [**Move**](#move) and the Handoff note to **Close**, **Delete** and, on a Local Task of a Project with a GitHub repo, **Link to issue**. Why a move or a Start was refused is shown in the panel too.

The dialogs, which ask for a [Starter skill](#starter-skills-at-start), for a Swap, whether to Stop a Session on Done, whether to **Stop it and continue**, what to **Promote** an Idea into, and quick capture, fit the screen and scroll when they are taller than it. In browsers where the on-screen keyboard shrinks the page, scrolling reaches every button with the keyboard open too.

A wider window shows the panel beside the board, as before. The Card of the Task it shows has a violet border.

### Back button

In the [phone layout](#phone-layout), Android's back button (or the browser's) closes the open Task panel or dialog instead of leaving the page. With a dialog over the panel, the first back closes the dialog and the next the panel. Closing a dialog this way is the same as its **Cancel**. With the on-screen keyboard open, Android's first back only closes the keyboard. Back does not close the **Menu**, the Sessions list, [Select text](#select-text) or the browser's own confirmation questions.

In a wider window, a phone held sideways included, back moves between pages as before: close the panel and dialogs with their buttons.

### Quick capture

With touch input (the same `pointer: coarse` condition as the [key bar](#key-bar), at any width), the keyboard's Enter adds a new line in quick capture, so that an Idea can run over several lines, and the **Capture** button saves it. Without touch input, Enter saves and Shift+Enter adds a line. The text shown in the empty box says which applies. In the phone layout, **Capture idea** in the header opens quick capture.

### Ideas, Projects and Sessions

You manage them in the phone layout as on a wider window, with each screen fitting its width:

- **Ideas**: choose **Inbox** in the **Menu**, or tap **Ideas** beside the Project's name on its board. Filter by Project, and **Edit**, **Promote** or **Drop** an Idea.
- **Projects**: **New project**, **Edit project** and **Archived projects**, where **Unarchive** is, are in the **Menu**. **Archive project** and **Sync now** are above the board.
- **Sessions**: tap the waiting count in the header for the [Sessions](#sessions) list, with **Open terminal**, **Stop** and the attach command with its **Copy** button. Should copying fail, the command is left selected, to copy by hand.

### The Focus view and the Terminal page

In the phone layout both fit the width of the screen.

The [Focus view](#focus-view)'s bar holds **Back to board**, **Capture idea** and the count of Sessions [waiting on you](#waiting-on-you), such as **1 waiting**, which opens the [Sessions](#sessions) list. As on a wider window, that count leaves out the current Task's Session. With two Tasks in Now, the buttons that switch between them take a line of their own.

While the current Task has a live Session, its Terminal gets nearly the whole screen. The title is cut to one line, with the Session state, **Show details** and **Done** under it. **Show details** opens the Handoff note, to read or edit, with the Task's body and the link to its Issue, and **Hide details** puts them all away again. **Read-only** and **Stop** stay above the Terminal. Without a live Session, the Handoff note shows as on a wider window, with **Start**, or **Resume** and **Start fresh**.

The [Terminal](#terminal) page's bar has two lines: **Back to board** beside the title and the Session state, then **Read-only**, **Stop**, **Capture idea** and the waiting count. On a very narrow screen, or with the read-only warning, the controls take more lines.

In both bars the [usage readout](#context-use-and-plan-limits) takes a line of its own while it has something to show.

### While the on-screen keyboard is open

With touch input, at any width, typing into a Terminal leaves only a slim top bar, the Terminal and the [key bar](#key-bar), in the Focus view and on the Terminal page. The top bar shows the title and the Session state, and a read-only Terminal keeps its warning. Close the keyboard, such as with Android's back button, to bring the rest back.

The browser doesn't say whether the keyboard is open, so cdeck guesses: a Terminal has the cursor, and the page is more than 150 px shorter than the tallest it has been at the same width. So if you turn the phone while the keyboard is open, close it and open it again should the bars stay.

### Installing

cdeck can be installed to your phone's home screen, with its own name and icon. It then opens like an app, full screen, on the board. Installing needs HTTPS, so set up [`tailscale serve`](#over-tailscale-with-https) first.

1. In Chrome on Android, open `https://machine.tailnet-name.ts.net`.
2. Open the browser's menu (⋮), choose **Add to Home screen**, then **Install**.

The installed app is the same cdeck: it needs to reach your machine over your tailnet, as there is no offline use. [Notifications](#notifications) can be enabled in it.

### Pull-to-reload

Pulling down never reloads the page, on any screen at any width, so that scrolling and dragging can't reload it by accident. The page [keeps up by itself](#live-updates). To reload it anyway, use the browser's reload button, or close the installed app and open it again.

## Notifications

cdeck can send a **Notification** to a browser by web push, which arrives even with no cdeck page or installed app open. It sends one when a Session starts [waiting on you](#waiting-on-you), and a test one when you ask.

### Enabling

Notifications are off until you enable them, in each browser you want them in. There are no keys, accounts or settings to set up.

1. Open cdeck at `localhost` on its own machine, or over HTTPS, such as through [`tailscale serve`](#over-tailscale-with-https). Browsers allow no web push over plain HTTP to another machine.
2. Press **Notifications: off** in the header (in the [phone layout](#phone-layout), open **Menu**), then **Enable notifications**, and allow them when the browser asks.
3. Press **Send test notification**. It shows even though you are looking at cdeck.

**Disable notifications**, in the same place, turns them off for that browser. If enabling is unavailable or fails, the same place says why.

"Each browser" means each browser profile and address: `localhost` and the Tailscale address count as two, and so do two browsers on one device. Each gets its own Notifications, and looking at cdeck in one neither quiets nor clears the other.

### What notifies

Each enabled browser gets a Notification when a Session of any Project becomes **Needs input** or **Ready** and stays so for 10 seconds. It reads like **Needs input · Fix login redirect**, with the Project's name beneath. The message holds the state, the Task's id and title and the Project's name, with a very long title or name shortened, and nothing else of the work: no question and no reply.

- Each wait is told of once. A move between Needs input and Ready notifies again; a further prompt while the Session still reads Needs input doesn't, and neither does going back to **Working**.
- A Session that ends, or moves on, within the 10 seconds sends nothing.
- A browser stays quiet about Sessions while a cdeck window in it is visible and focused. A window that is visible but not focused, such as one on a second monitor while you type elsewhere, does not quiet it, and neither does looking at the Session with `tmux attach`. What a browser kept quiet about is not shown after you switch away. Your other browsers are notified all the same, and the test Notification always shows.
- Sessions already waiting when cdeck starts send nothing, nor do changes made while it was down. After tmux has been unqueryable for a while, nothing is sent a second time.
- A push service keeps a message for an hour for a browser it can't reach, then drops it. A newer message about a Task replaces one still undelivered. While one is still being sent to a browser, only the newest of those that follow it about that Task is sent after it.
- A send that fails is logged and not retried.
- A Notification follows the [Session state](#session-state), so it can be missing or out of date where that misleads, and a Session that reports nothing sends none.

`CDECK_NOTIFICATION_DELAY_SECONDS` changes the 10 seconds, to anything above 0 and up to 3600.

### Replacing, tapping and clearing

- A browser shows at most one Notification about each Task. A newer one replaces it and gets your attention again.
- Tapping one about a Session brings an open cdeck window forward and takes it to that Task's [Terminal](#terminal) page without reloading, or opens a window there if none is open. Of several, it picks the focused one, else a visible one. A window that leaves another page for it loses what was typed there and not saved. If the Session has ended meanwhile, you see what that page shows without one.
- Tapping a test Notification brings an open cdeck window forward as it is, or opens the board.
- Loading cdeck in a focused window, or coming back to one, clears all of that browser's Notifications. A window that is only visible clears nothing. One answered elsewhere, such as in another browser or with `tmux attach`, stays until you open or come back to cdeck in that browser, or dismiss it.

### Supported browsers

| Browser | Support |
| --- | --- |
| Firefox and Brave on the desktop, Chrome and Brave on Android | Supported |
| Firefox on Android, and every other browser | Best effort |

- **Brave on the desktop** needs **Use Google services for push messaging** switched on in `brave://settings/privacy`. Without it, enabling fails.
- A **desktop browser that is fully closed** should be expected to receive nothing.
- **Brave on Android** relies on Google Play Services, and delivery with it closed is unconfirmed. Android may delay messages to save battery, and a force-stopped browser probably receives nothing.
- Private windows may not support web push.
- **Safari** and **iOS web apps**, best effort like the rest, require every push to show something, as far as is known (untested). [Staying quiet](#what-notifies) while cdeck is focused may then lead them to drop the subscription or the permission. If Notifications stop there, enable them again.

### What turns them off

Besides **Disable notifications**: blocking notifications for the site in the browser's settings or resetting that permission, or clearing the site's data. Allowing them again does not turn them back on: enable them again in cdeck. A push service that says a browser's subscription is gone has cdeck forget it, at the next send. An enabled browser registers itself again each time cdeck loads in it, so a changed subscription is picked up then.

For every browser at once, `CDECK_SESSION_WATCH_ENABLED=false` turns off the Notifications about Sessions, as it stops the [checks of tmux](#live-updates) they come from. The test one still works.

### What leaves your machine

Messages go through the push service of the browser's vendor, so cdeck needs outbound internet access to send them. They are encrypted for your browser: the service sees when a message goes and to which browser, not what it says. cdeck gives push services the placeholder contact `mailto:notifications@example.com`, nothing about you. It keeps its own signing key pair and the subscriptions in its database.

## Live updates

An open page keeps up with the board by itself, without reloading. A change made in another tab or on another device, the result of a Sync, a change of [Session state](#session-state), and a Session that appears or ends, however it ends, show within about a second.

cdeck checks tmux for Sessions once a second for as long as it runs, and each page holds one connection to it (`GET /api/events`, server-sent events) over which it is told that something changed; the page then fetches what it shows again, [Comments](#comments) and [listings of skills](#how-skills-are-listed) excepted. After a lost connection or a restart of cdeck, the page reconnects and catches up by itself. As a safety net, each page also fetches again every 60 seconds while it is visible, so that the board keeps moving should that connection be broken.

`CDECK_SESSION_WATCH_INTERVAL_SECONDS` sets the pause between two checks of tmux, and `CDECK_SESSION_WATCH_ENABLED=false` turns them off, which leaves a Session that ends by itself to the slow poll, stops the [Notifications](#notifications) about Sessions and keeps cdeck from noticing such an end to [remove a Done Task's Worktree](#removal-on-done). [Handoff notes](#handoff-notes) are written all the same, as cdeck looks for the exchanges of ended Sessions apart from these checks, though just as often.

## Handoff notes

A **Handoff note** is a short "where I left off" summary of a Task. cdeck writes it when a Session ends, however it ends, and you can edit, clear or write one in the Task panel or the [Focus view](#focus-view). A Card in Now or Next shows it, cut to two lines, while the Task has no live Session. A Task keeps only the latest. If it changes while you are editing it, the new note is shown beside your text before you save. There is nothing to set up.

### Where a note comes from

A note is made from one **exchange**: the last prompt and Claude's reply to it, from the last finished turn of the main agent. Nothing else of the conversation is used, and a turn that failed or that you interrupted is passed over. cdeck's [hooks](#session-state) save the exchange in a file in `$XDG_DATA_HOME/cdeck/exchanges`, or else `~/.local/share/cdeck/exchanges`, readable only by you, which is removed once cdeck has dealt with it.

Once the Session has ended:

1. The first 200 characters of the reply, on one line, appear at once as the note, marked **Excerpt**.
2. cdeck has the exchange condensed into two short lines, where the work stands and then the next step, which replace the excerpt a few seconds later.

If that model call fails, or takes longer than 60 seconds, the excerpt stays; the call is not retried, and cdeck's log says why it failed. An automatic note never replaces one from a later turn, and replaces your edit or clearing only if its turn finished after it. A Session with no finished turn leaves the note as it was, and so does one launched by an earlier version of cdeck that saves no exchange. An exchange that cdeck has not dealt with, because it was down or was shut down during the call, is picked up at the next start. Shutting cdeck down ends a call under way, and a call ended by SIGTERM, SIGINT or SIGHUP is likewise left for the next start.

### The model call, its cost and how to turn it off

Each ended Session with a finished turn costs at most one call, on Claude's cheaper Haiku model unless you choose another. It is sent the first 8,000 characters of the prompt and the last 8,000 of the reply, however long the conversation was. None is made for a Task that has been deleted, or whose note is already newer.

cdeck runs `claude -p`, found on its `PATH`, apart from your Sessions, with `--safe-mode --no-session-persistence --tools ""`: it uses no tools, runs none of your hooks (those managed by an administrator still run), saves no session, adds nothing to the resume picker and changes none of your conversations. `CDECK_CLAUDE_ARGS` doesn't apply to it.

It uses your Claude Code login, and counts against its usage. **If `ANTHROPIC_API_KEY` is set in cdeck's environment, Claude Code uses that key instead**, and the calls are billed to it; with an invalid key every call fails, which leaves excerpts.

| Setting | Default | What it does |
| --- | --- | --- |
| `CDECK_HANDOFF_SUMMARY` | `true` | Whether the model call is made. With `false`, notes stay excerpts, which cost nothing. |
| `CDECK_HANDOFF_MODEL` | `haiku` | The model it uses, as `claude --model` takes it. |

Both apply to all Projects.

### Known limits

- A note can be thin when the final reply says little about the work.
- Claude Code also sends a prompt when a background subagent or shell finishes (`UserPromptSubmit` fires then too), so the saved prompt is not always one you typed.
- Whatever leaves a Session without a [Session state](#session-state), such as `disableAllHooks`, a managed hook policy or `--bare`, also leaves it without a note.

## Comments

A Linked Task shows its Issue's **Comments** below its body, in the Task panel and under **Show details** in the [Focus view](#focus-view): oldest first, each with its author and date, as raw text with no markdown rendering. Comments hidden on GitHub are left out, with a line saying how many there are. They are read-only.

cdeck reads them from GitHub (`GET /api/tasks/{id}/comments`) each time they come into view, and again on **Refresh comments**, never by itself and never during a Sync. A Start reads them too, for [the starting prompt](#comments-in-the-starting-prompt). None are stored. A list is always complete, never partial: if GitHub can't be read in full, that place says why, above the list from an earlier read if there is one, which may be out of date. The rest of the Task works as usual.

## Focus view

The Focus view hides the board and shows only the **current Task**, the top one in Now. Enter it with **Focus view** in the header (in its **Menu** in the [phone layout](#phone-layout)), or by pressing `f` on the board while not typing in an input. **Back to board** leaves it, as does the browser's back button. It has its own address, `/focus`, so a reload or bookmark opens it again; cdeck's own address still opens on the board.

With two Tasks in Now, the buttons in its bar switch to the other. The switch is not kept: opening or reloading the Focus view shows the top of Now.

It shows the Task's title and Project, and its Handoff note with the note's age, which you can edit, clear or write there. What you have typed there stays with its Task while another is shown, until you leave the Focus view. **Show details** reveals the Task's body, a link to its Issue and its [Comments](#comments).

- With a live Session, its [Session state](#session-state) and its [Terminal](#terminal) are on the same screen, with **Stop** and **Read-only**. Keys, the [key bar](#key-bar), [Select text](#select-text), copy and paste and reconnecting work as in the Terminal, and no shortcut takes input from it: every key you type in it, `f` and `i` included, goes to Claude Code. Closing or reloading the tab meanwhile asks you to confirm.
- Without one, there is **Start**, or **Resume** and **Start fresh**, in the Terminal's place, under the same rules as on a Card, [Starter skills](#starter-skills-at-start) and **Stop it and continue** included.

Start, Resume and Stop keep you in the Focus view. A Session that ends, however it ends, gives way to the Handoff note; unlike on the Terminal page, its last screen is not kept. The Terminal connects when it is shown and disconnects when you leave or switch Task, which never ends the Session; on coming back, tmux redraws its screen. The page follows [changes](#live-updates) made elsewhere without reloading.

**Done** moves the current Task to Done. For one with a live Session it first asks, as the board does, whether to **Stop** the Session, **Keep it running** or **Cancel**. Once the current Task leaves Now, by this button or by a change made elsewhere, the view moves to the other Now Task. With Now empty, it offers the top Next Task of the Project whose board you last viewed (the first Project if you have viewed none, or that one is archived), and **Pull into Now** makes it the current Task. With nothing in that Project's Next, the page says so and offers the way back to the board. Other moves are made on the board.

**Capture idea** in its bar drops an Idea into the Inbox without leaving, with the current Task's Project preselected. So does `i` while neither the Terminal nor an input has the cursor. There is no shortcut for it from inside the Terminal.

**Sessions** in its bar opens the same [list](#sessions) as elsewhere, but its count of those [waiting on you](#waiting-on-you) leaves out the current Task's own Session. **Open terminal** on the other Task in Now switches to it, staying in the Focus view; on any Task outside Now it opens that Task's [Terminal](#terminal) page.

The cursor goes to the Terminal as you enter, switch Task, **Start** or **Resume**, and closing capture, the Sessions list or the question **Done** asks puts it back there. A Terminal that appears because of a change made elsewhere leaves the keyboard alone, as does any Terminal while you are typing in a field.

## Settings

**Settings**, under **More** in the header (in its **Menu** in the [phone layout](#phone-layout)), is where you say which of your Claude Code skills are **Starter skills**, those [offered at Start](#starter-skills-at-start). cdeck saves them. **Back to board** leaves the page.

The page has a **Global** section and one for each Project that isn't archived, which you expand by its name. Each skill has a box to switch it on or off:

- **Global** holds what Claude Code lists whichever Project it runs in, such as your own, plugin and claude.ai synced skills. A global skill is switched on once, for every Project; no Project can override it.
- A Project's section holds what Claude Code lists only in that Project's working directory, and switching one on is for that Project alone.
- Everything Claude Code lists gets a box, custom slash commands included, except what it marks as built-in.

A Project's Starter skills are kept when you archive it or change its working directory. One that Claude Code no longer lists is shown first, marked **Missing**, and can be switched off. If a Project's skill turns up in the global list, the global box takes over: once cdeck has seen it there, it removes that name from every Project's Starter skills, and the skill is a Starter skill only if switched on under **Global**.

### How skills are listed

Skills are listed as you open a section, and not again by themselves: **Global** as the page opens, a Project each time you expand it, which lists the global skills too, to tell the two apart. Nothing is listed for a Project you haven't expanded. To list again, leave the page and come back, or collapse the Project and expand it. If listing fails, the section says why, shows the Starter skills saved for it and lets you switch them off.

cdeck runs `claude -p`, found on its `PATH`, apart from your Sessions: in the Project's working directory, or for the global skills in an empty directory of its own (`global-skills`, beside [the exchanges](#where-a-note-comes-from)). It sends no prompt, so there is no model call, saves no conversation (`--no-session-persistence`), starts no MCP servers (`--strict-mcp-config`) and runs no hooks (those managed by an administrator still run). As with any `claude -p`, Claude Code asks no trust question about the directory, so list only Projects whose settings you trust. A listing is given up after 20 seconds.

`CDECK_CLAUDE_ARGS` doesn't apply to it, so skills added only through those arguments don't appear. cdeck asks for the list with the request the Claude Agent SDK uses, which is not a documented part of the command line: should a Claude Code update change it, the page says that listing failed.

## Sessions

**Start** on a Card runs `claude` in the Project's working directory, or in the Task's [Worktree](#parallel-sessions), in a tmux session named `task-<task id>` on your default tmux server. Join it with the command shown in the Task panel and the [Sessions](#sessions) list, such as `tmux attach -t '=task-1'`. The tmux session closes when Claude Code exits, along with any panes or windows you added to it. (Closing Claude's pane with `tmux kill-pane` from a shell outside that session can leave your other panes behind; end them before the next Start.) A Start of a Linked Task first reads its Issue's [Comments](#comments-in-the-starting-prompt), for which it waits at most 10 seconds; nothing is held for the Task yet, so a refusal, such as for a full Now, can also take that long to appear. If you move the Task to another Column during that read, it stays where you put it, with its Session, and nothing is swapped; a move to Done refuses the Start. **Stop it and continue** doesn't stop a Session that appeared meanwhile on a Task you didn't confirm: the Start is refused and you are asked again. The launch then takes a few seconds: if Claude Code exits in that time, the Start fails, the board stays as it was and what Claude Code printed is shown. During those seconds the Task's slot in Now, and the Swap you chose, are held for it: a change that would take the slot is refused, so try it again once the Start is over. If you move the Task itself meanwhile, it stays where you put it, with its Session.

Once a Task has had a Session, its Card offers **Resume** and **Start fresh** instead. Resume runs `claude --resume` where a Start would run, in the Project's current working directory or the Task's [Worktree](#parallel-sessions), which continues the Task's last conversation without sending the starting prompt again; a long conversation may open with a Claude Code dialog, which you answer in its Terminal or by attaching. Start fresh begins a new conversation, which replaces the old one once the launch succeeds, or as soon as cdeck sees that a prompt has been sent in it: it then stays, even if the launch fails, as it is the one last prompted in. Resume follows the same rules as Start and likewise fails if Claude Code exits within a few seconds. Claude Code deletes transcripts after 30 days by default; set `cleanupPeriodDays` in your Claude Code settings to change that. A Resume of a deleted conversation fails and offers Start fresh.

The Task's last conversation is the one in which a prompt was last sent, even if you switched inside the Session, such as with `/clear` or `/resume`. A conversation you switched to and sent nothing in doesn't count: after `/clear` and an exit, Resume continues the one before. A prompt need not be one you typed, as Claude Code also sends one when a background subagent or shell finishes. cdeck learns of the conversation from its [hooks](#session-state), looking about once a second while it runs, and again as you **Stop** a Session, also by moving its Task to Done or with **Stop it and continue**. So Resume continues an earlier conversation in these cases:

- You switched and sent a prompt, and the Session ended by itself, not by a Stop from the board, within about a second or while cdeck was down. With `CDECK_SESSION_WATCH_ENABLED=false` only a Stop from the board notices a switch.
- The Session reports nothing, as when it was launched by an earlier version of cdeck or hooks are turned off (such as by `disableAllHooks`): Resume then continues the conversation cdeck launched it with.

**Sessions** in the header counts the live Sessions of all Projects, and those [waiting on you](#waiting-on-you), and opens a list of them, each with its [Session state](#session-state) and how long that has lasted, **Open terminal** (see [Terminal](#terminal)) and its attach command. The commands work in any shell on this machine, including one reached over SSH or mosh, as the same user. **Stop** ends a Session and leaves its Task where it is.

A Task has at most one Session at a time, and so does a Project unless it has [Parallel Sessions](#parallel-sessions) on. With the switch off, a Start or Resume in a busy Project is refused, naming every Task that holds a Session, and offers **Stop it and continue** (**Stop them and continue** if there are several), which after your confirmation stops the Sessions of the Tasks named and opens the new one. If another Task of the Project has got a Session since you were asked, for example from another device, nothing is stopped or opened, and you are asked again about those that hold one then. Your confirmation is for the Tasks, so it also covers a newer Session of a Task named, and one that has ended meanwhile is no obstacle. If the new Session then fails to launch, those stopped stay stopped.

- Claude Code starts with your own settings. cdeck adds only its [Session state](#session-state) hooks and its [status line command](#context-use-and-plan-limits), which runs yours, and no permission flags; put any extra `claude` arguments in `CDECK_CLAUDE_ARGS`, for example `CDECK_CLAUDE_ARGS=--permission-mode plan`. The starting prompt of a Linked Task contains the Issue's text and some of its Comments, which on a public repo someone else may have written, so choose the permission mode with that in mind.
- `tmux` and `claude` must be on the `PATH` of the cdeck process.

### Parallel Sessions

**Parallel Sessions** is a switch on a Project, off by default, that gives each of its Tasks a **Worktree**: a checkout of its own, on its own branch, which the Task's Sessions run in. With it on, several Tasks of one Project can have a Session at once, with no cap of its own; the WIP limit applies as before, and a Task still has at most one Session.

#### The switch

Turn it on under **Edit project**; a new Project has it off. It needs a working directory in the checkout of a git repository, and is shown as unavailable, with git's reason, for the saved working directory of any other Project, so save a new directory before switching it on. While it is on, changing the working directory to one that is not in a git repository is refused: switch it off first, which can be saved together with the new directory. You can change the switch at any time, and live Sessions keep running where they are.

With it on, the first **Start** or **Resume** of a Task makes its Worktree, and no other Session is stopped or stands in its way, not even one still running in your main checkout from before. With it off, no Worktree is made, but a Task that has one keeps using it. A Task without one runs in the Project's working directory. New Starts and Resumes are then refused while another Task of the Project has a Session, whether in a Worktree or in the main checkout; if there are several, **Stop them and continue** names and stops them all.

#### Changing the working directory, and archiving

A Project keeps its working directory for as long as it has a Worktree. Saving a different one is refused, naming a Task that has a Worktree and where it is, and nothing else in that edit is saved; this is so with the switch off too. Saving the same directory, and changing anything else, is not refused. Without a Worktree the directory can be changed as usual. It also can't be changed while a Start or Resume of one of the Project's Tasks is under way, as that may be making a Worktree, or while a Worktree of the Project is being removed: try again once it is over.

A Worktree whose directory you deleted yourself doesn't block the change, which forgets it: the Task's next opening that needs a Worktree makes one. cdeck then also removes the registration your repository still has of that directory. One it can't remove, as a locked one, is left and doesn't block the change either. When a Worktree is [made again](#recreating-a-deleted-worktree) with the branch such a registration holds, cdeck removes it then if it can; a locked one refuses that opening with git's reason (see `git worktree unlock`). A broken one, whose directory is still there, does block it. cdeck forgets the Task's branch only if git confirms that the new directory is in another repository than the old one. Otherwise it remembers it, also when git can't tell, as when the old directory is gone or the new one is in no repository: a later Worktree of the Task uses that branch if the repository has it, and makes a new one if not. No branch is deleted from git.

A Project with Worktrees can be archived on the same terms as any other, when none of its Tasks is in Now or has a live Session, and its Worktrees and branches are left as they are.

#### Where Worktrees and branches are made

cdeck makes a Worktree with `git worktree add`, in a directory of its own in `$XDG_DATA_HOME/cdeck/worktrees`, or else `~/.local/share/cdeck/worktrees`, outside your repository. Its branch is named `cdeck/<task id>-<title>`, the title cut short and reduced to lowercase ASCII letters, digits and hyphens, with a number added if that name is taken, as it may be when a deleted Task's id is used again. A new Worktree takes over no existing branch, directory or Worktree; only a [recreated](#recreating-a-deleted-worktree) one uses the branch its Task already has. Your repository's git hooks run as for any `git worktree add`.

The new branch starts from the default branch of the remote `origin`, which cdeck fetches first, so a Worktree starts from up-to-date code and not from what your main checkout has checked out. cdeck asks `origin` which branch is its default, or, if it can't be asked or doesn't say, goes by the repository's `origin/HEAD`. The branch starts from the commit at `HEAD` of the Project's working directory instead when there is no `origin`, the fetch fails, or the default branch is unknown or not among those fetched. The fetch and the question are each given up after 60 seconds, and cdeck answers no password or passphrase prompt, so a remote that needs one counts as unreachable.

A new Worktree holds what is committed on that branch: uncommitted changes, untracked files and ignored files, such as installed dependencies, stay in your main checkout. To have ignored files such as `.env` copied, list them in a `.worktreeinclude` file at the top of your main checkout, in the pattern syntax of `.gitignore`:

```
.env
.env.local
config/secrets/
```

Only files that git ignores **and** `.worktreeinclude` matches are copied, as they are in your main checkout at that moment. A symbolic link is copied as a link, not followed. A file the new Worktree already has is not overwritten, and files of a repository nested inside yours are left. Without a `.worktreeinclude` nothing is copied. If a file can't be copied, as when it is unreadable or a committed link would put it outside the Worktree, no Worktree is made. Nothing is copied into a Worktree after it is made. cdeck runs no setup commands and links no directories.

If the working directory is a subfolder of the repository, Sessions run in the same subfolder of the Worktree, and are refused if the Worktree has none, as when nothing in it is committed. [Starter skills](#settings) are still listed from the Project's working directory, so a skill that is not committed there may be offered and be unknown in a Worktree.

#### In the Task panel

The Task panel of a Task that has a Worktree shows the **Worktree directory** and the **Worktree branch**, each with a **Copy** button, with the switch off too. Should copying fail, the text is left selected, to copy by hand. The directory is the top of the Worktree, also when Sessions run in a subfolder of it, and the branch is the one the Worktree was made on, even if you have switched branches inside it since. A Task without a Worktree shows neither.

#### Reuse and Resume

A Task has one Worktree, and every later Session of it runs there, with the uncommitted changes the last one left. Its branch is fixed when it is made: renaming the Task changes nothing, and if you switch branches inside the Worktree, cdeck leaves it so.

**Resume** of a conversation begun in the main checkout makes a Worktree and continues the conversation there. Uncommitted changes in the main checkout stay there.

cdeck removes the Worktree of a Task that is [Done](#removal-on-done), or that [Sync removes](#when-sync-removes-a-task), if nothing would be lost, and that of a Task you [delete or Dismiss](#deleting-or-dismissing-a-task-with-a-worktree), asking before unfinished work is discarded. Remove any other you no longer need with [**Remove Worktree**](#removing-a-worktree). A Task whose Worktree directory is there but broken, or belongs to another repository than the working directory's, is refused a Start or Resume, with the reason, and never runs in your main checkout instead.

#### Removal on Done

A Task that enters **Done** has its Worktree removed if it holds no [unfinished work](#removing-a-worktree) and the Task has no live Session, with the switch on or off. This is so however it gets there: a move on the board or in the Focus view, a Swap that sends it to Done, or a Sync of its closed Issue. As with **Remove Worktree**, the ignored files go with the directory, the branch is kept, and a directory you deleted yourself is only forgotten. A move that is refused or fails removes nothing.

A Task that leaves Done while cdeck is checking its Worktree for unfinished work keeps the Worktree. One moved out of Done while git is already removing the Worktree may still lose it.

With unfinished work, or if cdeck can't check, the move still succeeds, the Worktree is kept, and the Task panel says that it holds unfinished work, for as long as the Task is in Done. The Worktree is also kept, without that note, if git refuses the removal, as for a locked one, and while cdeck can't tell which Sessions are live.

A Task with a live Session keeps its Worktree. When the Session of a Done Task ends, however it ends, cdeck tries the removal once on the same terms: after **Stop**, a move to Done that stops it, or **Stop it and continue**, and when it ends by itself. cdeck notices the latter only while it runs, and not with `CDECK_SESSION_WATCH_ENABLED=false`. For a Task that is not Done, a Session ending removes nothing.

cdeck does not look at a kept Worktree again in the background, so the note stays after you have committed or discarded the work: remove the Worktree with [**Remove Worktree**](#removing-a-worktree), which also serves when an attempt was missed. A removal on Done can't go ahead while a Start or Resume, another removal of a Worktree or a change of the working directory is under way in the Task's Project. What calls for it, such as a move, **Stop** or **Sync**, doesn't wait for that: it answers at once, and cdeck makes the attempt in the background once the Project is free, on the same terms, updating open pages if it removes the Worktree or notes unfinished work. Should cdeck stop before then, the attempt is missed. With the Project free, the attempt is made before the answer, which then takes as long as git does.

#### Removing a Worktree

The Task panel of a Task that has a Worktree and no live Session offers **Remove Worktree**, with the switch off too. It removes the Worktree's directory, with the files git ignores in it, such as installed dependencies, and keeps the Task's branch: no removal deletes a branch. The Task then has no Worktree. With the switch off its next Start or Resume runs in the main checkout; with it on, that makes a Worktree again with the Task's branch, as [after a deletion](#recreating-a-deleted-worktree). A Project whose Worktrees have all been removed can change its working directory.

A Worktree holds **unfinished work** if it has uncommitted changes or untracked files (ignored files don't count), or a detached `HEAD` with commits that no local branch contains (a tag or remote-tracking branch doesn't count), or if cdeck can't check, as when git fails or the repository is gone. cdeck asks before discarding unfinished work, and removes nothing if you decline. A Worktree whose directory you deleted yourself holds nothing to lose: removing it needs no confirmation, and only forgets it and removes your repository's registration of it. cdeck removes a Worktree through the repository its `.git` file leads to, so removal works also when the Project's working directory is gone, as a folder your main checkout no longer has. Only if that repository is certainly gone, as when it was moved or deleted, does a confirmed removal delete the directory itself; if git can't be asked for another reason, such as a broken config or a timeout, the removal is refused with git's reason.

A Worktree directory that has lost its `.git` file leads to no repository, so it counts as holding unfinished work. A confirmed removal then asks the repository of the Project's working directory: if that has this exact directory registered as a Worktree, and not locked, cdeck deletes the directory and that registration, keeping the branch. Otherwise nothing is deleted. If the registration is locked, unlock it (see `git worktree unlock`). If the repository doesn't have the directory registered, as after `git worktree prune`, or can't be asked, as when the working directory is missing, delete the directory by hand; **Remove Worktree** then only forgets it. If the directory fails to delete, the Task keeps its Worktree, though part of the directory may be gone.

The removal is refused, with the reason, while the Task has a live Session, and while cdeck can't tell which Sessions are live, even if you confirmed. It is also refused while a Start or Resume in the Project, another removal of one of its Worktrees or a change of its working directory is under way: try again once it is over. A Start or Resume asked for during a removal waits for it. If git refuses the removal, as for a locked Worktree (see `git worktree unlock`) or a file it isn't allowed to delete, it fails with git's reason and the Task keeps its Worktree. A confirmed discard overrides unfinished work but never a lock.

**Link to issue** deletes the Task already holding that Issue, if there is one, so it is refused while that Task has a Worktree, even one whose directory you deleted: remove that Task's Worktree first. It is likewise refused while that Task has a live Session. A refused Link changes nothing.

#### Deleting or Dismissing a Task with a Worktree

**Delete** in the Task panel, which dismisses the Issue of a Linked Task, removes the Task's Worktree too, with the switch off as well, and keeps its branch. If the Worktree holds [unfinished work](#removing-a-worktree), cdeck asks a second time before discarding it; confirming that the Task's Session will be stopped does not confirm this. Declining cancels the whole deletion: the Task, its Worktree and its Session stay, and no Issue is dismissed.

A live Session is stopped before the Worktree is removed. cdeck checks for unfinished work before stopping it and again afterwards, so if Claude Code leaves work behind as it stops, you are asked then: the Task and its Worktree stay, and the Session stays stopped.

The deletion also fails, deleting nothing and dismissing no Issue, if git refuses the removal, as [for **Remove Worktree**](#removing-a-worktree): a confirmed discard overrides unfinished work but never a lock. A Session already stopped stays stopped, and **Resume** continues its conversation. A Task with a Worktree can't be deleted while a Start or Resume in its Project, a removal of one of its Worktrees or a change of its working directory is under way: try again once it is over. A Start or Resume asked for during the deletion waits for it.

#### When Sync removes a Task

**Sync** removes the Task of an Issue closed as not planned or as a duplicate. A Worktree the Task has is removed first, as by **Remove Worktree**, and its branch is kept. Sync never discards work: the Task stays, with its Worktree, while that holds [unfinished work](#removing-a-worktree), including when cdeck can't check, or if git refuses the removal, as for a locked Worktree or a file it isn't allowed to delete. It also stays while it has a live Session, while cdeck can't tell which Sessions are live, and while a Start or Resume in the Project is under way. The rest of the Sync goes on, and a later Sync removes the Task and its Worktree once nothing stands in the way. A Sync that fails to apply removes no Worktree.

An unexpected error while removing a Task doesn't stop the Sync either: the other removals go ahead, as do those of the Worktrees of Tasks the Sync moved to [Done](#removal-on-done), and a later Sync tries the failed Task again. Unlike the reasons above, such an error makes the Sync fail: it shows `Sync failed unexpectedly (<error type>). The server log has the details.`, naming the type of the first one. The rest of the Sync was saved all the same, so the time of the last successful Sync is that of this one.

An Issue reopened and closed again between two Syncs counts as closed anew, which Sync tells by its close time. Closed as not planned or as a duplicate, its Task is removed as above; otherwise the Task moves to **Done**, or stays there, finished at the new close time. A Linked Task's title, body and labels follow its Issue whether it is open or closed.

#### Recreating a deleted Worktree

If a Task's Worktree directory is gone, as after you deleted it or ran `git worktree remove`, the Task's next **Start** or **Resume** makes it again, with the switch on or off, in a new directory with the Task's branch checked out. The branch is used as it is, even if it has been merged, and Resume continues the Task's conversation there. Nothing is fetched for it. Of what the old directory held, only what was committed comes back; the files `.worktreeinclude` lists are copied from your main checkout, as into a new Worktree. A new branch is made, as for a new Worktree, only if the Task's branch is gone, as looked for in the repository of the Project's working directory.

If the repository still has the deleted directory registered as a Worktree, cdeck removes that registration. When the Task's branch is used, it also removes a registration that holds that branch if its directory is gone, lies in cdeck's own Worktrees directory and is not locked, as one left when a Worktree was removed while the working directory was missing. It removes no other registration and never runs `git worktree prune`. The Start or Resume is refused, with git's reason, if a registration in the way is locked (see `git worktree unlock`) or if the branch is checked out elsewhere, as in your main checkout or in a Worktree outside cdeck's directory.

#### When a Start or Resume fails

If the Worktree can't be made or used, the Start or Resume is refused with the reason: the board and the Task stay as they were, and no Session has been stopped. Making one happens after every other check, and can take a while, with the fetch to wait for and, in a large repository, many files to write; `git worktree add` is given up after 2 minutes. Changes you make to the board meanwhile win, as during a launch.

If making the Worktree or launching Claude Code fails, cdeck removes what that attempt made: the new Worktree, with anything written in it meanwhile, and its new branch, unless a commit was added to it. A Worktree and branch that were there before are not touched: after a failed recreation the branch stays, though the deleted directory's registration may be gone, and the Session does not run in your main checkout instead. If a request fails during or after the launch and the new Session can't be stopped, its new Worktree and branch are left, as the Session may still be running there; cdeck's log names them. Should the removal fail, or cdeck be killed in the middle of an attempt, a directory and branch may be left behind, which cdeck's log names after a failed removal; the next attempt makes new ones.

### Starter skills at Start

If a Task's Project has [Starter skills](#settings), the global ones and its own, **Start** and **Start fresh**, wherever they are offered, first ask which one to use: **No skill**, or one of the skills, in alphabetical order. One tap starts; **Cancel** starts nothing. Nothing is preselected or remembered. A button shows a skill's name without its plugin's, such as **pr** for `tools:pr`, unless two would look the same: those show their whole names. A Swap or **Stop it and continue** that the Start then asks for keeps the choice. With no Starter skills for the Project there is no question, and Resume never asks.

The chosen skill opens the new conversation: the [starting prompt](#comments-in-the-starting-prompt) is sent as `/<skill> ` followed by all of what it holds without a skill, so that the skill gets the Task's text. cdeck offers what is saved, without asking Claude Code, so a skill that is gone is still offered: Claude Code says in the Terminal that it doesn't know it, and **Start fresh**, once the Session is stopped or over, begins again. The server refuses a skill that is not switched on for the Task's Project, as when it was switched off while the question was open.

**Don't switch on a skill or command whose own `!` shell lines include its arguments**, in any form, such as `$ARGUMENTS`, `$1` or `$ARGUMENTS[0]`: custom commands, `SKILL.md` skills and plugins' ones alike. The arguments hold the Task's text, including a Linked Task's Issue and Comments, which on a public repo others may have written. Where the allowed tools permit it, shell syntax in that text can then run, such as `; rm …` or `$(…)` (seen with a custom command using `$ARGUMENTS`, Claude Code 2.1.332 and `allowed-tools: Bash`; the other forms and kinds were not tried). `!` lines and fences written in the Task's text itself are escaped and not run. cdeck doesn't check this or restrict which skills you can switch on.

### Comments in the starting prompt

A new conversation is sent the starting prompt, after the [chosen skill](#starter-skills-at-start) if any: the Task's title and body and, for a Linked Task, the Issue's link and its 3 oldest [Comments](#comments) that aren't hidden, each with its author and date (in UTC). Every line of a Comment is quoted with `> `, after a line telling Claude that the quoted text is what commenters wrote, so that a Comment can't pass for another one or for cdeck's own words. If there are more, it says how many and tells Claude to read them on GitHub. They are read from GitHub at each Start, **Start fresh** included, and never stored; Resume sends no prompt and reads none, and the Start of a Local Task reads nothing from GitHub.

The Comments, with their quoting and the line introducing them, take at most 50 KB of the prompt, or less where the title, the body and any [chosen skill](#starter-skills-at-start) leave less of the 131,071 bytes that can be passed to `claude`. One that doesn't fit is left out whole and counted among those to read on GitHub. If they can't be read in full within 10 seconds, the Start goes ahead and the prompt tells Claude to read them on GitHub; cdeck's log says why. (Should the rest of the prompt leave no room even for such a line, it is left out too.)

### Session state

A running Card, in the Now strip too, the Task panel and each entry of the **Sessions** list show what the Session is doing and for how long, such as **Ready · 4 min**:

| State | Meaning |
| --- | --- |
| **Working** | Claude Code is busy with a prompt, with subagents it launched that are still running or waiting on background work they started, or with a `/compact` of yours. |
| **Needs input** | Claude Code can't go on without you: a permission prompt, a question, a plan awaiting your approval or an MCP server's request for input is unanswered, even if other work continues, or a turn has failed, such as on a rate limit, billing or server error. |
| **Ready** | A turn has ended with no subagent still running and no background work of a subagent's still going, a `/compact` of yours has finished, or a conversation has just been started, resumed or cleared, and Claude Code awaits your next prompt. |

Each state has its own colour, wherever it is shown: **Working** is blue, **Ready** green, and **Needs input** a filled amber label, to stand out. Green only ever means **Ready**.

A Session that has reported nothing has no Session state, and shows just **Running**, in the **Working** blue, as cdeck doesn't guess: for example, it is still at Claude Code's trust dialog, or was launched by an earlier version of cdeck. It keeps working as any other.

The state is what Claude Code reports through its hooks. It says nothing about whether the Task is finished, never moves a Task between Columns, and goes when the Session ends.

Subagents, background work and compaction count like this:

- A subagent's prompt reads **Needs input** like any other, even after the main agent's turn has ended. One unanswered prompt is enough, however busy the other agents are.
- A turn that leaves subagents running keeps the Session **Working**. So does one that leaves running a background shell or monitor a subagent started, as a subagent waiting on those isn't listed as running. As each subagent finishes in the background, Claude Code takes another turn to hear of it, and the Session reads **Ready** once a turn ends with no such subagent, shell or monitor left.
- A subagent that starts or resumes puts the Session to **Working**, even after the main agent's turn has ended, though not while something needs your input.
- The main agent's own background shells, such as a dev server, and its monitors don't count, nor do scheduled prompts: a turn that leaves only those behind reads **Ready**.
- The agents Claude Code runs for its own ends are ignored.
- `/compact` reads **Working** until it has finished, then **Ready**. It clears a failed turn and the main agent's prompts, though not a subagent's, which keeps the Session in **Needs input**. Automatic compaction clears nothing and leaves the state as it is.

**Needs input** lasts until nothing waits for you any more, and then the Session reads Working or Ready again:

- A permission prompt, a question or a plan is cleared once you have approved or answered it and what it asked about has run.
- An MCP server's request for input is cleared once you answer, decline or cancel it.
- The end of the main agent's turn clears its prompts, and those of subagents no longer running, though not a failed turn.
- The end of a subagent clears its prompts.
- Your next prompt, or a `/compact` of yours, clears a failed turn and the main agent's prompts.
- Starting, resuming or clearing a conversation clears every prompt, subagents' included, and a failed turn.

Claude Code doesn't report everything, so a few cases mislead:

- Answering **No** to a permission prompt, or dismissing a prompt or question with Escape, leaves **Needs input**, as Claude Code reports nothing then. If the turn stops there, your next prompt clears it. A subagent's stays until that subagent finishes its tool calls or ends, or a turn of the main agent's ends without it running.
- After you approve a slow command, **Needs input** stays until the command has finished.
- A sandboxed command's request to reach the network shows only after about six seconds without your typing, as Claude Code reports it no sooner.
- A background shell or persistent monitor a subagent started that never ends, such as a dev server, keeps the Session **Working**, even after that subagent has finished. The Session then gets no Notification and isn't counted as [waiting on you](#waiting-on-you).
- If a subagent's background work ends and Claude Code reports nothing after it, or a resumed subagent finishes with no turn of the main agent's following, the Session stays **Working** until the main agent's next turn ends, and no Notification is sent.

There is nothing to set up. cdeck passes its hooks to each Session it launches, with `claude --settings`: they run beside your own hooks, which keep running, and cdeck writes to no settings file of yours or of a Project. Each hook runs a small program with cdeck's Python, which records the state on the Session's tmux session and prints nothing. cdeck need not be running for that, so after a restart it shows the current state and how long it has really lasted. A Session keeps the hooks it was launched with, so one launched by an earlier version of cdeck may never read **Needs input**, not follow a `/compact`, or read **Ready** while a resumed subagent works.

### Context use and plan limits

The bar of the [Terminal](#terminal) page and of the [Focus view](#focus-view) shows how much is used, in whole percent, such as **Context 42% · 5h 12% · Week 30%**:

| Figure | Meaning |
| --- | --- |
| **Context** | The context window of the shown Task's Session. |
| **5h** | Your account's 5-hour limit. |
| **Week** | Your account's 7-day limit. |

The figures are the ones Claude Code gives its [status line](https://code.claude.com/docs/en/statusline), and cdeck reads no transcript and asks no service for them. The limits are the account's, so each is taken from whichever live Session reported it last, and the Focus view shows them even while the current Task has no Session, as long as another live Session has reported them. A report counts as new for a limit only if its figures differ from the Session's last ones. Changes show [without reloading](#live-updates), and a limit goes within a few seconds of its reset time. While the [on-screen keyboard is open](#while-the-on-screen-keyboard-is-open), the readout is hidden.

Anything unknown is left out, and with nothing known there is no readout:

- A Session has reported nothing until you have accepted Claude Code's trust dialog.
- **Context** is unknown until the first response of a conversation, and after a `/compact` until the next one.
- **5h** and **Week** appear only for claude.ai subscribers, or behind a gateway with a spend limit, after a Session's first response, and either can be missing on its own.
- A Session launched by an earlier version of cdeck reports nothing, nor does one where `disableAllHooks` or managed settings keep cdeck's status line command from running. A `statusLine` in managed settings wins over cdeck's.
- Nothing is kept once the Sessions that reported it have ended.

To get the figures, cdeck passes each Session a `statusLine` command of its own, in the same `claude --settings` as its hooks. That replaces yours for the Session, so cdeck's command records the figures on the Session's tmux session and then becomes yours: the one Claude Code would have run, from a `--settings` in `CDECK_CLAUDE_ARGS`, the local settings (`.claude/settings.local.json`, at the top of the main checkout or else in the working directory), the Project's (`.claude/settings.json`) or your own (`settings.json` in `CLAUDE_CONFIG_DIR`, or else `~/.claude`), in that order. It gets the same input and environment, and what it prints and how it exits reach Claude Code unchanged. Its other options, such as `padding` and `refreshInterval`, are those it had when the Session was launched, while edits to the command apply to a running Session. cdeck changes none of these files.

With no status line of your own, cdeck's prints nothing. Claude Code still treats a status line as set up, and so hides some footer hints, such as `? for shortcuts`.

Claude Code heeds only one `--settings`, so cdeck combines one in `CDECK_CLAUDE_ARGS` with its own: your hooks run beside cdeck's, and your other settings apply. A file given that way is read as the Session is launched, and the combined settings are saved, readable only by you, in `settings` beside [the exchanges](#where-a-note-comes-from), until a later launch finds that Session ended. A Start or Resume fails if it can't be read as JSON.

### Waiting on you

A Session in **Needs input** or **Ready** is waiting on you. cdeck shows how many are, across all Projects, so that you notice them from anywhere:

- The header reads like **Sessions: 3 · 2 waiting**, in a Terminal's bar too. With none waiting it reads just **Sessions: 3**. In the [Focus view](#focus-view) the number waiting leaves out the current Task's Session.
- The browser tab title reads like **(2) cdeck**, and has no count when none is waiting.

A Session counts for as long as it is in either state, whether or not you have looked at it, in the browser or with `tmux attach`. The count drops once Claude Code gets going again, within the limits of what [Claude Code reports](#session-state).

The **Sessions** list puts those in Needs input first, then Ready, then Working, then those that show only Running. Within each group the Session longest in that state comes first, and among the Running ones the one that started earliest, so the top entry is where to go next.

All of this follows [changes](#live-updates) without reloading.

### Terminal

The Terminal shows a Session in the browser: the real Claude Code interface, filling the window, which you type into as in your own terminal, answering prompts and using Escape and Ctrl combinations included.

A successful **Start**, **Resume** or **Stop it and continue** on the board opens the Task's Terminal by itself (in the [Focus view](#focus-view) it shows there); one that is refused or fails leaves you on the board with the reason. If you leave the board while the launch is still under way, such as for the Inbox or another Project, nothing opens by itself. **Open terminal** gets you back to a Session: it is on a running Card, in the Now strip too, in the Task panel, and in the **Sessions** list, which reaches a Session of any Project. A running Card shows it under the [Session state](#session-state), on one row with **Stop**. The Task panel and the **Sessions** list also give the attach command, with its **Copy** button, which a Card leaves out. A Task without a live Session offers no Terminal, and a Task in Done that still has a Session does.

A bar shows the Project and Task title and, while the Session is live, its [Session state](#session-state), with these controls:

| Control | What it does |
| --- | --- |
| **Back to board** | Returns to the Task's Project board. |
| **Read-only** | Looks without touching, as [described below](#keys-copy-and-paste-and-links). |
| **Stop** | Ends the Session you are watching, after the same confirmation as on a Card. It is there until the Session is known to be over. |
| **Capture idea** | Drops an Idea into the Inbox, with this Task's Project preselected. |
| **Sessions** | Lists the live Sessions, to jump to another one's Terminal. |

The board's single-key shortcuts, such as `i`, are off in the Terminal: what you type goes to Claude Code. Closing capture or the Sessions list, or answering Stop's confirmation, puts the cursor back in the Terminal.

Each Task's Terminal has its own address, `/tasks/<task id>/terminal`, so a reload or bookmark opens it again, showing the Session's current screen. The browser's back button leaves the Terminal, as **Back to board** does. Leaving, or closing the tab, never ends the Session.

When Claude Code exits or the Session is stopped, the Terminal keeps the last screen and says **Session ended**. It then offers **Resume** under the same rules as a Card, Swap and **Stop it and continue** included, and **Start fresh**, with its [Starter skills](#starter-skills-at-start), after a Resume that fails to launch. There is no Resume for a Task that is in Done or has been deleted. The address of a Task with no live Session says so and offers Resume the same way. The last screen is kept only while the page stays open: cdeck saves no output of ended Sessions, and links on the kept screen may no longer open.

If the connection drops while the Session is live, as when cdeck restarts or a laptop sleeps, the Terminal shows **Reconnecting…** over the last screen and retries by itself, until it is back or learns that the Session has ended. When it can't connect, such as while tmux doesn't answer, it also says why, and keeps trying. Detaching with tmux's keys (`Ctrl+b d`) reconnects too.

A Session that ends never moves its viewers to another tmux session: cdeck turns tmux's `detach-on-destroy` option on for its own Sessions, whatever your tmux config says, and changes nothing for your other sessions. A Session launched by an earlier version of cdeck gets it when a Terminal first opens on it.

#### Keys, copy and paste, and links

What you type goes to Claude Code, with these differences from a plain terminal:

| Key | What it does |
| --- | --- |
| Shift+Enter | Inserts a newline: it sends Escape followed by Enter. |
| Ctrl+V | Pastes your browser's clipboard text. Multi-line text arrives as one paste, not submitted line by line. A clipboard with an image and no text [pastes the image](#images). |
| Ctrl+C | Copies the selected text, if any is selected in the browser, and otherwise interrupts. The selection stays until you click or type, so do that before a Ctrl+C that should interrupt. |

Dragging with the mouse selects in tmux (or in Claude Code, if it takes the mouse), which copies by itself. To select in the browser instead, hold Shift while dragging, or Option (⌥) on macOS, then copy with Ctrl+C, or Cmd+C on macOS. On macOS, paste with Cmd+V: browsers there don't paste on Ctrl+V. Nor do they copy on Ctrl+C: while text is selected it does nothing, so click to clear the selection before a Ctrl+C that should interrupt.

Keys your browser keeps for itself, such as Ctrl+W and Ctrl+T, don't reach Claude Code. Closing or reloading the tab while a Terminal is open asks you to confirm first, until its Session has ended; browsers only ask once you have clicked or typed in the page.

Text that Claude Code or tmux copies reaches your browser's clipboard (tmux sends it as an OSC 52 sequence, which needs its `set-clipboard` option to be `external`, the default, or `on`; cdeck leaves it as it is). The browser may refuse such a copy while the tab is not focused. Nothing can read your clipboard through a Terminal: such requests are ignored.

Clipboard features are not supported over plain HTTP on a non-localhost address, where browsers withhold clipboard access. Use `localhost` or [HTTPS through `tailscale serve`](#over-tailscale-with-https).

Links open in a new tab, leaving the Terminal open. For a link whose text may differ from its address, the Terminal shows the address and asks first.

A Terminal is interactive when it opens. Tick **Read-only** in its bar to look without touching, so that a stray keypress can't answer a permission prompt: the bar then says so, and cdeck passes nothing you type, paste or click to the Session, images included. Dragging selects nothing in tmux there; Shift-drag (Option-drag on macOS) still selects in the browser, for copying. The mouse wheel still scrolls (leave tmux's copy mode by scrolling to the bottom), and the window still follows your screen's size. With touch input, a read-only Terminal does not open the on-screen keyboard. cdeck's server enforces read-only, one connection at a time, so changing the box reconnects, other viewers stay as they are, and a reload opens the Terminal interactive again. The box can't be changed while the Terminal isn't showing the Session live. It guards against slips, not against anyone who can reach cdeck.

The mouse wheel, or with touch input [a swipe](#swipe-to-scroll), scrolls back through the conversation with either Claude Code renderer. cdeck leaves your choice of renderer as it is: the fullscreen one scrolls by itself, and with the classic one tmux scrolls, in its copy mode, which you leave by scrolling to the bottom or pressing `q`. How far back that goes is tmux's `history-limit`.

The Terminal is dark and shows 24-bit colour: cdeck starts Claude Code with `COLORTERM=truecolor` and `CLAUDE_CODE_TMUX_TRUECOLOR=1`, without which it keeps to 256 colours under tmux. A native terminal without 24-bit colour gets the nearest colours tmux can give it. Sessions already running keep what they had.

A Terminal is a `tmux attach` of its own, so tmux's key bindings work in it. It is not confined to its Task: those keys and Claude Code's shell mode reach the rest of this machine.

#### Images

You can send images from the device your browser is on, such as a screenshot, into the Session's prompt, on the Terminal page and in the [Focus view](#focus-view):

- Ctrl+V, or Cmd+V on macOS, with an image on the clipboard.
- The [key bar](#key-bar)'s **Paste**, when the clipboard holds an image.
- The key bar's **Image**, which opens your device's photo or file picker. Like the rest of the key bar, it is there with touch input only.

A clipboard with both text and an image pastes the text alone, and uploads nothing.

cdeck uploads each image to the server and pastes its path there into the Session, which Claude Code shows as `[Image #N]`. It never presses Enter, so add your text and send the prompt yourself. **Uploading image…** shows over the Terminal meanwhile. A Terminal that was scrolled back in tmux's copy mode returns to the prompt.

- PNG, JPEG and WebP images of up to 30 MB each are accepted. cdeck doesn't resize or convert them. Anything else, such as a GIF, a HEIC photo, another kind of file or a larger image, is refused, with a message that says why.
- Several images pasted or chosen at once go in one after another, in order. One that is refused or fails doesn't stop the others.
- A [read-only](#keys-copy-and-paste-and-links) Terminal, or one not showing the Session live, uploads nothing and says why; **Image** is disabled there, as **Paste** is. cdeck's server enforces the limits and read-only itself.
- **An image pasted while a permission prompt or question is open is lost**: it neither answers the prompt nor reaches the prompt box once that is dismissed. Answer first, then paste.
- Pasted while Claude Code is still starting, the path may arrive as plain text.

Images are kept in `$XDG_DATA_HOME/cdeck/images`, or else `~/.local/share/cdeck/images`, in a directory for each Session, readable only by you, never in the Project's directory. A file is named after the uploaded one, with whitespace and any character but ASCII letters, digits, `.`, `-` and `_` replaced by `-`, an extension that matches its type, and a number if the name is taken. An image is kept as long as its Session is live and deleted when that ends, or, if it ends while cdeck is not running, when cdeck next starts.

#### Key bar

With touch input, as on a phone, a row of keys that a phone's keyboard lacks sits under the Terminal, on the Terminal page and in the [Focus view](#focus-view). It shows at any screen width when the browser's main pointer is a finger (the `pointer: coarse` media query), so not with a mouse, a touchscreen laptop's included. Swipe the row sideways to reach all of it. It can't be configured.

| Key | What it does |
| --- | --- |
| Esc | Sends Escape, as to interrupt Claude or dismiss a prompt. |
| Tab, Shift+Tab | Send those keys, as to complete input or switch Claude Code's mode. |
| ← ↑ ↓ → | Send the arrow keys. |
| Ctrl | Tap it, then type a letter on your keyboard, to send that combination, such as Ctrl+R. It stays lit while armed; tap it again to cancel. A key of the bar, or a typed character with no Ctrl combination, is sent plain and switches it off. There are no Ctrl+arrow combinations. |
| Ctrl+C | Interrupts, even with text selected. |
| Newline | Inserts a newline, as Shift+Enter does. Enter still sends your prompt. |
| Paste | Pastes your clipboard's text, or [its image](#images) if it has no text, as Ctrl+V does. The browser may ask your permission first. Where it withholds or refuses the clipboard, as over [plain HTTP](#over-tailscale-with-https) to another machine, a message says why. |
| Image | Opens your device's photo or file picker, to [send images](#images). It needs no clipboard. |

Tapping a key leaves the on-screen keyboard as it was, open or closed. In browsers that support it, Chrome on Android among them, the keyboard shrinks the page, so that Claude Code's prompt and the key bar stay above it. The keys are disabled while the Terminal is **Read-only** or not showing the Session live; [**Select text**](#select-text), at the start of the bar, still works then.

#### Select text

**Select text**, at the start of the [key bar](#key-bar) and so offered with touch input, shows what is on the Terminal's screen as ordinary text, filling the window. Press and hold to select part of it, and copy it with your phone's own handles, or tap **Copy all** to copy the whole of it. Where the browser withholds or refuses the clipboard, as over [plain HTTP](#over-tailscale-with-https) to another machine, **Copy all** says why, and the text stays there to copy by hand. **Close** returns you to the Terminal. Opening Select text puts the on-screen keyboard away; tap the Terminal to bring it back, unless it is **Read-only**.

It covers one screen: the text as it was when you tapped the button, which stays still while Claude Code writes on. There is no longer history to offer, so to copy earlier text, scroll to it first. It also works on a **Read-only** Terminal and, on the Terminal page, on the kept screen of an ended Session. In the [Focus view](#focus-view), a Session that ends takes its Terminal away, and Select text with it.

#### Swipe to scroll

With touch input, swipe on the Terminal to scroll it, on the Terminal page and in the Focus view: swipe down to go back through the conversation, and up to come forward again. It turns the mouse wheel, a notch for each line of text your finger travels, so it scrolls [as the wheel does](#keys-copy-and-paste-and-links), with either Claude Code renderer and in a **Read-only** Terminal too. With the classic renderer, swipe up to the bottom to leave tmux's copy mode. Swiping needs the Session shown live. Scrolling stops when your finger does: a flick does not carry on. A tap focuses the Terminal for typing, as before, though on a **Read-only** one it opens no keyboard. A swipe leaves the on-screen keyboard open or closed, as it was. With it [closed](#while-the-on-screen-keyboard-is-open), a swipe that scrolls also takes the cursor off the Terminal, so with a hardware keyboard, tap the Terminal before typing again.

### Several viewers and your own tmux

The same Session can be open in several tabs, on several devices and in native terminals at once; opening one never disconnects another. They all show the same window, which takes the size of the most recently active viewer (tmux's default `window-size latest`), so a larger screen shows unused space around it and a smaller one only part of it until you type there.

cdeck turns tmux's `mouse` option on for its own Sessions, and for no other tmux session. Your tmux config, status bar, key bindings and server-wide options are left as they are. This also shows when you join a Session with `tmux attach`: the wheel scrolls it, clicks and drags go to tmux (or to Claude Code, if it takes the mouse), and selecting text in your terminal's own way usually needs Shift-drag. A Session launched by an earlier version of cdeck gets the option when a Terminal first opens on it.

### Under systemd

By default (`KillMode=control-group`), stopping a service also kills a tmux server that the service started, and every Session with it. To keep Sessions alive when cdeck stops or restarts, set this in the unit:

```ini
[Service]
KillMode=process
```

Also check the unit's `PATH` (it often lacks `~/.local/bin`, where `claude` may live), and don't set `PrivateTmp=true`: cdeck and the tmux server must see the same temporary directory.

> **Security:** the terminal endpoints are effectively a shell on this machine. Bind to localhost or a Tailscale address only, and never expose the app publicly.
