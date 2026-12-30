import { mediaQuery } from './media'
import { useSyncExternalStore } from 'react'
import {
  TIGHT_FOCUS_BAR_MAX_WIDTH,
  ONE_PANE_MAX_WIDTH,
  PANEL_OVER_BOARD_MAX_WIDTH,
  headerRoom,
  type HeaderRoom,
  panesForWidth,
  type PanelPlacement,
  type Panes,
  terminalBarRoom,
  type TerminalBarRoom,
} from './panes'

/** The widest window, in px, that gets the phone layout: above any phone held upright. */
const NARROW_MAX_WIDTH = ONE_PANE_MAX_WIDTH

const narrowScreen = mediaQuery(`(max-width: ${NARROW_MAX_WIDTH}px)`)

export const isNarrowScreen = narrowScreen.matches

/**
 * Whether the window is narrow enough for the phone layout. Only its width counts, not what kind
 * of device or input it has.
 */
export const useNarrowScreen = narrowScreen.useMatches

/** Whether the Focus view's bar, in the wide layout, has room for the buttons' icons only. */
export const useTightFocusBar = mediaQuery(`(max-width: ${TIGHT_FOCUS_BAR_MAX_WIDTH}px)`).useMatches

const resizes = {
  subscribe(onChange: () => void) {
    window.addEventListener('resize', onChange)
    return () => window.removeEventListener('resize', onChange)
  },
}

/**
 * How many panes the window has room for: one (the phone layout), two or three. Only its width
 * counts, as with `useNarrowScreen`, with which one pane agrees.
 */
export const usePanes = (): Panes =>
  useSyncExternalStore(resizes.subscribe, () => panesForWidth(window.innerWidth))

/** What the Terminal page's bar has room for at this width, in the wide layout. */
export const useTerminalBarRoom = (): TerminalBarRoom =>
  useSyncExternalStore(resizes.subscribe, () => terminalBarRoom(window.innerWidth))

/** What the header has given up at this width, in the wide layout. */
export const useHeaderRoom = (touch: boolean): HeaderRoom =>
  useSyncExternalStore(resizes.subscribe, () => headerRoom(window.innerWidth, touch))

const overBoardScreen = mediaQuery(`(max-width: ${PANEL_OVER_BOARD_MAX_WIDTH}px)`)

/**
 * Where the Task panel opens at this width: see `panelPlacementForWidth`. It reads the same media
 * queries as `isNarrowScreen`, so the two agree.
 */
export function panelPlacement(): PanelPlacement {
  return narrowScreen.matches() ? 'full' : overBoardScreen.matches() ? 'over' : 'page'
}

/** Calls `onChange` whenever `panelPlacement` changes. Returns how to stop. */
export function subscribePanelPlacement(onChange: () => void) {
  const stops = [narrowScreen.subscribe(onChange), overBoardScreen.subscribe(onChange)]
  return () => stops.forEach((stop) => stop())
}

export const usePanelPlacement = (): PanelPlacement =>
  useSyncExternalStore(subscribePanelPlacement, panelPlacement)
