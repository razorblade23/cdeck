/** Moves the item at `from` to `to`, shifting those between; the same list if either is outside it. */
export function moveItem<T>(items: T[], from: number, to: number): T[] {
  const inside = (place: number) => Number.isInteger(place) && place >= 0 && place < items.length
  if (!inside(from) || !inside(to) || from === to) return items
  const next = [...items]
  const [item] = next.splice(from, 1)
  next.splice(to, 0, item)
  return next
}

/** The next free key for an item of a draft list: they keep an item's identity as its name changes. */
export function nextKey(items: { key: number }[]): number {
  return items.reduce((highest, item) => Math.max(highest, item.key), 0) + 1
}

/** A name that no item of `taken` has: `base`, then `base-2`, `base-3` and so on. */
export function freeName(base: string, taken: string[]): string {
  if (!taken.includes(base)) return base
  for (let n = 2; ; n++) {
    if (!taken.includes(`${base}-${n}`)) return `${base}-${n}`
  }
}
