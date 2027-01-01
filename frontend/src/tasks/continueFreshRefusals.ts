import { useLayoutEffect, useRef } from 'react'
import { isUnderWay, type ContinueFreshOf } from './continueFresh'

/** What is used here of the mutation of a press, a Cancel or a Send of the Note. */
type Request = { isError: boolean; reset: () => void }

/**
 * Forgets a refused Cancel or Send once what it was about has ended, so that it is neither left on
 * show nor back with the next one, and a refused press once a later Continue fresh has started,
 * whether or not it was seen under way.
 * `taskId` is the Task pressed on, and `sessions` the live ones, with none to go by while they
 * can't be read.
 */
export function useForgetEndedRefusals(
  sessions: (ContinueFreshOf & { task_id: number })[] | null | undefined,
  taskId: number | undefined,
  {
    isError: pressRefused,
    reset: forgetPress,
    submittedAt,
  }: Request & { submittedAt: number },
  { isError: cancelRefused, reset: forgetCancel }: Request,
  { isError: sendRefused, reset: forgetSend }: Request,
) {
  const session = sessions?.find((s) => s.task_id === taskId)
  const underWay = !!session && isUnderWay(session)
  const cancelOver = !!sessions && !underWay
  const sendOver = !!sessions && session?.continue_fresh.progress?.state !== 'note_not_sent'
  const listed = session?.continue_fresh.progress?.pressed_at
  // The one listed as the press was made. `submittedAt` is new with each press, also with one
  // refused so quickly that it is never drawn as pending.
  const atPress = useRef({ submittedAt, listed })
  // cdeck lists a press as under way while it types the prompt, so the page can still have that one
  // when the press is refused. A later one is one under way after none was, or one that is over
  // and wasn't listed as the press was made. The press's own is not left once it is refused.
  const noneSinceRefused = useRef(false)
  useLayoutEffect(() => {
    if (atPress.current.submittedAt !== submittedAt) atPress.current = { submittedAt, listed }
    if (!pressRefused) noneSinceRefused.current = false
    else if (sessions && !underWay) {
      noneSinceRefused.current = true
      if (listed && listed !== atPress.current.listed) forgetPress()
    } else if (underWay && noneSinceRefused.current) forgetPress()
  }, [submittedAt, listed, pressRefused, sessions, underWay, forgetPress])
  useLayoutEffect(() => {
    if (cancelRefused && cancelOver) forgetCancel()
    if (sendRefused && sendOver) forgetSend()
  }, [cancelRefused, cancelOver, forgetCancel, sendRefused, sendOver, forgetSend])
}
