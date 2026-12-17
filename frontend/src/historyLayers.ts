/**
 * Which of what is open over a page, such as a panel or a dialog, the browser's back button closes.
 * Pure, so it is tested; `navigation.ts` keeps the history to it.
 */
import type { PanelPlacement } from './panes'

/** Something open over the page, or in its place. */
export type Layer = {
  close: () => unknown
  /** It takes the page's place in a wide window, as an open Task does the Board's. */
  fillsPage: boolean
}

/**
 * How many of the layers open have a history entry of their own, for back to leave: each of them in
 * the phone layout, and in a wide window while one of them fills the page, so that back closes a
 * dialog over it first. Otherwise none, and back leaves the page.
 */
export function layersWithEntry(
  layers: Pick<Layer, 'fillsPage'>[],
  placement: PanelPlacement,
): number {
  const backCloses =
    placement === 'full' || (placement === 'page' && layers.some((layer) => layer.fillsPage))
  return backCloses ? layers.length : 0
}
