import { TerminalLink } from '../terminal/TerminalLink'
import {
  launchOutput,
  sessionOffer,
  useStopSession,
  type OpenSessionRequest,
  type Task,
} from './api'
import { CopyableText } from './CopyableText'
import { SessionStateMarker } from './SessionStateMarker'

/** What a Card or panel needs to offer Start and Resume. */
export type Opening = {
  /** The Start or Resume under way, if any; no other can be asked for meanwhile. */
  pending: OpenSessionRequest | null
  onOpenSession: (task: Pick<Task, 'id' | 'project_id'>, resume: boolean) => void
}

/**
 * A Task's Session, on its Card and in its panel: its Session state with the link to its
 * Terminal, the command that joins it and Stop, or else Start, or Resume and Start fresh for a Task
 * with a previous conversation. A Task in Done offers neither of those. When the Sessions can't be
 * queried, they are still offered and the refusal says why. `onCard`, for the shorter Card, leaves
 * the command out and puts the link and Stop on one row.
 */
export function SessionControls({
  task,
  opening,
  onCard,
}: {
  task: Task
  opening: Opening
  onCard?: boolean
}) {
  if (task.has_session) {
    const link = <TerminalLink taskId={task.id} />
    const stop = <StopSession taskId={task.id} title={task.title} />
    return (
      <div style={{ fontSize: '0.85rem', display: 'grid', gap: 4 }}>
        <SessionStateMarker session={task} />
        {onCard ? (
          <div className="card-session-row">
            {link}
            {stop}
          </div>
        ) : (
          <>
            {link}
            <AttachCommand session={task} />
            {stop}
          </>
        )}
      </div>
    )
  }
  const offer = sessionOffer(task)
  if (offer === null) return null
  const { pending, onOpenSession } = opening
  const underWay = pending?.taskId === task.id ? pending : null

  function button(resume: boolean, label: string, busyLabel: string, variant?: 'primary') {
    return (
      <button
        type="button"
        data-variant={variant}
        disabled={pending !== null}
        onClick={() => onOpenSession(task, resume)}
        style={{ fontSize: '0.85rem' }}
      >
        {underWay?.resume === resume ? busyLabel : label}
      </button>
    )
  }

  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
      {offer === 'resume' ? (
        <>
          {button(true, 'Resume', 'Resuming…', 'primary')}
          {button(false, 'Start fresh', 'Starting…')}
        </>
      ) : (
        button(false, 'Start', 'Starting…', 'primary')
      )}
    </div>
  )
}

/** The command that joins a live Session from a terminal, or why there is none. */
export function AttachCommand({
  session,
}: {
  session: Pick<Task, 'attach_command' | 'attach_blocked'>
}) {
  if (session.attach_command) {
    return <CopyableText text={session.attach_command} copyLabel="Copy attach command" />
  }
  return session.attach_blocked && <small>{session.attach_blocked}</small>
}

/**
 * Why a Start or Resume was refused, with Claude Code's own message if it exited as soon as it
 * started, and Start fresh if `onStartFresh` offers it.
 */
export function SessionError({
  error,
  onStartFresh,
}: {
  error: Error
  onStartFresh?: () => void
}) {
  const output = launchOutput(error)
  return (
    <div role="alert" style={{ overflowWrap: 'anywhere', margin: '1em 0' }}>
      {error.message}
      {output && (
        <pre
          className="launch-output"
          style={{
            whiteSpace: 'pre-wrap',
            maxHeight: '15em',
            overflow: 'auto',
            padding: '0.5rem',
          }}
        >
          {output}
        </pre>
      )}
      {onStartFresh && (
        <button type="button" onClick={onStartFresh} style={{ display: 'block', marginTop: 4 }}>
          Start fresh
        </button>
      )}
    </div>
  )
}

/** Stop, behind a confirmation. `onAnswered` is called once that has been answered either way. */
export function StopSession({
  taskId,
  title,
  onAnswered,
}: {
  taskId: number
  title: string
  onAnswered?: () => void
}) {
  const stop = useStopSession()

  function confirmStop() {
    if (window.confirm(`Stop the Session of "${title}"? This ends Claude Code.`)) {
      stop.mutate(taskId)
    }
    onAnswered?.()
  }

  return (
    <>
      <button
        type="button"
        data-variant="danger"
        disabled={stop.isPending}
        onClick={confirmStop}
        style={{ justifySelf: 'start' }}
      >
        {stop.isPending ? 'Stopping…' : 'Stop'}
      </button>
      {stop.error && (
        <p role="alert" style={{ overflowWrap: 'anywhere', margin: 0 }}>
          {stop.error.message}
        </p>
      )}
    </>
  )
}
