import { useState, type KeyboardEvent } from 'react'
import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'
import { useMergeAssessment, useMergeTask, useOpenPullRequest } from './api'
import {
  canMerge,
  canOpenDraft,
  checksLine,
  chosenMethod,
  mergeButtonLabel,
  mergeMode,
  mergeOutcome,
  mergeRefusal,
  mergeRequest,
  needsLookingAgain,
  pullRequestRequest,
  splitFindings,
  type MergeAssessment,
  type MergeResult,
} from './pullRequest'
import { ApiError } from '../api/client'
import { methodWords } from '../projects/merging'

/** Tab and Shift+Tab go round the dialog's own controls instead of out to the page behind it. */
function keepFocusIn(event: KeyboardEvent<HTMLElement>, dialog: HTMLElement) {
  const controls = [
    ...dialog.querySelectorAll<HTMLElement>('button, a[href], input, select, textarea'),
  ].filter((e) => !(e as HTMLButtonElement).disabled)
  if (controls.length === 0) return
  const first = controls[0]
  const last = controls[controls.length - 1]
  const at = document.activeElement
  if (event.shiftKey && (at === first || !dialog.contains(at))) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && (at === last || !dialog.contains(at))) {
    event.preventDefault()
    first.focus()
  }
}

type Props = {
  taskId: number
  onClose: () => void
  /** Told what a Merge that went through answered, so that its note outlives this dialog. */
  onMerged: (result: MergeResult) => void
}

/**
 * The dialog of a Task's Pull request: **Merge** as the main button, **Open draft** beside it
 * where none is open. It reads the assessment when it opens and shows what stands in the way
 * (which refuses a press) and what only deserves a warning. A Merge cannot be taken back, so
 * the focus starts on **Cancel** and Enter in a field sends nothing.
 */
export function MergeDialog({ taskId, onClose, onMerged }: Props) {
  const dialogProps = useDialogProps()
  useBackToClose(onClose)
  const assessment = useMergeAssessment(taskId)
  const merge = useMergeTask(taskId)
  const [result, setResult] = useState<MergeResult | null>(null)
  const busy = merge.isPending

  return (
    <dialog
      open
      aria-label="Merge"
      {...dialogProps}
      className={['merge-dialog', dialogProps.className].filter(Boolean).join(' ')}
      onKeyDown={(e) => {
        if (e.key === 'Escape' && !busy) onClose()
        if (e.key === 'Tab') keepFocusIn(e, e.currentTarget)
      }}
    >
      <div style={{ display: 'grid', gap: 8, minWidth: 'min(32rem, 100%)' }}>
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Merge this Task's Pull request?</h2>
        {result ? (
          <MergeDone result={result} />
        ) : assessment.data ? (
          <Assessed
            taskId={taskId}
            assessment={assessment.data}
            looking={assessment.isFetching}
            merging={busy}
            error={merge.error}
            onMerge={(body) =>
              merge.mutate(body, {
                onSuccess: (done) => {
                  setResult(done)
                  onMerged(done)
                },
                onError: (error) => {
                  if (error instanceof ApiError && needsLookingAgain(error.reason)) {
                    void assessment.refetch()
                  }
                },
              })
            }
            onClose={onClose}
          />
        ) : assessment.error ? (
          <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
            Could not look at the branch: {assessment.error.message}
          </p>
        ) : (
          <p className="muted" style={{ margin: 0 }} role="status">
            Looking at the branch, its Pull request and its checks…
          </p>
        )}
        {(result || !assessment.data) && (
          <div style={{ display: 'flex', gap: 8 }}>
            {!result && assessment.error && (
              <button type="button" onClick={() => void assessment.refetch()}>
                Look again
              </button>
            )}
            <button type="button" autoFocus onClick={onClose}>
              {result ? 'Close' : 'Cancel'}
            </button>
          </div>
        )}
      </div>
    </dialog>
  )
}

function MergeDone({ result }: { result: MergeResult }) {
  const outcome = mergeOutcome(result)
  return (
    <div style={{ display: 'grid', gap: 4 }}>
      {outcome.lines.map((line, i) => (
        <p
          key={line}
          role="status"
          className={i > 0 && !outcome.done ? 'warning' : undefined}
          style={{ margin: 0, overflowWrap: 'anywhere' }}
        >
          {line}
        </p>
      ))}
      <a href={result.url} target="_blank" rel="noreferrer">
        Pull request
      </a>
    </div>
  )
}

