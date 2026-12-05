import { useEffect } from 'react'
import { setLeaveGuard } from '../leaveGuard'
import { useCloseConfirmation } from '../terminal/useCloseConfirmation'

/**
 * While `unsaved`, ask before the changes are lost: by closing or reloading the page, or by
 * going elsewhere in the app.
 */
export function useLeaveGuard(unsaved: boolean) {
  useCloseConfirmation(unsaved)
  useEffect(() => {
    if (!unsaved) return
    return setLeaveGuard(() => window.confirm('Leave and lose your unsaved changes?'))
  }, [unsaved])
}
