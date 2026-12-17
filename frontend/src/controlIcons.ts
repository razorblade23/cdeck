import type { HeaderControl } from './headerControls'
import type { IconName } from './icons'

/** The icon of each control of the header and the bottom tabs. Notifications' says if they are on. */
export const CONTROL_ICONS: Record<Exclude<HeaderControl, 'notifications'>, IconName> = {
  desk: 'desk',
  board: 'board',
  workflows: 'workflow',
  inbox: 'inbox',
  focusView: 'target',
  newProject: 'plus',
  editProject: 'pencil',
  archivedProjects: 'archive',
  settings: 'settings',
}
