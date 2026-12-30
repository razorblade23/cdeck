import { useEffect, useState, type KeyboardEvent } from 'react'
import { useDialogProps } from '../dialogProps'
import { openRun, useBackToClose } from '../navigation'
import { useMergeAssessment, useMergeTask, useOpenPullRequest, useResolveConflict } from './api'
import {
  canMerge,
  canOpenDraft,
  checksLine,
  chosenMethod,
  localMergeLine,
  mergeButtonLabel,
  mergeMode,
  mergeOutcome,
  mergeRefusal,
  mergeRequest,
  mergingLine,
  needsLookingAgain,
  notTestedLine,
  openingDraftLine,
  pullRequestRequest,
  resolveOffer,
  resolvingLine,
  splitFindings,
  type MergeAssessment,
  type MergeResult,
} from './pullRequest'
import { ApiError } from '../api/client'
import { methodWords } from '../projects/merging'
import { mergesAnyway } from '../workflows/readiness'
import { ReadinessList } from '../workflows/ReadinessList'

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
  const resolving = useResolveConflict(taskId)
  const [result, setResult] = useState<MergeResult | null>(null)
  const busy = merge.isPending || resolving.isPending
  const started = resolving.data?.run_id

  return (
    <dialog
      open
      aria-label="Merge"
      {...dialogProps}
      className={['merge-dialog', dialogProps.className].filter(Boolean).join(' ')}
      onKeyDown={(e) => {
        // Kept from the page behind it: on the Desk, Escape closes the Run and Ctrl+Enter sends.
        e.stopPropagation()
        if (e.key === 'Escape' && !busy) onClose()
        if (e.key === 'Tab') keepFocusIn(e, e.currentTarget)
      }}
    >
      <div className="merge-body">
        <h2 className="merge-title">
          {assessment.data?.local ? "Merge this Task's branch?" : "Merge this Task's Pull request?"}
        </h2>
        {started !== undefined ? (
          <p role="status" className="merge-text">
            An Agent is resolving the Conflict in a Run. Nothing is merged: once the Run has ended,
            look at the branch and press Merge.
          </p>
        ) : result ? (
          <MergeDone result={result} />
        ) : assessment.data ? (
          <Assessed
            taskId={taskId}
            assessment={assessment.data}
            looking={assessment.isFetching}
            merging={merge.isPending}
            resolving={resolving.isPending}
            error={merge.error ?? resolving.error}
            onResolve={() =>
              resolving.mutate(undefined, {
                onError: (error) => {
                  if (error instanceof ApiError && needsLookingAgain(error.reason)) {
                    void assessment.refetch()
                  }
                },
              })
            }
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
          <p role="alert" className="merge-text">
            Could not look at the branch: {assessment.error.message}
          </p>
        ) : (
          <p role="status" className="muted merge-plain loading-line">
            Looking at the branch and asking GitHub…
          </p>
        )}
        {(started !== undefined || result || !assessment.data) && (
          <div className="merge-row">
            {started !== undefined && (
              <button
                type="button"
                data-variant="primary"
                onClick={() => {
                  onClose()
                  openRun(started)
                }}
              >
                Open the Run
              </button>
            )}
            {started === undefined && !result && assessment.error && (
              <button type="button" onClick={() => void assessment.refetch()}>
                Look again
              </button>
            )}
            <button type="button" autoFocus onClick={onClose}>
              {result || started !== undefined ? 'Close' : 'Cancel'}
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
    <div className="merge-group">
      {outcome.lines.map((line, i) => (
        <p
          key={line}
          role="status"
          className={i > 0 && !outcome.done ? 'warning merge-text' : 'merge-text'}
        >
          {line}
        </p>
      ))}
      {result.url && (
        <a href={result.url} target="_blank" rel="noreferrer">
          Pull request
        </a>
      )}
    </div>
  )
}

function Assessed({
  taskId,
  assessment,
  looking,
  merging,
  resolving,
  error,
  onMerge,
  onResolve,
  onClose,
}: {
  taskId: number
  assessment: MergeAssessment
  /** The assessment is being read again. */
  looking: boolean
  merging: boolean
  /** A press of **Let an Agent resolve it** is under way. */
  resolving: boolean
  error: Error | null
  onMerge: (body: ReturnType<typeof mergeRequest>) => void
  onResolve: () => void
  onClose: () => void
}) {
  const open = useOpenPullRequest(taskId)
  const [title, setTitle] = useState(assessment.title)
  const [body, setBody] = useState(assessment.body)
  const [chosen, setChosen] = useState<string | null>(null)
  const mode = mergeMode(assessment)
  const { warnings: found } = splitFindings(assessment)
  const notTested = notTestedLine(assessment)
  const warnings = notTested ? [notTested, ...found] : found
  const offer = resolveOffer(assessment)
  const refusal = mergeRefusal(assessment)
  const method = chosenMethod(assessment, chosen)
  const pending = merging || resolving || open.isPending
  const seconds = useSecondsWhile(pending)
  const local = mode === 'merge-local'
  const checks = mode !== 'finish' && mode !== 'refused' && !local ? checksLine(assessment) : null

  return (
    <>
      {assessment.readiness && <ReadinessList found={assessment.readiness} withFindings />}
      {mode === 'finish' ? (
        <p className="merge-text">
          GitHub merged{' '}
          <a href={assessment.merged_url ?? undefined} target="_blank" rel="noreferrer">
            the Pull request
          </a>{' '}
          of this branch already. Pressing the button only finishes the Task: nothing is merged
          again.
        </p>
      ) : local ? (
        <p className="muted merge-plain">{localMergeLine(assessment)}</p>
      ) : (
        mode !== 'refused' && (
          <p className="muted merge-plain">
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
        <p role="alert" className="merge-text">
          {refusal}
        </p>
      )}
      {offer && !offer.offered && (
        <p className="muted merge-text">An Agent can't resolve it now. {offer.why}</p>
      )}
      {warnings.length > 0 && (
        <ul className="warning merge-list">
          {warnings.map((text) => (
            <li key={text} role="status" className="merge-wrap">
              {text}
            </li>
          ))}
        </ul>
      )}
      {checks && (
        <p className="merge-plain" data-testid="checks">
          {checks}
        </p>
      )}
      {mode === 'merge-new' && (
        <>
          <label className="merge-field">
            Title
            <input value={title} onChange={(e) => setTitle(e.target.value)} />
          </label>
          <label className="merge-field">
            Description
            <textarea value={body} rows={6} onChange={(e) => setBody(e.target.value)} />
          </label>
        </>
      )}
      {mode !== 'finish' && mode !== 'refused' && !local && (
        <label className="merge-field">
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
        <p role="alert" className="merge-text">
          {error.message}
        </p>
      )}
      {open.error && (
        <p role="alert" className="merge-text">
          {open.error.message}
        </p>
      )}
      {looking && !merging && (
        <p className="muted merge-plain loading-line" role="status">
          Looking at the branch again…
        </p>
      )}
      {pending && (
        <p className="muted merge-plain loading-line" role="status">
          {merging
            ? mergingLine(mode, assessment.pull_request_draft ?? false, seconds, {
                target: assessment.target_branch,
                pushes: assessment.pushes,
              })
            : resolving
              ? resolvingLine(seconds)
              : openingDraftLine(seconds)}
        </p>
      )}
      <div className="merge-row">
        {offer?.offered && (
          <button
            type="button"
            data-variant="primary"
            disabled={pending || looking}
            onClick={onResolve}
          >
            {resolving ? 'Starting…' : 'Let an Agent resolve it'}
          </button>
        )}
        <button
          type="button"
          data-variant={offer?.offered ? undefined : 'primary'}
          disabled={pending || looking || !canMerge(assessment, title)}
          onClick={() => onMerge(mergeRequest(assessment, title, body, chosen))}
        >
          {mergeButtonLabel(mode, merging, mergesAnyway(assessment.readiness))}
        </button>
        {!local && !assessment.pull_request_url && !assessment.merged_url && (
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
        <button type="button" autoFocus disabled={merging || resolving} onClick={onClose}>
          Cancel
        </button>
      </div>
    </>
  )
}

/** The whole seconds `active` has been true for; 0 while it is not. */
function useSecondsWhile(active: boolean): number {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    if (!active) return
    const began = Date.now()
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - began) / 1000)), 1000)
    return () => {
      clearInterval(timer)
      setSeconds(0)
    }
  }, [active])
  return seconds
}
