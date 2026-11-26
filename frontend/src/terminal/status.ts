import type { Status } from './TerminalScreen'

/**
 * Whether there is no Session to show or wait for: it is known to be over, there never was one, or
 * there is no such Task.
 */
export function hasNoSession(status: Status | null): boolean {
  return status !== null && status.kind !== 'reconnecting'
}
