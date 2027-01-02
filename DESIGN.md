---
name: cdeck
description: A personal kanban board with a coding Agent behind each Task, dark and quiet until something needs you.
colors:
  bg: "#0e1020"
  field-bg: "#0b0d1a"
  panel-bg: "#161930"
  popover-bg: "#191c34"
  raised-bg: "#1f2340"
  button-bg: "#232743"
  line: "#2c3055"
  raised-border: "#30355c"
  button-border: "#373c63"
  raised-hover-border: "#555c94"
  text: "#e8e9f6"
  muted: "#a7a9c4"
  link: "#8fb8ff"
  accent: "#8b5cf6"
  primary-bg: "#8452f0"
  label-text: "#cdbbff"
  primary-text: "#ffffff"
  danger: "#fb7185"
  warning: "#fbbf24"
  state-needs-input: "#fbbf24"
  state-needs-input-text: "#1a1000"
  state-working: "#60a5fa"
  state-ready: "#34d399"
typography:
  headline:
    fontFamily: "system-ui, 'Segoe UI', Roboto, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 700
    lineHeight: 1.2
  title:
    fontFamily: "system-ui, 'Segoe UI', Roboto, sans-serif"
    fontSize: "1.05rem"
    fontWeight: 600
    lineHeight: 1.3
  item:
    fontFamily: "system-ui, 'Segoe UI', Roboto, sans-serif"
    fontSize: "0.95rem"
    fontWeight: 600
    lineHeight: 1.3
  body:
    fontFamily: "system-ui, 'Segoe UI', Roboto, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.5
  secondary:
    fontFamily: "system-ui, 'Segoe UI', Roboto, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.45
  meta:
    fontFamily: "system-ui, 'Segoe UI', Roboto, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 400
    lineHeight: 1.4
  chip:
    fontFamily: "system-ui, 'Segoe UI', Roboto, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 600
    lineHeight: "1.35rem"
  code:
    fontFamily: "ui-monospace, 'SFMono-Regular', 'Cascadia Code', Menlo, Consolas, monospace"
    fontSize: "0.875em"
rounded:
  control: "8px"
  raised: "10px"
  panel: "14px"
  pill: "999px"
spacing:
  xs: "0.25rem"
  sm: "0.5rem"
  md: "0.75rem"
  lg: "1rem"
  section: "1.75rem"
  page: "2rem"
components:
  button:
    backgroundColor: "{colors.button-bg}"
    textColor: "{colors.text}"
    rounded: "{rounded.control}"
    padding: "0.3rem 0.65rem"
  button-primary:
    backgroundColor: "{colors.primary-bg}"
    textColor: "{colors.primary-text}"
    rounded: "{rounded.control}"
    padding: "0.3rem 0.65rem"
  button-danger:
    textColor: "{colors.danger}"
    rounded: "{rounded.control}"
    padding: "0.3rem 0.65rem"
  icon-button:
    textColor: "{colors.muted}"
    rounded: "{rounded.control}"
    height: "1.875rem"
    padding: "0 0.4rem"
  field:
    backgroundColor: "{colors.field-bg}"
    textColor: "{colors.text}"
    rounded: "{rounded.control}"
    padding: "0.35rem 0.6rem"
  panel:
    backgroundColor: "{colors.panel-bg}"
    rounded: "{rounded.panel}"
    padding: "1.125rem 1.25rem 1.25rem"
  card:
    backgroundColor: "{colors.raised-bg}"
    rounded: "{rounded.raised}"
    padding: "0.5rem"
  desk-row:
    backgroundColor: "{colors.raised-bg}"
    rounded: "{rounded.raised}"
    padding: "0.55rem 0.75rem"
  count:
    backgroundColor: "{colors.raised-bg}"
    textColor: "{colors.muted}"
    typography: "{typography.chip}"
    rounded: "{rounded.pill}"
    padding: "0 0.45rem"
  session-needs-input:
    backgroundColor: "{colors.state-needs-input}"
    textColor: "{colors.state-needs-input-text}"
    rounded: "{rounded.control}"
    padding: "0.1em 0.5em"
---

# Design System: cdeck

How cdeck looks. [`docs/ui-patterns.md`](docs/ui-patterns.md) says how it behaves: where a feature belongs, phone and desktop, dialogs, wording, and the known gaps between these rules and the app today.

The tokens above are named after the CSS custom properties in `frontend/src/index.css` (`bg` is `--bg`), which is the source: change a value there first, then here. `primary-bg` is the exception in kind: `--primary-bg` is a gradient, and the token holds its first end.

## Overview

**Creative North Star: "The Night Watch"**

One person keeps watch over several Projects from a dark, quiet room. Nearly everything is violet-black and still. When an Agent stops and waits, its light comes on in amber, and it is the first thing you see. The design succeeds when a glance at a phone answers one question: does anything need me?

So colour is a signal, not decoration. A state has one colour wherever it shows, and surfaces are told apart by small steps of tone rather than by hue. Density is welcome, since you watch many things at once, but each item keeps the same order: what it is, then its state, then the details. The theme is called Midnight Violet in the code, and it is dark only.

**Key Characteristics:**

