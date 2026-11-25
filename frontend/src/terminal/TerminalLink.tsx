import type { MouseEvent } from 'react'
import { openTerminal, terminalPath } from '../navigation'

/**
 * "Open terminal": a real link, so that it can also be opened in a new tab. `onOpen` is called
 * when it opens the Terminal here.
 */
export function TerminalLink({ taskId, onOpen }: { taskId: number; onOpen?: () => void }) {
  function open(event: MouseEvent) {
    // A modified click is left to the browser, for a new tab or window.
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    openTerminal(taskId)
    onOpen?.()
  }

  return (
    <a href={terminalPath(taskId)} onClick={open} style={{ justifySelf: 'start' }}>
      Open terminal
    </a>
  )
}
