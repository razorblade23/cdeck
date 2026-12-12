type Box = { left: number; top: number; width: number; height: number }

/** How far a tooltip stands off what it explains, and off the edges of the window. */
const GAP = 6
const MARGIN = 8

/**
 * Where a tooltip goes, in window coordinates: centred above `anchor`, or below it where there is
 * no room above, and moved sideways as far as it takes to stay inside the window.
 */
export function tipPlacement(
  anchor: Box,
  tip: { width: number; height: number },
  viewport: { width: number; height: number },
): { left: number; top: number; below: boolean } {
  const above = anchor.top - GAP - tip.height
  const below = above < MARGIN
  const top = below ? anchor.top + anchor.height + GAP : above
  const centred = anchor.left + anchor.width / 2 - tip.width / 2
  const left = Math.max(MARGIN, Math.min(centred, viewport.width - MARGIN - tip.width))
  return { left, top, below }
}
