import type { Status } from './TerminalScreen'

/**
 * Whether there is no Session to show or wait for: it is known to be over, there never was one, or
 * there is no such Task.
 */
export function hasNoSession(status: Status | null): boolean {
  return status !== null && status.kind !== 'reconnecting'
}

/**
 * Whether an ended Terminal is to open the Session its Task has got elsewhere. That takes the
 * Task's data to be read after the status became an ended one (`endedAt`, as `Date.now()` gave it,
 * and `updatedAt` the same of the data), as what was read before may still be of the Session that
 * has just ended. And it takes no opening of a Session from this page under way, which opens its
 * own.
 */
export function shouldOpenNewSession(args: {
  status: Status | null
  endedAt: number | null
  hasSession: boolean | null | undefined
  updatedAt: number
  opening: boolean
}): boolean {
  const { status, endedAt, hasSession, updatedAt, opening } = args
  return (
    hasNoSession(status) &&
    status?.kind !== 'task_not_found' &&
    endedAt !== null &&
    hasSession === true &&
    updatedAt > endedAt &&
    !opening
  )
}
