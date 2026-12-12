import { useLiveUpdates } from './api/useLiveUpdates'
import App from './App'
import { FocusView } from './focus/FocusView'
import { useIsFocusView, useIsWorkflowsPage, useRunPageId, useTerminalTaskId } from './navigation'
import { useWaitingTitle } from './tasks/useWaitingTitle'
import { WorkflowsPage } from './workflowsPage/WorkflowsPage'
import { TerminalView } from './terminal/TerminalView'
import { DispatchSheetHost } from './workflows/DispatchSheet'
import { RunPageHost } from './workflows/RunPage'

/**
 * The board, the Focus view, a Run's page or a Terminal, by the address. The board is unmounted while another
 * is open, so that none of its keyboard shortcuts take keys meant for Claude Code.
 */
export function Root() {
  useLiveUpdates() // here, which stays mounted, so that a page holds one stream throughout
  useWaitingTitle() // here too, so that the title keeps its count on every page
  const taskId = useTerminalTaskId()
  const focusView = useIsFocusView()
  const workflowsPage = useIsWorkflowsPage()
  const runPage = useRunPageId() !== null
  if (taskId !== null) return <TerminalView key={taskId} taskId={taskId} />
  if (focusView) return <FocusView />
  if (runPage) return <RunPageHost />
  if (workflowsPage) return <WorkflowsPage />
  return (
    <>
      <App />
      <DispatchSheetHost />
    </>
  )
}
