import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'
import { placeName } from './parentCard'
import { taskNumber } from './taskNumber'
import type { ChildrenOpen } from './api'

type Props = {
  refusal: ChildrenOpen
  /** Finish the Task with all of its open Child Tasks, which are then finished as `wontfix`. */
  onConfirm: () => void
  /** Leave the Parent Task, and all below it, where they are. */
  onCancel: () => void
}

/**
 * A Parent Task with open Child Tasks is going to Done: finish them as `wontfix` too, or leave the
 * Parent Task open, which is the default.
 */
export function FinishChildrenDialog({ refusal, onConfirm, onCancel }: Props) {
  const dialogProps = useDialogProps()
  useBackToClose(onCancel)
  const { children } = refusal

  return (
    <dialog
      open
      aria-label="Open Child Tasks"
      {...dialogProps}
      className={`${dialogProps.className ?? ''} parent-dialog`.trim()}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          onConfirm()
        }}
        style={{ display: 'grid', gap: 8 }}
      >
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Finish its Child Tasks too?</h2>
        <p style={{ margin: 0, overflowWrap: 'anywhere' }}>
          "{refusal.title}" has {children.length} open Child Task{children.length === 1 ? '' : 's'},
          at any level:
        </p>
        <ul style={{ margin: 0, overflowWrap: 'anywhere' }}>
          {children.map((child) => (
            <li key={child.id}>
              {taskNumber(child.number)} {child.title}{' '}
              <small>({placeName({ column: child.column, parent_id: refusal.taskId })})</small>
            </li>
          ))}
        </ul>
        <p style={{ margin: 0 }}>
          Finishing them gives each the <code>wontfix</code> Label, as dropped, not done.
        </p>
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="submit" data-variant="danger">
            Finish them as wontfix
          </button>
          <button type="button" onClick={onCancel} autoFocus>
            Leave it open
          </button>
        </div>
      </form>
    </dialog>
  )
}
