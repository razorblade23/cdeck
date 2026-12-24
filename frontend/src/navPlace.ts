import type { HeaderControl } from './headerControls.ts'
import type { Panes } from './panes.ts'
import { isBoardPath, isDeskPath, isWorkflowsPath, runIdOfPath } from './routes.ts'

/** A page with an address of its own that the main navigation goes to. */
export type MainPage = 'desk' | 'board' | 'workflows'

/** What opens over the Desk or the Board without an address of its own. */
export type Screen = 'inbox' | 'newProject' | 'editProject' | 'archivedProjects' | 'settings'

/** What is open, as the navigation names it. */
export type Place = MainPage | Screen

/** The name of each, as its control says it. */
export const PLACE_NAMES: Record<Place, string> = {
  desk: 'Desk',
  board: 'Board',
  workflows: 'Workflows',
  inbox: 'Inbox',
  newProject: 'New project',
  editProject: 'Edit project',
  archivedProjects: 'Archived projects',
  settings: 'Settings',
}

/**
 * What is open at `path`, with `screen` over it, if any. A Run shown in the Desk's panes is the
 * Desk. `null` on a page that is a full screen of its own: a Run in one pane, the Focus view and a
 * Terminal.
 */
export function openPlace(path: string, screen: Screen | null, panes: Panes): Place | null {
  const page = mainPage(path, panes)
  return page && (screen ?? page)
}

/**
 * Whether going to `path` leaves the form that creates the first Project on screen: it is shown on
 * the Desk and on the Board.
 */
export function keepsFirstRunForm(path: string, panes: Panes): boolean {
  const place = openPlace(path, null, panes)
  return place === 'desk' || place === 'board'
}

function mainPage(path: string, panes: Panes): MainPage | null {
  if (isWorkflowsPath(path)) return 'workflows'
  if (isBoardPath(path)) return 'board'
  if (runIdOfPath(path) !== null) return panes === 1 ? null : 'desk'
  return isDeskPath(path) ? 'desk' : null
}

/** The one place in the navigation that is lit, and the row of a menu that is lit with it. */
export type Lit = {
  /** Where the light is: the wide header's group, the phone's bottom tabs, or a menu's button. */
  on: 'nav' | 'tabs' | 'more' | 'menu'
  /** The button in the group or the tabs, or the row in the menu. */
  control: HeaderControl
}

const inWideNav = (place: Place) =>
  place === 'desk' || place === 'board' || place === 'workflows' || place === 'inbox'
const inTabs = (place: Place) => place === 'desk' || place === 'board' || place === 'workflows'

/** What is lit while `place` is open, in the phone layout (`phone`) or the wide one. */
export function lit(place: Place | null, phone: boolean): Lit | null {
  if (!place) return null
  if (phone) return { on: inTabs(place) ? 'tabs' : 'menu', control: place }
  return { on: inWideNav(place) ? 'nav' : 'more', control: place }
}
