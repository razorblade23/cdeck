import { useRef, useState } from 'react'
import { usePullRequest } from './api'
import { MergeDialog } from './MergeDialog'
import {
  mergeOutcome,
  pullRequestButtonLabel,
  pullRequestOffer,
  type MergeResult,
} from './pullRequest'

type Props = {
  taskId: number
  /** Whether the Task has a Worktree branch to read the Pull request of. */
  hasBranch: boolean
  /** Whether a Run of a Workflow on the Task is unfinished. */
  unfinishedRun: boolean
}

/**
 * The Pull request of a Task: the link where GitHub shows one for its branch, and the button
 * that opens the dialog to merge it or, where there is none, to open one. The button is disabled
 * with its reason where a Pull request may not be opened or merged now. Nothing for a Project
 * without a GitHub repo. What a Merge that did not finish the Task said stays under the button
 * after the dialog is closed.
 */
export function PullRequestSection({ taskId, hasBranch, unfinishedRun }: Props) {
  const found = usePullRequest(taskId, unfinishedRun, hasBranch)
  const [dialogOpen, setDialogOpen] = useState(false)
  const opener = useRef<HTMLButtonElement>(null)
  const [merged, setMerged] = useState<MergeResult | null>(null)
  const offer = pullRequestOffer(found.data)
  const left = merged && !merged.finished ? mergeOutcome(merged).lines.slice(1) : []
  // The dialog, and what a merge said, outlive the Pull request being read again: once merged, the
  // Worktree may be gone, and with it what the button needs.
  const dialog = dialogOpen && (
    <MergeDialog
      taskId={taskId}
      onClose={() => {
        setDialogOpen(false)
        // Back to the button that opened it, as the dialog itself does not give the focus back.
        queueMicrotask(() => opener.current?.focus())
      }}
      onMerged={setMerged}
    />
  )
  if (found.error) {
    return (
      <>
        <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
          Could not look for a Pull request: {found.error.message}
        </p>
        {dialog}
      </>
    )
  }
  if (offer.kind === 'hidden') return <>{dialog}</>
  return (
    <div style={{ display: 'grid', gap: 4, justifyItems: 'start' }}>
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
          disabled={offer.kind === 'disabled'}
          onClick={() => setDialogOpen(true)}
        >
          {left.length > 0 ? 'Finish Task' : pullRequestButtonLabel(offer.url)}
        </button>
        {offer.url && (
          <a href={offer.url} target="_blank" rel="noreferrer">
            Pull request
          </a>
        )}
      </div>
      {offer.kind === 'disabled' && (
        <small className="muted" role="note">
          {offer.reason}
        </small>
      )}
      {left.map((line) => (
        <small key={line} className="warning" role="status">
          {line}
        </small>
      ))}
      {dialog}
    </div>
  )
}
