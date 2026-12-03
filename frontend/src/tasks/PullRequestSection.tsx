import { useState } from 'react'
import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'
import { useOpenPullRequest, usePullRequest } from './api'
import {
  canOpenPullRequest,
  pullRequestOffer,
  pullRequestRequest,
  type PullRequestState,
} from './pullRequest'

type Props = {
  taskId: number
  /** Whether the Task has a Worktree branch to read the Pull request of. */
  hasBranch: boolean
  /** Whether a Run of a Workflow on the Task is Queued, Running or At a Gate. */
  unfinishedRun: boolean
}

/**
 * **Open Pull request** for a Task: the link where GitHub shows one for its branch, the button, or
 * the button disabled with its reason. Nothing for a Project without a GitHub repo. The button
 * opens a dialog to edit the title and body, then pushes the branch and opens a draft.
 */
export function PullRequestSection({ taskId, hasBranch, unfinishedRun }: Props) {
  const found = usePullRequest(taskId, unfinishedRun, hasBranch)
  const [dialogOpen, setDialogOpen] = useState(false)
  const offer = pullRequestOffer(found.data)
  if (found.error) {
    return (
      <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
        Could not look for a Pull request: {found.error.message}
      </p>
    )
  }
  if (offer.kind === 'hidden') return null
  return (
    <div style={{ display: 'grid', gap: 4, justifyItems: 'start' }}>
      {offer.kind === 'link' ? (
        <a href={offer.url} target="_blank" rel="noreferrer">
          Pull request
        </a>
      ) : (
        <button
          type="button"
          disabled={offer.kind === 'disabled'}
          onClick={() => setDialogOpen(true)}
        >
          Open Pull request
        </button>
      )}
      {offer.kind === 'disabled' && (
        <small className="muted" role="note">
          {offer.reason}
        </small>
      )}
      {dialogOpen && found.data && (
        <PullRequestDialog
          taskId={taskId}
          state={found.data}
          onClose={() => setDialogOpen(false)}
        />
      )}
    </div>
  )
}

function PullRequestDialog({
  taskId,
  state,
  onClose,
}: {
  taskId: number
  state: PullRequestState
  onClose: () => void
}) {
  const dialogProps = useDialogProps()
  useBackToClose(onClose)
  const open = useOpenPullRequest(taskId)
  const [title, setTitle] = useState(state.title)
  const [body, setBody] = useState(state.body)

  return (
    <dialog open aria-label="Open Pull request" {...dialogProps}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (!canOpenPullRequest(title)) return
          open.mutate(pullRequestRequest(title, body), { onSuccess: onClose })
        }}
        style={{ display: 'grid', gap: 8, minWidth: 'min(32rem, 100%)' }}
      >
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Open Pull request</h2>
        <p className="muted" style={{ margin: 0 }}>
          Pushes the Task's branch as it is and opens a draft against the default branch.
        </p>
        {state.warning && (
          <p role="status" className="warning" style={{ margin: 0, overflowWrap: 'anywhere' }}>
            {state.warning}
          </p>
        )}
        <label style={{ display: 'grid', gap: 2 }}>
          Title
          <input value={title} onChange={(e) => setTitle(e.target.value)} autoFocus />
        </label>
        <label style={{ display: 'grid', gap: 2 }}>
          Description
          <textarea value={body} rows={6} onChange={(e) => setBody(e.target.value)} />
        </label>
        {open.error && (
          <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
            {open.error.message}
          </p>
        )}
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="submit" disabled={open.isPending || !canOpenPullRequest(title)}>
            {open.isPending ? 'Opening…' : 'Open draft'}
          </button>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
