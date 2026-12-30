/** Which Task the Board's panel shows while the one asked for is read. Pure, so it is tested. */

type BoardTask = { id: number; project_id: number }

/** The read of the Task asked for by its id, for one the Board does not list. */
type Reading<T> = { data: T | undefined; isPending: boolean; error: Error | null }

export type OpenedTask<T> = {
  /** The Task last read for the panel: kept, to stand in while another is read. */
  openedFrom: T | undefined
  /** The Task the panel shows, if there is one. */
  shown: T | undefined
  /** Whether `shown` is not the Task asked for, which is still being read. */
  loadingAnother: boolean
  /** The Task asked for could not be read: the one to go back to, and why. */
  failed: { backTo: number; reason: string } | null
}

export function pickOpenedTask<T extends BoardTask>({
  openId,
  projectId,
  boardRead,
  listed,
  reading,
  lastRead,
}: {
  openId: number | null
  projectId: number
  /** Whether the Board has been read: before that no Task shows. */
  boardRead: boolean
  /** The Task asked for, if the Board lists it. */
  listed: T | undefined
  reading: Reading<T>
  /** `openedFrom` as it was last. */
  lastRead: T | undefined
}): OpenedTask<T> {
  const own = reading.data?.project_id === projectId ? reading.data : undefined
  const read = boardRead ? (listed ?? own) : undefined
  const openedFrom = openId === null ? undefined : (read ?? lastRead)
  const shown = read ?? (boardRead && reading.isPending ? openedFrom : undefined)
  const loadingAnother = shown !== undefined && shown.id !== openId
  // Not when it is the Task on screen that can't be read: that one closes.
  const settled = boardRead && openId !== null && read === undefined && !reading.isPending
  const failed =
    settled && openedFrom !== undefined && openedFrom.id !== openId
      ? {
          backTo: openedFrom.id,
          reason: reading.error?.message ?? 'It belongs to another Project.',
        }
      : null
  return { openedFrom, shown, loadingAnother, failed }
}
