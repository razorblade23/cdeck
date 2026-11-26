import { useCallback, useState, type RefObject } from 'react'
import { isTextField } from '../shortcuts'
import type { Task } from '../tasks/api'
import { StopSession } from '../tasks/SessionControls'
import { ReadOnlyToggle } from '../terminal/ReadOnlyToggle'
import { hasNoSession } from '../terminal/status'
import { TerminalPane } from '../terminal/TerminalPane'
import type { ScreenHandle, Status } from '../terminal/TerminalScreen'
import { useCloseConfirmation } from '../terminal/useCloseConfirmation'

/**
 * The Terminal of the current Task's Session, with Stop and the read-only switch, behaving as on
 * the Terminal page, except that it keeps no screen of a Session that is over: `onOver` is called
 * then, and must be stable. It connects when mounted and disconnects when unmounted. There are no
 * keyboard shortcuts here: every key is Claude Code's. It takes the keys as it appears only if
 * `takesKeys` says then that the user asked for it, and no text field has them. `screen` is given
 * the screen's handle.
 */
export function FocusTerminal({
  task,
  screen,
  takesKeys,
  onOver,
}: {
  task: Task
  screen: RefObject<ScreenHandle | null>
  takesKeys: boolean
  onOver: () => void
}) {
  const [status, setStatus] = useState<Status | null>(null)
  const [readOnly, setReadOnly] = useState(false) // not kept: a reload is interactive again
  const [askedFor, setAskedFor] = useState(takesKeys)
  useCloseConfirmation(true)

  const showStatus = useCallback(
    (next: Status | null) => {
      setStatus(next)
      if (hasNoSession(next)) onOver()
    },
    [onOver],
  )

  /** The switch gives a new screen, which the user has asked for. */
  function switchReadOnly(next: boolean) {
    setAskedFor(true)
    setReadOnly(next)
  }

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
        <ReadOnlyToggle readOnly={readOnly} disabled={status !== null} onChange={switchReadOnly} />
        {/* After the answer, the next key goes to Claude Code again. */}
        <StopSession
          taskId={task.id}
          title={task.title}
          onAnswered={() => screen.current?.focus()}
        />
      </div>
      <TerminalPane
        ref={screen}
        taskId={task.id}
        readOnly={readOnly}
        status={status}
        onStatus={showStatus}
        shouldFocus={() => askedFor && !isTextField(document.activeElement)}
      />
    </>
  )
}
