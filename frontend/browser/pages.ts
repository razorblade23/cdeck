// Every main page and drawer the page rules are checked on (docs/testing.md#page-rules). A new one
// is added here. Each is listed under a group that shares one cdeck, in the order visited.
import { expect, type Locator } from '@playwright/test'
import type { Visit } from './visit.ts'

export type Surface = {
  name: string
  /** Where only one width has it. */
  width?: 'phone' | 'desktop'
  /** The area its controls are in, if not the whole page. */
  scope?: string
  /** Only its presses are checked: the page itself is checked elsewhere. */
  pressesOnly?: boolean
  /** What takes Tab by design here (see `tabWalk`). */
  keepsTab?: string
  /** Brings it on screen, by the keyboard where that takes a press. */
  open(visit: Visit): Promise<void>
  /** Closes it, by the keyboard, after it has been checked. */
  close?(visit: Visit): Promise<void>
}

export type Group = {
  name: string
  /** What preview.sh adds to its samples for these pages. */
  setup?: string
  surfaces: Surface[]
}

/** A page at an address, ready once `ready` is on it. */
const at = (path: string, ready: (visit: Visit) => Locator) => async (visit: Visit) => {
  await visit.goto(path)
  await expect(ready(visit)).toBeVisible()
}

const heading = (name: string | RegExp) => (v: Visit) =>
  v.page.getByRole('heading', { name, exact: typeof name === 'string' }).first()

const button = (v: Visit, name: string | RegExp) =>
  v.page.getByRole('button', { name, exact: typeof name === 'string' }).first()

/** The header's menu: More in the wide layout, Menu on the phone. */
const menuButton = (v: Visit) => button(v, v.phone ? 'Menu' : 'More')

/** A page with no address of its own, opened from the header's menu over the Board. */
const fromMenu = (name: string, title: string | RegExp = name): Surface => ({
  name,
  async open(v) {
    await v.goto('/board')
    await menuButton(v).press('Enter')
    await v.press(v.page.locator('.menu-row', { hasText: name }), `opening ${name} from the menu`, {
      shows: heading(title)(v),
    })
  },
})

