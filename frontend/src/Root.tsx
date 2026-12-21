import { useLiveUpdates } from './api/useLiveUpdates'
import App from './App'
import { FocusView } from './focus/FocusView'
import { usePanes } from './layout'
import { useIsFocusView, useIsWorkflowsPage, useRunPageId, useTerminalTaskId } from './navigation'
import { useWaitingTitle } from './tasks/useWaitingTitle'
import { TerminalView } from './terminal/TerminalView'
import { DispatchSheetHost } from './workflows/DispatchSheet'
import { RunChildrenHost } from './workflows/RunChildrenDialog'
import { RunNextHost } from './workflows/RunNextDialog'
import { RunPageHost } from './workflows/RunPage'

/**
 * The Desk, the Board and the Workflows page (all of them `App`, whose header stays while you go
 * between them), the Focus view, a Run's page or a Terminal, by the address. `App` is unmounted while
 * another is open, so that none of its keyboard shortcuts take keys meant for Claude Code.
 */
export function Root() {
  useLiveUpdates() // here, which stays mounted, so that a page holds one stream throughout
  useWaitingTitle() // here too, so that the title keeps its count on every page
  const taskId = useTerminalTaskId()
  const focusView = useIsFocusView()
  const workflowsPage = useIsWorkflowsPage()
  const panes = usePanes()
  // In two or three panes a Run is the Desk's middle pane, so its address shows the Desk.
  const runPage = useRunPageId() !== null && panes === 1
  if (taskId !== null) return <TerminalView key={taskId} taskId={taskId} />
  if (focusView) return <FocusView />
  if (runPage) return <RunPageHost />
  return (
    <>
      <App />
      {/* Opened from a Card, and so not on the Workflows page. */}
      {!workflowsPage && (
        <>
          <DispatchSheetHost />
          <RunChildrenHost />
          <RunNextHost />
        </>
      )}
    </>
  )
}
