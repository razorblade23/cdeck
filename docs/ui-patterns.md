# UI patterns

How cdeck's interface works, for designing a feature that fits it: where things go, how phone and desktop differ, how it asks, answers and words things. How it looks (colours, type, spacing, components) is in [DESIGN.md](../DESIGN.md). Who it is for and the product's principles are in [PRODUCT.md](../PRODUCT.md), and its terms are in the [Glossary](../GLOSSARY.md).

The other pages here say exactly what each screen does. This one says what they have in common.

## Where things live

| Place | Answers | Put here |
| --- | --- | --- |
| [Desk](desk.md) `/` | What needs me, across all Projects? | Anything that waits on you, is running, or is to be reviewed |
| [Board](board.md) `/board` | What is next in this Project? | Planning: a Task's order, Column, Labels and start |
| Task panel | What is this Task? | All there is to read or change about one Task |
| [Run page](workflows/using.md#the-run-page) `/runs/<id>` | What did the Agent do, and what do I decide? | A Run's Steps, evidence, Gates, questions |
| [Focus view](focus-view.md) `/focus` and [Terminal](terminal.md) | Let me work with the Agent. | The live Session, with as little around it as possible |
| [Workflows](workflows/using.md#the-workflows-page) `/workflows` | What can run, and what is running? | Workflow files, Runs and the Queue |
| Inbox | What did I think of? | Ideas, kept apart from Tasks |
| Settings, Edit project | How should cdeck behave? | Choices made once, for all Projects or one, and rare actions on a whole Project, as [Renumber](board.md#renumber) |

Rules for choosing:

1. **If it waits on you, it goes on the Desk**, under Needs you, and opens in one press the place where you answer it. Never only a badge, a menu entry or a colour on a Card.
2. **If it is about one Task, it goes in the Task panel** first. It earns a place on the Card only if it helps you choose among Cards without opening them.
3. **A Card keeps to its title, the Priority set on it, its Run's line, one row of controls, a line for its Assessment and its Labels.** While the Run is unfinished, its line is in that row, in the place of **Start**. A new control there must matter often enough to push another into the panel.
4. **If you choose it once, it is a setting.** If you choose it each time, it is an option where you start the work, with the last or default choice already made.
5. **Extend a place before adding one.** A new page needs a question that no place in the table answers.

## Phone and desktop

The phone comes first: design the 390px layout, then give the wide one more room, not more features. Widths and breakpoints are in [DESIGN.md](../DESIGN.md#layout), and the details in [Phone](phone.md).

- **Everything that needs you can be done on the phone**, with one hand: what you press sits low or is pinned to the foot of the screen, and is at least 44px (2.75rem) tall.
- **Both layouts have the same features.** What changes is the form:

| | Phone layout | Wider |
| --- | --- | --- |
| Main navigation | Bottom tabs, an icon over a word, and **Menu** for the rest | One group in the header, an icon and a word each, the word alone [where room is short](../DESIGN.md#layout), and **More** for the rare ones. Notifications, Sessions and **More** are icons alone |
| The page open | Its tab is lit, or **Menu** and its row | Its button is lit, or **More** and its row |
| Task panel | Full screen | Over the Board's edge up to 900px, and above that in the Board's place |
| Run | Full screen: a compact header with **Details**, and, while it needs you, a tab for what waits and one for the Run | Beside the list it came from, with what waits pinned under the timeline |
| The editor's side panel | A sheet from the bottom | Down the right side |
| Columns | Now pinned, the others as tabs | All in view |
| The Blocked view | One indented column, read downwards | A map from left to right, with lines |
| Changing a Task's Column | **Move**, or hold to drag within a Column | **Move** in the Task panel, or drag |
| Bars over a Terminal | Icons | Icons with words, and icons alone where the title needs the room: see [DESIGN.md](../DESIGN.md#layout) |

- **Width and touch are separate questions.** Width decides the layout (`useNarrowScreen`, `usePanes`). Touch decides only what touch needs, at any width (`useTouchInput`): the key bar, Enter making a new line, the **Capture idea** button.
- **Nothing depends on hover.** A tooltip adds to what is shown, and by touch a held press shows it. Dragging needs another way to do the same, as **Move** in the Task panel is.
- **Back closes the top layer** in the phone layout. Anything that covers the page calls `useBackToClose`. In a wide window back is left alone, except where something takes the page's place, as an open Task does the Board's: it passes `fillsPage`, and back then closes what is open over it first, and then that. Such a page also closes on Escape (`useEscape`), keeps what it replaced mounted but `hidden`, and puts its scroll position and focus back.
- **Keyboard shortcuts are extras** for the desktop, never the only way. Single keys do nothing while you type, and no single key does something final. A key that acts on what a page shows goes through `useDeskKeys` or `useEscape`, which are silent while something is over the page. `useShortcut`, for `i` and `f`, doesn't look at that.

## Showing state

- **What a check found** is one line where the thing it checked is shown: what passed, or what failed, with the output folded until you open it, as "Verified:" and "Verify failed:" are on a [Run page](workflows/using.md#the-run-page).
- **One order for an item:** its title, then Project, state and details on one line. The state is in words, in its colour, and the same words everywhere: use the [Glossary](../GLOSSARY.md)'s.
- **Show the count next to the heading**, and nothing at zero.
- **What you didn't ask for stays quiet.** [Intake](board.md#intake-on-the-board) is a folded button or an unchosen tab with its count, never a Column.
- **Text you approve by a press is shown whole**, and one that changes under you turns the press off until you have read it.
- **Say what it waits for.** Queued alone is not enough: "waiting for a free place".
- **Say how long**, where it matters that it is stuck: "Needs input · 4 min".
- **Pages keep themselves up to date** over [live updates](board.md#live-updates). Don't add a Refresh button. New data must not move what you are about to press, or lose what you are typing.

### In the Workflow editor

- **A card shows what its kind is for.** Its other fields are folded under **More** on the card, so a long Step is not a long card. There a value shows by its shape (a list as tokens, a flat mapping as pairs), never as raw JSON unless it nests. Fields you can change are in the Step's panel, not on the card. A Guard shows as one line on its Step's card ("Carries on when `outcome` is `done`; otherwise: ..."), and its fields are a fold of the panel that offers **Add Guard** only in a version 2 file; the file's version is a field of the Workflow settings.
- **Connections are shown where you are looking.** The open Step's panel lists the Steps that read it, and each card at the other end of a connection says so (`step-connection`), by a word and a line as well as colour. The words come from the check, kept from the last valid text while you type.
- **A branch heading says what it tests.** A Condition's branch is a fold whose heading reads as a sentence ("`brief.outcome` is `done`", "Otherwise"), with, folded, its count of Steps in muted at the right. Its branches hang from its card by one rule. A Repeat step's body is such a branch too, headed as a sentence ("Repeat until `review.verdict` is `clean`, at most 2 times"); its card leaves `max` and `until` to the check's sentence and that heading, and its panel has Passes at most, Ends when and the values that end it. Add Step offers a Repeat only in a version 2 file, and inside a Repeat's body (a Condition's branch there included) only Agent, Model, Condition, Gate and Notify, with no Patterns; Move to… offers a body only to a Step that fits. An error in a body Step is marked on that Step. The top-level list ends in an **Add Step** button; inside a branch Add Step is a quiet button, so that a deep file is not a column of buttons.
- **Move to…** lists the places a Step can go, a warning on each that would break a reference, and does the move in the text. It is offered with Add Step, never as a drag.
- **A Draft is not a Workflow.** It has a **Draft** chip on its file's card (or a row of its own for a new file), and when opened a summary above the tree. Saving writes the file through the usual save, and only then discards that Draft: a newer Draft that arrived meanwhile is kept, and the editor says "Saved. A newer Draft arrived meanwhile; it is still waiting."
- **Discarding a Draft asks first**, by `window.confirm`, naming the file and what is lost ("The Draft is dropped and cannot be brought back"), and for a new file that no file is created. It discards only the Draft that was on screen: a newer one that arrived meanwhile is kept, and the card says so. **Open draft** asks first only where the Draft is stale, saying what the file now is: a changed file's Draft, that saving would replace the changes made since; a new file's, that a file of that name now exists and saving as new will be refused.
- **A kind is chosen from groups.** Add Step lists the kinds under group headings from the Workflow schema, each with what it does and when to use it. Nothing of that text is written in the editor.
- **New Workflow says what a Starting point needs.** Under each Starting point, "Needs: …" in `muted`; and once chosen, those the Projects don't yet meet are listed above the buttons, with "The file is created anyway; set these up afterwards." A need is never a reason to refuse.

### A Draft of a Project's lists

The words and rules of a Workflow Draft hold in Edit project too: the **Draft** chip, the summary, **Open draft**, which asks first where the Draft is stale, and **Discard**, which always does. Opening replaces only the three lists in the form. What would block the save is said in the summary, before you press Save.

### Empty, loading and failed

Every list and panel has all three:

- **Empty:** one muted sentence. "Nothing needs you." Where there is a next step, say it: "Nothing to triage. Tap Capture idea to capture an Idea." Keep the heading, so that the place stays known.
- **Loading:** a muted "Loading…" in place, with no skeletons and no full-page spinner. While data is refreshed, what was there stays. What stands in for something still loading can't be typed in. A wait of seconds on GitHub or git says instead what it waits for, with the [loading ring](../DESIGN.md#loading-ring) after it: "Looking at the branch and asking GitHub…". Work that goes on after you have left, as a Take on does, says so on its Card with the same ring ("Taking on…"), and there why it failed.
- **Failed:** what went wrong, in the danger colour with `role="alert"`, beside what failed. The rest of the page goes on working.

## Acting

- **The result shows where you pressed.** cdeck has no toasts: a change shows in the thing changed, and a refusal under the control that was refused, with the reason and what to do about it. In a form that edits a list, a refusal about one item (the API's `field` and `place`) shows under that item and scrolls into view; one about the whole list shows at Save: in the save bar, where the page has one.
- **A page says whether a change counts yet.** It either saves each change as you make it and says **Saved** beside that control, or has one **Save**, in a bar that stays in view and says **Unsaved changes**, then **Saved**. Never both for one control. Settings does the first, Edit project and the Workflow editor the second. In detail:
  - Saving at once: one line under the heading says so. Only the control changed last says **Saved**, until you change something else or leave; there is no timer. Nothing moves for it, and a failed change says only why. A field that is saved as you leave it says **Unsaved changes** while it holds something else than what is saved, a refused value too.
  - With a **Save**: the page stays open after it, and keeps the focus on **Save**, which is `aria-disabled` while there is nothing to save. A refusal or a notice about the whole page stands in the bar, above the button. Only what was changed is sent, so that a page that stays open never puts an old value back.
  - A form inside a page that saves at once, as a Backend's, has a **Save** of its own, says **Unsaved changes** beside its buttons, and asks before you leave the page. Once it has closed, its row says **Saved**.
  - A form that makes something new, as New project, has a plain button at its end.
- **Work that goes on after its panel has closed** shows on the item's Card, as a Take on does. The accepted press closes the panel and marks the Card from its own answer, not from the next reading, and puts the focus on that Card. A status line with the [loading ring](../DESIGN.md#loading-ring) says what is going on, and why it failed stays there, whole, in the danger colour. Nothing else opens by itself. Should the Card leave while it has the focus, the focus goes to one near it, never to the page's body.
- **While it works**, the button is disabled and says so: **Publish** becomes **Publishing…**. Where it waits seconds on GitHub, a muted status line with the [loading ring](../DESIGN.md#loading-ring) above the buttons also says what it is doing, and after 10 seconds how long it has taken (" · 14 s"). It goes as soon as the answer comes.
- **Work that takes long and needs nothing more of you** is started by the press, which closes the dialog and answers at once, as **Merge** does. The button that opened it says **Merging…** and stays focusable (`aria-disabled`), and the line with the loading ring stands under it, then the result or the reason in its place. The server holds how it goes, so a reload and another device show it too. Use the ring, not a progress bar, where the length isn't known.
- **Whether an action is offered is the backend's to say** (`can_steer`, `can_accept`, `retry`); the page only formats it.
- **A control that can't be used now** is disabled and says why, in its tooltip or beside it. One that could never apply here isn't shown.
- **A control opens in place** (a form under the row, a fold, the panel) before it opens a dialog. On a Card, what is rarely chosen is in its **⋯** menu, over the Cards below (`CardMenu`).
- **An Agent or a model is chosen with one picker** everywhere a start is offered (`ChoicePicker`): a field that says its label and current choice, and unfolds its list under itself. Arrows, Home, End and a letter move in it, Enter and Space choose, and Escape closes the list alone. Forms of settings keep `select`.
- **Only you decide.** Approving a Run, answering a Gate, opening a Pull request and merging one are always a press of yours, with the text you approve in view, or a Merge step you allowed on a Project (ADR-0042). Where it can't be taken back, say so before: "Your Answer is final."

### Asking first

| When | Use |
| --- | --- |
| It can be undone, or costs nothing | Nothing. Just do it. |
| It loses work or can't be undone, and the answer is yes or no | `window.confirm`, naming the thing and what is lost: "Delete "…"? Its Session will be stopped, which ends Claude. This cannot be undone." |
| There are more than two answers, or something to fill in or read first | A dialog (`useDialogProps`, `useBackToClose`) |

In a dialog:

- The heading is the question: "Now is full. Swap one out?"
- Each button says what it does, in a verb: **Stop**, **Keep it running**. Never Yes or OK.
- The action comes first and **Cancel** last. Cancel, and Android's back, change nothing.
- Where pressing Enter by mistake would lose work, **Cancel** has the focus. Otherwise the likely answer has it.
- It fits the window and scrolls what doesn't fit, in both layouts. `useDialogProps` sees to that, so a dialog sets no height of its own. Where the text can be long, as what a Workflow save widens, the text scrolls and the buttons stay at the dialog's foot (`SaveQuestionDialog`).
- One dialog at a time. If the answer leads to another question, ask both in one.
- An act refused with `queued_runs`, as it would start or Cancel Queued Runs, asks in the one Runs dialog (`RunsDialog`, through `useRunsConfirmation` and `askingAboutRuns`, or for a move to Done or a Session that Swaps, after the other questions, through `useSessionOpening`), whichever act it is: the act with what it does to the Runs, then **Keep the blocker**. Don't make another.

### What you type

- What you typed is never lost: not by a live update, a resize, a refused save or a Run that moved on. If it can't be sent, it stays on screen to copy.
- Edit project stays on its Project when that is archived elsewhere, says so, and can still be saved. It stays archived.
- Files chosen in a form count as what you typed. They upload after the form is saved, never as they are chosen, and one that fails stays listed with its reason, to try again. A form that takes files uses `useTaskFiles` and [the file list](../DESIGN.md#file-list).
- Leaving with unsaved changes, or with files still on their way, asks first (`leaveGuard.ts`). A change of address that keeps the form on screen doesn't ask, as between Desk and Board on first run. What takes the page's content off the screen without a change of address asks `mayLeave` itself. A form's own **Cancel** drops the changes without asking, as in Edit project and New project; its back arrow asks. A form nobody changed, or just saved, never asks.
- Enter sends from a one-line field. In a longer text it makes a new line, and a button sends; a Run's note or reply also goes with Ctrl+Enter or Cmd+Enter. Only [quick capture](phone.md#quick-capture) differs, and its box says so.

## Words

Plain, short and literal, as in these docs.

- **Glossary terms are capitalised** (a Task, a Run, a Gate) and used exactly. One thing has one name. A new term goes in the Glossary before it goes in the interface.
- **Buttons are verbs** in sentence case: **Add a Note**, **Open terminal**. **cdeck** is always lowercase.
- **Speak to "you"**, and name who acts: you, an Agent, or cdeck.
- **An error says what happened and then what to do.** No apology, no code, no "something went wrong".
- **No exclamation marks, emoji or praise.**

## Accessibility

WCAG 2.2 AA.

- Use real elements: `button`, `a`, `label`, `details`, `select`. A row you press is a `button`.
- An icon alone has a name (`IconButton` requires one), and an icon beside words is hidden from assistive technology.
- Mark what is current with `aria-current`, a toggle with `aria-pressed`, a tab with `aria-selected`, and style it from that attribute, so that the two can't differ. In the main navigation exactly one place is current: a menu's button has `aria-current="true"` and says which page is open, and its row has `page`. `navPlace.ts` decides which.
- Use `role="alert"` for a failure and `role="status"` for other news.
- Colour is never the only sign of a state, and motion never the only sign of activity.

## Checklist for a feature

Answer these in the Issue or spec, before building:

1. Which question does it answer, and so which place does it belong to?
2. Can it wait on you? Then how does it show on the Desk, and does it [notify](notifications.md#what-notifies)?
3. What does it look like at 390px, and what is pressed with a thumb?
4. Which state colour applies, if any, and in which words?
5. What does it show when empty, loading, failed, refused, and with a very long title?
6. What can't be undone, and where is that said?
7. Which existing parts is it built from? If it needs a new one, why?
8. Are all its words in the Glossary?

Before it is done, look at it at 390, 768 and 1400px, by keyboard, and with reduced motion. If it changes a rule here or in DESIGN.md, change the document in the same Pull request.

## Known gaps

Where the app doesn't follow its own rules, as measured on 2026-12-17. New work follows the rule, not the gap. Remove a line when it is fixed.

**On the phone, at 390px:**

- **Labels** and **Archive project** on the Board are 27px tall.
- The icons in the bars over a Terminal are 40px tall, and a Card's icons are 34px wide, both on purpose, to save room. So is a Card's Run line, 36px tall at its own 0.8125rem size: it is a line of the Card, not a field.

**Contrast:**

- The border of a field is 1.4 to 1.8:1 against what it lies on, under the 3:1 asked of the edge of a control.

**Behaviour:**

- Dialogs don't close on Escape, apart from quick capture, the Merge dialog and the question a refused Workflow save asks, the focus can leave them for the page behind, and it isn't given back to what opened them when they close, again apart from the last two, which keep Tab inside them (`keepFocusIn`) and return the focus to their button. Where that button of the Merge dialog is gone or disabled, as after a merge made elsewhere, the focus goes to the line that says how the merge goes or what it came to. That line is there only while a merge is working or has something to say; without it, the focus is dropped.
- Some places say "Reading…" for loading.

**Consistency:**

- The Inbox and Archived projects don't use the form page parts.
- Older parts, the dialogs of the Task panel most of all, are styled inline in the components, with gaps of 6 and 8px.
- Buttons with no size of their own show the browser's 13.3px.
- Near-duplicate sizes (0.8, 0.85 and 0.9375rem) and radii (6 and 7px, and a Run pane's 0.5rem where a panel has 14px) could join the scale.
