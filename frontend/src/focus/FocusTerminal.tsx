import { useCallback, useState, type RefObject } from 'react'
import type { Task } from '../tasks/api'
import { StopSession } from '../tasks/SessionControls'
import { hasNoSession } from '../terminal/status'
import { TerminalScreen, type ScreenHandle, type Status } from '../terminal/TerminalScreen'
import { Notice, ReadOnlyToggle } from '../terminal/TerminalView'
import { useCloseConfirmation } from '../terminal/useCloseConfirmation'

/**
 * The Terminal of the current Task's Session, with Stop and the read-only switch, behaving as on
 * the Terminal page, except that it keeps no screen of a Session that is over: `onOver` is called
 * then, and must be stable. It connects when mounted and disconnects when unmounted. There are no
 * keyboard shortcuts here: every key is Claude Code's. `screen` is given the screen's handle.
 */
export function FocusTerminal({
  task,
  screen,
  onOver,
}: {
  task: Task
  screen: RefObject<ScreenHandle | null>
  onOver: () => void
}) {
  const [status, setStatus] = useState<Status | null>(null)
  const [readOnly, setReadOnly] = useState(false) // not kept: a reload is interactive again
  useCloseConfirmation(true)

  const showStatus = useCallback(
    (next: Status | null) => {
      setStatus(next)
      if (hasNoSession(next)) onOver()
    },
    [onOver],
  )

  return (
    <>
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'flex-end',
          alignItems: 'center',
          gap: '1rem',
          padding: '0.25rem 1rem',
          borderTop: '1px solid #8884',
        }}
      >
        <ReadOnlyToggle readOnly={readOnly} disabled={status !== null} onChange={setReadOnly} />
        {/* After the answer, the next key goes to Claude Code again. */}
        <StopSession
          taskId={task.id}
          title={task.title}
          onAnswered={() => screen.current?.focus()}
        />
      </div>
      <div style={{ position: 'relative', flex: 1, minHeight: 0, padding: 4 }}>
        <TerminalScreen ref={screen} taskId={task.id} readOnly={readOnly} onStatus={showStatus} />
        {status && <Notice status={status} />}
      </div>
    </>
  )
}