export const GROUPS: Group[] = [
  {
    name: 'Desk and Board',
    surfaces: [
      { name: 'Desk', open: at('/', heading('Desk')) },
      { name: 'Board', open: at('/board', (v) => button(v, /Sample Task in Now$/)) },
      {
        name: 'Task panel',
        scope: '.task-panel',
        async open(v) {
          await v.goto('/board')
          await v.press(button(v, /Sample Task in Now$/), 'opening it by its Card', {
            shows: v.page.getByRole('complementary', { name: 'Task details' }),
          })
        },
        async close(v) {
          await v.press(button(v, 'Close'), 'closing it by Close', {
            hides: v.page.getByRole('complementary', { name: 'Task details' }),
          })
        },
      },
      {
        name: 'New Task form',
        scope: '.new-task',
        async open(v) {
          await v.goto('/board')
          await v.press(button(v, 'Add task to Now'), 'opening it', {
            shows: v.page.locator('.new-task'),
          })
        },
        async close(v) {
          await v.press(button(v, 'Cancel'), 'closing it by Cancel', {
            hides: v.page.locator('.new-task'),
          })
        },
      },
      {
        name: 'Labels filter',
        async open(v) {
          await v.goto('/board')
          await v.press(button(v, 'Labels'), 'opening it', {
            shows: v.page.getByRole('group', { name: 'Filter by Label' }),
          })
        },
      },
      {
        name: 'Blocked view',
        async open(v) {
          await v.goto('/board')
          await v.press(button(v, /^Blocked( \d+)?$/), 'opening it', {
            shows: v.page.getByText('Blocked sample Task').first(),
          })
        },
      },
    ],
  },
  {
    // Its own cdeck, as its Project is the one the Board then shows.
    name: 'Intake',
    setup: 'intake_samples',
    surfaces: [
      {
        name: 'Intake',
        scope: '.intake',
        async open(v) {
          await v.goto('/board')
          const toggle = v.phone
            ? v.page.getByRole('button', { name: /^Intake/ })
            : v.page.locator('.intake-toggle')
          await v.press(toggle.first(), 'opening it', {
            shows: v.page.getByText('Watering reminders arrive twice').first(),
          })
        },
      },
    ],
  },
  {
    name: 'header',
    setup: 'live_session',
    surfaces: [
      {
        name: 'Menu',
        scope: '.header-popover',
        async open(v) {
          await v.goto('/board')
          await v.press(menuButton(v), 'opening it', { shows: v.page.locator('.header-popover') })
        },
        async close(v) {
          await v.press(menuButton(v), 'closing it by its button', {
            hides: v.page.locator('.header-popover'),
          })
        },
      },
      {
        // On the phone it is part of the Menu.
        name: 'Notifications menu',
        width: 'desktop',
        scope: '.header-popover',
        async open(v) {
          await v.goto('/board')
          await v.press(button(v, /^Notifications/), 'opening it', {
            shows: v.page.getByRole('region', { name: 'Notifications' }),
          })
        },
        async close(v) {
          await v.press(button(v, /^Notifications/), 'closing it by its button', {
            hides: v.page.getByRole('region', { name: 'Notifications' }),
          })
        },
      },
      {
        name: 'Sessions drawer',
        scope: '.header-popover',
        async open(v) {
          await v.goto('/board')
          await v.press(button(v, /^Sessions/), 'opening it', {
            shows: v.page.getByText('Task with a live Session').last(),
          })
        },
        async close(v) {
          await v.press(button(v, /^Sessions/), 'closing it by its button', {
            hides: v.page.locator('.header-popover'),
          })
        },
      },
      {
        name: 'Quick capture',
        scope: '[role=dialog]',
        async open(v) {
          await v.goto('/board')
          await expect(button(v, /Sample Task in Now$/)).toBeVisible()
          const dialog = v.page.getByRole('dialog', { name: 'Quick capture' })
          if (v.phone) await v.press(button(v, 'Capture idea'), 'opening it', { shows: dialog })
          else await v.pressKey('i', 'opening it', { shows: dialog })
        },
        async close(v) {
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
        async open(v) {
          if (v.phone) return fromMenu('Inbox').open(v)
          await v.goto('/board')
          await v.press(button(v, 'Inbox'), 'opening it', { shows: heading('Inbox')(v) })
        },
      },
      fromMenu('Settings'),
      fromMenu('New project', 'New Project'),
      fromMenu('Edit project', /^Edit Sample/),
      fromMenu('Archived projects'),
    ],
  },
  {
    name: 'Workflows',
    surfaces: [
      {
        name: 'Runs tab',
        open: at('/workflows', (v) => v.page.getByRole('region', { name: 'At a Gate' })),
      },
      {
        name: 'Queue tab',
        async open(v) {
          await v.goto('/workflows')
          await v.press(v.page.getByRole('tab', { name: 'Queue' }), 'opening it', {
            shows: v.page.getByRole('tabpanel'),
          })
        },
      },
      {
        name: 'Workflows tab',
        async open(v) {
          await v.goto('/workflows')
          await v.press(v.page.getByRole('tab', { name: 'Workflows' }), 'opening it', {
            shows: v.page.getByText('polish.yaml').first(),
          })
        },
      },
      {
        name: 'Workflow editor',
        async open(v) {
          await v.goto('/workflows')
          await v.page.getByRole('tab', { name: 'Workflows' }).press('Enter')
          await v.press(button(v, /polish/i), 'opening a file', {
            shows: button(v, 'Add Step'),
          })
        },
      },
      {
        name: 'Step panel',
        scope: '.side-panel',
        async open(v) {
          await v.press(button(v, /^(Edit )?go\b/), 'opening a Step', {
            shows: v.page.locator('.side-panel'),
          })
        },
        async close(v) {
          await v.press(button(v, 'Done'), 'closing it by Done', {
            hides: v.page.locator('.side-panel'),
          })
        },
      },
      {
        name: 'Workflow settings',
        scope: '.side-panel',
        async open(v) {
          await v.press(v.page.locator('.workflow-settings'), 'opening it', {
            shows: v.page.getByRole('dialog', { name: 'Workflow settings' }),
          })
        },
        async close(v) {
          await v.press(button(v, 'Done'), 'closing it by Done', {
            hides: v.page.getByRole('dialog', { name: 'Workflow settings' }),
          })
        },
      },
    ],
  },
  {
    name: 'Run page',
    surfaces: [
      { name: 'Run At a Gate', open: at('/runs/1', (v) => v.page.getByLabel('At a Gate', { exact: true })) },
      { name: 'Run of a Repeat', open: at('/runs/4', (v) => v.page.getByText('polish', { exact: true }).first()) },
      {
        name: 'Run at the overrule Gate',
        async open(v) {
          await v.goto(`/runs/${await v.cdeck.sh('echo "$OVERRULE"')}`)
          await expect(v.page.getByText('The review still blocks.').first()).toBeVisible()
        },
      },
      {
        name: 'Cancelled Child Run',
        async open(v) {
          await v.cdeck.sh('run_states')
          const child = await v.cdeck.sh(
            `python3 -c 'import sqlite3, sys; db = sqlite3.connect(sys.argv[1]); print(db.execute("select id from run where parent_run_id = ?", (sys.argv[2],)).fetchone()[0])' "\${CDECK_DATABASE_URL#sqlite:///}" "$PARENT_CANCELLED"`,
          )
          await v.goto(`/runs/${child}`)
          await expect(button(v, 'Open the Parent Run')).toBeVisible()
        },
      },
      {
        name: 'Gate answered',
        async open(v) {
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
        async open(v) {
          await v.goto(`/runs/${await v.cdeck.sh('echo "$NOT_READY"')}`)
          await expect(button(v, /^Merge/)).toBeEnabled()
        },
      },
      {
        name: 'Merge drawer',
        scope: '.merge-dialog',
        async open(v) {
          await v.press(button(v, /^Merge/), 'opening it', {
            shows: v.page.getByRole('dialog', { name: 'Merge' }).getByRole('button', { name: 'Cancel' }),
          })
        },
        async close(v) {
          await v.pressKey('Escape', 'closing it by Escape', {
            hides: v.page.getByRole('dialog', { name: 'Merge' }),
          })
        },
      },
    ],
  },
  {
    name: 'Terminal',
    setup: 'live_session',
    surfaces: [
      {
        name: 'Terminal page',
        keepsTab: '.xterm textarea',
        async open(v) {
          await v.goto(`/tasks/${await v.cdeck.sh('echo "$LIVE"')}/terminal`)
          await expect(button(v, 'Read-only')).toBeVisible()
          await expect(v.page.locator('.xterm-rows')).toBeVisible()
        },
      },
      {
        name: 'Read-only Terminal',
        async open(v) {
          await v.press(button(v, 'Read-only'), 'switching Read-only on', {
            shows: v.page.getByRole('button', { name: 'Read-only', pressed: true }),
          })
        },
        async close(v) {
          await v.press(button(v, 'Read-only'), 'switching Read-only off', {
            shows: v.page.getByRole('button', { name: 'Read-only', pressed: false }),
          })
        },
      },
      {
        name: 'Continue fresh cancelled',
        pressesOnly: true,
        async open(v) {
          await v.goto('/board')
          await button(v, /Task with a live Session$/).press('Enter')
          const cancel = button(v, 'Cancel')
          await v.press(button(v, 'Continue fresh'), 'pressing Continue fresh', { shows: cancel })
          // The stand-in Agent never answers, so the handoff is still being written.
          await v.press(cancel, 'pressing Cancel', { hides: cancel })
        },
      },
      {
        name: 'Focus view',
        async open(v) {
          await v.goto('/focus')
          await expect(button(v, 'Done')).toBeVisible()
        },
      },
    ],
  },
]
