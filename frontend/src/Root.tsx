import { useLiveUpdates } from './api/useLiveUpdates'
import App from './App'
import { useTerminalTaskId } from './navigation'
import { useWaitingTitle } from './tasks/useWaitingTitle'
import { TerminalView } from './terminal/TerminalView'

/**
 * The board or a Terminal, by the address. The board is unmounted while a Terminal is open, so
 * that none of its keyboard shortcuts take keys meant for Claude Code.
 */
export function Root() {
  useLiveUpdates() // here, which stays mounted, so that a page holds one stream throughout
  useWaitingTitle() // here too, so that the title keeps its count on the board and in a Terminal
  const taskId = useTerminalTaskId()
  return taskId === null ? <App /> : <TerminalView key={taskId} taskId={taskId} />
}
