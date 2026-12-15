import { useCallback, useState, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { useNarrowScreen } from '../layout'
import { isTextField } from '../shortcuts'
import type { Task } from '../tasks/api'
import { StopSession } from '../tasks/SessionControls'
import { ReadOnlyToggle } from '../terminal/ReadOnlyToggle'
import { hasNoSession } from '../terminal/status'
import { TerminalPane } from '../terminal/TerminalPane'
import type { ScreenHandle, Status } from '../terminal/TerminalScreen'
import { useCloseConfirmation } from '../terminal/useCloseConfirmation'
import { useKeyboardOpen } from '../terminal/useKeyboardOpen'

/**
 * The Terminal of the current Task's Session, with Stop and the read-only switch, behaving as on
 * the Terminal page, except that it keeps no screen of a Session that is over: `onOver` is called
 * then, and must be stable. It connects when mounted and disconnects when unmounted. There are no
 * keyboard shortcuts here: every key is Claude Code's. It takes the keys as it appears only if
 * `takesKeys` says then that the user asked for it, and no text field has them. `screen` is given
 * the screen's handle. While the on-screen keyboard is open, of Stop and the switch only the
 * read-only warning is left.
 *
 * Stop and the switch are a row of their own above the Terminal. In the phone layout they are
 * icons, put into `controlsSlot`, an element of the title row, and none are shown before it is
 * there.
 */
export function FocusTerminal({
  task,
  screen,
  takesKeys,
  onOver,
  controlsSlot,
}: {
  task: Task
  screen: RefObject<ScreenHandle | null>
  takesKeys: boolean
  onOver: () => void
  controlsSlot: HTMLElement | null
}) {
  const [status, setStatus] = useState<Status | null>(null)
  const [readOnly, setReadOnly] = useState(false) // not kept: a reload is interactive again
  const [askedFor, setAskedFor] = useState(takesKeys)
  useCloseConfirmation(true)
  const keyboardOpen = useKeyboardOpen()
  const narrow = useNarrowScreen()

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

  const controls = (
    <>
      <ReadOnlyToggle
        readOnly={readOnly}
        disabled={status !== null}
        onChange={switchReadOnly}
        warningOnly={keyboardOpen}
        icon={narrow}
      />
      {/* Hidden rather than removed, so that a refusal to Stop stays said. */}
      <div style={{ display: keyboardOpen ? 'none' : 'contents' }}>
        {/* After the answer, the next key goes to Claude Code again. */}
        <StopSession
          taskId={task.id}
          title={task.title}
          agent={task.agent}
          onAnswered={() => screen.current?.focus()}
          icon={narrow}
        />
      </div>
    </>
  )

  return (
    <>
      {narrow ? (
        controlsSlot && createPortal(controls, controlsSlot)
      ) : (
        <div className="terminal-controls" hidden={keyboardOpen && !readOnly}>
          {controls}
        </div>
      )}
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
