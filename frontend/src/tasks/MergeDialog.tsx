import { useQueryClient } from '@tanstack/react-query'
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type RefObject,
} from 'react'
import { useDialogProps } from '../dialogProps'
import { Icon } from '../icons'
import { keepFocusIn } from '../keepFocusIn'
import { openRun, useBackToClose } from '../navigation'
import { useMergeAssessment, useMergeTask, useOpenPullRequest, useResolveConflict } from './api'
import {
  canMerge,
  canOpenDraft,
  checksLine,
  chosenMethod,
  headMovedLine,
  localMergeLine,
  mergeButtonLabel,
  MERGE_ASSESSMENT_KEY,
  mergeMode,
  mergeRefusal,
  mergeRequest,
  mergeWaits,
  mergingLine,
  needsLookingAgain,
  notTestedLine,
  offersSkip,
  openingDraftLine,
  pullRequestRequest,
  resolveOffer,
  resolvingLine,
  splitFindings,
  type MergeAssessment,
} from './pullRequest'
import { ApiError } from '../api/client'
import { methodWords } from '../projects/merging'
import { mergesAnyway } from '../workflows/readiness'
import { ReadinessList } from '../workflows/ReadinessList'

type Props = {
  taskId: number
  /** `started` is whether the dialog closes because a merge has begun. */
  onClose: (started: boolean) => void
}

/**
 * The dialog of a Task's Pull request: **Merge** as the main button, **Open draft** beside it
 * where none is open. It shows the assessment read ahead, if there is one, and says what stands
 * in the way (which refuses a press) and what only deserves a warning. A press of Merge closes
 * it, as the merge is carried out after. A Merge cannot be taken back, so the focus starts on
 * **Cancel** and Enter in a field sends nothing.
 */
export function MergeDialog({ taskId, onClose }: Props) {
  const dialogProps = useDialogProps()
  const close = () => onClose(false)
  useBackToClose(close)
  const assessment = useMergeAssessment(taskId)
  const merge = useMergeTask(taskId)
  const resolving = useResolveConflict(taskId)
  const [openedAt] = useState(() => Date.now())
  const [refusedAt, setRefusedAt] = useState<number | null>(null)
  const waits =
    assessment.data !== undefined && mergeWaits(assessment.dataUpdatedAt, openedAt, refusedAt)
  const busy = merge.isPending || resolving.isPending
  const started = resolving.data?.run_id
  const discard = useDiscardOnClose(taskId)
  const cancel = useRef<HTMLButtonElement>(null)
  const focusCancel = useCallback(() => queueMicrotask(() => cancel.current?.focus()), [])

  const refused = (error: Error) => {
    discard()
    if (error instanceof ApiError && needsLookingAgain(error.reason)) {
      setRefusedAt(Date.now())
      void assessment.refetch()
    }
  }

  return (
    <dialog
      open
      aria-label="Merge"
      {...dialogProps}
      className={['merge-dialog', dialogProps.className].filter(Boolean).join(' ')}
      onKeyDown={(e) => {
        // Kept from the page behind it: on the Desk, Escape closes the Run and Ctrl+Enter sends.
        e.stopPropagation()
        if (e.key === 'Escape' && !busy) close()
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
        ) : assessment.data ? (
          <Assessed
            taskId={taskId}
            assessment={assessment.data}
            waits={waits}
            looking={assessment.isFetching}
            // The error stays while it is read again, and with it the button, which may have the focus.
            staleBecause={assessment.isError ? assessment.error.message : null}
            onLookAgain={() => void assessment.refetch()}
            cancel={cancel}
            onFocusLost={focusCancel}
            merging={merge.isPending}
            resolving={resolving.isPending}
            error={merge.error ?? resolving.error}
            onResolve={() =>
              resolving.mutate(undefined, { onSuccess: discard, onError: refused })
            }
            onMerge={(body) =>
              merge.mutate(body, {
                onSuccess: () => {
                  discard()
                  onClose(true)
                },
                onError: refused,
              })
            }
            onDrafted={() => {
              discard()
              close()
            }}
            onClose={close}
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
        {(started !== undefined || !assessment.data) && (
          <div className="merge-row">
            {started !== undefined && (
              <button
                type="button"
                data-variant="primary"
                onClick={() => {
                  close()
                  openRun(started)
                }}
              >
                Open the Run
              </button>
            )}
            {started === undefined && assessment.error && (
              <LookAgain
                looking={assessment.isFetching}
                onPress={() => void assessment.refetch()}
                onFocusLost={focusCancel}
              />
            )}
            <button ref={cancel} type="button" autoFocus onClick={close}>
              {started !== undefined ? 'Close' : 'Cancel'}
            </button>
          </div>
        )}
      </div>
    </dialog>
  )
}

/**
 * Has the assessment kept for the Task thrown away once the dialog closes, as it no longer holds:
 * after a merge, a refusal, a draft or a Resolution.
 */
function useDiscardOnClose(taskId: number): () => void {
  const queryClient = useQueryClient()
  const spent = useRef(false)
  useEffect(
    () => () => {
      if (spent.current) {
        queryClient.removeQueries({ queryKey: [MERGE_ASSESSMENT_KEY, taskId] })
      }
    },
    [queryClient, taskId],
  )
  return () => {
    spent.current = true
  }
}

/**
 * Reads the assessment again. `onFocusLost` is called where it has the keyboard focus as it goes:
 * that is for **Cancel**, and not for Merge, which another Enter would press.
 */
function LookAgain({
  looking,
  onPress,
  onFocusLost,
}: {
  looking: boolean
  onPress: () => void
  onFocusLost: () => void
}) {
  const button = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    const own = button.current
    // Runs while the button is still in the page, and so still has the focus.
    return () => {
      if (own === document.activeElement) onFocusLost()
    }
  }, [onFocusLost])
  return (
    <button
      ref={button}
      type="button"
      aria-disabled={looking || undefined}
      onClick={() => {
        if (!looking) onPress()
      }}
    >
      Look again
    </button>
  )
}