function Assessed({
  taskId,
  assessment,
  looking,
  merging,
  error,
  onMerge,
  onClose,
}: {
  taskId: number
  assessment: MergeAssessment
  /** The assessment is being read again. */
  looking: boolean
  merging: boolean
  error: Error | null
  onMerge: (body: ReturnType<typeof mergeRequest>) => void
  onClose: () => void
}) {
  const open = useOpenPullRequest(taskId)
  const [title, setTitle] = useState(assessment.title)
  const [body, setBody] = useState(assessment.body)
  const [chosen, setChosen] = useState<string | null>(null)
  const mode = mergeMode(assessment)
  const { warnings } = splitFindings(assessment)
  const refusal = mergeRefusal(assessment)
  const method = chosenMethod(assessment, chosen)
  const pending = merging || open.isPending
  const checks = mode !== 'finish' && mode !== 'refused' ? checksLine(assessment) : null

  return (
    <>
      {mode === 'finish' ? (
        <p style={{ margin: 0, overflowWrap: 'anywhere' }}>
          GitHub merged{' '}
          <a href={assessment.merged_url ?? undefined} target="_blank" rel="noreferrer">
            the Pull request
          </a>{' '}
          of this branch already. Pressing the button only finishes the Task: nothing is merged
          again.
        </p>
      ) : (
        mode !== 'refused' && (
          <p className="muted" style={{ margin: 0 }}>
            {assessment.pull_request_url ? (
              <>
                Merges{' '}
                <a href={assessment.pull_request_url} target="_blank" rel="noreferrer">
                  the open Pull request
                </a>
                {assessment.pull_request_draft ? ', marking the draft as ready first' : ''}. Its
                title and description stay as GitHub has them.
              </>
            ) : (
              "Pushes the Task's branch as it is, opens a Pull request ready for review and merges it."
            )}{' '}
            This cannot be taken back.
          </p>
        )
      )}
      {refusal && (
        <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
          {refusal}
        </p>
      )}
      {warnings.length > 0 && (
        <ul className="warning" style={{ margin: 0, paddingLeft: '1.2rem' }}>
          {warnings.map((text) => (
            <li key={text} role="status" style={{ overflowWrap: 'anywhere' }}>
              {text}
            </li>
          ))}
        </ul>
      )}
      {checks && (
        <p style={{ margin: 0 }} data-testid="checks">
          {checks}
        </p>
      )}
      {mode === 'merge-new' && (
        <>
          <label style={{ display: 'grid', gap: 2 }}>
            Title
            <input value={title} onChange={(e) => setTitle(e.target.value)} />
          </label>
          <label style={{ display: 'grid', gap: 2 }}>
            Description
            <textarea value={body} rows={6} onChange={(e) => setBody(e.target.value)} />
          </label>
        </>
      )}
      {mode !== 'finish' && mode !== 'refused' && (
        <label style={{ display: 'grid', gap: 2 }}>
          Merge method
          <select value={method} onChange={(e) => setChosen(e.target.value)}>
            {assessment.methods.map((m) => (
              <option key={m} value={m}>
                {methodWords(m)}
              </option>
            ))}
          </select>
        </label>
      )}
      {error && (
        <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
          {error.message}
        </p>
      )}
      {open.error && (
        <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
          {open.error.message}
        </p>
      )}
      {looking && !merging && (
        <p className="muted" style={{ margin: 0 }} role="status">
          Looking at the branch again…
        </p>
      )}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button
          type="button"
          data-variant="primary"
          disabled={pending || looking || !canMerge(assessment, title)}
          onClick={() => onMerge(mergeRequest(assessment, title, body, chosen))}
        >
          {mergeButtonLabel(mode, merging)}
        </button>
        {!assessment.pull_request_url && !assessment.merged_url && (
          <button
            type="button"
            disabled={pending || !canOpenDraft(assessment, title)}
            onClick={() =>
              open.mutate(pullRequestRequest(title, body), {
                onSuccess: onClose,
              })
            }
          >
            {open.isPending ? 'Opening…' : 'Open draft'}
          </button>
        )}
        <button type="button" autoFocus disabled={merging} onClick={onClose}>
          Cancel
        </button>
      </div>
    </>
  )
}
