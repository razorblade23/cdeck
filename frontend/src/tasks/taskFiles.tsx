import { IconButton } from '../IconButton'
import { sizeText } from '../uploads/files'
import type { ColumnName } from './api'
import type { TaskFiles } from './useTaskFiles'

/** The files chosen so far, each with its Remove, and why any of the last chosen is not there. */
export function ChosenFiles({ files }: { files: TaskFiles }) {
  const { chosen, refusals, phase, sending, remove } = files
  return (
    <>
      {phase.at !== 'failed' && chosen.length > 0 && (
        <ul className="chosen-files" aria-label="Files">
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
    </>
  )
}

/**
 * That the files are on their way, or which of them didn't arrive and why. `savedNote` says what
 * did happen, if anything, before the list, such as "The Task was added, but".
 */
export function UploadOutcome({ files, savedNote }: { files: TaskFiles; savedNote?: string }) {
  const { phase, status, into } = files
  if (phase.at === 'uploading') {
    return (
      <p ref={status} role="status" tabIndex={-1} className="upload-status">
        Uploading…
      </p>
    )
  }
  if (phase.at !== 'failed') return null
  const one = phase.failed.length === 1
  return (
    <div role="alert" className="failed-files">
      <p className="board-alert">
        {savedNote
          ? `${savedNote} ${one ? 'this file was not:' : 'these files were not:'}`
          : `${one ? 'This file was' : 'These files were'} not added to the ${into}:`}
      </p>
      <ul className="chosen-files">
        {phase.failed.map(({ file, why }, index) => (
          <li key={index}>
            <FileName file={file} />
            <span className="chosen-file-why">{sentence(why)}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/**
 * **File**, which opens the device's file picker. Nothing for a Task in Done: files are not kept
 * there, and the server refuses them with `task_done`.
 */
export function FileButton({ files, column }: { files: TaskFiles; column: ColumnName }) {
  const { fileButton, sending, picker } = files
  if (column === 'done') return null
  return (
    <button ref={fileButton} type="button" disabled={sending} onClick={picker.open}>
      File
    </button>
  )
}

/** What is left to do once a file has failed: try those again, or close the form without them. */
export function FailedActions({ files }: { files: TaskFiles }) {
  const { phase, tryAgain, retry, onDone } = files
  if (phase.at !== 'failed') return null
  return (
    <>
      <button
        ref={tryAgain}
        type="button"
        data-variant="primary"
        onClick={() => retry(phase.target, phase.failed)}
      >
        Try again
      </button>
      <button type="button" onClick={onDone}>
        Close
      </button>
    </>
  )
}

function FileName({ file }: { file: File }) {
  return (
    <span className="chosen-file">
      <span className="chosen-file-name">{file.name}</span>{' '}
      <span className="chosen-file-size">{sizeText(file.size)}</span>
    </span>
  )
}

/** A reason that stands by itself rather than after a colon. */
const sentence = (why: string) =>
  why.charAt(0).toUpperCase() + why.slice(1) + (/[.!?]$/.test(why) ? '' : '.')