function Assessed({
  taskId,
  assessment,
  waits,
  looking,
  staleBecause,
  onLookAgain,
  cancel,
  onFocusLost,
  merging,
  resolving,
  error,
  onMerge,
  onResolve,
  onDrafted,
  onClose,
}: {
  taskId: number
  assessment: MergeAssessment
  /** Merge waits for the assessment to be read again. */
  waits: boolean
  /** The assessment is being read again. */
  looking: boolean
  /** Why the last read of it failed; null where it did not. */
  staleBecause: string | null
  onLookAgain: () => void
  cancel: RefObject<HTMLButtonElement | null>
  onFocusLost: () => void
  merging: boolean
  /** A press of **Let an Agent resolve it** is under way. */
  resolving: boolean
  error: Error | null
  onMerge: (body: ReturnType<typeof mergeRequest>) => void
  onResolve: () => void
  onDrafted: () => void
  onClose: () => void
}) {
  const open = useOpenPullRequest(taskId)
  // Null until you type in the field: until then it follows what is read.
  const [typedTitle, setTitle] = useState<string | null>(null)
  const [typedBody, setBody] = useState<string | null>(null)
  const title = typedTitle ?? assessment.title
  const body = typedBody ?? assessment.body
  const [chosen, setChosen] = useState<string | null>(null)
  const mode = mergeMode(assessment)
  const { warnings: found } = splitFindings(assessment)
  const notTested = notTestedLine(assessment)
  const [firstHead] = useState(assessment.head)
  const moved = headMovedLine(firstHead, assessment.head)
  const warnings = [moved, notTested, ...found].filter((line) => line !== null)
  const offer = resolveOffer(assessment)
  const refusal = mergeRefusal(assessment)
  const method = chosenMethod(assessment, chosen)
  const pending = merging || resolving || open.isPending
  const seconds = useSecondsWhile(pending)
  const local = mode === 'merge-local'
  const unavailable = pending || waits || !canMerge(assessment, title)
  const checks = mode !== 'finish' && mode !== 'refused' && !local ? checksLine(assessment) : null
  const skippable = offersSkip(assessment)
  const [skipOpen, setSkipOpen] = useState(false)
  const more = useRef<HTMLButtonElement>(null)
  /** Escape closes what is open under the buttons, and leaves the dialog open. */
  const closeSkip = (e: KeyboardEvent) => {
    if (e.key !== 'Escape' || !skipOpen) return
    e.stopPropagation()
    setSkipOpen(false)
    more.current?.focus()
  }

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
            {skippable && 'It merges only once the checks allow it. '}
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
      {waits && looking && !merging && (
        <p className="muted merge-plain loading-line" role="status">
          Looking at the branch again…
        </p>
      )}
      {staleBecause && (
        <>
          <p role="status" className="warning merge-text">
            This couldn't be refreshed, so it may be out of date: {staleBecause}
          </p>
          {waits && <LookAgain looking={looking} onPress={onLookAgain} onFocusLost={onFocusLost} />}
        </>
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
            disabled={pending || waits}
            onClick={onResolve}
          >
            {resolving ? 'Starting…' : 'Let an Agent resolve it'}
          </button>
        )}
        <span className={skippable ? 'merge-split' : undefined}>
          <button
            type="button"
            data-variant={offer?.offered ? undefined : 'primary'}
            // Not `disabled`, which would drop the focus where a quiet re-read takes it away.
            aria-disabled={unavailable || undefined}
            onClick={() => {
              if (!unavailable) onMerge(mergeRequest(assessment, title, body, chosen))
            }}
          >
            {mergeButtonLabel(mode, merging, mergesAnyway(assessment.readiness))}
          </button>
          {skippable && (
            <button
              ref={more}
              type="button"
              data-variant="primary"
              aria-label="More ways to merge"
              aria-expanded={skipOpen}
              aria-disabled={unavailable || undefined}
              onClick={() => {
                if (!unavailable) setSkipOpen(!skipOpen)
              }}
              onKeyDown={closeSkip}
            >
              <Icon name="chevronDown" />
            </button>
          )}
        </span>
        {skippable && skipOpen && (
          <SkipChecks
            disabled={unavailable}
            onPress={() => onMerge(mergeRequest(assessment, title, body, chosen, true))}
            onKeyDown={closeSkip}
            onFocusLost={onFocusLost}
          />
        )}
        {!local && !assessment.pull_request_url && !assessment.merged_url && (
          <button
            type="button"
            disabled={pending || !canOpenDraft(assessment, title)}
            onClick={() =>
              open.mutate(pullRequestRequest(title, body), {
                onSuccess: onDrafted,
              })
            }
          >
            {open.isPending ? 'Opening…' : 'Open draft'}
          </button>
        )}
        <button
          ref={cancel}
          type="button"
          autoFocus
          disabled={merging || resolving}
          onClick={onClose}
        >
          Cancel
        </button>
      </div>
    </>
  )
}

/**
 * The other way to merge, on a line of its own under the dialog's buttons. It follows the button
 * that opens it in the order of Tab, and is not given the focus: a second Enter would merge.
 * `onFocusLost` is called where it has the focus as it goes.
 */
function SkipChecks({
  disabled,
  onPress,
  onKeyDown,
  onFocusLost,
}: {
  disabled: boolean
  onPress: () => void
  onKeyDown: (e: KeyboardEvent) => void
  onFocusLost: () => void
}) {
  const button = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    const own = button.current
    // Runs while the button is still in the page, and so still has the focus.
    return () => {
      if (own === document.activeElement) onFocusLost()
    }
  }, [onFocusLost])
  return (
    <div className="merge-skip">
      <button
        ref={button}
        type="button"
        aria-disabled={disabled || undefined}
        onClick={() => {
          if (!disabled) onPress()
        }}
        onKeyDown={onKeyDown}
      >
        Merge without waiting for checks
      </button>
    </div>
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
