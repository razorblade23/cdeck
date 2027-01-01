import { useLayoutEffect, useRef } from 'react'
import { isUnderWay, type ContinueFreshOf } from './continueFresh'

/** What is used here of the mutation of a press, a Cancel or a Send of the Note. */
type Request = { isError: boolean; reset: () => void }

/**
 * Forgets a refused Cancel or Send once what it was about has ended, so that it is neither left on
 * show nor back with the next one, and a refused press once a later Continue fresh has started.
 * `taskId` is the Task pressed on, and `sessions` the live ones, with none to go by while they
 * can't be read.
 */
export function useForgetEndedRefusals(
  sessions: (ContinueFreshOf & { task_id: number })[] | null | undefined,
  taskId: number | undefined,
  { isError: pressRefused, reset: forgetPress }: Request,
  { isError: cancelRefused, reset: forgetCancel }: Request,
  { isError: sendRefused, reset: forgetSend }: Request,
) {
  const session = sessions?.find((s) => s.task_id === taskId)
  const underWay = !!session && isUnderWay(session)
  const cancelOver = !!sessions && !underWay
  const sendOver = !!sessions && session?.continue_fresh.progress?.state !== 'note_not_sent'
  // cdeck lists a press as under way while it types the prompt, so the page can still have that one
  // when the press is refused. Only one under way after none was is a later one.
  const noneSinceRefused = useRef(false)
  useLayoutEffect(() => {
    if (!pressRefused) noneSinceRefused.current = false
    else if (sessions && !underWay) noneSinceRefused.current = true
    else if (underWay && noneSinceRefused.current) forgetPress()
  }, [pressRefused, sessions, underWay, forgetPress])
  useLayoutEffect(() => {
    if (cancelRefused && cancelOver) forgetCancel()
    if (sendRefused && sendOver) forgetSend()
  }, [cancelRefused, cancelOver, forgetCancel, sendRefused, sendOver, forgetSend])
}
