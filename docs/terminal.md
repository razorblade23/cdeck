# Terminal

The Terminal shows a Session in the browser: the real Claude Code interface, filling the window, which you type into as in your own terminal, answering prompts and using Escape and Ctrl combinations included.

A successful **Start**, **Resume** or **Stop it and continue** on the board opens the Task's Terminal by itself (in the [Focus view](focus-view.md#focus-view) it shows there); one that is refused or fails leaves you on the board with the reason. If you leave the board while the launch is still under way, such as for the Inbox or another Project, nothing opens by itself. **Open terminal** gets you back to a Session: it is on a running Card, in the Now strip too, in the Task panel, and the **Sessions** list, which reaches a Session of any Project, opens one when you press its row. A running Card shows it as an [icon](board.md#card-controls) after the [Session state](sessions.md#session-state), on one row with **Stop**. The Task panel also gives the attach command, with its **Copy** button, and the **Sessions** list an icon that copies it; a Card leaves it out. A Task without a live Session offers no Terminal, and a Task in Done that still has a Session does.

A bar shows the Project and Task title and, while the Session is live, its [Session state](sessions.md#session-state), with these controls (in the [phone layout](phone.md#the-focus-view-and-the-terminal-page), icons in a first row, **Read-only** a lock, and the Session state in a second). The bar also shows the model and the [usage figures](sessions.md#context-use-and-plan-limits). In a narrower window it leaves things out so that the title stays readable: up to 1600px wide the controls are icons and only the plan limits of the live Session's own Agent show, up to 1200px no plan limits do, and up to 800px the model goes and the Session state is an icon and its time. An [offer of Continue fresh](sessions.md#the-offer-in-the-bars) stays at every width, and the title is cut for it:

| Control | What it does |
| --- | --- |
| **Back to board** | Returns to the Task's Project board. |
| **Read-only** | Looks without touching, as [described below](#keys-copy-and-paste-and-links). |
| **Stop** | Ends the Session you are watching, after the same confirmation as on a Card. It is there until the Session is known to be over. |
| **Capture idea** | Drops an Idea into the Inbox, with this Task's Project preselected once [it is known](phone.md#quick-capture). |
| **Sessions** | Lists the live Sessions, to jump to another one's Terminal. Closing it puts the cursor back in this one, except by a press elsewhere. |

The board's single-key shortcuts, such as `i`, are off in the Terminal: what you type goes to Claude Code. Closing capture or the Sessions list, or answering Stop's confirmation, puts the cursor back in the Terminal.

Each Task's Terminal has its own address, `/tasks/<task id>/terminal`, so a reload or bookmark opens it again, showing the Session's current screen. The browser's back button leaves the Terminal, as **Back to board** does. Leaving, or closing the tab, never ends the Session.

When Claude Code exits or the Session is stopped, the Terminal keeps the last screen and says **Session ended**. It then offers **Resume** under the same rules as a Card, Swap and **Stop it and continue** included (but also while the Task has an unfinished Run, when its [Card does not](board.md#card-controls)), and **Start fresh**, with its [Starter skills](sessions.md#starter-skills-at-start) and [model picker](sessions.md#choosing-a-model), after a Resume that fails to launch. There is no Resume for a Task that is in Done or has been deleted. The address of a Task with no live Session says so and offers Resume the same way. In either case the Terminal takes no more input, and Tab and Shift+Tab move past it; while it is connecting or reconnecting they stay with it. A Terminal left open on an ended Session picks up by itself a Session its Task gets elsewhere, as when it is started or resumed from a Card on another tab or device, and shows it with no reload. The last screen is kept only while the page stays open: cdeck saves no output of ended Sessions, and links on the kept screen may no longer open. It is the screen as the browser last drew it, so it has these limits:

- A Terminal that had fallen far behind when the Session ended, as over a slow connection, keeps what it had received by then. The final output may be missing, and tmux's `[exited]`, or part of it, may show on it.
- A Session whose final screen is completely blank keeps the last screen that wasn't.
- Links a program marked as such (OSC 8), whose text may differ from their address, can't be clicked on it. Plain addresses still can.

If the connection drops while the Session is live, as when cdeck restarts or a laptop sleeps, the Terminal shows **Reconnecting…** over the last screen and retries by itself, until it is back or learns that the Session has ended. When it can't connect, such as while tmux doesn't answer, it also says why, and keeps trying. Detaching with tmux's keys (`Ctrl+b d`) reconnects too.

No connection is left to hang: one that has not shown the Session in 5 s is dropped and another is made, with 10 s for the second in a row and 20 s from then on, so that a slow link still gets through. When you come back to the page, or the browser says the network is back, a Terminal that is reconnecting tries again at once.

A Session that ends never moves its viewers to another tmux session: cdeck turns tmux's `detach-on-destroy` option on for its own Sessions, whatever your tmux config says, and changes nothing for your other sessions. A Session launched by an earlier version of cdeck gets it when a Terminal first opens on it.

## Moved Sessions

If you [move Claude's pane](sessions.md#moving-claudes-pane) into another tmux session, the Terminal and the attach command go there and switch to its window and pane, with a command such as `tmux attach -t '$3:@5.%7'`. Switching also changes what other clients attached to that tmux session show.

A Terminal that is open as the pane moves, even to another window of a tmux session of yours, reconnects to where Claude now is, showing **Reconnecting…** for a moment. When Claude Code exits or the Session is stopped, a Terminal showing a tmux session of yours disconnects and says **Session ended**, though that tmux session lives on. Should Claude's pane have been the only one in that tmux session, which then closes, your `detach-on-destroy` setting may have tmux show another of your sessions there for a moment first; nothing you type reaches that one through cdeck.

While two Tasks' Claudes are in one tmux session, neither Task has a Terminal or an attach command: both say **Another Task's Agent is in the same tmux session. Move one of them out to use its Terminal or attach command.** A Terminal already open there disconnects, and passes on nothing you type from the moment the other Claude is there, so it can't reach the wrong one. It keeps retrying, and connects once one of them has moved out. **Stop** works as ever.

cdeck sets none of its tmux options on a tmux session it didn't create.

## Keys, copy and paste, and links

What you type goes to Claude Code, with these differences from a plain terminal:

| Key | What it does |
| --- | --- |
| Shift+Enter | Inserts a newline, with the keys the Agent takes for it: for Claude Code, Escape followed by Enter. cdeck's server tells the page which keys these are (`GET /api/agents`). |
| Ctrl+V | Pastes your browser's clipboard text. Multi-line text arrives as one paste, not submitted line by line. A clipboard with files and no text [sends the files](#images-and-files). |
| Ctrl+C | Copies the selected text, if any is selected in the browser, and otherwise interrupts. The selection stays until you click or type, so do that before a Ctrl+C that should interrupt. |

Dragging with the mouse selects in tmux (or in Claude Code, if it takes the mouse), which copies by itself. To select in the browser instead, hold Shift while dragging, or Option (⌥) on macOS, then copy with Ctrl+C, or Cmd+C on macOS. On macOS, paste with Cmd+V: browsers there don't paste on Ctrl+V. Nor do they copy on Ctrl+C: while text is selected it does nothing, so click to clear the selection before a Ctrl+C that should interrupt.

Keys your browser keeps for itself, such as Ctrl+W and Ctrl+T, don't reach Claude Code. Closing or reloading the tab while a Terminal is open asks you to confirm first, until its Session has ended; browsers only ask once you have clicked or typed in the page.

Text that Claude Code or tmux copies reaches your browser's clipboard (tmux sends it as an OSC 52 sequence, which needs its `set-clipboard` option to be `external`, the default, or `on`; cdeck leaves it as it is). The browser may refuse such a copy while the tab is not focused. Nothing can read your clipboard through a Terminal: such requests are ignored.

Clipboard features are not supported over plain HTTP on a non-localhost address, where browsers withhold clipboard access. Use `localhost` or [HTTPS through `tailscale serve`](setup.md#over-tailscale-with-https).

Links open in a new tab, leaving the Terminal open. For a link whose text may differ from its address, the Terminal shows the address and asks first.

A Terminal is interactive when it opens. Tick **Read-only** in its bar to look without touching, so that a stray keypress can't answer a permission prompt: the bar then says so, and cdeck passes nothing you type, paste, drop or click to the Session, files included. Dragging selects nothing in tmux there; Shift-drag (Option-drag on macOS) still selects in the browser, for copying. The mouse wheel still scrolls (leave tmux's copy mode by scrolling to the bottom), and the window still follows your screen's size. The wheel reaches tmux wherever it turns, so over tmux's status line it still switches the Session's window, for every viewer, if you have opened more than one. With touch input, a read-only Terminal does not open the on-screen keyboard. cdeck's server enforces read-only, one connection at a time, so changing the box reconnects, other viewers stay as they are, and a reload opens the Terminal interactive again. The box can't be changed while the Terminal isn't showing the Session live. It guards against slips, not against anyone who can reach cdeck.

The mouse wheel, or with touch input [a swipe](#swipe-to-scroll), scrolls back through the conversation with either Claude Code renderer. cdeck leaves your choice of renderer as it is: the fullscreen one scrolls by itself, and with the classic one tmux scrolls, in its copy mode, which you leave by scrolling to the bottom or pressing `q`. How far back that goes is tmux's `history-limit`.

The Terminal is dark and shows 24-bit colour: cdeck starts Claude Code with `COLORTERM=truecolor` and `CLAUDE_CODE_TMUX_TRUECOLOR=1`, without which it keeps to 256 colours under tmux. A native terminal without 24-bit colour gets the nearest colours tmux can give it. Sessions already running keep what they had.

Tables and code blocks wider than the Terminal are wrapped, and in a narrow one, as on a phone, Claude Code shows a table as a list. Its fullscreen renderer would otherwise cut them off with `…` and scroll them sideways with the mouse, which touch input can't do, so cdeck starts it with `CLAUDE_CODE_HORIZONTAL_SCROLL=0`. To have the sideways scrolling, set that variable to `1` in the environment Sessions inherit; cdeck then leaves it alone. A Session already running gets the wrapping once it is stopped and resumed.

A Terminal is a `tmux attach` of its own, so tmux's key bindings work in it. It is not confined to its Task: those keys and Claude Code's shell mode reach the rest of this machine.

## Images and files

You can send images and other files, such as a PDF, a log or a CSV, from the device your browser is on into the Session's prompt, on the Terminal page and in the [Focus view](focus-view.md#focus-view):

- Ctrl+V, or Cmd+V on macOS, with files on the clipboard and no text.
- Drag and drop onto the Terminal.
- The [key bar](#key-bar)'s **File**, which opens your device's file picker. Like the rest of the key bar, it is there with touch input only.
- The key bar's **Paste**, when the clipboard holds an image and no text. It takes text and images only.

A clipboard with both text and files pastes the text alone, and uploads nothing. Dropping a file never makes the browser open it, even when the file is refused.

cdeck uploads each file to the server and pastes its path there into the Session. It never presses Enter, so add your text and send the prompt yourself. **Uploading…** shows over the Terminal meanwhile. A Terminal that was scrolled back in tmux's copy mode returns to the prompt.

- A file of any type can be up to 30 MB, with no limit on their total. cdeck doesn't resize, convert or unpack them. Folders can't be sent.
- PNG, JPEG and WebP images, told apart by their content, are [images](#images): Claude Code shows each as `[Image #N]`. Everything else, GIF and HEIC included, is an [ordinary file](#other-files), whose path is pasted followed by a space.
- Several files pasted, dropped or chosen at once go in one after another, in order. One that is refused or fails doesn't stop the others.
- A [read-only](#keys-copy-and-paste-and-links) Terminal, or one not showing the Session live, uploads nothing and says why; **File** is disabled there, as **Paste** is. cdeck's server enforces the limit and read-only itself.
- **An image pasted while a permission prompt or question is open is lost**: it neither answers the prompt nor reaches the prompt box once that is dismissed. Answer first, then send it. Do the same with other files, though what becomes of their paths then has not been checked.

In both cases a file is named after the uploaded one, with whitespace and any character but ASCII letters, digits, `.`, `-` and `_` replaced by `-`, no leading dot, and a number if the name is taken. It is kept on the server, readable only by you, never in the Project's directory or a Worktree.

### Images

Images are kept in `$XDG_DATA_HOME/cdeck/images`, or else `~/.local/share/cdeck/images`, in a directory for each Session, with an extension that matches its type. An image is kept as long as its Session is live and deleted when that ends, or, if it ends while cdeck is not running, when cdeck next starts.

### Other files

Besides those sent to a Terminal, these are the files attached in the board's [**+** form](board.md#adding-a-task), a Task's [**Edit** form](board.md#the-task-panel) or a [Note's form](board.md#the-task-panel), which are of any type, images too. They need no Session.

Other files are kept in `$XDG_DATA_HOME/cdeck/files`, or else `~/.local/share/cdeck/files`, in a directory for each Task of each database, so a cdeck run with another database leaves them alone. The Agent reads them from disk when it needs them, so they belong to the Task and last across its Sessions and Resumes. They are removed:

- once the Task is in Done with no live Session, however it got there and however the Session ended, even while cdeck was not running;
- when the Task is removed: by Delete, Dismiss, or a Link to the Issue it holds.

Both happen at the next [clean-up](setup.md#configuration), a moment later by default. A Task moved back out of Done can Resume a conversation that names files now gone; send them again.

Moving or renaming the database file leaves the files saved until then in place, and cdeck no longer removes them. The files are outside the Agent's working directory, and cdeck grants a Session no access to them, so its Agent may ask your permission before it reads one. Answer the prompt in the Terminal. The [Agent steps](workflows/spec.md#the-tasks-files) of the Task's own Runs can read all of them without asking, and can't write them.

## Key bar

With touch input, as on a phone, a row of keys that a phone's keyboard lacks sits under the Terminal, on the Terminal page and in the [Focus view](focus-view.md#focus-view). It shows at any screen width when the browser's main pointer is a finger (the `pointer: coarse` media query), so not with a mouse, a touchscreen laptop's included. Swipe the row sideways to reach all of it. It can't be configured.

| Key | What it does |
| --- | --- |
| Esc | Sends Escape, as to interrupt Claude or dismiss a prompt. |
| Tab, Shift+Tab | Send those keys, as to complete input or switch Claude Code's mode. |
| ← ↑ ↓ → | Send the arrow keys. |
| Ctrl | Tap it, then type a letter on your keyboard, to send that combination, such as Ctrl+R. It stays lit while armed; tap it again to cancel. A key of the bar, or a typed character with no Ctrl combination, is sent plain and switches it off. There are no Ctrl+arrow combinations. |
| Ctrl+C | Interrupts, even with text selected. |
| Newline | Inserts a newline, as Shift+Enter does. Enter still sends your prompt. |
| Paste | Pastes your clipboard's text, or [its image](#images-and-files) if it has no text, as Ctrl+V does. The browser may ask your permission first. Where it withholds or refuses the clipboard, as over [plain HTTP](setup.md#over-tailscale-with-https) to another machine, a message says why. |
| File | Opens your device's photo or file picker, to [send files](#images-and-files). It needs no clipboard. |

Tapping a key leaves the on-screen keyboard as it was, open or closed. In browsers that support it, Chrome on Android among them, the keyboard shrinks the page, so that Claude Code's prompt and the key bar stay above it. The keys are disabled while the Terminal is **Read-only** or not showing the Session live; [**Select text**](#select-text), at the start of the bar, still works then.

## Select text

**Select text**, at the start of the [key bar](#key-bar) and so offered with touch input, shows what is on the Terminal's screen as ordinary text, filling the window. Press and hold to select part of it, and copy it with your phone's own handles, or tap **Copy all** to copy the whole of it. Where the browser withholds or refuses the clipboard, as over [plain HTTP](setup.md#over-tailscale-with-https) to another machine, **Copy all** says why, and the text stays there to copy by hand. **Close** returns you to the Terminal. Opening Select text puts the on-screen keyboard away; tap the Terminal to bring it back, unless it is **Read-only**.

It covers one screen: the text as it was when you tapped the button, which stays still while Claude Code writes on. There is no longer history to offer, so to copy earlier text, scroll to it first. It also works on a **Read-only** Terminal and, on the Terminal page, on the kept screen of an ended Session. In the [Focus view](focus-view.md#focus-view), a Session that ends takes its Terminal away, and Select text with it.

## Swipe to scroll

With touch input, swipe on the Terminal to scroll it, on the Terminal page and in the Focus view: swipe down to go back through the conversation, and up to come forward again. It turns the mouse wheel, a notch for each line of text your finger travels, so it scrolls [as the wheel does](#keys-copy-and-paste-and-links), with either Claude Code renderer and in a **Read-only** Terminal too. With the classic renderer, swipe up to the bottom to leave tmux's copy mode. Swiping needs the Session shown live. Scrolling stops when your finger does: a flick does not carry on. A tap focuses the Terminal for typing, as before, though on a **Read-only** one it opens no keyboard. A swipe leaves the on-screen keyboard open or closed, as it was. With it [closed](phone.md#while-the-on-screen-keyboard-is-open), a swipe that scrolls also takes the cursor off the Terminal, so with a hardware keyboard, tap the Terminal before typing again.

## Several viewers and your own tmux

The same Session can be open in several tabs, on several devices and in native terminals at once; opening one never disconnects another. They all show the same window, which takes the size of the most recently active viewer (tmux's default `window-size latest`), so a larger screen shows unused space around it and a smaller one only part of it until you type there.

cdeck turns tmux's `mouse` option on for the tmux sessions it creates for Sessions, and for no other, so not for [one you moved Claude into](#moved-sessions). Your tmux config, status bar, key bindings and server-wide options are left as they are. This also shows when you join a Session with `tmux attach`: the wheel scrolls it, clicks and drags go to tmux (or to Claude Code, if it takes the mouse), and selecting text in your terminal's own way usually needs Shift-drag. A Session launched by an earlier version of cdeck gets the option when a Terminal first opens on it.
