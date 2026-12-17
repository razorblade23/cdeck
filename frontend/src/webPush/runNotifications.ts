/** What following a Notification of a Run says: which Run's page to open. Pure, so it is tested. */

/** What the service worker sends the page it picked for a tapped Notification of a Run. */
export type OpenRunMessage = {
  type: 'open-run'
  runId: number
  /** `time-limit` where it should land on the running step's time and its buttons. */
  focus?: string
}

function isRunId(value: unknown): value is number {
  return Number.isSafeInteger(value) && (value as number) > 0
}

export function isOpenRunMessage(data: unknown): data is OpenRunMessage {
  if (typeof data !== 'object' || data === null) return false
  const { type, runId } = data as Partial<Record<keyof OpenRunMessage, unknown>>
  return type === 'open-run' && isRunId(runId)
}
