/** How many panes the window shows by its width. Pure, so it is tested; `layout.ts` reads the window. */

export type Panes = 1 | 2 | 3

/** The widest window, in px, with one pane: the phone layout. */
export const ONE_PANE_MAX_WIDTH = 600
/** The narrowest window, in px, with three panes. */
export const THREE_PANES_MIN_WIDTH = 1200

/** One pane (the phone layout) up to 600 px, two from 601 to 1199 px, three from 1200 px. */
export function panesForWidth(width: number): Panes {
  if (width <= ONE_PANE_MAX_WIDTH) return 1
  return width < THREE_PANES_MIN_WIDTH ? 2 : 3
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
