import { lit, type MainPage, type Place } from './navPlace.ts'
import type { Panes } from './panes.ts'
import { BOARD_PATH, DESK_PATH, WORKFLOWS_PATH } from './routes.ts'

export type BottomTab = {
  key: MainPage
  path: string
  label: string
  /** The number shown on the tab, if any. */
  count?: string
  ariaLabel?: string
  current: boolean
}

/**
 * The phone layout's bottom tabs, Desk | Board | Workflows, with the page open marked: none of them
 * while something else is open over it, as the Inbox. `null` where there are no tabs: in two or
 * three panes, and on a page that is a full screen of its own (`place` null). The Desk tab carries
 * the Needs you count, if any.
 */
export function bottomTabs(
  place: Place | null,
  panes: Panes,
  deskCount: { text: string; label: string } | null,
): BottomTab[] | null {
  if (panes !== 1 || !place) return null
  const light = lit(place, true)
  const current = (key: MainPage) => light?.on === 'tabs' && light.control === key
  return [
    {
      key: 'desk',
      path: DESK_PATH,
      label: 'Desk',
      ...(deskCount && { count: deskCount.text, ariaLabel: `Desk, ${deskCount.label}` }),
      current: current('desk'),
    },
    { key: 'board', path: BOARD_PATH, label: 'Board', current: current('board') },
    { key: 'workflows', path: WORKFLOWS_PATH, label: 'Workflows', current: current('workflows') },
  ]
}
