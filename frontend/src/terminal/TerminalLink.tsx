import type { MouseEvent } from 'react'
import { navigate, terminalPath } from '../navigation'

/** "Open terminal": a real link, so that it can also be opened in a new tab. */
export function TerminalLink({ taskId }: { taskId: number }) {
  const path = terminalPath(taskId)

  function open(event: MouseEvent) {
    // A modified click is left to the browser, for a new tab or window.
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    navigate(path)
  }

  return (
    <a href={path} onClick={open} style={{ justifySelf: 'start' }}>
      Open terminal
    </a>
  )
}
