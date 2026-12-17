import { useEffect } from 'react'
import { setLeaveGuard } from '../leaveGuard'
import { useCloseConfirmation } from '../terminal/useCloseConfirmation'

/**
 * While `unsaved`, ask before what is unsaved is lost: by closing or reloading the page, or by
 * going elsewhere in the app, which asks `question`.
 */
export function useLeaveGuard(
  unsaved: boolean,
  question = 'Leave and lose your unsaved changes?',
) {
  useCloseConfirmation(unsaved)
  useEffect(() => {
    if (!unsaved) return
    return setLeaveGuard(() => window.confirm(question))
  }, [unsaved, question])
}
