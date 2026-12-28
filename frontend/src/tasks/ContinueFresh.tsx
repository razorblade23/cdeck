import { useState } from 'react'
import { Icon } from '../icons'
import {
  useCancelContinueFresh,
  useContinueFresh,
  useLiveSessions,
  useSendContinuationNote,
} from './api'
import { continueFreshView, isUnderWay } from './continueFresh'

/**
 * Continue fresh for a Task with a live Session, in its panel: the button, with why it can't be
 * pressed or how the last one ended under it. While one is under way the button says what cdeck is
 * doing, with **Cancel** until the conversation is being cleared, and after a Note that didn't get through
 * it sends it again. Nothing for an Agent that doesn't support it. Key it by the Task.
 */
export function ContinueFresh({ taskId }: { taskId: number }) {
  const sessions = useLiveSessions().data?.list
  const session = sessions?.find((s) => s.task_id === taskId)
  const [wasUnderWay, setWasUnderWay] = useState(false)
  const press = useContinueFresh(taskId)
  const cancel = useCancelContinueFresh(taskId)
  const send = useSendContinuationNote(taskId)
  if (session && wasUnderWay !== isUnderWay(session)) setWasUnderWay(isUnderWay(session))
  // Sessions that can't be listed say nothing of whether this one has ended.
  const view = sessions ? continueFreshView(session, wasUnderWay) : null
  if (view === null) return null
  const { button, outcome } = view
  const action = button ?? view.send
  const error = action && (press.error ?? cancel.error ?? send.error)
  const pressing = view.send ? send : press
  return (
    <div className="continue-fresh">
      {action && (
        <div className="continue-fresh-row">
          <button
            type="button"
            className="quiet-button"
            data-busy={view.busy || undefined}
            disabled={action.disabled || pressing.isPending}
            onClick={() => {
              cancel.reset()
              press.reset()
              send.reset()
              pressing.mutate()
            }}
          >
            <Icon name="note" />
            {action.label}
          </button>
          {view.cancel && (
            <button type="button" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
              {cancel.isPending ? 'Cancelling…' : 'Cancel'}
            </button>
          )}
        </div>
      )}
      {error && <p role="alert">{error.message}</p>}
      {/* Always there, so that a screen reader is told of what comes to stand in it. */}
      <p role="status">
        {view.busy && <span className="sr-only">{button?.label}</span>}
        {outcome && !outcome.failed && outcome.text}
      </p>
      {outcome?.failed && !error && <p role="alert">{outcome.text}</p>}
      {action?.why && <p>{action.why}</p>}
    </div>
  )
}
