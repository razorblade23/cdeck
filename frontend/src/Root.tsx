import { useLiveUpdates } from './api/useLiveUpdates'
import App from './App'
import { useTrackRuns } from './prototype/install'
import { RunOverlay } from './prototype/mounts'
import { FocusView } from './focus/FocusView'
import { useIsFocusView, useTerminalTaskId } from './navigation'
import { useWaitingTitle } from './tasks/useWaitingTitle'
import { TerminalView } from './terminal/TerminalView'

/**
 * The board, the Focus view or a Terminal, by the address. The board is unmounted while another
 * is open, so that none of its keyboard shortcuts take keys meant for Claude Code.
 */
export function Root() {
  useLiveUpdates() // here, which stays mounted, so that a page holds one stream throughout
  useWaitingTitle() // here too, so that the title keeps its count on every page
  useTrackRuns()
  const taskId = useTerminalTaskId()
  const focusView = useIsFocusView()
  if (taskId !== null) return <TerminalView key={taskId} taskId={taskId} />
  return (
    <>
      {focusView ? <FocusView /> : <App />}
      <RunOverlay />
    </>
  )
}
