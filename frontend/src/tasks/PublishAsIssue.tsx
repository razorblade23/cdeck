import { useState } from 'react'
import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'
import { usePublishPreview, usePublishTask } from './publish'
import { previewOutdated, publishWarnings } from './publishPreview'

/**
 * **Publish as Issue** for a Local Task of a Project with a GitHub repo. It opens a dialog with the
 * repository and the exact title and body that will be sent, before anything is.
 */
export function PublishAsIssue({ taskId }: { taskId: number }) {
  const [open, setOpen] = useState(false)
  return (
    <div style={{ marginTop: '1rem' }}>
      <button type="button" onClick={() => setOpen(true)}>
        Publish as Issue
      </button>
      {open && <PublishDialog taskId={taskId} onClose={() => setOpen(false)} />}
    </div>
  )
}

function PublishDialog({ taskId, onClose }: { taskId: number; onClose: () => void }) {
  const dialogProps = useDialogProps()
  useBackToClose(onClose)
  const preview = usePublishPreview(taskId)
  const publish = usePublishTask(taskId)
  const shown = preview.data
  const outdated = previewOutdated(publish.error)
  const warnings = shown ? publishWarnings(shown) : []

  return (
    <dialog
      open
      aria-label="Publish as Issue"
      {...dialogProps}
      style={{
        ...dialogProps.style,
        ...(dialogProps.className === undefined && {
          width: 'min(40rem, calc(100% - 1rem))',
          maxHeight: 'calc(100% - 2rem)',
          overflowY: 'auto',
        }),
      }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (shown) publish.mutate(shown.digest, { onSuccess: onClose })
        }}
        style={{ display: 'grid', gap: 8 }}
      >
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Publish as Issue</h2>
        {preview.error && (
          <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
            Could not read what would be sent: {preview.error.message}
          </p>
        )}
        {preview.isFetching && !shown && <p className="muted">Reading…</p>}
        {shown && (
          <>
            <p className="muted" style={{ margin: 0 }}>
              {shown.existing_issue_number === null ? (
                <>
                  Creates an Issue in <strong>{shown.repo}</strong> with only this title and body,
                  and Links the Task to it.
                </>
              ) : (
                <>
                  Links the Task to Issue #{shown.existing_issue_number} in{' '}
                  <strong>{shown.repo}</strong>, which an earlier try made. Nothing is sent.
                </>
              )}{' '}
              GitHub owns the text from then on; Labels, Notes and the rest stay in cdeck.
            </p>
            <div style={{ display: 'grid', gap: 2 }}>
              <strong>Title</strong>
              <pre style={{ margin: 0, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
                {shown.title}
              </pre>
            </div>
            <div style={{ display: 'grid', gap: 2 }}>
              <strong>Body</strong>
              <pre
                style={{
                  margin: 0,
                  whiteSpace: 'pre-wrap',
                  overflowWrap: 'anywhere',
                  maxHeight: '40vh',
                  overflow: 'auto',
                }}
              >
                {shown.body}
              </pre>
            </div>
            {warnings.map((warning) => (
              <p
                key={warning}
                role="status"
                className="warning"
                style={{ margin: 0, overflowWrap: 'anywhere' }}
              >
                {warning}
              </p>
            ))}
          </>
        )}
        {publish.error && (
          <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
            {outdated
              ? 'The Task changed since this was shown, so nothing was sent. Read it again below.'
              : `Could not publish: ${publish.error.message}`}
          </p>
        )}
        <div style={{ display: 'flex', gap: 6 }}>
          <button
            type="submit"
            data-variant="primary"
            disabled={!shown || preview.isFetching || publish.isPending}
          >
            {publish.isPending ? 'Publishing…' : 'Publish'}
          </button>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
