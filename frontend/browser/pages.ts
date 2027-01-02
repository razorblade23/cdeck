// Every main page and drawer the page rules are checked on (docs/testing.md#page-rules). A new one
// is added here. Each is listed under a group that shares one cdeck, in the order visited.
//
// A surface is checked once the sample content it should show is on it: a page checked while it
// still loads has fewer controls, and so fewer faults, than it has.
import { expect, type Locator } from '@playwright/test'
import { card, wholeCard } from './board.ts'
import type { Visit } from './visit.ts'

export type Surface = {
  name: string
  /** Where only one width has it. */
  width?: 'phone' | 'desktop'
  /** Only its presses are checked: the page itself is checked elsewhere. */
  pressesOnly?: boolean
  /** What takes Tab by design here (see `tabWalk`). */
  keepsTab?: string
  /** Brings it on screen, by the keyboard where that takes a press. */
  open(visit: Visit): Promise<void>
  /** Closes it, by the keyboard, after it has been checked. */
  close?(visit: Visit): Promise<void>
} & (
  | {
      /** The area its controls are in, if not the whole page. */
      scope: string
      /**
       * Whether it is a dialog over the page, so that Tab may stay inside it: at both widths, or
       * only at the phone's, where it fills the window. From any other, Tab must get out.
       */
      modal: boolean | 'phone'
    }
  | { scope?: never; modal?: never }
)

export type Group = {
  name: string
  /** What preview.sh adds to its samples for these pages. */
  setup?: string
  surfaces: readonly Surface[]
}

/** A page at an address, ready once all of `ready` is on it. */
const at = (path: string, ready: (visit: Visit) => Locator[]) => async (visit: Visit) => {
  await visit.goto(path)
  await visit.shows(ready(visit))
}

const heading = (v: Visit, name: string | RegExp) =>
  v.page.getByRole('heading', { name, exact: typeof name === 'string' }).first()

const button = (v: Visit, name: string | RegExp) =>
  v.page.getByRole('button', { name, exact: typeof name === 'string' }).first()

const text = (v: Visit, words: string | RegExp) => v.page.getByText(words).first()

/** The header's menu: More in the wide layout, Menu on the phone. */
const menuButton = (v: Visit) => button(v, v.phone ? 'Menu' : 'More')

/** The Board with its Cards, their Runs and their Tracks read. */
async function board(v: Visit) {
  await v.goto('/board')
  await v.shows([
    card(v.page, 'Sample Task in Now'),
    v.page.locator('.run-card-line').first(),
    button(v, 'Track: small'),
  ])
}

/** A page with no address of its own, opened from the header's menu over the Board. */
async function openFromMenu(v: Visit, row: string, shows: Locator[]) {
  await board(v)
  await menuButton(v).press('Enter')
  await v.press(v.page.locator('.menu-row', { hasText: row }), `opening ${row} from the menu`, {
    shows,
  })
}

const fromMenu = <const N extends string>(name: N, shows: (v: Visit) => Locator[]) => ({
  name,
  open: (v: Visit) => openFromMenu(v, name, shows(v)),
})

const editProject = (v: Visit) => [
  heading(v, /^Edit Sample/),
  button(v, 'Add a Track'),
  text(v, 'Blocks the save'),
]

async function openInbox(v: Visit, shows: Locator[]) {
  if (v.phone) return openFromMenu(v, 'Inbox', shows)
  await board(v)
  await v.press(button(v, 'Inbox'), 'opening it', { shows })
}

async function openWorkflowsTab(v: Visit) {
  await v.goto('/workflows')
  await v.press(v.page.getByRole('tab', { name: 'Workflows' }), 'opening it', {
    shows: text(v, 'polish.yaml'),
  })
}

async function openPolishFile(v: Visit) {
  await openWorkflowsTab(v)
  await v.press(button(v, /polish/i), 'opening a file', {
    shows: [button(v, 'Add Step'), button(v, /^(Edit )?go\b/)],
  })
}

