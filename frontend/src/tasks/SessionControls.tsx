import { useRef, useState } from 'react'
import { TerminalLink } from '../terminal/TerminalLink'
import {
  launchOutput,
  sessionOffer,
  useStopSession,
  type OpenSessionRequest,
  type Task,
} from './api'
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
 * queried, they are still offered and the refusal says why.
 */
export function SessionControls({ task, opening }: { task: Task; opening: Opening }) {
  if (task.has_session) {
    return (
      <div style={{ fontSize: '0.85rem', display: 'grid', gap: 4 }}>
        <SessionStateMarker session={task} />
        <TerminalLink taskId={task.id} />
        {task.attach_command && <AttachCommand command={task.attach_command} />}
        <StopSession taskId={task.id} title={task.title} />
      </div>
    )
  }
  const offer = sessionOffer(task)
  if (offer === null) return null
  const { pending, onOpenSession } = opening
  const underWay = pending?.taskId === task.id ? pending : null

  function button(resume: boolean, label: string, busyLabel: string) {
    return (
      <button
        type="button"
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
          {button(true, 'Resume', 'Resuming…')}
          {button(false, 'Start fresh', 'Starting…')}
        </>
      ) : (
        button(false, 'Start', 'Starting…')
      )}
    </div>
  )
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
    <div role="alert" style={{ color: 'crimson', overflowWrap: 'anywhere', margin: '1em 0' }}>
      {error.message}
      {output && (
        <pre
          style={{
            whiteSpace: 'pre-wrap',
            maxHeight: '15em',
            overflow: 'auto',
            background: '#8881',
            borderRadius: 4,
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
        disabled={stop.isPending}
        onClick={confirmStop}
        style={{ justifySelf: 'start' }}
      >
        {stop.isPending ? 'Stopping…' : 'Stop'}
      </button>
      {stop.error && (
        <p role="alert" style={{ color: 'crimson', overflowWrap: 'anywhere', margin: 0 }}>
          {stop.error.message}
        </p>
      )}
    </>
  )
}

/** The command that joins a Session from a terminal, with a button to copy it. */
export function AttachCommand({ command }: { command: string }) {
  const code = useRef<HTMLElement>(null)
  const [outcome, setOutcome] = useState<'copied' | 'failed' | null>(null)

  function copy() {
    // Selected first: the fallback copies the selection, and so can the user should copying fail.
    if (code.current) window.getSelection()?.selectAllChildren(code.current)
    // Only a secure context (https or localhost) has navigator.clipboard. Over plain http, as on
    // a Tailscale address, the older copy command still works.
    if (!window.isSecureContext) {
      setOutcome(document.execCommand('copy') ? 'copied' : 'failed')
      return
    }
    void navigator.clipboard.writeText(command).then(
      () => setOutcome('copied'),
      () => setOutcome('failed'),
    )
  }

  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 4 }}>
      <code ref={code} style={{ userSelect: 'all', overflowWrap: 'anywhere' }}>
        {command}
      </code>
      <button type="button" aria-label="Copy attach command" onClick={copy}>
        {outcome === 'copied' ? 'Copied' : 'Copy'}
      </button>
      {outcome === 'failed' && <small role="status">Could not copy. Copy the selected text.</small>}
    </div>
  )
}
