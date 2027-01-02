/**
 * Where a key takes the focus in a list of choices with these labels, from the one at `from`: the
 * arrows by one, without going round, Home and End to the ends, and a typed letter to the next
 * choice that starts with it, going round. Null for a key that isn't the list's.
 */
export function choiceAfterKey(key: string, from: number, labels: string[]): number | null {
  const last = labels.length - 1
  if (key === 'ArrowDown') return Math.min(last, from + 1)
  if (key === 'ArrowUp') return Math.max(0, from - 1)
  if (key === 'Home') return 0
  if (key === 'End') return last
  if ([...key].length !== 1 || key === ' ') return null
  const typed = key.toLocaleLowerCase()
  for (let step = 1; step <= labels.length; step++) {
    const at = (from + step) % labels.length
    if (labels[at].toLocaleLowerCase().startsWith(typed)) return at
  }
  return from
}