/** What opens over a page by a press, and is closed again once it has been checked. */
function layer<const N extends string>(own: {
  name: N
  width?: 'phone' | 'desktop'
  /** What it is on screen as. */
  scope: string
  modal: boolean | 'phone'
  /** Gets to where its opener is. */
  from(v: Visit): Promise<unknown>
  opener(v: Visit): Locator
  /** The sample content it is to hold. */
  holds(v: Visit, layer: Locator): Locator[]
  /** How it is closed: by a button of its own, by the one that opened it, or by Escape. */
  closedBy: 'Cancel' | 'Close' | 'Done' | 'Keep the blocker' | 'its button' | 'Escape'
  /** The press that opens it, where known failures name it so. */
  opening?: string
}) {
  const { name, width, scope, modal, from, opener, holds, closedBy, opening = 'opening it' } = own
  return {
    name,
    width,
    scope,
    modal,
    async open(v: Visit) {
      await from(v)
      // The presses on the way there are checked with the surface they open.
      v.faults = []
      const it = v.page.locator(scope)
      await v.press(opener(v), opening, { shows: [it, ...holds(v, it)] })
    },
    async close(v: Visit) {
      const it = v.page.locator(scope)
      const what = `closing it by ${closedBy}`
      if (closedBy === 'Escape') return v.pressKey('Escape', what, { hides: it })
      const by =
        closedBy === 'its button' ? opener(v) : it.getByRole('button', { name: closedBy, exact: true })
      await v.press(by, what, { hides: it })
    },
  }
}

/** One of the dialogs that makes a Workflow file, renames or copies one. */
const fileDialog = <const N extends string>(
  name: N,
  from: (v: Visit) => Promise<void>,
  opener: string,
  holds: (v: Visit, dialog: Locator) => Locator[],
) =>
  layer({
    name,
    scope: 'dialog.file-dialog',
    modal: true,
    from,
    opener: (v) => button(v, opener),
    holds,
    closedBy: 'Cancel',
  })

const terminalPage = async (v: Visit) => {
  await v.goto(`/tasks/${await v.cdeck.sh('echo "$LIVE"')}/terminal`)
  await v.shows([
    button(v, 'Read-only'),
    v.page.locator('.xterm-rows').filter({ hasText: 'Stand-in Agent' }),
  ])
}

