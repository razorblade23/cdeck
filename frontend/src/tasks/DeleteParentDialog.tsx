import { useState } from 'react'
import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'

type Props = {
  /** The question about the Task itself, as asked for a Task with no Child Tasks. */
  question: string
  /** The sentence naming the Notes that come back, for each choice; empty where none do. */
  comingBack: { keep: string; delete: string }
  /** How many Child Tasks it has of its own. */
  childCount: number
  /** Whether the Task has a parent, which the Child Tasks then pass to. */
  hasParent: boolean
  onConfirm: (children: 'keep' | 'delete') => void
  onCancel: () => void
}

/**
 * Deleting a Parent Task: keep its Child Tasks, which is the default, or delete them, and all
 * below them, too.
 */
export function DeleteParentDialog({
  question,
  comingBack,
  childCount,
  hasParent,
  onConfirm,
  onCancel,
}: Props) {
  const dialogProps = useDialogProps()
  const [children, setChildren] = useState<'keep' | 'delete'>('keep')
  useBackToClose(onCancel)
  const them = childCount === 1 ? 'Child Task' : 'Child Tasks'

  return (
    <dialog
      open
      aria-label="Delete a Parent Task"
      {...dialogProps}
      className={`${dialogProps.className ?? ''} parent-dialog`.trim()}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          onConfirm(children)
        }}
        style={{ display: 'grid', gap: 8 }}
      >
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Delete it?</h2>
        <p style={{ margin: 0, overflowWrap: 'anywhere' }}>{question}</p>
        <label className="choice">
          <input
            type="radio"
            name="children"
            checked={children === 'keep'}
            onChange={() => setChildren('keep')}
          />
          <span>
            Keep its {childCount} {them}
            <small>
              {hasParent
                ? 'They go under its own parent.'
                : 'Open ones come onto the board in its Column, or in Later if it is in Now.'}
            </small>
          </span>
        </label>
        <label className="choice">
          <input
            type="radio"
            name="children"
            checked={children === 'delete'}
            onChange={() => setChildren('delete')}
          />
          <span>
            Delete them too, at every level
            <small>
              Refused, naming which, while any has a live Session, an unfinished Run or unfinished
              work in its Worktree.
            </small>
          </span>
        </label>
        {comingBack[children] && (
          <p role="status" style={{ margin: 0 }}>
            {comingBack[children].trim()}
          </p>
        )}
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="submit" data-variant="danger">
            Delete
          </button>
          <button type="button" onClick={onCancel} autoFocus>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
