// The `.ts` extension lets node's test runner load this file.
import { ApiError } from '../api/client.ts'

/** What a save may be told to do all the same, each only after you were told why it wasn't. */
export type SaveConsent = {
  overwrite?: boolean
  save_anyway?: boolean
  confirm_widening?: boolean
}

export type SaveRefusal = {
  kind: 'changed' | 'invalid' | 'widening' | 'failed'
  message: string
  /** What the save widens, for a `widening` one. */
  changes?: string[]
  /** The consent to save again with, or null where saving again can't be agreed to. */
  retry: SaveConsent | null
}

/** Why a save made with `consent` was refused, and what agreeing to would try next. */
export function saveRefusal(error: unknown, consent: SaveConsent): SaveRefusal {
  const message = error instanceof Error ? error.message : String(error)
  const reason = error instanceof ApiError ? error.reason : undefined
  if (reason === 'file_changed') {
    // What was confirmed was listed against the file as it was, so it is asked again.
    const agreed = { ...consent }
    delete agreed.confirm_widening
    return { kind: 'changed', message, retry: { ...agreed, overwrite: true } }
  }
  if (reason === 'unconfirmed_widening') {
    const found = (error as ApiError).data?.changes
    return {
      kind: 'widening',
      message,
      changes: Array.isArray(found) ? found.map(String) : [],
      retry: { ...consent, confirm_widening: true },
    }
  }
  if (reason === 'invalid_workflow') {
    const found = (error as ApiError).data?.error
    return {
      kind: 'invalid',
      message: typeof found === 'string' ? found : message,
      retry: { ...consent, save_anyway: true },
    }
  }
  return { kind: 'failed', message, retry: null }
}
