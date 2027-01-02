import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { useNow } from '../useNow'
import { useMergeProgress, usePullRequest, useReadMergeAhead, useStopWaiting } from './api'
import { MergeDialog } from './MergeDialog'
import {
  endedLines,
  isWaiting,
  MERGE_ASSESSMENT_KEY,
  pullRequestOffer,
  secondsSoFar,
  sectionButton,
  workingLine,
  type MergeProgress,
} from './pullRequest'

type Props = {
  taskId: number
  /** Whether the Task has a Worktree branch to read the Pull request of. */
  hasBranch: boolean
  /** Whether a Run of a Workflow on the Task is unfinished. */
  unfinishedRun: boolean
  /** Of the section, where there is anything to show. */
  style?: CSSProperties
}

/**
 * The Pull request of a Task: the link where GitHub shows one for its branch, and the button
 * **Merge**, whose dialog also opens a draft where there is none. The button is disabled
 * with its reason where a Pull request may not be opened or merged now. For a Project without a
 * GitHub repo the button merges with git (ADR-0050), and nothing else is offered. A merge is
 * carried out after the dialog has closed: how it goes, and what it came to, is under the button.
 */
export function PullRequestSection({ taskId, hasBranch, unfinishedRun, style }: Props) {
  const found = usePullRequest(taskId, unfinishedRun, hasBranch)
  const progress = useMergeProgress(taskId)
  const [dialogOpen, setDialogOpen] = useState(false)
  const opener = useRef<HTMLButtonElement>(null)
  const told = useRef<HTMLDivElement>(null)
  // A press closed the dialog: the focus goes to the line that says how the merge goes, which
  // stays whatever becomes of the button.
  const [toTold, setToTold] = useState(false)
  // Without the branch, what was last read of it no longer holds.
  const standing = hasBranch ? found.data : undefined
  const error = hasBranch ? found.error : null
  const offer = pullRequestOffer(standing)
  const button = sectionButton(offer, progress.data)
  const state = progress.data?.state
  useDiscardAssessment(taskId, state, dialogOpen)
  useReadMergeAhead(
    taskId,
    !dialogOpen &&
      state !== undefined &&
      state !== 'working' &&
      button !== null &&
      !button.disabled,
    standing,
  )
  const working = state === 'working'
  const ended = endedLines(progress.data)
  const telling = working || ended.length > 0
  useEffect(() => {
    if (toTold && told.current) {
      told.current.focus()
      setToTold(false)
    }
  }, [toTold, telling])
  const url = progress.data?.result?.url
  const focusTold = useCallback(() => queueMicrotask(() => told.current?.focus()), [])
  // The dialog, and what a merge said, outlive the Pull request being read again: once merged, the
  // Worktree may be gone, and with it what the button needs.
  const dialog = dialogOpen && (
    <MergeDialog
      taskId={taskId}
      onClose={(started) => {
        setDialogOpen(false)
        if (started) setToTold(true)
        // Back to the button that opened it, as the dialog itself does not give the focus back.
        // A merge made elsewhere may have taken or disabled it: then to the line that says so.
        else
          queueMicrotask(() => {
            const button = opener.current
            if (button && !button.disabled) button.focus()
            else told.current?.focus()
          })
      }}
    />
  )
  const shown = !error && button !== null
  const section = (error || shown || telling) && (
    <div style={{ display: 'grid', gap: 4, justifyItems: 'start', alignContent: 'start', ...style }}>
      {error && (
        <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
          Could not look for a Pull request: {error.message}
        </p>
      )}
      {shown && (
        <div
          style={{
            display: 'flex',
            gap: 8,
            flexWrap: 'wrap',
            alignItems: 'center',
          }}
        >
          <button
            ref={opener}
            type="button"
            className="merge-button"
            disabled={button.disabled}
            aria-disabled={button.busy || undefined}
            data-busy={button.busy || undefined}
            onClick={() => {
              if (!button.busy) setDialogOpen(true)
            }}
          >
            {button.label}
          </button>
          {offer.kind !== 'hidden' && offer.url && (
            <a href={offer.url} target="_blank" rel="noreferrer">
              Pull request
            </a>
          )}
        </div>
      )}
      {shown && !button.busy && offer.kind === 'disabled' && (
        <small className="muted" role="note">
          {offer.reason}
        </small>
      )}
      {telling && (
        <div
          ref={told}
          tabIndex={-1}
          role="status"
          style={{ display: 'grid', gap: 4, overflowWrap: 'anywhere' }}
        >
          {progress.data && working && (
            <Working progress={progress.data} receivedAt={progress.dataUpdatedAt} />
          )}
          {isWaiting(progress.data) && <StopWaiting taskId={taskId} onFocusLost={focusTold} />}
          {ended.map(({ text, warning }) => (
            // Failed checks are named a line each.
            <small
              key={text}
              className={warning ? 'warning' : 'muted'}
              style={{ whiteSpace: 'pre-line' }}
            >
              {text}
            </small>
          ))}
          {url && (
            <small>
              <a href={url} target="_blank" rel="noreferrer">
                Pull request
              </a>
            </small>
          )}
        </div>
      )}
    </div>
  )
  // The dialog keeps its place whatever is beside it: the Pull request is read anew when a Run
  // begins, and a dialog that moved would lose what it just did.
  return (
    <>
      {section}
      {dialog}
    </>
  )
}

function Working({ progress, receivedAt }: { progress: MergeProgress; receivedAt: number }) {
  const now = useNow(1000)
  return (
    <small className="muted loading-line">
      {workingLine(progress, secondsSoFar(progress, receivedAt, now))}
    </small>
  )
}

/**
 * Ends a wait for checks without merging. `onFocusLost` is called where it has the keyboard focus
 * as it goes, which it does as the wait ends.
 */
function StopWaiting({ taskId, onFocusLost }: { taskId: number; onFocusLost: () => void }) {
  const stop = useStopWaiting(taskId)
  const button = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    const own = button.current
    // Runs while the button is still in the page, and so still has the focus.
    return () => {
      if (own === document.activeElement) onFocusLost()
    }
  }, [onFocusLost])
  return (
    <>
      <button
        ref={button}
        type="button"
        className="merge-button"
        aria-disabled={stop.isPending || undefined}
        onClick={() => {
          if (!stop.isPending) stop.mutate()
        }}
      >
        Stop waiting
      </button>
      {stop.error && <small className="warning">{stop.error.message}</small>}
    </>
  )
}

/**
 * Throws away the assessment kept for the Task as a merge begins or ends, also where it was
 * pressed on another device. An open dialog keeps what it shows.
 */
function useDiscardAssessment(taskId: number, state: string | undefined, dialogOpen: boolean) {
  const queryClient = useQueryClient()
  const before = useRef(state)
  useEffect(() => {
    if (before.current !== undefined && before.current !== state && !dialogOpen) {
      queryClient.removeQueries({ queryKey: [MERGE_ASSESSMENT_KEY, taskId] })
    }
    before.current = state
  }, [queryClient, taskId, state, dialogOpen])
}
