import { useLayoutEffect, useRef } from 'react'
import { isUnderWay, type ContinueFreshOf } from './continueFresh'

/** What is used here of the mutation of a press, a Cancel or a Send of the Note. */
type Request = { isError: boolean; reset: () => void }

/**
 * Forgets a refused Cancel or Send once what it was about has ended, so that it is neither left on
 * show nor back with the next one, and a refused press once one that was under way since, as from
 * another page, has ended. `taskId` is the Task pressed on, and `sessions` the live ones,
 * with none to go by while they can't be read.
 */
export function useForgetEndedRefusals(
  sessions: (ContinueFreshOf & { task_id: number })[] | null | undefined,
  taskId: number | undefined,
  { isError: pressRefused, reset: forgetPress }: Request,
  { isError: cancelRefused, reset: forgetCancel }: Request,
  { isError: sendRefused, reset: forgetSend }: Request,
) {
  const session = sessions?.find((s) => s.task_id === taskId)
  const listed = !!sessions
  const underWay = !!session && isUnderWay(session)
  const cancelOver = listed && !underWay
  const sendOver = !!sessions && session?.continue_fresh.progress?.state !== 'note_not_sent'
  // Whether one was under way when the Sessions could last be read. A press is refused with none
  // under way, so that there is none now says nothing of it by itself.
  const wasUnderWay = useRef(false)
  useLayoutEffect(() => {
    if (pressRefused && cancelOver && wasUnderWay.current) forgetPress()
    if (cancelRefused && cancelOver) forgetCancel()
    if (sendRefused && sendOver) forgetSend()
    if (listed) wasUnderWay.current = underWay
  }, [
    listed,
    underWay,
    pressRefused,
    forgetPress,
    cancelRefused,
    cancelOver,
    forgetCancel,
    sendRefused,
    sendOver,
    forgetSend,
  ])
}
