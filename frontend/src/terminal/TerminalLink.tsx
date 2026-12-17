import type { MouseEvent } from 'react'
import { IconButton } from '../IconButton'
import { Icon } from '../icons'
import { openTerminal, terminalPath } from '../navigation'

/**
 * "Open terminal": a real link, so that it can also be opened in a new tab. `onOpen` is called
 * when it is followed here. `showInPlace` is asked first: true says that the present page now
 * shows the Session itself, so the Terminal page is not opened.
 */
export function TerminalLink({
  taskId,
  onOpen,
  showInPlace,
  icon,
  prominent,
}: {
  taskId: number
  onOpen?: () => void
  showInPlace?: (taskId: number) => boolean
  /** As an icon, for a Card's action bar. */
  icon?: boolean
  /** As the main button, for the Task panel. */
  prominent?: boolean
}) {
  function open(event: MouseEvent) {
    // A modified click is left to the browser, for a new tab or window.
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    if (!showInPlace?.(taskId)) openTerminal(taskId)
    onOpen?.()
  }

  if (icon) {
    return <IconButton icon="terminal" label="Open terminal" href={terminalPath(taskId)} onClick={open} />
  }

  if (prominent) {
    return (
      <a href={terminalPath(taskId)} onClick={open} className="panel-primary">
        <Icon name="terminal" />
        Open terminal
      </a>
    )
  }

  return (
    <a href={terminalPath(taskId)} onClick={open} style={{ justifySelf: 'start' }}>
      Open terminal
    </a>
  )
}
