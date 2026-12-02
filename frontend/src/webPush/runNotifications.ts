/** What following a Notification of a Run says: which Run's drawer to open. Pure, so it is tested. */

/** What the service worker sends the page it picked for a tapped Notification of a Run. */
export type OpenRunMessage = { type: 'open-run'; runId: number }

function isRunId(value: unknown): value is number {
  return Number.isSafeInteger(value) && (value as number) > 0
}

export function isOpenRunMessage(data: unknown): data is OpenRunMessage {
  if (typeof data !== 'object' || data === null) return false
  const { type, runId } = data as Partial<Record<keyof OpenRunMessage, unknown>>
  return type === 'open-run' && isRunId(runId)
}

/** The query of the address the service worker opens a new window at for a Run: `/?run=7`. */
export const RUN_QUERY = 'run'

/** The Run a page address names, as `/?run=7` does, or null. */
export function runIdOfSearch(search: string): number | null {
  const text = new URLSearchParams(search).get(RUN_QUERY)
  if (text === null || !/^\d+$/.test(text)) return null
  const id = Number(text)
  return isRunId(id) ? id : null
}
