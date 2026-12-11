import { useAgentName } from '../agents/api'
import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'

type Props = {
  title: string
  /** The key of the Agent of the Task's Session. */
  agent: string
  /** Make the move to Done, stopping the Task's Session or leaving it running. */
  onConfirm: (stopSession: boolean) => void
  /** Leave the Task where it is. */
  onCancel: () => void
}

/** A Task with a live Session is moving to Done: Stop is the default, keeping it open the choice. */
export function StopOnDoneDialog({ title, agent: agentKey, onConfirm, onCancel }: Props) {
  const dialogProps = useDialogProps()
  const agent = useAgentName(agentKey)
  useBackToClose(onCancel)

  return (
    <dialog open aria-label="Stop the Session" {...dialogProps}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          onConfirm(true)
        }}
        style={{ display: 'grid', gap: 8 }}
      >
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Stop the Session too?</h2>
        <p style={{ margin: 0, overflowWrap: 'anywhere' }}>
          "{title}" is moving to Done while {agent} is still running.
        </p>
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="submit" data-variant="danger" autoFocus>
            Stop
          </button>
          <button type="button" onClick={() => onConfirm(false)}>
            Keep it running
          </button>
          <button type="button" onClick={onCancel}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
