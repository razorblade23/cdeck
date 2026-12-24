/**
 * The words of the line over Done and of its button, or null when Done holds no more than `limit`
 * Cards, which then all show and need no line.
 */
export function doneRange(
  limit: number,
  total: number,
  shown: { showsAll: boolean; loading: boolean },
): { words: string; button: string } | null {
  if (total <= limit) return null
  return {
    words: shown.showsAll ? `All ${total}` : `Last ${limit} of ${total}`,
    button: shown.loading ? 'Loading…' : shown.showsAll ? `Show last ${limit}` : 'Show all',
  }
}
