import { useCallback, useState, type RefObject } from 'react'
import { useRefetchBoards, type NowTask } from '../tasks/api'
import type { ScreenHandle } from '../terminal/TerminalScreen'
import { HandoffNoteSection } from '../tasks/HandoffNote'
import type { NoteDrafts } from '../tasks/noteDrafts'
import { SessionControls, SessionError } from '../tasks/SessionControls'
import { SessionStateMarker } from '../tasks/SessionStateMarker'
import { StopOnDoneDialog } from '../tasks/StopOnDoneDialog'
import { useSessionOpening } from '../tasks/useSessionOpening'
import { FocusTerminal } from './FocusTerminal'

type Props = {
  task: NowTask
  /** When `task` was read from the server. */
  readAt: number
  /** Move the Task to Done, stopping its Session or leaving it running. */
  onFinish: (stopSession: boolean) => void
  /** While a move to Done is under way. */
  finishDisabled: boolean
  /** Given the Terminal's handle. */
  screen: RefObject<ScreenHandle | null>
  /** Whether, as this appears, the user has asked to see the Task, so its Terminal takes the keys. */
  takesKeys: boolean
  noteDrafts: NoteDrafts
}

/**
 * The current Task: its title and Project, its Session state, its Handoff note and, behind a
 * toggle, its body and Issue link, with the Done button. Below them is the live Session's
 * Terminal, or else the buttons that Start or Resume one. A Terminal takes the keys if it comes
 * with this on the user's asking, or of a Start or Resume asked for here, and never otherwise.
 */
export function CurrentTask({
  task,
  readAt,
  screen,
  takesKeys,
  noteDrafts,
  onFinish,
  finishDisabled,
}: Props) {
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [askingStop, setAskingStop] = useState(false)
  // Whether the user has asked for the Terminal: the one this comes with, or one of a Session
  // opened from here. Once it has gone, no longer.
  const [askedFor, setAskedFor] = useState(takesKeys && task.has_session === true)
  // A Session opened from here shows by itself, once the board says it is live.
  const { opening, dialogs, refusal } = useSessionOpening(() => setAskedFor(true))
  const { live, onOver } = useLiveSession(task.has_session, readAt)
  const [wasLive, setWasLive] = useState(live)
  if (live !== wasLive) {
    setWasLive(live)
    if (!live) setAskedFor(false)
  }

  function cancelDone() {
    setAskingStop(false)
    screen.current?.focus() // so that the next key goes to Claude Code again
  }

  return (
    <>
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          gap: '0.5rem 1rem',
          padding: '0.75rem 1rem',
        }}
      >
        <h1 style={{ fontSize: '1.1rem', margin: 0, minWidth: 0, overflowWrap: 'anywhere' }}>
          <span style={{ fontWeight: 'normal' }}>{task.project_name} · </span>
          {task.title}
        </h1>
        {live && task.has_session && <SessionStateMarker session={task} />}
        <div style={{ display: 'flex', gap: '0.5rem', marginLeft: 'auto' }}>
          <button aria-expanded={detailsOpen} onClick={() => setDetailsOpen((open) => !open)}>
            {detailsOpen ? 'Hide details' : 'Show details'}
          </button>
          {/* With a live Session, asked before the move is made, as on the board. */}
          <button
            disabled={finishDisabled}
            onClick={() => (task.has_session ? setAskingStop(true) : onFinish(false))}
          >
            Done
          </button>
        </div>
      </div>
      {/* In the same place with and without a Terminal, so that a draft of the note outlives the
          Session. Above a Terminal it takes only part of the window. */}
      <div
        style={{
          display: 'grid',
          alignContent: 'start',
          gap: '0.75rem',
          padding: '0 1rem 0.75rem',
          overflowY: 'auto',
          flexShrink: live ? 0 : 1,
          maxHeight: live ? '35%' : undefined,
        }}
      >
        <HandoffNoteSection task={task} drafts={noteDrafts} />
        {detailsOpen && <Details task={task} />}
      </div>
      {live ? (
        <FocusTerminal
          task={task}
          screen={screen}
          takesKeys={askedFor || opening.pending !== null}
          onOver={onOver}
        />
      ) : (
        <div style={{ padding: '0 1rem 1rem', justifyItems: 'start', display: 'grid' }}>
          {/* A Session known to be over is no longer offered, even before the board says so. */}
          {task.has_session !== true && <SessionControls task={task} opening={opening} />}
          {refusal && <SessionError {...refusal} />}
        </div>
      )}
      {dialogs}
      {askingStop && (
        <StopOnDoneDialog
          title={task.title}
          onCancel={cancelDone}
          onConfirm={(stopSession) => {
            setAskingStop(false)
            onFinish(stopSession)
          }}
        />
      )}
    </>
  )
}

/**
 * Whether to show the Task's Terminal. While the Sessions can't be queried, what was last known
 * stands, so that a Terminal stays. `onOver` says that the Terminal has found its Session over:
 * it goes at once, and the board is read again, which alone can bring one back.
 */
function useLiveSession(hasSession: boolean | null, readAt: number) {
  const [known, setKnown] = useState(hasSession === true)
  if (hasSession !== null && hasSession !== known) setKnown(hasSession)
  const [overAt, setOverAt] = useState<number | null>(null)
  const refetchBoards = useRefetchBoards()
  const onOver = useCallback(() => {
    setOverAt(Date.now())
    refetchBoards()
  }, [refetchBoards])
  return { live: (hasSession ?? known) && (overAt === null || readAt > overAt), onOver }
}

function Details({ task }: { task: NowTask }) {
  return (
    <section aria-label="Task details" style={{ display: 'grid', gap: '0.5rem' }}>
      {task.issue_url && (
        <a
          href={task.issue_url}
          target="_blank"
          rel="noreferrer"
          style={{ color: 'LinkText', justifySelf: 'start' }}
        >
          Issue #{task.issue_number} on GitHub
        </a>
      )}
      <p style={{ margin: 0, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
        {task.body || <em>This Task has no body.</em>}
      </p>
    </section>
  )
}
