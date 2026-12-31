import { useEffect, useEffectEvent, useState } from 'react'
import { onIntakeRequest, takeIntakeRequest } from './intakeOpen'

/**
 * Whether the Board of this Project shows Intake unfolded: folded at first, and open once it is
 * asked for with `openIntake`, before the Board is there or while it is. `onAsked` runs then, for
 * the phone layout's tab.
 */
export function useIntakeOpen(projectId: number, onAsked: () => void) {
  const [open, setOpen] = useState(false)
  const take = useEffectEvent(() => {
    if (!takeIntakeRequest(projectId)) return
    setOpen(true)
    onAsked()
  })
  useEffect(() => {
    queueMicrotask(take) // after the effect, as it changes state
    return onIntakeRequest(take)
  }, [projectId])
  return [open, setOpen] as const
}
