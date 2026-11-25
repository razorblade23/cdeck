import { useState } from 'react'
import type { Task } from './api'

type Props = {
  task: Task
  /** The Task whose Start is under way, if any; no other can be asked for meanwhile. */
  startingTaskId: number | null
  onStart: (taskId: number) => void
}

/**
 * A Task's Session, on its Card and in its panel: the running marker with the command that joins
 * it, or else Start. A Task in Done offers no Start. When the Sessions can't be queried, Start is
 * still offered and its refusal says why.
 */
export function SessionControls({ task, startingTaskId, onStart }: Props) {
  if (task.has_session) {
    return (
      <div style={{ fontSize: '0.85rem', display: 'grid', gap: 4 }}>
        <strong style={{ color: 'seagreen' }}>● Running</strong>
        {task.attach_command && <AttachCommand command={task.attach_command} />}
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

function AttachCommand({ command }: { command: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 4 }}>
      {/* One click selects it all, for where the page may not use the clipboard. */}
      <code style={{ userSelect: 'all', overflowWrap: 'anywhere' }}>{command}</code>
      {/* Only a secure context (https or localhost) has a clipboard to write to. */}
      {window.isSecureContext && (
        <button
          type="button"
          aria-label="Copy attach command"
          onClick={() => {
            void navigator.clipboard.writeText(command).then(
              () => setCopied(true),
              () => setCopied(false),
            )
          }}
        >
          {copied ? 'Copied' : 'Copy'}
        </button>
      )}
    </div>
  )
}
