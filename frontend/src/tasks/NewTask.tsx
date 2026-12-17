import { useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { IconButton } from '../IconButton'
import { sizeText, withinSize, type FailedUpload } from '../uploads/files'
import { useFilePicker } from '../uploads/useFilePicker'
import { useLeaveGuard } from '../workflows/useLeaveGuard'
import { useAttachFiles, useCreateTask, type ColumnName, type TaskCreate } from './api'
import type { Refusal } from './useSessionOpening'

/** A file chosen for the Task. The same one can be chosen twice, so each choice has its own id. */
type Chosen = { id: number; file: File }

/**
 * Where the form is: `writing` until the Task is made, then `uploading` its files, one after
 * another, and `failed` if any didn't arrive. From there on it never makes a Task again.
 */
type Phase =
  | { at: 'writing' }
  | { at: 'uploading' }
  | { at: 'failed'; taskId: number; failed: FailedUpload[] }

/**
 * The form for a new Task in a Column. Files can be attached to it, except in Done, where they
 * aren't kept. They are uploaded once the Task is made.
 */
export function NewTask(props: {
  projectId: number
  column: ColumnName
  onDone: () => void
  onRefusal: Refusal
  isAsked: (error: unknown) => boolean
}) {
  const create = useCreateTask(props.projectId)
  const attach = useAttachFiles()
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [chosen, setChosen] = useState<Chosen[]>([])
  const [refusals, setRefusals] = useState<string[]>([]) // of the files chosen last
  const [phase, setPhase] = useState<Phase>({ at: 'writing' })
  const nextId = useRef(0)
  // The files now listed: they can change while a question, such as a Swap, holds up the Task.
  const listed = useRef(chosen)
  useLayoutEffect(() => {
    listed.current = chosen
  }, [chosen])
  const form= useRef<HTMLFormElement>(null)
  const fileButton = useRef<HTMLButtonElement>(null)
  const status = useRef<HTMLParagraphElement>(null)
  const tryAgain = useRef<HTMLButtonElement>(null)

  const picker = useFilePicker((files) => {
    const { taken, refusals } = withinSize(files)
    setRefusals(refusals)
    setChosen((earlier) => [...earlier, ...taken.map((file) => ({ id: nextId.current++, file }))])
  })

  const writing = phase.at === 'writing'
  const sending = create.isPending || phase.at === 'uploading'
  useLeaveGuard(
    phase.at === 'failed' || (sending && chosen.length > 0),
    phase.at === 'failed'
      ? 'Leave without the files that were not added to the Task?'
      : 'Files are still being added to the Task. Leave, and perhaps lose them?',
  )

  // The control in use goes as the actions change. Focus elsewhere on the page is left there.
  useLayoutEffect(() => {
    const next = phase.at === 'uploading' ? status.current : tryAgain.current
    const focused = document.activeElement
    if (!focused || focused === document.body || form.current?.contains(focused)) next?.focus()
  }, [phase.at])

  async function upload(taskId: number, files: File[]) {
    setPhase({ at: 'uploading' })
    const failed = await attach(taskId, files)
    if (failed.length === 0) {
      props.onDone()
      return
    }
    setPhase({ at: 'failed', taskId, failed })
  }

  function send(vars: TaskCreate) {
    create.mutate(vars, {
      onSuccess: (task) => {
        const files = listed.current.map(({ file }) => file)
        if (files.length === 0) props.onDone()
        else void upload(task.id, files)
      },
      onError: (error) => props.onRefusal(error, (more) => send({ ...vars, ...more })),
    })
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!writing) return // the Task is made
    setRefusals([])
    send({ title, body: body.trim() === '' ? null : body, column: props.column })
  }

  function retry(taskId: number, failed: FailedUpload[]) {
    // Only these are still listed.
    setChosen(failed.map(({ file }) => ({ id: nextId.current++, file })))
    void upload(taskId, failed.map(({ file }) => file))
  }

  function remove(index: number) {
    // Before its button goes: to the next file's, or else the one before, or else File.
    const buttons = form.current?.querySelectorAll<HTMLElement>('.new-task-files button')
    const next = buttons?.[index + 1] ?? buttons?.[index - 1] ?? fileButton.current
    next?.focus()
    setChosen((files) => files.filter((_, at) => at !== index))
  }

  return (
    <form ref={form} onSubmit={submit} className="new-task">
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
      {phase.at !== 'failed' && chosen.length > 0 && (
        <ul className="new-task-files" aria-label="Files">
          {chosen.map(({ id, file }, index) => (
            <li key={id}>
              <FileName file={file} />
              <IconButton
                icon="close"
                label={`Remove ${file.name}`}
                disabled={sending}
                onClick={() => remove(index)}
              />
            </li>
          ))}
        </ul>
      )}
      {refusals.length > 0 && (
        <div role="alert" className="board-alert">
          {refusals.map((refusal, index) => (
            <p key={index}>{refusal}</p>
          ))}
        </div>
      )}
      {create.error && !props.isAsked(create.error) && (
        <p role="alert" className="board-alert">
          {create.error.message}
        </p>
      )}
      {phase.at === 'failed' && (
        <div role="alert" className="new-task-failed">
          <p className="board-alert">
            The Task was added, but{' '}
            {phase.failed.length === 1 ? 'this file was not:' : 'these files were not:'}
          </p>
          <ul className="new-task-files">
            {phase.failed.map(({ file, why }, index) => (
              <li key={index}>
                <FileName file={file} />
                <span className="new-task-file-why">{sentence(why)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {phase.at === 'uploading' && (
        <p ref={status} role="status" tabIndex={-1} className="new-task-status">
          Uploading…
        </p>
      )}
      <div className="new-task-actions">
        {phase.at === 'failed' ? (
          <>
            <button
              ref={tryAgain}
              type="button"
              data-variant="primary"
              onClick={() => retry(phase.taskId, phase.failed)}
            >
              Try again
            </button>
            <button type="button" onClick={props.onDone}>
              Close
            </button>
          </>
        ) : (
          <>
            <button type="submit" data-variant="primary" disabled={sending}>
              Add
            </button>
            {props.column !== 'done' && (
              <button ref={fileButton} type="button" disabled={sending} onClick={picker.open}>
                File
              </button>
            )}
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
      {picker.input}
    </form>
  )
}

function FileName({ file }: { file: File }) {
  return (
    <span className="new-task-file">
      <span className="new-task-file-name">{file.name}</span>{' '}
      <span className="new-task-file-size">{sizeText(file.size)}</span>
    </span>
  )
}

/** A reason that stands by itself rather than after a colon. */
const sentence = (why: string) =>
  why.charAt(0).toUpperCase() + why.slice(1) + (/[.!?]$/.test(why) ? '' : '.')
