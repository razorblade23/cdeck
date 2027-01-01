/**
 * Keeps the focus by a Task's Card in Intake (ADR-0082): after its Take on was accepted, and when
 * the Card that has it leaves Intake. Never the document's body while the Board is on screen.
 */

/**
 * Focuses the first of these that is on screen: the Task's Card in Intake, those of `neighbours`,
 * the Task's Card where it is now, any Card in Intake, what opens Intake, and Next. Returns what
 * took the focus. The page is not scrolled.
 */
export function focusInIntake(
  taskId: number,
  neighbours: readonly number[] = [],
): HTMLElement | null {
  const inIntake = (id: number) => `.board .intake-card[data-task-id="${id}"] .card-title`
  const places = [
    inIntake(taskId),
    ...neighbours.map(inIntake),
    `.board .card[data-task-id="${taskId}"] .card-title`,
    '.board .intake-card .card-title',
    '.board .intake-toggle', // the wide layout's
    '.board .column-tab[data-tab="intake"]', // the phone's
    '.board .column-tab[data-tab="next"]',
    '.board [data-column="next"] .column-add',
  ]
  for (const place of places) {
    const element = document.querySelector<HTMLElement>(place)
    if (!element) continue
    element.focus({ preventScroll: true })
    // One out of sight doesn't take it.
    if (document.activeElement === element) return element
  }
  return null
}

/**
 * For a Card in Intake, as the clean-up that runs before it is taken out of the page: one that has
 * the focus hands it to the Card that took its place.
 */
export function handOnFocus(card: Element, taskId: number) {
  return () => {
    if (!card.contains(document.activeElement)) return
    const cards = [...(card.parentElement?.children ?? [])]
    const at = cards.indexOf(card)
    // Those after it, then those before it, the nearest first.
    const neighbours = [...cards.slice(at + 1), ...cards.slice(0, at).reverse()].map((one) =>
      Number(one.getAttribute('data-task-id')),
    )
    // Once the page has been drawn without it.
    queueMicrotask(() => {
      if (document.activeElement !== document.body) return
      const focused = focusInIntake(taskId, neighbours)
      // Where its ring shows, it is in view; else a reading doesn't move your page.
      if (focused?.matches(':focus-visible')) focused.scrollIntoView({ block: 'nearest' })
    })
  }
}
