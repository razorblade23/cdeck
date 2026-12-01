import { useLiveUpdates } from './api/useLiveUpdates'
import App from './App'
import { FocusView } from './focus/FocusView'
import { useIsFocusView, useTerminalTaskId } from './navigation'
import { useWaitingTitle } from './tasks/useWaitingTitle'
import { TerminalView } from './terminal/TerminalView'
import { DispatchSheetHost } from './workflows/DispatchSheet'
import { RunDrawerHost } from './workflows/RunDrawer'

/**
 * The board, the Focus view or a Terminal, by the address. The board is unmounted while another
 * is open, so that none of its keyboard shortcuts take keys meant for Claude Code.
 */
export function Root() {
  useLiveUpdates() // here, which stays mounted, so that a page holds one stream throughout
  useWaitingTitle() // here too, so that the title keeps its count on every page
  const taskId = useTerminalTaskId()
  const focusView = useIsFocusView()
  if (taskId !== null) return <TerminalView key={taskId} taskId={taskId} />
  if (focusView) return <FocusView />
  return (
    <>
      <App />
      <DispatchSheetHost />
      <RunDrawerHost />
    </>
  )
}
