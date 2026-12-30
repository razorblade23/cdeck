/** How many panes the window shows by its width. Pure, so it is tested; `layout.ts` reads the window. */

export type Panes = 1 | 2 | 3

/** The widest window, in px, with one pane: the phone layout. */
export const ONE_PANE_MAX_WIDTH = 600
/** The widest window, in px, where the Task panel lies over the board instead of in its place. */
export const PANEL_OVER_BOARD_MAX_WIDTH = 900
/** The widest window, in px, where the Focus view's bar has its buttons as icons only. */
export const TIGHT_FOCUS_BAR_MAX_WIDTH = 1000
/** The widest windows, in px, where the Terminal page's bar gives up something more for the title. */
export const TERMINAL_BAR_ICONS_MAX_WIDTH = 1600
export const TERMINAL_BAR_NO_LIMITS_MAX_WIDTH = 1200
export const TERMINAL_BAR_NO_MODEL_MAX_WIDTH = 800
/** The narrowest window, in px, with three panes. */
export const THREE_PANES_MIN_WIDTH = 1200

/** One pane (the phone layout) up to 600 px, two from 601 to 1199 px, three from 1200 px. */
export function panesForWidth(width: number): Panes {
  if (width <= ONE_PANE_MAX_WIDTH) return 1
  return width < THREE_PANES_MIN_WIDTH ? 2 : 3
}

/** Which plan limits a bar shows: every Agent's, those of its Session's own Agent only, or none. */
export type LimitsShown = 'all' | 'own' | 'none'

/** What the Terminal page's bar has room for beside the Task's title. */
export type TerminalBarRoom = {
  iconsOnly: boolean
  limits: LimitsShown
  model: boolean
  shortState: boolean // the Session state as an icon and its time
}

const WITH_WORDS: TerminalBarRoom = { iconsOnly: false, limits: 'all', model: true, shortState: false }
const WITH_ICONS: TerminalBarRoom = { ...WITH_WORDS, iconsOnly: true, limits: 'own' }
const WITHOUT_LIMITS: TerminalBarRoom = { ...WITH_ICONS, limits: 'none' }
const WITHOUT_MODEL: TerminalBarRoom = { ...WITHOUT_LIMITS, model: false, shortState: true }

/** The same object for the same room, as `useSyncExternalStore` needs. */
export function terminalBarRoom(width: number): TerminalBarRoom {
  if (width <= TERMINAL_BAR_NO_MODEL_MAX_WIDTH) return WITHOUT_MODEL
  if (width <= TERMINAL_BAR_NO_LIMITS_MAX_WIDTH) return WITHOUT_LIMITS
  return width <= TERMINAL_BAR_ICONS_MAX_WIDTH ? WITH_ICONS : WITH_WORDS
}

/**
 * What the wide layout's header has given up so that its controls fit on one row: nothing, then
 * space (`tight`), then the icons beside its words (`words`), then the wordmark (`bare`).
 */
export type HeaderRoom = 'full' | 'tight' | 'words' | 'bare'

/** The widest windows, in px, where the header gives up something more, by what points at it. */
const HEADER_MAX_WIDTHS = {
  mouse: { tight: 1060, words: 940, bare: 0 },
  // The header has **Capture idea** too.
  touch: { tight: 1199, words: 1060, bare: 880 },
}

/** Every control stays, with its word, at any width. */
export function headerRoom(width: number, touch: boolean): HeaderRoom {
  const { tight, words, bare } = HEADER_MAX_WIDTHS[touch ? 'touch' : 'mouse']
  if (width <= bare) return 'bare'
  if (width <= words) return 'words'
  return width <= tight ? 'tight' : 'full'
}

export type PanelPlacement = 'full' | 'over' | 'page'

/**
 * Where the Task panel opens: filling the window up to 600 px, over the board's right edge from
 * 601 to 900 px, and above that as a page, in place of the board.
 */
export function panelPlacementForWidth(width: number): PanelPlacement {
  if (width <= ONE_PANE_MAX_WIDTH) return 'full'
  return width <= PANEL_OVER_BOARD_MAX_WIDTH ? 'over' : 'page'
}

/** Whether a drop at (`x`, `y`) is over `rect`, such as the panel lying over the board. */
export function pointInRect(
  point: { x: number; y: number },
  rect: { left: number; right: number; top: number; bottom: number },
): boolean {
  return (
    point.x >= rect.left && point.x <= rect.right && point.y >= rect.top && point.y <= rect.bottom
  )
}

/**
 * Where a Run's evidence is shown: folded in the Run on a phone, as a tab of the Run pane in two
 * panes, and as a pane of its own in three, which stays to say when there is none.
 */
export function evidencePlacement(
  panes: Panes,
  hasEvidence: boolean,
): 'folded' | 'tab' | 'pane' | 'none' {
  if (panes === 3) return 'pane'
  if (!hasEvidence) return 'none'
  return panes === 2 ? 'tab' : 'folded'
}
