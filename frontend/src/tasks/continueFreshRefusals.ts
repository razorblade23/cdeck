import { useLayoutEffect } from 'react'
import { isUnderWay, type ContinueFreshOf } from './continueFresh'

/** What is used here of the mutation of a Cancel or a Send of the Note. */
type Request = { isError: boolean; reset: () => void }

/**
 * Forgets a refused Cancel or Send once what it was about has ended, so that it is neither left on
 * show nor back with the next one. `taskId` is the Task pressed on, and `sessions` the live ones,
 * with none to go by while they can't be read.
 */
export function useForgetEndedRefusals(
  sessions: (ContinueFreshOf & { task_id: number })[] | null | undefined,
  taskId: number | undefined,
  { isError: cancelRefused, reset: forgetCancel }: Request,
  { isError: sendRefused, reset: forgetSend }: Request,
) {
  const session = sessions?.find((s) => s.task_id === taskId)
  const cancelOver = !!sessions && !(session && isUnderWay(session))
  const sendOver = !!sessions && session?.continue_fresh.progress?.state !== 'note_not_sent'
  useLayoutEffect(() => {
    if (cancelRefused && cancelOver) forgetCancel()
    if (sendRefused && sendOver) forgetSend()
  }, [cancelRefused, cancelOver, forgetCancel, sendRefused, sendOver, forgetSend])
}
