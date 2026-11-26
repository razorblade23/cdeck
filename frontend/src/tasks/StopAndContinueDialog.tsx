import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'

type Props = {
  /** The Task whose Session keeps the Project busy. */
  holdingTitle: string
  /** Stop that Session, then go on with what was refused. */
  onConfirm: () => void
  /** Change nothing. */
  onCancel: () => void
}

/** The Project is busy: offers to stop the Session holding it and continue, once confirmed. */
export function StopAndContinueDialog({ holdingTitle, onConfirm, onCancel }: Props) {
  const dialogProps = useDialogProps()
  useBackToClose(onCancel)

  return (
    <dialog open aria-label="Project busy" {...dialogProps}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          onConfirm()
        }}
        style={{ display: 'grid', gap: 8 }}
      >
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>This Project already has a Session</h2>
        <p style={{ margin: 0, overflowWrap: 'anywhere' }}>
          It is on "{holdingTitle}". Stop it and continue? This ends Claude Code there.
        </p>
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="submit">Stop it and continue</button>
          {/* Focused, so that a stray Enter ends nothing. */}
          <button type="button" autoFocus onClick={onCancel}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
