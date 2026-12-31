import { useState, type FormEvent } from 'react'
import { useCreateTask, type BoardColumnName, type TaskCreate } from './api'
import { ChosenFiles, FailedActions, FileButton, UploadOutcome } from './taskFiles'
import type { Refusal } from './useSessionOpening'
import { useTaskFiles } from './useTaskFiles'

/**
 * The form for a new Task in a Column. Files can be attached to it, except in Done, where they
 * aren't kept. They are uploaded once the Task is made.
 */
export function NewTask(props: {
  projectId: number
  column: BoardColumnName
  onDone: () => void
  onRefusal: Refusal
  isAsked: (error: unknown) => boolean
}) {
  const create = useCreateTask(props.projectId)
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const files = useTaskFiles(create.isPending, props.onDone)
  const { chosen, phase, sending } = files

  const writing = phase.at === 'writing'

  function send(vars: TaskCreate) {
    create.mutate(vars, {
      onSuccess: (task) => files.uploadTo({ taskId: task.id }),
      onError: (error) => props.onRefusal(error, (more) => send({ ...vars, ...more })),
    })
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!writing) return // the Task is made
    files.clearRefusals()
    send({ title, body: body.trim() === '' ? null : body, column: props.column })
  }

  return (
    <form ref={files.form} onSubmit={submit} className="new-task">
      <input
        aria-label="Title"
        placeholder="Title"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        disabled={!writing}
        required
        autoFocus
      />
      <textarea
        aria-label="Body (markdown)"
        placeholder="Body (markdown, optional)"
        value={body}
        onChange={(e) => setBody(e.target.value)}
        disabled={!writing}
        rows={3}
      />
      <ChosenFiles files={files} />
      {create.error && !props.isAsked(create.error) && (
        <p role="alert" className="board-alert">
          {create.error.message}
        </p>
      )}
      <UploadOutcome files={files} savedNote="The Task was added, but" />
      <div className="new-task-actions">
        {phase.at === 'failed' ? (
          <FailedActions files={files} />
        ) : (
          <>
            <button type="submit" data-variant="primary" disabled={sending}>
              Add
            </button>
            <FileButton files={files} column={props.column} />
            {/* Not once the Task exists, nor while it is being made for files to follow. */}
            {writing && (
              <button
                type="button"
                disabled={sending && chosen.length > 0}
                onClick={props.onDone}
              >
                Cancel
              </button>
            )}
          </>
        )}
      </div>
      {files.picker.input}
    </form>
  )
}