- Dark only, on violet-tinted neutrals, with one soft violet glow at the top of the page.
- Amber means it waits on you. Nothing else looks as urgent.
- Surfaces step up in tone: page, panel, raised item.
- The system's own font, compact sizes, weight instead of size for hierarchy.
- Motion is small and rare, and says something is going on.

## Colors

A violet-black ground, one violet accent, and four state colours that are never used for anything else.

### Primary

- **Signal Violet** (`accent`): what you can act on or have selected: the primary button, the focus ring, the selected item, a hovered control's edge. The primary button is a gradient (`linear-gradient(135deg, #8452f0, #5b5eea)`), a little darker than the accent so that white text reads on it at 4.5:1 or more.
- **Pale Violet** (`label-text`): text on a violet tint, as in Labels, Step types, the Needs you count and panel icons. Its ground is the accent at 20% (`--label-bg`).

### State

- **Lamp Amber** (`warning`, `state-needs-input`): it waits on you, or is past a limit you set. At a Gate, Has questions, Needs input, over the WIP target, a read-only Terminal, unsaved changes.
- **Alarm Rose** (`danger`): it failed, is Blocked, or the action removes or stops something.
- **Working Blue** (`state-working`): an Agent is at work. Running, At a Join, Working.
- **Ready Green** (`state-ready`): it finished well. Ready, Completed, Succeeded, usable.

Queued has no colour: it is muted, as nothing is happening and nothing is wrong. The one exception is a Track's chip, which is blue, without motion, for a Queued Run too: grey there means that no Run is under way.

### Neutral

- **Midnight** (`bg`): the page, under the glow `radial-gradient(90rem 40rem at 20% -10%, #2a1f5c 0%, var(--bg) 60%)`.
- **Well** (`field-bg`): darker than everything, for what is typed into or read as output: fields, code, logs.
- **Panel** (`panel-bg`), **Popover** (`popover-bg`), **Raised** (`raised-bg`), **Button** (`button-bg`): each a step lighter. See Elevation & Depth.
- **Line** (`line`), **Raised Edge** (`raised-border`), **Control Edge** (`button-border`): borders of panels and dividers, of raised items, and of controls.
- **Moonlight** (`text`) and **Haze** (`muted`): main and secondary text. Both pass AA on every surface above (`muted` is 5.8:1 at worst, on a selected item).

### Project colours

Each Project has a colour (`--project-colour`), one of six presets or your own: Cyan `#67e8f9`, Copper `#c2855a`, Lavender `#c4b5fd`, Lime `#bef264`, Fuchsia `#e879f9`, Sand `#f5d9b0`. It marks whose an item is: a 4px stripe on a Card, a dot before the Project's name, the border of the Project switcher, and a tint (12%) behind the header of the Task panel, which fades into the panel. Text is never set in it there: you can pick any colour. `frontend/src/projects/colour.ts` holds the presets and warns when a colour is hard to read or close to a state's.

### Named Rules

**The One Meaning Rule.** A state colour means its state everywhere and nothing else. Green only ever means it finished well. If a new thing needs a colour and is none of the four states, it gets none.

**The Colour Is Never Alone Rule.** A state is always written in words beside its colour, or, where only an icon fits, named in its tooltip and to assistive technology.

**The Mixed Tint Rule.** A tint is mixed from its token with `color-mix()`, never a new hex: about 10% for a notice's ground, 20% for a Label, 22% for a selection, 45% for the edge of an item that needs you.

## Typography

