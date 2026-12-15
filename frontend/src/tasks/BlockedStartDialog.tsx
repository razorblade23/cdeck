import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'
import { blockerNames } from './blockers'

type Props = {
  title: string
  /** The blockers that are not yet in Done. */
  blockers: readonly { id: number; title: string }[]
  onConfirm: () => void
  onCancel: () => void
}

/** A Start on a Blocked Task only warns, naming what blocks it, and lets you go on. */
export function BlockedStartDialog({ title, blockers, onConfirm, onCancel }: Props) {
  const dialogProps = useDialogProps()
  useBackToClose(onCancel)

  return (
    <dialog open aria-label="Blocked Task" {...dialogProps}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          onConfirm()
        }}
        style={{ display: 'grid', gap: 8 }}
      >
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Start a Blocked Task?</h2>
        <p style={{ margin: 0, overflowWrap: 'anywhere' }}>
          "{title}" is waiting for {blockerNames(blockers)}, which {blockers.length === 1 ? 'is' : 'are'}{' '}
          not in Done yet.
        </p>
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
