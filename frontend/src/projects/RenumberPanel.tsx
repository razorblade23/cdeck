import { useState } from 'react'
import { createPortal } from 'react-dom'
import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'
import { Callout, Panel } from '../page'
import { doneSentence, mentionSentence, rangeSentence, textLines } from './renumber'
import { useRenumber, useRenumberPreview } from './renumberApi'

/**
 * Renumber, on Edit project. It is an action of its own, not a field of the form: it shows what it
 * would change in a dialog, and only the press there does it. Its buttons never submit the form.
 */
export function RenumberPanel({ projectId }: { projectId: number }) {
  const [open, setOpen] = useState(false)
  const renumber = useRenumber(projectId)
  return (
    <Panel
      id="project-numbers"
      icon="layers"
      title="Task numbers"
      description="Renumber gives this Project's Tasks the numbers 1, 2, 3 and so on, in the order they were made, Done ones included."
    >
      {renumber.data && (
        <p className="renumber-done" role="status">
          {doneSentence(renumber.data)} A backup of how it was is at{' '}
          <code>{renumber.data.backup_path}</code>.
        </p>
      )}
      {renumber.error && !open && (
        <Callout tone="danger" role="alert">
          {renumber.error.message}
        </Callout>
      )}
      <div className="form-actions">
        <button
          type="button"
          disabled={renumber.isPending}
          onClick={() => {
            renumber.reset()
            setOpen(true)
          }}
        >
          {renumber.isPending ? 'Renumbering…' : 'Renumber…'}
        </button>
      </div>
      {open && (
        <RenumberDialog
          projectId={projectId}
          renumber={renumber}
          onClose={() => setOpen(false)}
        />
      )}
    </Panel>
  )
}

function RenumberDialog({
  projectId,
  renumber,
  onClose,
}: {
  projectId: number
  renumber: ReturnType<typeof useRenumber>
  onClose: () => void
}) {
  const dialogProps = useDialogProps('10%')
  useBackToClose(onClose)
  const preview = useRenumberPreview(projectId, renumber.isPending || renumber.isSuccess)
  const data = preview.data
  const range = data && rangeSentence(data)

  // On the body: the page it is asked from keeps a transform from rising into place, which would
  // hold a fixed dialog to the page's height rather than the window's.
  return createPortal(
    <dialog
      open
      aria-labelledby="renumber-heading"
      {...dialogProps}
      className={`renumber-dialog ${dialogProps.className ?? ''}`}
    >
      <h2 id="renumber-heading">Renumber this Project's Tasks?</h2>
      {preview.isPending && <p className="muted">Loading…</p>}
      {preview.error && (
        <Callout tone="danger" role="alert">
          {preview.error.message}
        </Callout>
      )}
      {data && (
        <>
          {range && <p>{range}</p>}
          <p>{mentionSentence(data)}</p>
          {data.texts.length > 0 && (
            <details>
              <summary>Show the mentions</summary>
              <ul>
                {textLines(data.texts).map((text) => (
                  <li key={text.key}>{text.line}</li>
                ))}
              </ul>
            </details>
          )}
          <p>These keep the old numbers, which go on finding their Tasks:</p>
          <ul>
            {data.keeps_old_numbers.map((kept) => (
              <li key={kept}>{kept}</li>
            ))}
          </ul>
          <p>The database is backed up first. There is no button to undo this.</p>
          {data.refusal_reason && (
            <Callout tone="danger" role="alert">
              {data.refusal_reason}
            </Callout>
          )}
        </>
      )}
      {renumber.error && (
        <Callout tone="danger" role="alert">
          {renumber.error.message}
        </Callout>
      )}
      <div className="form-actions">
        <button
          type="button"
          data-variant="primary"
          disabled={!data || data.refusal_code !== null || renumber.isPending}
          onClick={() => renumber.mutate(undefined, { onSuccess: onClose })}
        >
          {renumber.isPending ? 'Renumbering…' : 'Renumber'}
        </button>
        <button type="button" autoFocus disabled={renumber.isPending} onClick={onClose}>
          Cancel
        </button>
      </div>
    </dialog>,
    document.body,
  )
}
