import { BOARD_PATH, DESK_PATH, WORKFLOWS_PATH, isBoardPath, isDeskPath, isWorkflowsPath } from './routes.ts'
import type { Panes } from './panes.ts'

export type BottomTab = {
  key: 'desk' | 'board' | 'workflows'
  path: string
  label: string
  ariaLabel?: string
  current: boolean
}

/**
 * The phone layout's bottom tabs, Desk | Board | Workflows, with the page open marked. `null` where
 * there are none: in two or three panes, and on a page that is a full screen of its own (a Run, the
 * Focus view, a Terminal). The Desk tab carries the Needs you count, if any.
 */
export function bottomTabs(
  path: string,
  panes: Panes,
  deskCount: { text: string; label: string } | null,
): BottomTab[] | null {
  if (panes !== 1) return null
  const onWorkflows = isWorkflowsPath(path)
  const onBoard = isBoardPath(path)
  const onDesk = !onWorkflows && !onBoard && isDeskPath(path)
  if (!(onWorkflows || onBoard || onDesk)) return null
  return [
    {
      key: 'desk',
      path: DESK_PATH,
      label: deskCount ? `Desk ${deskCount.text}` : 'Desk',
      ...(deskCount && { ariaLabel: `Desk, ${deskCount.label}` }),
      current: onDesk,
    },
    { key: 'board', path: BOARD_PATH, label: 'Board', current: onBoard },
    { key: 'workflows', path: WORKFLOWS_PATH, label: 'Workflows', current: onWorkflows },
  ]
}