**Body Font:** `system-ui` (with `'Segoe UI', Roboto, sans-serif`)
**Mono Font:** `ui-monospace` (with the system's monospace fonts)

**Character:** The device's own font at every size. It loads at once over a tailnet and reads as part of the phone it is installed on.

### Hierarchy

- **Headline** (700, 1.75rem, 1.2): a page's one `h1`, as Desk or a Project's name. 1.5rem on a form page in the phone layout.
- **Title** (600, 1.05rem, 1.3): a section or panel heading. A Column's is 1rem, and so are a Task panel's, at 700; the rows that fold in it are quieter, at 600 and 0.9375rem. The Task's title over them is 1.375rem, 700.
- **Item** (600, 0.95rem, 1.3): the Task's title on a Card, a Desk item or a Run. 1rem in the phone layout, but on a Card, where it stays 0.95rem.
- **Body** (400, 1rem, 1.5): rendered markdown and running text, at most 65ch in a panel's description.
- **Secondary** (400, 0.875rem, 1.45): descriptions, notices, empty states. Often muted.
- **Meta** (400, 0.8125rem, 1.4): the line under an item's title, hints, ages. 0.875rem on the Desk in the phone layout. The state in it is 600.
- **Chip** (600, 0.75rem, 1.35rem): counts, Step types and statuses, in a pill. The smallest text; only the "optional" tag on a form field is smaller.
- **Code** (0.875em, mono): paths, addresses, model names, commands, YAML.

### Named Rules

**The Weight First Rule.** Set one thing above another by weight (600 against 400) and by `text` against `muted` before reaching for a larger size.

**The Steady Figures Rule.** Counts, ages, percentages and Task numbers use `font-variant-numeric: tabular-nums`, so that they don't jump as they change.

**The Sixteen Pixel Rule.** In the phone layout, text is typed into fields of at least 1rem. Below that the phone zooms in on the field.

## Layout

Width alone decides the layout, never the device or its input. The breakpoints live in `frontend/src/panes.ts`:

| Width | Layout |
| --- | --- |
| up to 600px | **Phone layout**: one pane, bottom tabs, the Task panel full screen. |
| 601 to 900px | Two panes. The Task panel (22rem) lies over the board's right edge. |
| 901 to 1199px | Two panes. An open Task takes the Board's place, in one column. |
| 1200px and up | Three panes on the Desk: Desk, Run, Evidence. An open Task has two columns: what it says, and what you do with it on the right. |

The bars over a Terminal have their own. On the Terminal page the title says whose Session it is, so it is cut last: first the buttons lose their words, then the plan limits go, then the model. Only the offer of Continue fresh (the [Context offer](#context-offer-signature)) stays when there is no more to give up, and the title is cut for it. The Focus view's bar has a title for each Task in Now, and cuts those before the figures.

| Bar | Buttons as icons | No plan limits | No model |
| --- | --- | --- | --- |
| The Terminal page's | up to 1600px, with the limits of the Session's own Agent only | up to 1200px | up to 800px, where the Session state is short too |
| The Focus view's | up to 1000px | never | never |

The wide layout's header takes one row from 768px and at most two from 601px, with a Desk count of three digits and a Project's name of any length. It gives up more with touch input, where it has **Capture idea** too (`headerRoom`):

| The header | Less space, words at 0.8125rem | No icons beside words, page padding 0.75rem | No wordmark |
| --- | --- | --- | --- |
| With a mouse | up to 1060px | up to 940px | never |
| With touch input | up to 1199px | up to 1060px | up to 880px |

- **Page padding:** 2rem, and 0.75rem in the phone layout.
- **Rhythm:** 0.5rem between items of a list and between controls, 0.75rem to 1rem between the parts of a panel and between panels, 1.75rem between sections. Inside a group, 0.2rem to 0.375rem.
- **Widths:** a form page is at most 42rem (Settings 52rem), a Run's page 48rem, a side panel 26rem. A Task in the Board's place is at most 52rem in one column; in two, 48rem and 22rem with 2rem between them, so 75rem in all, aligned left. Its running text is at most 34rem, about 70 characters, while code, tables and diagrams use the whole column. The Board and the Desk use the whole width.
- **Grids** fit their columns themselves: `repeat(auto-fit, minmax(min(100%, 20rem), 1fr))`. Prefer this to another breakpoint.
- **Scrolling:** a page scrolls down only. Wide content (code, tables, diagrams) scrolls inside itself. A scrolling pane sets `overscroll-behavior: contain`.
- **Long words:** titles, names and paths come from you and from Agents, so let them wrap (`overflow-wrap: anywhere`, `min-width: 0` on grid and flex children) or cut them to one line with an ellipsis. They never widen the page.

## Elevation & Depth

Depth is tone first. Each surface is a step lighter than the one it lies on and has a 1px border; shadows are faint on items and deep only on what floats over the page.

| Level | Ground | Border | Shadow | Used for |
| --- | --- | --- | --- | --- |
| Well | `field-bg` | `button-border` | none | Fields, code, logs |
| Page | `bg` and its glow | none | none | Every page |
| Panel | `panel-bg` | `line` | none | Columns, panels, panes, the Task panel |
| Raised | `raised-bg` | `raised-border` | `0 2px 8px #0005` | Cards, Desk items, rows, Runs |
| Popover | `popover-bg` | `button-border` | `0 16px 48px #000a` | Menus, dialogs, quick capture |

A tooltip is a popover with a smaller shadow (`0 4px 14px #0008`). What lies over what is fixed in `frontend/src/layers.ts`: add a layer there, never a `z-index` by guess.

### Named Rules

**The One Step Rule.** Put a surface on the next one down: a raised item on a panel or the page, never a raised item on a raised item. Inside a raised box, go back to the panel's tone.

**The Edge Speaks Rule.** To mark an item, colour its border, not its ground: `raised-hover-border` hovered, `accent` open or selected (with the 22% tint), amber or rose at 45% when it needs you.

## Shapes

Corners follow the surface: 8px on controls (`--control-radius`), 10px on raised items, 14px on panels, popovers and dialogs (`--panel-radius`), and a full pill for Labels, counts, chips and switches. What sits inside is never rounder than what holds it. Borders are 1px; a 2px line is used for a Run's timeline and the top of a dock, and 4px only for a Project's stripe.

Icons are drawn in `frontend/src/icons.tsx` as one set: a 24-unit grid, one 2-unit stroke with round ends, in the colour of the text beside them, 1.0625rem (1.25rem in the phone layout). Draw a new one there to the same rules; don't add an icon library or use emoji.

## Components

Solid and quiet: controls sit still until used, and answer at once. Base styles are in `:where()`, so a class always wins over them.

### Buttons

- **Default:** `button-bg` with a `button-border` edge. Hovered, the edge turns violet and the ground takes a 12% tint.
- **Primary** (`data-variant="primary"`): the violet gradient, white 600 text. One in a view or group: the thing you most likely came to do.
- **Danger** (`data-variant="danger"`): rose text and edge on no ground, so that it doesn't compete with the primary. Hovered, an 18% rose tint.
- **Toggle** (`aria-pressed`): pressed, a 35% violet tint and a violet edge.
- **Focus:** a 2px violet ring, 2px outside. A field on a form page has a soft 3px ring instead.
- **Disabled:** 50% opacity. An icon button stays focusable (`aria-disabled`), so that its tooltip can say why. The focus ring is never dimmed: an `aria-disabled` button showing it keeps full opacity, and its words, icon, ground and border are dimmed by colour instead. A new ground or edge for a button needs its dimmed form there too.
- **Pressed:** in the header, the bottom tabs, the bars, form pages and the empty Focus view, a button shrinks to 97%.

### Icon buttons

`IconButton` shows an icon alone, muted and with no edge until hovered. It names itself in a tooltip on hover (after 400ms), on keyboard focus, or when held by touch (450ms), and a held press does nothing else. With `pressShowsTip`, for an icon that only tells something, as the lock of a Blocked Card, a click or a short tap shows the tooltip too, and by touch it stays until a press elsewhere or a scroll. A dot in its corner says a choice other than the default stands. Open (`expanded`), it has the tint and a violet edge, without a glow; with `current` it wears [the light](#navigation), as **More** does while a page in it is open. With `opensBelow` its tooltip keeps out of the way of what it opened. In the wide header it is 2.125rem, as tall as the buttons beside it. `outline` gives it a default button's ground and edge, as a Card's **Run** has, so that Start or Resume stays the one filled button. `chip-button` is the same control with a short text, as the Track has: its text and edge, never its ground, wear the colour of a state (`data-tone`), which isn't dimmed while the chip can't be pressed, and a dashed edge means untriaged. Under the pointer only its ground changes. A long name is cut, whole in the tooltip, and in a narrow Card the chip gives way before a control wraps.

A Card's menu (`CardMenu`, `card-menu`) is a popover over the Cards below, as tall as the room there is, which scrolls inside. Its rows are flat with the violet tint on hover, 2.25rem tall, 2.75rem in the phone layout. The one of **⋯** is 21rem wide, in parts headed at Meta size in 600 and `muted`, with a 1px `line` between them.

The picker of an Agent or a model (`ChoicePicker`, `choice-picker`) is a default button as wide as its place, with its label in `muted`, the current choice in `text` and a chevron that turns over. Its list unfolds under it on `field-bg` with a 1px `line`, at most 16rem tall; beside Start or Start fresh the picker is up to 20rem wide, and the button has the same least height. In a Card's menu only the menu scrolls. Rows are as tall as a menu's, and the current one has the 22% tint and a tick.

### Chips

- **Label:** pale violet on a 20% violet tint, no border.
- **Count:** muted on the raised ground. Violet where it counts what needs you; amber when Now is over its target.
- **Status:** coloured text and a 45% edge, no ground, as Usable on a Workflow.
- **State markers** (Blocked, Claimed, `3/8 done`) are not pills, so that they aren't taken for Labels. Counts of Child Tasks' Runs by state (`2 Running · 3 Completed`) are words in their states' colours, dotted apart, each count and its state kept on one line. On a Card, Blocked is the lock alone in a square (1.5rem; 1.75rem in the phone layout, in a 2.75rem area to press), with the same rose icon, 60% edge and 14% tint. Its tooltip names the blockers. In a row of a Child Task it is a small rose lock with no square, before the text at the row's end, named Blocked.

### Cards and items

- **Card:** a raised item with the Project's 4px stripe on the left. Title, then the state markers, the Priority set on the Task itself (`card-priority`, "High priority", in Meta, 600, `muted`: it is no state, so it has no colour), the Run's line, one row of icons and Labels, with 0.375rem between them. While the Run is unfinished, its line is in the row of icons instead. A Blocked Card has a lock in its top right corner, level with the first line, which wraps before it. Its border turns violet while its panel is open.
- **Card's Run line** (`run-card-line`): one quiet row, a button that opens the Run. It stands under the title; while the Run is unfinished, no Session is live and the Task isn't in Done, it is first in the row of icons, in the place of Start or Resume, and takes the room the others leave; where that would be under 10rem, they wrap to the next line. It has no ground and no edge until hovered (the 10% accent tint), its icon in line with the title's text. A small state icon, the state in words in 600, then the Step and why it waits in `muted`, parted by dots, in Meta with tabular figures, and a muted chevron at the right end. Running and At a Join are `state-working` blue (icon and word); Queued is muted. Only a Run that needs you is tinted, by the Mixed Tint Rule, its text in `text`: At a Gate and Has questions amber, Failed rose. Last Run and the lines to related Runs have no icon and are muted throughout. Long text wraps, never cut. In the phone layout it stays at Meta and is 2.25rem tall to press, a room-saving exception to 2.75rem.
- **Kind choice** (`kind-choice`, in `kind-choices` under a group heading in Meta, 600, `muted`): one full-width button of Add Step per kind, left-aligned: the name in 600, what it does, then when to use it in `muted`, all in Secondary. The groups (Work, Decide, Record, Child Tasks, Ship) and their order come from the Workflow schema, and a group with no kind to add is left out. At least 2.75rem tall; the same in the panel and in the phone sheet.
- **Step card** (`step-card`, in the Workflow editor's tree): a raised item that is one button, with its Step's id, its kind in `muted` and the check's sentence in Secondary. Under that, the Steps it reads, each a name in `link` that opens that Step (`step-reads`). Its essentials follow, each a line in Secondary (`step-fact`). A Step's Guard is one more such line (`step-guard`), with its field and values as `code`. The other fields the Step sets are folded under **More** (`step-more`), a plain `summary` in `muted`, 2rem tall, so a card shows only what its kind is for. A Repeat step's card carries no essentials: its body below it is a branch (`step-branch`) headed with the sentence of what ends it. A Step that has an error shows it on its own card. It is tinted in the accent while its panel is open.
- **Connection mark** (`step-connection`): while a Step is open, each card at the other end of one of its connections wears a word and an arrow in Meta, 600, `accent` (what the open Step reads, or what reads it), and a 4px left border in the accent: solid for what the open Step reads, dashed for what reads it, double for both. The border's line tells them apart, so that colour is not the only sign. Shown at every width.
- **Move to…** (`move-places`, `move-place`): a button of the open Step's panel, below Add Step, that opens a list of places in place, one button each, at least 2.75rem tall. A place that would break a reference carries a line saying so in `danger` (`workflow-problem`), and is still offered; a place the Step can't go to isn't. Nowhere to go says so in `muted`.
- **Draft chip and row** (`workflow-draft`, `workflow-draft-mark`): on a Workflow file's card, a **Draft** chip in `warning` with a 55% edge, no ground (a Status chip, never a state), then "A new file" or "A change to this file", the Task that wrote it and its reason in `muted`. A new file's Draft with no file yet has a row of its own. **Open draft** and **Discard** are plain buttons on the card.
- **Workflow warnings** (`workflow-warnings`): a plain list in `warning` at Meta size, on a Workflow file's card and under the editor's check line. A warning is no error: the card keeps its status and its edge. No warnings, no list.
- **Draft summary** (`workflow-draft-summary`): above the tree of an opened Draft, the chip and its reason, then a `dl` of lines (Steps added, removed, changed; Projects added, removed), each only if it has something to say. What the Draft widens (Grants, MCP servers, Triggers) stands apart under **Widens** as a warning. A stale Draft says so in `warning`. It describes the Draft as submitted, not the text as you go on editing it.
- **Desk item:** the whole item is one button, but for its Task's number in the top right corner, which is pressed apart (`desk-task`, beside `desk-row` in a `desk-item`). The number is Meta in 500 and `muted` whatever the state, on the baseline of the title's first line, which wraps before it; hovered or focused, it is `link` and underlined. In the phone layout it is 2.75rem square to press, from the item's corner inwards, but looks as it reads. Title, then a line of Project, state and details parted by dots (under Needs you, how long ago it began to need you comes straight after the state, as "12 min ago", `muted` whatever its age), then perhaps a status line with an icon. A Run not ready to merge has its reason on such a line, in `text` with a warning triangle in the item's tone. Under To review only **Ready to merge** is green: any other Run there is `muted`. Under a Parent Run's, a muted line with a chevron, and no raised box, counts its Child Runs by state and shows or hides them.
- **Draft of a Project's lists** (`project-draft-chip`, `project-draft`): beside the Project's name on the Board, the same **Draft** chip inside a bare button of full touch height, which leads to Edit project. There a Panel comes first, with the chip in its title and the Task and reason as its description. It holds, each only if there is something to say, what blocks the save, a stale Draft and Tracks that never match as warning Callouts, then a `dl` for each list, with what a changed entry was and becomes, and the Tasks it moves, folded past five. **Open draft** is the primary button until the Draft is opened, and **Discard** is `danger`.

- **Desk line of Intake** (`desk-intake`): a Desk item of one line, the Project's name after its colour dot, then the count, in Secondary with tabular figures, at least 2.75rem tall, with no tone and no Task number. A long name wraps beside the count.
- **Desk section heading** (`desk-section-toggle`): the `h2` holds one full-width button with the title, the count pill and a chevron that turns a quarter when open, bare until hovered; folding keeps the heading and its count. While folded over the open Run it is marked as that Run's item would be (`data-contains-open`), with ", contains the open Run" for assistive technology. The groups of the Workflows tab fold from the same heading (`workflow-group-toggle`): the title and count wrap where they must, and a folded one adds, in Meta and `muted`, how many of its files are not usable, have a Draft or have warnings ("1 not usable · 1 Draft"), with no zeros.
- **Blocked map item** (`blocked-item`): a raised item like the Desk's, but not one button: its title, its Task numbers and its next step are pressed apart. Over the title, **Begin here** in 600 and `text`. Only the lock and "Blocked by" are rose; the edge is amber or rose only when the item needs you. It has no Project stripe, as all are of one Project. In the phone layout a number is 2.75rem to press but looks as it reads: the area reaches over the plain words beside it and the plain lines above and below.
- **Lines between items:** 2px in `raised-hover-border`, dashed from a Child Task to its Parent Task, `accent` for those of the item hovered or focused. They run in the 2.5rem between the columns, or in an empty lane, never behind an item, and are hidden from assistive technology, as the items say the same in words. In the phone layout they are one line per level down the left side, 0.75rem apart.
- **Row list:** settings framed as one raised list with a line between rows.

### Notes

A Note in the timeline (`note`) is a line in Meta and `muted`, its Category among it in 600 and `text` (`note-category`), then the text and one row of buttons (`note-actions`). A Superseded Note is one Secondary line in `muted` with no ground (`note-superseded`): a quiet button in `muted` that opens it, with the fold's chevron, then what replaced it as a link. The filters by Category above the timeline are the Board's Label filter chips (`label-filter-chip`), 2rem tall. In the phone layout the line's two presses, the chips and the buttons are 2.75rem tall. The parts are in `frontend/src/tasks/NoteMarking.tsx`, and the words for a Category in `noteCategory.ts`.

### Folds

A part of the Task panel that folds (`FoldRow`, or `FoldHeading` with `FoldContent`, in `frontend/src/tasks/Fold.tsx`) has one full-width button in an `h3`: an icon, the name, a short muted summary of what is in it at the right, and a chevron that turns over. No box and no ground until hovered; rows of the same kind have a line between them. Folded, the content stays mounted but `inert`, so nothing typed is lost. An error or a warning of that part shows outside the fold. A list inside is of plain rows with a hover tint (`child-row`), never boxes in a box.

A quiet button (`quiet-button`) is an icon and words in pale violet with no edge, for what stands back, as **Show all** and **Add a Child Task**.

The fields a Step's card folds away sit under a small **More** (`step-more` in `frontend/src/workflowsPage/StepCard.tsx`): a default button at Meta size in 600, never primary, with the number of fields in muted, tabular figures and a chevron that turns over; 2.25rem tall in the phone layout, as the Card's Run line. Opened, the fields fade in and come down 4px (opacity only under reduced motion) and close at once, each key in muted beside its value, or above it in the phone layout.

A value token (`step-more-items`) is one item of a list under **More**, such as a Grant: `ui-monospace` at chip size in muted, with a 1px `button-border` edge, no ground and the `control` radius, so it reads as code and is never taken for a Label. A flat mapping is written as `key value` pairs between muted ` · `; a nested value stays cut-short JSON, in muted monospace.

A long text, a Body, a Note or a Comment, is shortened with `ClampedBody` (`frontend/src/tasks/ClampedBody.tsx`): its first lines (8 for a Body, 5 in the timeline), fading out through a 4rem mask so that it fades into whatever is behind it, and a quiet **Show all** under it, whose chevron turns over. When it opens by itself is in [the Task panel](docs/board.md#the-task-panel). In [a Task in Intake](docs/board.md#a-task-in-intake-opened) nothing is shortened, as it is what you approve.

### Intake

The wide Board's **Intake** button (`intake-toggle`) is a default button with the count chip and a chevron, which points right while folded. A Card in Intake (`intake-card`) is a Card with no action bar: its title, then where it came from and its age in muted at Meta size, then its Labels. While it is being taken on, a status line says **Taking on…** with the [loading ring](#loading-ring), and one that was not says why in the danger colour (`card-status`, the same line above the buttons of the opened Task). Take on and Turn down (`intake-actions`) are the Task panel's one large button with the rest beside it, with what a press will do in muted above and below; in the phone layout they are pinned at the panel's foot (`intake-foot`), on the panel's ground with a line above.

### Inputs

On the well's ground with a `button-border` edge, the label over the field in 600 and a muted hint under it. An error is rose text under the field (`role="alert"`). A switch is a checkbox with the class `switch`, for a setting that takes effect at once.

### File list

The files a form has chosen (a Task's **+** and **Edit**, **Add a Note** and a Note's **Edit**, from `frontend/src/tasks/taskFiles.tsx`): a row each in `chosen-files`, with a line between rows. A row (`chosen-file`) is the name in full, wrapping where it must, then its size in `muted` with tabular figures, and at its right end a **Remove** icon button, 2.75rem square in the phone layout. Past 15rem the list scrolls, so that the form's buttons stay near. A refused file is not listed, and why shows under the list (`role="alert"`). While they upload, a muted **Uploading…** (`upload-status`) stands under the list. Those that failed (`failed-files`) are listed again, each with its reason under its name, after a line saying what was saved.

### Navigation

- **The light** (`NavLight`, `--page-light`): a 1px `accent` edge, the 22% tint and a soft violet glow (`0 0 14px`, the accent at 45%) around the page that is open. It is the one glow on a control, and means this and nothing else. One per group of buttons lies behind the button with `aria-current="page"`, which it reads for itself. The button of a menu, and the row in it, wear the same light without moving. In forced colours it is a 3px edge in the system's highlight colour.
- **Header:** a translucent violet bar (`#131530cc`), about 3.3rem tall in the wide layout, with the wordmark in a violet to blue gradient, then one group of Desk, Board, Workflows and Inbox, Focus view set apart from it, the Project switcher edged in the Project's colour, and at the right end icons alone. Its buttons (`nav-button`) are an icon and a 600 word in `muted` with no ground and no edge; hovered, `text` and a 14% tint. Open or not they are as wide, so nothing moves. In a narrower window the switcher is cut short, and the header gives up space, then icons, then the wordmark, but never a control or its word: see [Layout](#layout). It wraps only between its groups. In the phone layout its controls are words on the default button, 2.75rem tall.
- **Menus** (`HeaderMenu`, `MenuRow`): flat full-width rows, an icon then a word, with no box and a hover tint, and a thin line between groups. 2.25rem tall, 2.75rem in the phone layout.
- **Bottom tabs** (phone layout): Desk, Board, Workflows, each an icon over a 600 word, 3rem tall, the open one in the light. A count lies beside the icon, out of the flow.
- **Tabs and segmented controls:** the open one has the 22% violet tint and a violet edge. One that switches the view of a page (`board-view`) is of toggles (`aria-pressed`), and looks the same.

### Loading ring

The class `loading-line` on a status line (`role="status"`) draws a small ring after its text: a 2px `currentColor` circle open on one side, turning once in 800ms, and once in 2.4s under `prefers-reduced-motion`. It is for a wait of seconds on GitHub or git, or to read a Task while another stands in for it, on a line that says what is waited for ("Looking at the branch and asking GitHub…"). It also turns on a Card in Intake, above the buttons of that Task opened, and at the end of its row under its Parent Task, while cdeck takes the Task on; that row is a button, so the line in it has no `role`. It is the one spinner: no other, and never one over a whole panel.

### Form page parts

`Page`, `PageHead`, `Panel` and `Callout` from `frontend/src/page.tsx`, with the classes `fields`, `field`, `row-list` and `setting-row`. Build any new form or settings page from these.

**Save bar** (`SaveBar` from `frontend/src/SaveBar.tsx`, class `save-bar`): the one Save of a page, sticky at the foot of the window, above the bottom tabs in the phone layout, on `bg` with a 1px `line` over it. From left to right: **Save** (primary), the status words, and on Edit project **Cancel** at the far end, away from the thumb's way to Save. **Unsaved changes** is `warning`, **Saved** is `muted`, never green, which means Ready. A refusal or a notice is a Callout above them; on Edit project that part is at most 11rem or 30% of the window tall, and scrolls. All three fit one row at 360px. What Tab or the browser scrolls to on Edit project stops above the bar (`--save-bar-room`).

**"Saved" mark** (`Mark` from `frontend/src/settings/MarkArea.tsx`, class `saved-mark`): on a page that saves each change at once, the `check` icon and **Saved** in `muted`, 0.8125rem, after the label of the control changed last, or beside a control with no label. **Unsaved changes** in `warning` takes its place, without an icon, while a field holds what isn't saved. It keeps its room while it is away, and where a label leaves it none it hangs under the label with no height of its own, so that no row moves. It is hidden from assistive technology, so that it is no part of the control's name; one `sr-only` status line of the page says "Saved: Default Agent". Neither part has any motion.

### Session state (signature)

Working and Running are blue text, Ready is green text, and **Needs input** alone is filled amber with dark text, so that stalled work catches the eye before anything else on a Card.

### Live Sessions rows

The **Sessions** panel (`sessions-panel`) is a popover under the header, 24rem wide, or 8px from each edge in the phone layout, and at most 70vh tall. Its heading row (Title, the count chip, a `close` icon) stays while the rows scroll under it. A row is flat, as a menu's is: a 1px `line` between rows and the violet tint on hover, no raised box. The whole row is one link to the Terminal (`session-link`), led by a muted `terminal` icon level with the title's first line. The title is in Item type, at most two lines, and the Meta line under it wraps, each dot kept with what it follows. The `copy` and **Stop** icons lie over the link's top right corner, never inside it: the title keeps clear of them and the Meta line runs on below. They are 2.75rem square in the phone layout. A message takes a line of its own across the row, in line with the title.

### Context offer (signature)

In a bar over a Terminal, once Context use reaches the percentage you set, the Context figure is amber (`warning`, past a limit you set) in 600, with **Context is getting full** for assistive technology, and **Continue fresh** appears: a plain `IconButton` with the `note` icon, muted and with no edge, at the size of the bar's other icons (1.875rem square, 2.25 by 2.5rem in the phone layout). The figure is the signal and the icon the way to act on it, so the icon is never amber. Its tooltip names it, with **Context is getting full** as `detail`, or the reason while it can't be pressed; that and the text for assistive technology are what keep colour from being alone. In the wide layout it stands beside the figure: its own padding is the only gap, so it sits closer to that than to the next one, and its focus ring is drawn inside its edge. In the phone layout, where it would break up the row of small figures, it stands at the right end of that row, vertically centred, and the figures are centred in the room left.

The bar holds that one icon in every state, so that it stays one line: while under way the `close` icon, **Cancel Continue fresh**, and once too late to cancel the `note`, dimmed. What is going on is a centred, muted line under the bar, as status must be readable without holding anything. A failure is such a line in `danger`, and **Send the Continuation Note**, a rare repair that needs you, stands below it: a chip in `text` words with a 45% amber edge, 2rem tall, 2.75rem in the phone layout, with no icon in the bar. No divider stands after the icon. The Focus view's bar takes a second row for the figures in the phone layout while the icon shows.

In the Task panel the Context figure stands in the row of the **Continue fresh** button, after its buttons (`continue-fresh-context`): plain text, not a button, in Secondary size, `muted` with tabular figures, reading `Ctx 42%` at every width, with `Context 42%` for assistive technology. It is amber in 600, with the same words for assistive technology, exactly when the bar's figure is; the panel's button doesn't change. A Codex Session has the figure alone there. Unknown Context leaves nothing in its place.

### Run timeline (signature)

Steps down a 2px line, each a dot in its state's colour: a ring if it was skipped or not reached, a soft halo while it runs. One vertical list at every width.

### Findings (signature)

Under a Run's timeline, past a `line` rule: the heading **Findings** with the number open beside it, then each step's name with its Pass, and its findings as rows with a line between them, no box. A row is the number and title in 600, then grade, state and place in muted Meta, then the problem and, for a rejected or deferred one, the reason. Open ones come first, then deferred, and the rejected and fixed fold away under their counts. A grade or a state gets no colour: the four state colours are a Run's and a Step's.

### Readiness list (signature)

Why a Run is or isn't ready to merge (`ReadinessList`), at the top of its Run page and in the Merge dialog, the same list in both, with no box and no heading. First the verdict in 600: **Ready green** for a ready one ("Ready to merge", "Was ready to merge" once the Run has merged it), **Lamp Amber** for "Not ready to merge:" and its reason, as it waits on you, and no colour where the Run is not judged or a commit was made since. Under it a plain bulleted list: review, tests, Verify commands, commits since the review, none coloured. A line that says the Workflow names no review or test step is a link to the public page about it. The Merge dialog adds the findings' counts and, muted, the open and overruled ones by name; the Run page has its Findings section instead.

### Gate's blocking findings (signature)

In the dock of a Gate with an answer that does something to findings: the heading **Blocking findings** with the number open in muted beside it, one muted line on what a mark does, then the findings as rows like those of Findings (number and title in 600, muted facts, the problem and, for wrong behaviour, its trigger, path and outcome). Under each, two toggle buttons, **Wrong** and **Defer**, `aria-pressed`, at most one pressed; pressing it again takes the mark away. With none listed, the line says "No blocking finding is open."

### Suggestion at a Gate (signature)

In the dock of the Gate of a suggestion of Triage's (`run-suggestion`): the question in 600, as the Card and the Desk word it, then Reason, Related Tasks, Assessment and Track as names in 600 over their values, all in view. A related Task reads as a link (`link`, underlined) with its number and title, at least 2.75rem to press in the phone layout, and its Column in `muted`. The Answers are plain buttons named for what they do. It adds no colour: the dock's amber says it waits on you.

### Dock (signature)

What a Run needs of you is pinned under its timeline: a 2px amber or rose line on top, a 6% tint of the same colour, then the question and its Answers. It stays in reach however far the timeline scrolls.

In the phone layout it has a tab to itself instead, beside **Run**, in the look of the Column tabs (`column-tab`), with no state colour on the tabs. It keeps its line and tint and takes all the height left: what is read scrolls, and under a 1px line what you answer with is pinned at the foot, in controls at least 44px tall. Where two choices follow each other, as Retry and Accept, nothing is pinned.

### Motion

Colour changes take 120ms `ease-out`. What opens or moves uses `--ease-out` (`cubic-bezier(0.16, 1, 0.3, 1)`) for 140 to 360ms and travels at most 8px. The one exception is the light of the main navigation, which glides the whole way to the next button in 200ms; it doesn't glide when its button only moves or changes width. What opens from the header slides 4px in 140ms and closes at once. In the Sessions panel the tick of a copy fades in over 140ms, and so does a Session that begins while the panel is open; rows that are there when it opens, move or leave don't. The only looping motion is a Desk item's small activity icon, a loading ring, on a Card too while its Task is being taken on, and the light on the 1px edge of a Track's chip while its Run is Running: one short light, without a glow, once round in 3s at a constant speed. Everything that moves has a `prefers-reduced-motion` version that stays still, or for the loading ring turns slowly. Hover styles sit in `@media (hover: hover)`, or they stick after a tap.

## Do's and Don'ts

### Do:

- **Do** use the custom properties in `index.css`, and `color-mix()` for a tint of one.
- **Do** keep amber for what waits on you or is past your limit, and write the state in words beside it.
- **Do** use one primary button in a view or group.
- **Do** start from `IconButton`, `Panel`, `Callout`, `FoldRow`, `desk-row` or `row-list` before making a new part.
- **Do** keep text at 4.5:1 against its ground, and 3:1 for icons and focus rings.
- **Do** put new styles in `index.css` as a class, beside the part they belong to.

### Don't:

- **Don't** use a state colour for decoration, a category or a brand touch.
- **Don't** give a Project's colour to anything but a mark of that Project.
- **Don't** fill an item with amber or rose. Only the Needs input state is, and its count on a Parent Task's Card; a Card's Run line and the dock are tinted.
- **Don't** put a raised item inside a raised item.
- **Don't** add a light theme, a web font, an icon library or a component library as part of a feature. Each is a decision of its own.
- **Don't** use the page's glow, the navigation's light, the wordmark's gradient or the primary gradient anywhere else.
- **Don't** copy a [known gap](docs/ui-patterns.md#known-gaps) because the app has it.
