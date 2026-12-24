import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'
import { blockerNames } from './blockers'
import { claimHolder } from './claims.ts'
import type { Task } from './api'

type Props = {
  title: string
  /** The blockers that are not yet in Done. */
  blockers: readonly { id: number; number: number; title: string }[]
  /** The Claim another Session holds on it, if any. */
  claim?: Task['claim']
  onConfirm: () => void
  onCancel: () => void
}

/**
 * A Start on a Blocked Task, or one another Session has Claimed, only warns, naming what blocks it
 * and whose Claim it is, in one dialog if both, and lets you go on.
 */
export function BlockedStartDialog({ title, blockers, claim, onConfirm, onCancel }: Props) {
  const dialogProps = useDialogProps()
  useBackToClose(onCancel)

  return (
    <dialog open aria-label={blockers.length > 0 ? 'Blocked Task' : 'Claimed Task'} {...dialogProps}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          onConfirm()
        }}
        style={{ display: 'grid', gap: 8 }}
      >
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>
          Start a {blockers.length > 0 ? 'Blocked' : 'Claimed'} Task?
        </h2>
        {blockers.length > 0 && (
          <p style={{ margin: 0, overflowWrap: 'anywhere' }}>
            "{title}" is Blocked by {blockerNames(blockers)}, which{' '}
            {blockers.length === 1 ? 'is' : 'are'} not in Done yet.
          </p>
        )}
        {claim && (
          <p style={{ margin: 0, overflowWrap: 'anywhere' }}>
            "{title}" is Claimed by the Session on {claimHolder(claim)}.
          </p>
        )}
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="submit" data-variant="primary" autoFocus>
            Start anyway
          </button>
          <button type="button" onClick={onCancel}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