const DECLARED = [
  {
    name: 'Desk',
    surfaces: [
      {
        name: 'Desk',
        open: at('/', (v) => [
          heading(v, 'Desk'),
          text(v, 'Task whose Run is polishing'),
          text(v, 'Task whose review still blocks'),
          text(v, 'Nothing to review.'),
        ]),
      },
    ],
  },
  {
    name: 'Board',
    surfaces: [
      { name: 'Board', open: board },
      {
        name: 'Labels filter',
        async open(v: Visit) {
          await board(v)
          const filter = v.page.getByRole('group', { name: 'Filter by Label' })
          await v.press(button(v, 'Labels'), 'opening it', {
            shows: [filter, filter.getByRole('button', { name: 'enhancement' })],
          })
        },
      },
      {
        name: 'Blocked view',
        async open(v: Visit) {
          await board(v)
          await v.press(button(v, /^Blocked( \d+)?$/), 'opening it', {
            shows: text(v, 'Blocked sample Task'),
          })
        },
      },
    ],
  },
  {
    name: 'Task panel and New Task form',
    surfaces: [
      layer({
        name: 'Task panel',
        scope: '.task-panel',
        modal: 'phone',
        from: board,
        opener: (v) => button(v, /Sample Task in Now$/),
        holds: (_, panel) => [panel.getByText('There are no Notes yet.')],
        closedBy: 'Close',
        opening: 'opening it by its Card',
      }),
      layer({
        name: 'New Task form',
        scope: '.new-task',
        modal: false,
        from: board,
        opener: (v) => button(v, 'Add task to Now'),
        holds: (_, form) => [form.getByRole('textbox').first()],
        closedBy: 'Cancel',
      }),
    ],
  },
  {
    // A Queued Run that waits for a blocker, so that removing the blocker asks about it.
    name: 'Runs dialog',
    setup: 'queued_run',
    surfaces: [
      layer({
        name: 'Runs dialog',
        scope: 'dialog[aria-label="Queued Runs"]',
        modal: true,
        async from(v) {
          await board(v)
          await card(v.page, 'Blocked sample Task').press('Enter')
          await v.shows([button(v, /^Remove blocker/)])
        },
        opener: (v) => button(v, /^Remove blocker/),
        holds: (_, dialog) => [dialog.getByText('Blocked sample Task')],
        closedBy: 'Keep the blocker',
      }),
    ],
  },
  {
    name: 'Board dialogs',
    surfaces: [
      layer({
        name: 'More ways to start',
        scope: '.start-menu',
        modal: false,
        from: board,
        opener: (v) =>
          wholeCard(v.page, 'Assessed sample Task').getByRole('button', {
            name: 'More ways to start',
          }),
        holds: (_, menu) => [
          menu.getByRole('button', { name: /^Model:/ }),
          menu.getByRole('button', { name: 'twice', exact: true }),
        ],
        closedBy: 'Escape',
      }),
      layer({
        name: 'Dispatch sheet',
        scope: 'dialog[aria-label="Dispatch a Workflow"]',
        modal: true,
        from: board,
        opener: (v) =>
          wholeCard(v.page, 'Assessed sample Task').getByRole('button', {
            name: 'Run',
            exact: true,
          }),
        holds: (_, sheet) => [sheet.getByRole('heading', { name: 'Text you approve' })],
        closedBy: 'Cancel',
      }),
      layer({
        name: 'Run Next',
        scope: 'dialog[aria-label="Run Next"]',
        modal: true,
        from: board,
        opener: (v) => button(v, 'Run Next'),
        holds: (_, dialog) => [dialog.getByRole('checkbox').first()],
        closedBy: 'Cancel',
      }),
      layer({
        name: 'Run children',
        scope: 'dialog[aria-label="Run children"]',
        modal: true,
        from: board,
        opener: (v) =>
          wholeCard(v.page, 'Parent sample Task').getByRole('button', { name: 'Run children' }),
        holds: (_, dialog) => [dialog.getByText('Open Child Task').first()],
        closedBy: 'Cancel',
      }),
    ],
  },
  {
    // Its own cdeck, as its Project is the one the Board then shows.
    name: 'Intake',
    setup: 'intake_samples',
    surfaces: [
      {
        name: 'Intake',
        // A column at the phone's width, a strip of its own in the wide layout.
        scope: 'section[aria-label="Intake"]',
        modal: false,
        async open(v: Visit) {
          await v.goto('/board')
          const toggle = v.phone
            ? v.page.getByRole('button', { name: /^Intake/ })
            : v.page.locator('.intake-toggle')
          await v.press(toggle.first(), 'opening it', {
            shows: [text(v, 'Watering reminders arrive twice'), text(v, 'Seed library')],
          })
        },
      },
    ],
  },
  {
    name: 'header',
    setup: 'live_session',
    surfaces: [
      layer({
        name: 'Menu',
        scope: '.header-popover',
        modal: false,
        from: board,
        opener: menuButton,
        holds: (_, menu) => [menu.locator('.menu-row', { hasText: 'Settings' })],
        closedBy: 'its button',
      }),
      layer({
        // On the phone it is part of the Menu.
        name: 'Notifications menu',
        width: 'desktop',
        scope: '.header-popover',
        modal: false,
        from: board,
        opener: (v) => button(v, /^Notifications/),
        holds: (v) => [
          v.page.getByRole('region', { name: 'Notifications' }).getByRole('button').first(),
        ],
        closedBy: 'its button',
      }),
      layer({
        name: 'Sessions drawer',
        scope: '.header-popover',
        modal: false,
        from: board,
        opener: (v) => button(v, /^Sessions/),
        holds: (_, drawer) => [drawer.getByText('Task with a live Session')],
        closedBy: 'its button',
      }),
      {
        name: 'Quick capture',
        scope: '[role=dialog]',
        modal: true,
        async open(v: Visit) {
          await board(v)
          const dialog = v.page.getByRole('dialog', { name: 'Quick capture' })
          const shows = [dialog, dialog.locator('select:has(option:text-is("Sample"))')]
          if (v.phone) await v.press(button(v, 'Capture idea'), 'opening it', { shows })
          else await v.pressKey('i', 'opening it', { shows })
        },
        async close(v: Visit) {
          await v.pressKey('Escape', 'closing it by Escape', {
            hides: v.page.getByRole('dialog', { name: 'Quick capture' }),
          })
        },
      },
    ],
  },
  {
    name: 'menu pages',
    surfaces: [
      {
        name: 'Inbox',
        open: (v: Visit) => openInbox(v, [heading(v, 'Inbox'), text(v, 'Nothing to triage.')]),
      },
      fromMenu('Settings', (v) => [
        heading(v, 'Settings'),
        button(v, 'Add a Backend'),
        text(v, 'No Backends.'),
      ]),
      fromMenu('New project', (v) => [heading(v, 'New Project'), button(v, 'Create')]),
      fromMenu('Edit project', editProject),
      fromMenu('Archived projects', (v) => [
        heading(v, 'Archived projects'),
        text(v, 'No archived Projects.'),
      ]),
    ],
  },
  {
    name: 'Inbox and Edit project dialogs',
    setup: 'idea_sample',
    surfaces: [
      layer({
        name: 'Promote Idea dialog',
        scope: 'dialog[aria-label="Promote Idea"]',
        modal: true,
        from: (v) => openInbox(v, [text(v, 'Sample Idea')]),
        opener: (v) => button(v, 'Promote'),
        holds: (_, dialog) => [dialog.locator('select:has(option:text-is("Sample"))').first()],
        closedBy: 'Cancel',
      }),
      layer({
        name: 'Renumber dialog',
        scope: 'dialog.renumber-dialog',
        modal: true,
        from: (v) => openFromMenu(v, 'Edit project', editProject(v)),
        opener: (v) => button(v, 'Renumber…'),
        holds: (_, dialog) => [dialog.getByText('These keep the old numbers')],
        closedBy: 'Cancel',
      }),
    ],
  },
  {
    name: 'Workflows',
    surfaces: [
      {
        name: 'Runs tab',
        open: at('/workflows', (v) => [
          v.page.getByRole('region', { name: 'At a Gate' }),
          text(v, 'Task whose review still blocks'),
        ]),
      },
      {
        name: 'Queue tab',
        async open(v: Visit) {
          await v.goto('/workflows')
          await v.press(v.page.getByRole('tab', { name: 'Queue' }), 'opening it', {
            shows: text(v, 'The Queue is empty.'),
          })
        },
      },
      { name: 'Workflows tab', open: openWorkflowsTab },
      { name: 'Workflow editor', open: openPolishFile },
      {
        name: 'Step panel',
        scope: '.side-panel',
        modal: false,
        async open(v: Visit) {
          await v.press(button(v, /^(Edit )?go\b/), 'opening a Step', {
            shows: [
              v.page.locator('.side-panel'),
              v.page.locator('.side-panel').getByRole('textbox').first(),
            ],
          })
        },
        async close(v: Visit) {
          await v.press(button(v, 'Done'), 'closing it by Done', {
            hides: v.page.locator('.side-panel'),
          })
        },
      },
      layer({
        name: 'Workflow settings',
        scope: '.side-panel',
        modal: false,
        from: async () => {},
        opener: (v) => v.page.locator('.workflow-settings'),
        holds: (_, panel) => [panel.getByRole('textbox').first()],
        closedBy: 'Done',
      }),
    ],
  },
  {
    name: 'Workflow file dialogs',
    surfaces: [
      fileDialog('New Workflow dialog', openWorkflowsTab, 'New Workflow', (_, dialog) => [
        dialog.getByRole('checkbox', { name: 'Sample' }),
        dialog.getByRole('radio').nth(1),
      ]),
      fileDialog('Rename dialog', openPolishFile, 'Rename', (_, dialog) => [
        dialog.getByRole('textbox'),
      ]),
      fileDialog('Duplicate dialog', openPolishFile, 'Duplicate', (_, dialog) => [
        dialog.getByRole('textbox'),
      ]),
      fileDialog('Copy to Project dialog', openPolishFile, 'Copy to Project…', (_, dialog) => [
        dialog.getByRole('radio', { name: 'Sample' }),
      ]),
    ],
  },
  {
    name: 'Run page',
    surfaces: [
      {
        name: 'Run At a Gate',
        open: at('/runs/1', (v) => [
          v.page.getByLabel('At a Gate', { exact: true }),
          v.page.getByRole('button', { name: 'go', exact: true }),
        ]),
      },
      { name: 'Run of a Repeat', open: at('/runs/4', (v) => [text(v, 'Running now')]) },
      {
        name: 'Run at the overrule Gate',
        async open(v: Visit) {
          await v.goto(`/runs/${await v.cdeck.sh('echo "$OVERRULE"')}`)
          await v.shows([
            text(v, 'The review still blocks.'),
            v.page.getByRole('button', { name: 'stop', exact: true }),
          ])
        },
      },
      {
        name: 'Cancelled Child Run',
        async open(v: Visit) {
          await v.cdeck.sh('run_states')
          await v.goto(`/runs/${await v.cdeck.sh('echo "$CANCELLED_CHILD"')}`)
          await v.shows([
            button(v, 'Open the Parent Run'),
            button(v, /^Child Run of sample on “Parent Task/),
          ])
        },
      },
      {
        name: 'Gate answered',
        async open(v: Visit) {
          await v.goto('/runs/1')
          const gate = v.page.getByLabel('At a Gate', { exact: true })
          await v.press(gate.getByRole('button', { name: 'go', exact: true }), 'answering the Gate', {
            hides: gate,
          })
        },
      },
    ],
  },
  {
    name: 'Merge',
    setup: 'unnamed_run',
    surfaces: [
      {
        name: 'Completed Run',
        async open(v: Visit) {
          await v.goto(`/runs/${await v.cdeck.sh('echo "$NOT_READY"')}`)
          await expect(button(v, /^Merge/)).toBeEnabled()
        },
      },
      layer({
        name: 'Merge drawer',
        scope: '.merge-dialog',
        modal: true,
        from: async () => {},
        opener: (v) => button(v, /^Merge/),
        holds: (_, dialog) => [
          dialog.getByRole('button', { name: 'Cancel' }),
          dialog.getByRole('button', { name: /^Merge/ }),
        ],
        closedBy: 'Escape',
      }),
    ],
  },
  {
    name: 'Terminal',
    setup: 'live_session',
    surfaces: [
      { name: 'Terminal page', keepsTab: '.xterm textarea', open: terminalPage },
      layer({
        // The key bar it is opened from is there for touch.
        name: 'Select text layer',
        width: 'phone',
        scope: '[role=dialog][aria-label="Select text"]',
        modal: true,
        from: terminalPage,
        opener: (v) => button(v, 'Select text'),
        holds: (_, view) => [view.locator('pre').filter({ hasText: 'Stand-in Agent' })],
        closedBy: 'Close',
      }),
      {
        name: 'Read-only Terminal',
        async open(v: Visit) {
          await terminalPage(v)
          await v.press(button(v, 'Read-only'), 'switching Read-only on', {
            shows: v.page.getByRole('button', { name: 'Read-only', pressed: true }),
          })
        },
        async close(v: Visit) {
          await v.press(button(v, 'Read-only'), 'switching Read-only off', {
            shows: v.page.getByRole('button', { name: 'Read-only', pressed: false }),
          })
        },
      },
      {
        name: 'Continue fresh cancelled',
        pressesOnly: true,
        async open(v: Visit) {
          await board(v)
          await button(v, /Task with a live Session$/).press('Enter')
          const cancel = button(v, 'Cancel')
          await v.press(button(v, 'Continue fresh'), 'pressing Continue fresh', { shows: cancel })
          // The stand-in Agent never answers, so the handoff is still being written.
          await v.press(cancel, 'pressing Cancel', { hides: cancel })
        },
      },
      {
        name: 'Focus view',
        async open(v: Visit) {
          await v.goto('/focus')
          await v.shows([button(v, 'Done'), button(v, 'Write a note')])
        },
      },
    ],
  },
] as const satisfies readonly Group[]

export const GROUPS: readonly Group[] = DECLARED

/** The names of the pages and drawers above. */
export type SurfaceName = (typeof DECLARED)[number]['surfaces'][number]['name']
