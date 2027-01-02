# Focus view

The Focus view hides the board and shows only the **current Task**, the top one in Now. Enter it with **Focus view** in the header, beside the pages (in its **Menu** in the [phone layout](phone.md#phone-layout)), or by pressing `f` on the board while not typing in an input. **Back to board** leaves it, as does the browser's back button. It has its own address, `/focus`, so a reload or bookmark opens it again; cdeck's own address opens on the [Desk](desk.md).

With more than one Task in Now, its bar has a button for each, which switches to that Task, the titles cut short before the figures beside them are (up to 1000 px wide the bar's other buttons are icons); in the [phone layout](phone.md#the-focus-view-and-the-terminal-page) one button, **Switch Task**, switches to the next one, after the last back to the first. The switch is not kept: opening or reloading the Focus view shows the top of Now.

It shows the Task's number (`T-42`, see [Task numbers](board.md#task-numbers)), title and Project, and its Handoff note with the note's age, which you can edit, clear or write there. What you have typed there stays with its Task while another is shown, until you leave the Focus view. **Show details** reveals the Task's body, a link to its Issue and its [timeline of Notes and Comments](comments.md#comments).

- With a live Session, its [Session state](sessions.md#session-state) and its [Terminal](terminal.md#terminal) are on the same screen, with **Stop** and **Read-only**. Keys, the [key bar](terminal.md#key-bar), [Select text](terminal.md#select-text), copy and paste and reconnecting work as in the Terminal, and no shortcut takes input from it: every key you type in it, `f` and `i` included, goes to Claude Code. Closing or reloading the tab meanwhile asks you to confirm.
- Without one, there is **Start**, or **Resume** and **Start fresh**, in the Terminal's place, under the same rules as on a Card (but also while the Task has an unfinished Run, when its [Card has none](board.md#card-controls)), [Starter skills](sessions.md#starter-skills-at-start), the [model picker](sessions.md#choosing-a-model) and **Stop it and continue** included.

Start, Resume and Stop keep you in the Focus view. A Session that ends, however it ends, gives way to the Handoff note; unlike on the Terminal page, its last screen is not kept. The Terminal connects when it is shown and disconnects when you leave or switch Task, which never ends the Session; on coming back, tmux redraws its screen. The page follows [changes](board.md#live-updates) made elsewhere without reloading.

**Done** moves the current Task to Done. For one with a live Session it first asks, as the board does, whether to **Stop** the Session, **Keep it running** or **Cancel**. A Parent Task with open Child Tasks asks, as on the board, whether to finish them as `wontfix` or leave it open. Once the current Task leaves Now, by this button or by a change made elsewhere, the view moves to the other Now Task. With Now empty, it offers the top Next Task of the Project whose board you last viewed (the first Project if you have viewed none, or that one is archived), and **Pull into Now** makes it the current Task. With nothing in that Project's Next, the page says so and offers the way back to the board. Other moves are made on the board.

Its bar also [offers Continue fresh](sessions.md#the-offer-in-the-bars) for the current Task's Session.

**Capture idea** in its bar drops an Idea into the Inbox without leaving, with the current Task's Project preselected. So does `i` while neither the Terminal nor an input has the cursor. There is no shortcut for it from inside the Terminal. It [opens at once](phone.md#quick-capture), and the Project is chosen once it is known.

**Sessions** in its bar opens the same [list](sessions.md#sessions) as elsewhere, and shows no count on the button. Pressing another Task in Now there switches to it, staying in the Focus view; on any Task outside Now it opens that Task's [Terminal](terminal.md#terminal) page.

The cursor goes to the Terminal as you enter, switch Task, **Start** or **Resume**, and closing capture, the Sessions list (other than by a press elsewhere) or the question **Done** asks puts it back there. A Terminal that appears because of a change made elsewhere leaves the keyboard alone, as does any Terminal while you are typing in a field.
