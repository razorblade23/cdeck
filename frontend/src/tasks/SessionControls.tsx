import { useRef, useState } from 'react'
import { launchOutput, useStopSession, type Task } from './api'

type Props = {
  task: Task
  /** The Task whose Start is under way, if any; no other can be asked for meanwhile. */
  startingTaskId: number | null
  onStart: (taskId: number) => void
}

/**
 * A Task's Session, on its Card and in its panel: the running marker with the command that joins
 * it and Stop, or else Start. A Task in Done offers no Start. When the Sessions can't be queried,
 * Start is still offered and its refusal says why.
 */
export function SessionControls({ task, startingTaskId, onStart }: Props) {
  if (task.has_session) {
    return (
      <div style={{ fontSize: '0.85rem', display: 'grid', gap: 4 }}>
        <strong style={{ color: 'seagreen' }}>● Running</strong>
        {task.attach_command && <AttachCommand command={task.attach_command} />}
        <StopSession taskId={task.id} title={task.title} />
      </div>
    )
  }
  if (task.column === 'done') return null
  return (
    <button
      type="button"
      disabled={startingTaskId !== null}
      onClick={() => onStart(task.id)}
      style={{ justifySelf: 'start', fontSize: '0.85rem' }}
    >
      {startingTaskId === task.id ? 'Starting…' : 'Start'}
    </button>
  )
}

/** Why a Start was refused, with Claude Code's own message if it exited as soon as it started. */
export function StartError({ error }: { error: Error }) {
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
    </div>
  )
}

/** Stop, behind a confirmation. */
export function StopSession({ taskId, title }: { taskId: number; title: string }) {
  const stop = useStopSession()

  function confirmStop() {
    if (window.confirm(`Stop the Session of "${title}"? This ends Claude Code.`)) {
      stop.mutate(taskId)
    }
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
