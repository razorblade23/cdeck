import { useAgentNames } from '../agents/api'
import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'
import type { HoldingTask } from './api'

type Props = {
  /** The Tasks whose Sessions keep the Project busy, at least one. */
  holdingTasks: HoldingTask[]
  /** Stop those Sessions, then go on with what was refused. */
  onConfirm: () => void
  /** Change nothing. */
  onCancel: () => void
}

/** The Project is busy: offers to stop the Sessions holding it and continue, once confirmed. */
export function StopAndContinueDialog({ holdingTasks, onConfirm, onCancel }: Props) {
  const dialogProps = useDialogProps()
  const agent = useAgentNames(holdingTasks.map((task) => task.agent))
  useBackToClose(onCancel)
  const several = holdingTasks.length > 1
  const action = several ? 'Stop them and continue' : 'Stop it and continue'

  return (
    <dialog open aria-label="Project busy" {...dialogProps}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          onConfirm()
        }}
        style={{ display: 'grid', gap: 8 }}
      >
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>
          {several ? 'This Project already has Sessions' : 'This Project already has a Session'}
        </h2>
        {several ? (
          <>
            <p style={{ margin: 0 }}>They are on:</p>
            <ul style={{ margin: 0, overflowWrap: 'anywhere' }}>
              {holdingTasks.map((task) => (
                <li key={task.id}>"{task.title}"</li>
              ))}
            </ul>
            <p style={{ margin: 0 }}>{action}? This ends {agent} in each of them.</p>
          </>
        ) : (
          <p style={{ margin: 0, overflowWrap: 'anywhere' }}>
            It is on "{holdingTasks[0].title}". {action}? This ends {agent} there.
          </p>
        )}
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="submit" data-variant="danger">
            {action}
          </button>
          {/* Focused, so that a stray Enter ends nothing. */}
          <button type="button" autoFocus onClick={onCancel}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
